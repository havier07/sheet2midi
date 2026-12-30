"""Wall-clock estimates for local, sequential image processing and compilation."""
from __future__ import annotations

import json
import math
import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from statistics import median
from tempfile import NamedTemporaryFile
from time import monotonic, perf_counter

from .config import omr_deadline
from .schemas import StageEstimate


@lru_cache(maxsize=1)
def cpu_factor() -> float:
    """Measure integer throughput once per spawned worker. Bound slow hosts."""
    start = previous = perf_counter()
    samples = []
    value = 1
    while len(samples) < 100 and previous - start < .025:
        for _ in range(4000):
            value = (value * 1664525 + 1013904223) & 0xFFFFFFFF
        now = perf_counter()
        samples.append(now - previous)
        previous = now
    # Ignore occasional descheduling. A Python loop is only a proxy for the
    # Java and ONNX engines, so damp its impact on the starting prediction.
    cost = median(samples)
    cores = min(8, os.cpu_count() or 1)
    return min(1.65, max(.65, math.sqrt(cost / .00032) * (4 / cores) ** .25))


def available_ram_gib() -> float:
    try:
        if os.name == "nt":
            import ctypes
            # MEMORYSTATUSEX starts with two DWORDs and seven ULONGLONGs.
            values = (ctypes.c_uint64 * 8)()
            values[0] = ctypes.sizeof(values)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(values)):
                return values[2] / 2**30
        else:
            return os.sysconf("SC_AVPHYS_PAGES") * os.sysconf("SC_PAGE_SIZE") / 2**30
    except (AttributeError, OSError, ValueError):
        pass
    return 4.


def hardware_factor() -> float:
    pressure = max(0., 4 - available_ram_gib()) / 10
    return round(cpu_factor() * (1 + pressure), 4)


@dataclass(frozen=True)
class PageProfile:
    source: str
    staff_count: int = 6
    engine: str = ""


def _read(path):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return {k: v for k, v in data.items() if isinstance(v, (int, float))
                    and math.isfinite(v) and .2 <= v <= 5}
    except (OSError, ValueError, OverflowError):
        pass
    return {}


class EtaEstimator:
    """One plan in actual processing order. Never retain decoded page images."""

    def __init__(self, data_dir: Path, *, source: str, page_count: int,
                 factor=None, clock=monotonic, cpu_timeout: int = 180):
        self.path = Path(data_dir) / "eta_calibration.json"
        self.calibration = _read(self.path)
        self.factor = hardware_factor() if factor is None else factor
        self.clock = clock
        self.started = self.since = clock()
        self.source = source
        self.cpu_timeout = cpu_timeout
        self.pages = [PageProfile(source) for _ in range(page_count)]
        self.active = None
        self.actual = {}
        self.terminal = None
        self.plan = self._plan()

    def _plan(self):
        plan = {}
        count = len(self.pages)
        for number, profile in enumerate(self.pages, 1):
            kind = profile.source
            staves = max(1, profile.staff_count)
            which = profile.engine or ("audiveris" if kind in {"pdf", "vector"} else "homr")
            engine = "Audiveris" if which == "audiveris" else "HOMR"
            where = f"trang {number}/{count}"
            cv = {"camera": 4.2, "vector": 1.25, "pdf": 2.4}.get(kind, 1.)
            recognition = (14 + 3.6 * staves if which == "audiveris" else 7 + 2.2 * staves)
            recognition *= {"camera": 1.2, "vector": .95}.get(kind, 1.)
            label = f"Nhận dạng {where}" + (f" ({engine})" if profile.engine else "")
            plan["preprocess_cv", number] = (f"Sơ xử lý ảnh {where}", cv + .035 * staves, kind)
            plan["omr_recognition", number] = (label, recognition, f"{kind}.{which}")
            plan["ocr_fusion", number] = (f"Ghép lời và nhãn {where}", 1.6 + .23 * staves, kind)
        complexity = sum(p.staff_count for p in self.pages)
        plan["compile_mei", 0] = ("Biên dịch MIDI và MEI", .38 + .08 * count + .055 * complexity,
                                  "omr" if count else "symbolic")
        return {key: (label, baseline * self.factor, f"{key[0]}.{model}")
                for key, (label, baseline, model) in plan.items()}

    def describe(self, page: int, profile: PageProfile):
        while page > len(self.pages):
            self.pages.append(PageProfile(self.source))
            # A two-page spread was decoded in the previous CV step.
            self.actual["preprocess_cv", len(self.pages)] = 0.
        self.pages[page-1] = profile
        self.plan = self._plan()

    def _close(self, now):
        if self.active is not None:
            self.actual[self.active] = max(0., now - self.since)

    def begin(self, stage: str, page=0):
        key = stage, page
        if key == self.active:
            return
        now = self.clock()
        self._close(now)
        self.active = key
        self.since = now

    def finish(self, status="completed"):
        now = self.clock()
        self._close(now)
        self.terminal = status
        self.ended = now
        if status != "completed":
            return
        # Store ratios to the uncalibrated model, not to a prediction that
        # already contains yesterday's EMA. Failed or aborted work cannot train.
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            values = _read(self.path)
            for key, seconds in self.actual.items():
                _, baseline, model = self.plan[key]
                if seconds < .01:
                    continue
                ratio = min(5., max(.2, seconds / baseline))
                values[model] = round(.75 * values.get(model, 1.) + .25 * ratio, 5)
            with NamedTemporaryFile("w", encoding="utf-8", dir=self.path.parent, delete=False) as f:
                temp = Path(f.name)
                json.dump(values, f, indent=2, sort_keys=True)
            try:
                temp.replace(self.path)
            finally:
                temp.unlink(missing_ok=True)
        except OSError:
            pass  # Calibration is advisory, never invalidate a compiled score.

    def snapshot(self):
        now = self.ended if self.terminal else self.clock()
        rows = []
        remaining = 0.
        for key, (label, baseline, model) in self.plan.items():
            estimated = max(.01, baseline * self.calibration.get(model, 1.))
            if key[0] == "omr_recognition":
                estimated = min(estimated, omr_deadline(len(self.pages), self.cpu_timeout))
            elapsed = self.actual.get(key, 0.)
            status = "completed" if key in self.actual else "pending"
            if self.active == key:
                elapsed = max(0., now - self.since)
                status = self.terminal or "running"
                # Keep the original estimate so a heartbeat cannot restart
                # the UI countdown once a stage has exceeded its budget.
            if status in {"running", "pending"}:
                remaining += max(0., estimated - elapsed)
            rows.append(StageEstimate(stage=key[0], label=label, estimated_seconds=round(estimated, 2),
                                      elapsed_seconds=round(elapsed, 2), status=status))
        return {"total_estimated_seconds": round(sum(r.estimated_seconds for r in rows), 2),
                "eta_seconds": 0. if self.terminal else round(remaining, 2),
                "elapsed_seconds": round(max(0., now - self.started), 2), "stage_estimates": rows}

