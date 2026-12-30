"""Audiveris 5.11 batch export, including split books."""
import os
import re
from pathlib import Path

from backend.core import proc_guard
from backend.core.config import Settings
from backend.core.eta_estimator import available_ram_gib
from backend.core.schemas import StructuredError
from backend.core.security import detect_format
from backend.pipeline.ingestion import ingest

from . import OMRError, page_input, retry_crash, run_cli
from .stitcher import stitch_pages


def read_movements(directory: Path) -> bytes:
    def order(path):
        name = path.relative_to(directory).with_suffix("").as_posix()
        # mvt2 is before mvt10. A plain score.mxl precedes score.mvt1.mxl.
        return [int(s) if i % 2 else s.casefold() for i, s in enumerate(re.split(r"(\d+)", name))], name

    paths = sorted((p for p in directory.rglob("*") if p.is_file()
                    and p.suffix.lower() == ".mxl"), key=order)
    if not paths:
        raise OMRError("E301", "Audiveris exported no MXL")
    movements = []
    for path in paths:
        data = path.read_bytes()
        if detect_format(data) != "mxl":
            raise OMRError("E301", f"Invalid Audiveris export {path.name}")
        score = ingest(data)
        if isinstance(score, StructuredError):
            raise OMRError(score.code, score.message)
        movements.append(score)
    return stitch_pages(movements, movements=True)


class AudiverisEngine:
    def __init__(self, settings: Settings | None = None, *, one_line_staves=True):
        self.cli = (settings or Settings()).audiveris_cli_path
        self.one_line_staves = one_line_staves

    @retry_crash
    def recognize(self, job_id: str, image: bytes, *, timeout_sec: int) -> bytes:
        return self.recognize_once(job_id, image, timeout_sec=timeout_sec)

    def recognize_once(self, job_id: str, image: bytes, *, timeout_sec: int,
                       low_memory: bool = False) -> bytes:
        if not self.cli or not self.cli.is_file():
            raise OMRError("E303", "Set AUDIVERIS_CLI_PATH to Audiveris 5.11")
        with page_input(image) as source:
            output = source.parent / "out"
            output.mkdir()
            # Windows' packaged launcher starts at 512 MiB and allows 8 GiB.
            # Override both limits in this JVM only. On crowded machines,
            # reduce the number of parallel systems and GC worker threads.
            env = os.environ.copy()
            options = "-Xms64m -Xmx1536m -XX:MaxMetaspaceSize=512m"
            if low_memory or available_ram_gib() < 2:
                options += " -XX:ActiveProcessorCount=2 -XX:+UseSerialGC"
            env["_JAVA_OPTIONS"] = options
            one_line = str(self.one_line_staves).lower()
            run_cli([self.cli.resolve(), "-batch", "-export", "-option",
                     "org.audiveris.omr.sheet.ProcessingSwitches.indentations=false",
                     "-option", f"org.audiveris.omr.sheet.ProcessingSwitches.oneLineStaves={one_line}",
                     "-option", "org.audiveris.omr.sheet.ProcessingSwitches.drumNotation=false",
                     "-option", "org.audiveris.omr.sheet.ProcessingSwitches.crossHeads=false",
                     "-output", output, "--", source], source, job_id, timeout_sec,
                    engine="Audiveris", env=env)
            return read_movements(output)

    def cancel(self, job_id: str) -> bool:
        return proc_guard.cancel_job(job_id)
