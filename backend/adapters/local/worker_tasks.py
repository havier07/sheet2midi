"""Spawn entry points. No ASGI dependencies."""
import gc
import logging
import re
import shutil
from contextlib import closing
from threading import Event, RLock, Thread
from time import monotonic

from backend.core import proc_guard
from backend.core.errors import MESSAGES, problem
from backend.core.eta_estimator import EtaEstimator, PageProfile
from backend.core.schemas import JobStatus as Status
from backend.core.schemas import ProgressEvent, StructuredError
from backend.pipeline.hitl import compile_editor
from backend.pipeline.ingestion import ingest
from backend.pipeline.sanitizer import DeterministicSanitizer

IMAGES = {"png", "jpg", "tiff", "webp", "heic", "heif"}
log = logging.getLogger(__name__)


def terminal(jobs, jid, status, error=None, **timing):
    labels = {Status.COMPLETED: "Hoàn tất", Status.COMPLETED_WITH_WARNINGS: "Hoàn tất với cảnh báo",
              Status.CANCELLED: "Đã hủy"}
    return jobs.advance(ProgressEvent(job_id=jid, status=status, stage=status.name, **timing,
        progress=100, message=error.user_message if error else labels.get(status, status.name), error=error))


def fail_job(jobs, settings, jid, error, **timing):
    # Publish the diagnostic before the terminal event. Never leave partial
    # artifacts from a failed compile accessible as the current version.
    out = settings.storage_root / "artifacts" / jid
    if jobs.get(jid).status not in (Status.RUNNING, Status.QUEUED):
        return False
    shutil.rmtree(out, ignore_errors=True)
    try:
        out.mkdir(parents=True, exist_ok=True)
        (out / "diagnostic.json").write_text(error.model_dump_json(indent=2), encoding="utf-8")
    except OSError:
        log.exception("Could not persist diagnostic for %s", jid)
    return terminal(jobs, jid, Status.FAILED, error, **timing)


def select_pdf_pages(data, indices):
    # PDFium stays in the isolated worker, including direct uploads from R2.
    from io import BytesIO

    import pypdfium2 as pdf

    with closing(pdf.PdfDocument(data)) as src, closing(pdf.PdfDocument.new()) as dest:
        if indices[-1] >= len(src):
            raise ValueError("E105")
        dest.import_pages(src, pages=indices)
        stream = BytesIO()
        dest.save(stream)
        return stream.getvalue()


def _page_count(kind, pages, limit):
    if kind != "pdf":
        return len(pages) if kind in IMAGES else 0
    try:
        import pypdfium2 as pdf
    except ImportError:
        return 1
    with closing(pdf.PdfDocument(pages[0])) as document:
        return max(1, min(len(document), limit))


def recognize_pages(pages, manual_corners, report, *, settings, jid, kind, eta=None, regions=None, gpu=None):
    """Consume one decoded page at a time, including spread splits."""
    try:
        from PIL import UnidentifiedImageError

        from backend.pipeline.omr import OMRError
        from backend.pipeline.omr.editor_regions import preview_regions
        from backend.pipeline.omr.router import OMRRouter
        from backend.pipeline.omr.stitcher import stitch_pages
        from backend.pipeline.preprocess import (
            PreprocessError,
            preprocess_image,
            preprocess_pdf,
        )
    except ImportError as exc:
        return problem("E303", stage="preprocess_cv", detail=exc)

    def restored():
        if kind == "pdf":
            yield from preprocess_pdf(pages[0], max_pages=settings.max_pages_per_job)
        else:
            for image in pages:
                yield from preprocess_image(image, manual_corners=manual_corners)

    router = OMRRouter(settings, homr=gpu) if gpu else OMRRouter(settings)
    slash_votes = []
    count = len(eta.pages) if eta else _page_count(kind, pages, settings.max_pages_per_job)
    scores = []
    boxes = []
    report("PREPROCESSING", 15, "Khôi phục ảnh và đo khuông nhạc")
    try:
        # enumerate can keep the previous (index, page) tuple alive while
        # the generator renders the next PDF page.
        for page in restored():
            i = len(scores) + 1
            if i > settings.max_pages_per_job:
                raise OMRError("E105", "Too many restored pages")
            count = max(i, count)
            engine = router.engine_for(jid, page)
            name = "Audiveris" if engine == "audiveris" else "HOMR"
            profile = PageProfile(page.source_kind, len(page.staves), engine)
            progress = 15 + round(50 * (i - 1) / count)
            if eta:
                report("OMR_RECOGNITION", progress + round(15/count),
                       f"Nhận dạng trang {i}/{count} ({name})", page=i, profile=profile)
            else:
                report("OMR_RECOGNITION", 35, f"Nhận dạng trang {i}")

            def fusion(i=i, count=count, progress=progress):
                report("TEXT_AND_MERGE", progress + round(43/count),
                       f"Ghép lời và nhãn trang {i}/{count}", page=i)

            def recovery(message):
                report("OMR_RECOGNITION", progress + round(15/count),
                       f"{message} · trang {i}/{count}")

            try:
                scores.append(router.recognize_page(jid, page, page_count=count,
                                                     notify=recovery, slash_votes=slash_votes,
                                                     before_fusion=fusion if eta else None))
                if regions is not None:
                    out = settings.storage_root / "artifacts" / jid
                    boxes.append(preview_regions(page, scores[-1], out, i, jid))
            except OMRError as exc:
                exc.context.update(page=i, page_count=count, engine=name)
                raise
            finally:
                del page
                gc.collect()
            if eta and i < count:
                report("PREPROCESSING", 15 + round(50*i/count),
                       f"Sơ xử lý ảnh trang {i+1}/{count}", page=i+1)
        if not scores:
            raise OMRError("E301", "No pages to recognize")
        report("TEXT_AND_MERGE", 65 if eta else 55, "Ghép các bè và ô nhịp liên trang")
        return stitch_pages(scores, page_regions=boxes if regions is not None else None,
                            score_regions=regions, slash_votes=slash_votes)
    except PreprocessError as exc:
        if isinstance(exc.__cause__, UnidentifiedImageError):
            return problem("E303", stage="preprocess_cv", detail=exc)
        code = {"E104": "E201", "E105": "E301"}.get(exc.code, exc.code)
        return problem(code, stage="preprocess_cv", detail=exc, context={"page": len(scores)+1})


def watch_cli(jobs, jid, done, heartbeat, gpu=None, interval=.2):
    # proc_guard owns process handles in this child, not in the ASGI process.
    next_update = monotonic() + 5
    while not done.wait(interval):
        if jobs.get(jid).status == Status.CANCELLED:
            proc_guard.cancel_job(jid)
            if gpu:
                gpu.cancel(jid)
        elif monotonic() >= next_update:
            heartbeat()
            next_update = monotonic() + 5


def run_job(jobs, settings, jid, pages, kind, corners, options, *, gpu=None, storage=None):
    out = settings.storage_root / "artifacts" / jid
    done = Event()
    watcher = None
    published = False
    eta = None
    lock = RLock()
    latest = {}
    current = "ingestion"
    omr = kind == "pdf" or kind in IMAGES

    def publish():
        with lock:
            if done.is_set() or not latest:
                return False
            return jobs.advance(ProgressEvent(job_id=jid, status=Status.RUNNING,
                                              **latest, **eta.snapshot()))

    def report(stage, progress, message, *, page=0, profile=None):
        nonlocal current
        with lock:
            if stage == "PREPROCESSING" and omr:
                eta.begin("preprocess_cv", page or 1)
            elif stage == "OMR_RECOGNITION" and profile:
                eta.describe(page, profile)
                eta.begin("omr_recognition", page)
            elif stage == "TEXT_AND_MERGE" and page:
                eta.begin("ocr_fusion", page)
            elif stage == "SANITIZATION":
                eta.begin("compile_mei")
            current = eta.active[0] if eta.active else "ingestion"
            latest.update(stage=stage, progress=max(latest.get("progress", 0), progress), message=message)
            if not publish():
                raise proc_guard.JobCancelled(jid)

    def fail(error):
        with lock:
            done.set()
            if eta:
                eta.finish("failed")
            return fail_job(jobs, settings, jid, error, **(eta.snapshot() if eta else {}))

    try:
        if "_pdf_indices" in options:
            if kind != "pdf":
                raise ValueError("E106")
            options = dict(options)
            pages = [select_pdf_pages(pages[0], options.pop("_pdf_indices"))]
        count = _page_count(kind, pages, settings.max_pages_per_job)
        eta = EtaEstimator(settings.storage_root, source=kind, page_count=count,
                           cpu_timeout=settings.omr_timeout_cpu_sec)
        report("INGESTION", 0, "Đọc tệp đầu vào")
        if omr or kind in ("mscz", "mscx"):
            watcher = Thread(target=watch_cli, args=(jobs, jid, done, publish, gpu,
                                                     1.5 if storage else .2), daemon=True)
            watcher.start()
        regions = {}
        if omr:
            raw = recognize_pages(pages, corners, report, settings=settings, jid=jid, kind=kind,
                                  eta=eta, regions=regions, gpu=gpu)
        else:
            raw = ingest(pages[0], settings=settings, job_id=jid)
            if not isinstance(raw, StructuredError):
                report("PREPROCESSING", 15, "Đã chuẩn hóa bản nhạc số")
                report("OMR_RECOGNITION", 35, "Bỏ qua nhận dạng ảnh")
                report("TEXT_AND_MERGE", 55, "Dùng lời và các bè trong tệp")
        if isinstance(raw, StructuredError):
            if raw.stage == "request":
                raw = problem(raw.code, stage=current, detail=raw.message)
            published = fail(raw)
            return
        report("SANITIZATION", 70, "Kiểm tra MusicXML và trường độ")
        sanitizer = DeterministicSanitizer()
        clean = sanitizer.sanitize(raw)
        report("COMPILATION", 85, "Biên dịch MIDI, MEI và bản đồ đồng bộ")
        result = compile_editor(clean, out, sanitizer, options=options, omr=omr, regions=regions)
        if storage:
            try:
                storage.publish(jid, out)
            except Exception as exc:
                published = fail(problem("E303", stage="storage", detail=type(exc).__name__,
                                         message="Không thể lưu kết quả lên kho đám mây."))
                return
        warnings = sanitizer.rhythm_warning or result.sync_map.warnings
        status = Status.COMPLETED_WITH_WARNINGS if warnings else Status.COMPLETED
        with lock:
            done.set()
            eta.finish()
            published = terminal(jobs, jid, status, **eta.snapshot())
    except proc_guard.JobCancelled:
        terminal(jobs, jid, Status.CANCELLED)
    except Exception as exc:
        log.exception("Job %s failed during %s", jid, current)
        code = getattr(exc, "code", None) or re.split(r"[:_ ]", str(exc), 1)[0]
        published = fail(problem(code if code in MESSAGES else "E401", stage=current,
                                 subcode=getattr(exc, "subcode", ""), detail=exc,
                                 context=getattr(exc, "context", {})))
    finally:
        done.set()
        if watcher:
            watcher.join()
        if not published:
            shutil.rmtree(out, ignore_errors=True)
