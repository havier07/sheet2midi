"""Route S4A pages by the largest staff system and stitch in capture order."""
from collections.abc import Iterable, Sized
from dataclasses import replace
from io import BytesIO
from itertools import pairwise
from time import monotonic
from typing import Literal

from PIL import Image

from backend.core.config import Settings, omr_deadline
from backend.core.ports import OMREnginePort
from backend.pipeline.cv_verifier import barlines, rebase_strip
from backend.pipeline.preprocess import RestoredPage

from . import OMRError
from ._healing import heal_measures
from .audiveris_engine import AudiverisEngine
from .homr_engine import HomrEngine
from .stitcher import apply_page_context, count_systems, stitch_pages


def _paired_rows(page):
    """Locate repeated grand staves independently of the engine's print marks."""
    rows = page.staves
    if (not page.inverted or not page.staffspace or len(rows) < 4 or len(rows) % 2
            or any(s.lines != 5 for s in rows)):
        return []
    height = len(page.gray_clean)
    gaps = [(a.source_bbox[3] * height, b.source_bbox[1] * height) for a, b in pairwise(rows)]
    inner = max(b - a for a, b in gaps[::2])
    if min(b - a for a, b in gaps[1::2]) < max(1.5 * inner, 6 * page.staffspace):
        return []
    cuts = [0]
    for a, b in gaps[1::2]:
        # Prefer whitespace near the midpoint, away from ledger lines.
        start, end = round((2*a+b)/3), round((a+2*b)/3)
        density = (page.binary_wolf[start:end] == 0).sum(axis=1)
        cuts.append(min(range(start, end), key=lambda y: (density[y-start], abs(2*y-a-b))))
    return [*cuts, height]


def _largest_system(page: RestoredPage) -> int:
    """Prefer verified grand staves when annotations fill inter-system gaps.

    A barline crossing the gap keeps staves together even on a widely spaced
    system. For ambiguous layouts retain the conservative S4A page count.
    """
    if len(page.staves) <= 2 or not page.staffspace:
        return len(page.staves)
    height = page.binary_wolf.shape[0]
    largest = size = 1
    for above, below in pairwise(page.staves):
        top = round(above.source_bbox[3] * height)
        bottom = round(below.source_bbox[1] * height)
        gap = page.binary_wolf[top:bottom]
        if (bottom - top >= 7 * page.staffspace and
                (gap.min(axis=1) > 0).sum() >= page.staffspace):
            size = 1
        else:
            size += 1
            largest = max(largest, size)
    return 2 if largest > 2 and _grand_staff(page) else largest


def _grand_staff(page, locked=False):
    """Require repeated through-bars inside pairs and none across pairs.

    A pedal row or ledger lines can consume most of the blank pixel rows.
    Once established, tolerate a broken separator inside a pair on scans.
    """
    rows, s = page.staves, page.staffspace
    if not rows or len(rows) % 2 or not s or any(row.lines != 5 for row in rows):
        return False
    h = len(page.gray_clean)
    for i, (upper, lower) in enumerate(pairwise(rows)):
        a, b = round(upper.source_bbox[3]*h), round(lower.source_bbox[1]*h)
        if b <= a:
            return False
        if i % 2:
            if b-a < 4*s or barlines(page.gray_clean[a:b] < 155, s):
                return False
        else:
            top, bottom = round(upper.source_bbox[1]*h), round(lower.source_bbox[3]*h)
            if len(barlines(page.gray_clean[top:bottom] < 155, s)) < (1 if locked else 2):
                return False
    return True


def select_engine(page: RestoredPage) -> Literal["audiveris", "homr"]:
    if not page.staves:
        raise OMRError("E301", "No staves to recognize")
    if any(staff.lines != 5 for staff in page.staves):
        return "audiveris"
    if _largest_system(page) > 2:
        return "audiveris"
    return "homr"


class OMRRouter:
    def __init__(self, settings: Settings | None = None, *,
                 audiveris: OMREnginePort | None = None, homr: OMREnginePort | None = None):
        self.settings = settings or Settings()
        # Enabling one-line percussion also enables Audiveris' drum head
        # templates. Avoid that extra search for all-pitched systems.
        self.pitched = audiveris or AudiverisEngine(self.settings, one_line_staves=False)
        self.cloud = self.settings.app_mode == 'cloud'
        self.remote = homr if self.cloud else None
        self._piano_job = None
        self.engines = {
            "audiveris": audiveris or AudiverisEngine(self.settings),
            "homr": homr or HomrEngine(self.settings),
        }

    def engine_for(self, job_id, page):
        # Routers consume a document in order. Never carry a lock across
        # jobs or use it to override a connected score or a percussion row.
        if self._piano_job != job_id:
            self._piano_job = None
        if _grand_staff(page, self._piano_job == job_id):
            self._piano_job = job_id
            return "homr" if not self.cloud or self.remote else "audiveris"
        return select_engine(page)

    @staticmethod
    def _png(page, name, economical=False):
        raster = Image.fromarray(page.gray_clean)
        ratio = 1
        # Direct SDK callers may supply a restored screenshot at native scale.
        if (name == "audiveris" and page.source_kind == "screenshot"
                and page.staffspace is not None and page.staffspace < 14):
            if page.staffspace < 6:
                raise OMRError("E202", "Staff spacing below 6px")
            ratio = 18 / page.staffspace
        if economical:
            ratio = min(ratio * .8, 240 / page.effective_dpi) if page.effective_dpi else ratio * .8
            if page.staffspace:
                ratio = max(ratio, 6 / page.staffspace)
        if ratio != 1:
            raster = raster.resize(tuple(max(1, round(v * ratio)) for v in raster.size),
                                   Image.Resampling.LANCZOS)
        with raster, BytesIO() as image:
            raster.save(image, format="PNG", **({"dpi": (240, 240)} if economical else {}))
            return image.getvalue()

    def _recognize(self, job_id, page, name, timeout, notify):
        if name == "homr" and self.cloud:
            if self.remote:
                try:
                    return self.remote.recognize(job_id, self._png(page, name),
                                                 timeout_sec=self.settings.omr_timeout_gpu_sec)
                except OMRError as exc:
                    if self._piano_job == job_id:
                        raise
                    if notify:
                        notify(f"{exc.code} · Chuyển sang Audiveris CPU")
            elif notify:
                notify("Chạy Audiveris CPU")
            name = "audiveris"
        if name == "homr":
            return self.engines[name].recognize(job_id, self._png(page, name), timeout_sec=timeout)
        engine = self.pitched if all(s.lines == 5 for s in page.staves) else self.engines[name]
        failures = []
        for attempt in (1, 2):
            if attempt == 2 and notify:
                notify("Thử lại Audiveris ở chế độ tiết kiệm RAM")
            try:
                image = self._png(page, name, attempt == 2)
                if isinstance(engine, AudiverisEngine):
                    return engine.recognize_once(job_id, image, timeout_sec=timeout, low_memory=attempt == 2)
                return engine.recognize(job_id, image, timeout_sec=timeout)
            except OMRError as exc:
                if exc.code not in {"E311", "E312"} and not (attempt == 2 and exc.code == "E301"):
                    raise
                failures.append(dict(exc.context, attempt=attempt, code=exc.code))
            finally:
                image = None
        if self.cloud:
            last = failures[-1].copy()
            raise OMRError(last.pop("code"), "Audiveris failed twice", **last)
        if notify:
            notify("Chuyển sang HOMR dự phòng")
        try:
            return self.engines["homr"].recognize(job_id, self._png(page, "homr"), timeout_sec=timeout)
        except OMRError as exc:
            # Keep the original timeout or final crash for existing API consumers.
            primary = failures[0] if failures[0]["code"] == "E311" else failures[-1]
            context = dict(primary, engine="Audiveris", attempts=failures,
                           fallback=dict(exc.context, engine="HOMR", code=exc.code))
            raise OMRError(context.pop("code"), f"Audiveris failed twice, HOMR: {exc}", **context) from exc

    def recognize_page(self, job_id: str, page: RestoredPage, *, page_count=1,
                       before_fusion=None, notify=None, slash_votes=None) -> bytes:
        timeout = omr_deadline(page_count, self.settings.omr_timeout_cpu_sec)
        deadline = monotonic() + timeout
        name = self.engine_for(job_id, page)
        raw = self._recognize(job_id, page, name, timeout, notify)
        cuts = _paired_rows(page)
        if cuts and count_systems(raw) < len(cuts) - 1:
            # An incomplete export need not be a prefix. Replace it as a
            # whole, once, to prevent duplicated or reordered systems.
            def strips():
                for i, (top, bottom) in enumerate(pairwise(cuts)):
                    if notify:
                        notify(f"Khôi phục hệ khuông {i+1}/{len(cuts)-1}")
                    strip = replace(page, gray_clean=page.gray_clean[top:bottom],
                                    binary_wolf=page.binary_wolf[top:bottom],
                                    staves=page.staves[2*i:2*i+2])
                    yield rebase_strip(self._recognize(job_id, strip, name, timeout, notify), top)

            raw = stitch_pages(strips(), systems=True)
            if count_systems(raw) < len(cuts)-1:
                raise OMRError("E301", "Incomplete grand staff coverage")
        if before_fusion:
            before_fusion()
        if self.cloud or name != "homr":
            return apply_page_context(raw, page, job_id, slash_votes)

        # Reread only a system with a verifiable, gap-only discrepancy. The
        # budget is shared across all retries on this page, never per measure.
        def after_repair(root):
            until = min(deadline, monotonic() + 30)

            def reread(gray):
                remaining = int(until - monotonic())
                if remaining <= 0:
                    return None
                if notify:
                    notify("Kiểm tra lại khoảng trống trong ô nhịp")
                with Image.fromarray(gray) as image, BytesIO() as stream:
                    size = tuple(round(v * 1.15) for v in image.size)
                    with image.resize(size, Image.Resampling.LANCZOS) as enlarged:
                        enlarged.save(stream, "PNG")
                    engine = self.engines["homr"]
                    run = engine.recognize_once if isinstance(engine, HomrEngine) else engine.recognize
                    try:
                        return run(job_id, stream.getvalue(), timeout_sec=remaining)
                    except (OMRError, ValueError, SyntaxError):
                        return None  # Optional recovery. Retain the primary warning.

            heal_measures(root, page, reread)

        return apply_page_context(raw, page, job_id, slash_votes, after_repair)

    def recognize_pages(self, job_id: str, pages: Iterable[RestoredPage]) -> bytes:
        count = len(pages) if isinstance(pages, Sized) else 1
        slash_votes = []

        def scores():
            index = 0
            for page in pages:
                index += 1
                if index > self.settings.max_pages_per_job:
                    raise OMRError("E105", "Too many restored pages")
                yield self.recognize_page(job_id, page, page_count=max(count, index),
                                          slash_votes=slash_votes)
                del page

        return stitch_pages(scores(), slash_votes=slash_votes)

    def cancel(self, job_id: str) -> bool:
        return any(engine.cancel(job_id) for engine in self.engines.values())
