"""HOMR CPU inference in a dedicated interpreter or the caller's process."""
import shutil
from pathlib import Path
from threading import Event
from time import monotonic

from lxml import etree

from backend.core import proc_guard
from backend.core.config import Settings
from backend.pipeline.ingestion import parse_musicxml

from . import OMRError, page_input, retry_crash, run_cli
from ._homr_inference import infer


class HomrEngine:
    def __init__(self, settings: Settings | None = None):
        self.python = (settings or Settings()).homr_python_path
        self._running: dict[str, Event] = {}

    @retry_crash
    def recognize(self, job_id: str, image: bytes, *, timeout_sec: int) -> bytes:
        with page_input(image) as source:
            if self.python is not None:
                runner = source.parent / "infer.py"
                shutil.copyfile(Path(__file__).with_name("_homr_inference.py"), runner)
                run_cli([self.python.resolve(), "-I", runner, source], source, job_id, timeout_sec,
                        engine="HOMR")
            else:
                self._in_process(job_id, source, timeout_sec)
            output = source.with_suffix(".musicxml")
            if not output.is_file():
                raise OMRError("E301", "HOMR exported no MusicXML")
            root = parse_musicxml(output.read_bytes())
            return etree.tostring(root, encoding="UTF-8", xml_declaration=True)

    def _in_process(self, job_id: str, source: Path, timeout_sec: int):
        # A native inference call cannot be interrupted safely in process.
        # Reject late results. Use HOMR_PYTHON_PATH for hard timeouts.
        deadline = monotonic() + timeout_sec
        cancelled = self._running[job_id] = Event()
        try:
            infer(source)
        except (ImportError, FileNotFoundError, PermissionError):
            raise
        except Exception as exc:
            raise OMRError("E301", str(exc)) from exc
        finally:
            self._running.pop(job_id, None)
        if cancelled.is_set():
            raise proc_guard.JobCancelled(job_id)
        if monotonic() >= deadline:
            raise OMRError("E311", f"HOMR timed out after {timeout_sec}s",
                           engine="HOMR", timeout_seconds=timeout_sec)

    def cancel(self, job_id: str) -> bool:
        if self.python is not None:
            return proc_guard.cancel_job(job_id)
        cancelled = self._running.get(job_id)
        if cancelled is None:
            return False
        cancelled.set()
        return True
