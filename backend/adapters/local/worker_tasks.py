"""Spawn entry points. No ASGI dependencies."""
import re
import shutil
from threading import Event, Thread

from backend.core import proc_guard
from backend.core.errors import MESSAGES, problem
from backend.core.schemas import JobStatus as Status, ProgressEvent, StructuredError
from backend.pipeline.compiler import CompilerConfig, DeterministicMidiCompiler
from backend.pipeline.ingestion import ingest
from backend.pipeline.sanitizer import DeterministicSanitizer

IMAGES = {"png", "jpg", "tiff", "webp", "heic", "heif"}


def terminal(jobs, jid, status, error=None):
    labels = {Status.COMPLETED: "Hoàn tất", Status.COMPLETED_WITH_WARNINGS: "Hoàn tất với cảnh báo",
              Status.CANCELLED: "Đã hủy"}
    return jobs.advance(ProgressEvent(job_id=jid, status=status, stage=status.name,
        progress=100, message=error.message if error else labels.get(status, status.name), error=error))


def recognize_pages(pages, manual_corners, report):
    """S4 hook. Pages are in the original multipart order."""
    return problem("E303")


def watch_cli(jobs, jid, done):
    # proc_guard owns process handles in this child, not in the ASGI process.
    while not done.wait(.1):
        if jobs.get(jid).status == Status.CANCELLED and proc_guard.cancel_job(jid):
            return


def run_job(jobs, settings, jid, pages, kind, corners, options):
    out = settings.storage_root / "artifacts" / jid
    done = Event()
    watcher = None
    published = False

    def report(stage, progress, message):
        if not jobs.advance(ProgressEvent(job_id=jid, status=Status.RUNNING,
                                         stage=stage, progress=progress, message=message)):
            raise proc_guard.JobCancelled(jid)

    try:
        report("INGESTION", 0, "Đọc tệp đầu vào")
        if kind == "pdf" or kind in IMAGES:
            raw = recognize_pages(pages, corners, report)
        else:
            if kind in ("mscz", "mscx"):
                watcher = Thread(target=watch_cli, args=(jobs, jid, done), daemon=True)
                watcher.start()
            raw = ingest(pages[0], settings=settings, job_id=jid)
            if not isinstance(raw, StructuredError):
                report("PREPROCESSING", 15, "Đã chuẩn hóa bản nhạc số")
                report("OMR_RECOGNITION", 35, "Bỏ qua nhận dạng ảnh")
                report("TEXT_AND_MERGE", 55, "Dùng lời và các bè trong tệp")
        if isinstance(raw, StructuredError):
            terminal(jobs, jid, Status.FAILED, problem(raw.code))
            return
        report("SANITIZATION", 70, "Kiểm tra MusicXML và trường độ")
        sanitizer = DeterministicSanitizer()
        clean = sanitizer.sanitize(raw)
        report("COMPILATION", 85, "Biên dịch MIDI, MEI và bản đồ đồng bộ")
        compiler = DeterministicMidiCompiler(CompilerConfig(**options))
        result = compiler.compile_clean(clean, out, player=True)
        warnings = sanitizer.rhythm_warning or result.sync_map.warnings
        status = Status.COMPLETED_WITH_WARNINGS if warnings else Status.COMPLETED
        published = terminal(jobs, jid, status)
    except proc_guard.JobCancelled:
        terminal(jobs, jid, Status.CANCELLED)
    except Exception as exc:
        code = getattr(exc, "code", None) or re.split(r"[:_ ]", str(exc), 1)[0]
        terminal(jobs, jid, Status.FAILED, problem(code if code in MESSAGES else "E401"))
    finally:
        done.set()
        if watcher:
            watcher.join()
        if not published:
            shutil.rmtree(out, ignore_errors=True)
