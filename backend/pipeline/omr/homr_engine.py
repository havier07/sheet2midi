"""HOMR CPU inference in a dedicated interpreter or the caller's process."""
import atexit
import json
import math
import os
import shutil
import subprocess
import sys
from pathlib import Path
from threading import Event, Lock, Timer
from time import monotonic

from lxml import etree

from backend.core import proc_guard
from backend.core.config import Settings
from backend.pipeline.ingestion import parse_musicxml

from . import OMRError, page_input, retry_crash, run_cli
from ._homr_inference import infer

_RUNNER = Path(__file__).with_name("_homr_inference.py")


class HomrWorker:
    """One serialized pipe per local job-pool process, shared across routers."""

    def __init__(self, *, idle_sec=300, runner=_RUNNER):
        self.idle_sec = idle_sec
        self.runner = runner
        self.lock = Lock()
        self.tree = self.work = self.timer = self.config = None

    def _stop(self):
        if self.timer:
            self.timer.cancel()
            self.timer = None
        if self.tree:
            tree, self.tree = self.tree, None
            try:
                if not tree.cancelled:
                    tree.kill()
            finally:
                tree.process.stdin.close()
                tree.process.stdout.close()
        if self.work:
            shutil.rmtree(self.work, ignore_errors=True)
            self.work = None

    def close(self):
        with self.lock:
            self._stop()

    def _expire(self, token):
        with self.lock:
            if token is self.timer:
                self._stop()

    def _start(self, python, profile):
        self.work = proc_guard.to_ascii_work_path()
        runner = self.work / "infer.py"
        shutil.copyfile(self.runner, runner)
        args = [python, "-I", "-u", runner, "--worker"]
        if profile:
            args.append("--profile")
        process = subprocess.Popen(
            args, cwd=self.work, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, start_new_session=os.name != "nt",
            creationflags=(subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW
                           if os.name == "nt" else 0),
        )
        self.tree = proc_guard.ProcessTree(process)
        self.config = (python, profile)

    def request(self, python, source, job_id, timeout, *, profile=False):
        if not job_id or not math.isfinite(timeout) or timeout <= 0:
            raise ValueError("Expected job ID and positive timeout")
        with self.lock:
            deadline = monotonic() + timeout
            if self.timer:
                self.timer.cancel()
                self.timer = None
            try:
                if (not self.tree or self.tree.process.poll() is not None
                        or self.config != (python, profile)):
                    self._stop()
                    self._start(python, profile)
                proc = self.tree.process
                payload = (json.dumps(str(source)) + "\n").encode("ascii")
                remaining = deadline - monotonic()
                if remaining <= 0:
                    raise OMRError("E311", f"HOMR timed out after {timeout}s",
                                   engine="HOMR", timeout_seconds=timeout)
                try:
                    result = run_cli(proc.args, source, job_id, remaining, engine="HOMR",
                                     pipe=self.tree, payload=payload)
                except OMRError as exc:
                    if exc.code == "E311":
                        exc.context["timeout_seconds"] = timeout
                    raise
                try:
                    response = json.loads(result.stdout)
                except ValueError:
                    response = {"error": "broken pipe"}
                if not isinstance(response, dict) or "stats" not in response:
                    detail = str(response).replace(str(source.parent), "<work>")
                    raise OMRError("E312", f"HOMR worker failed: {detail}", engine="HOMR",
                                   exit_code=proc.poll())
                timer = Timer(self.idle_sec, lambda: self._expire(timer))
                timer.daemon = True
                self.timer = timer
                timer.start()
                return response["stats"]
            except BaseException:
                self._stop()
                raise


_worker = HomrWorker()
atexit.register(_worker.close)


class HomrEngine:
    def __init__(self, settings: Settings | None = None, *, persistent=None, profile=False):
        self.python = (settings or Settings()).homr_python_path
        # Explicit isolation with the application's own interpreter retains the
        # one-shot CLI contract. A dedicated HOMR venv defaults to persistence.
        if persistent is None:
            persistent = self.python is not None and self.python.absolute() != Path(sys.executable)
        self.persistent = persistent
        self.profile = profile
        self.last_profile = {}
        self._running: dict[str, Event] = {}

    @retry_crash
    def recognize(self, job_id: str, image: bytes, *, timeout_sec: int) -> bytes:
        return self.recognize_once(job_id, image, timeout_sec=timeout_sec)

    def recognize_once(self, job_id: str, image: bytes, *, timeout_sec: int) -> bytes:
        self.last_profile = {}
        with page_input(image) as source:
            if self.python is None:
                self._in_process(job_id, source, timeout_sec)
            elif self.persistent:
                self.last_profile = _worker.request(self.python.absolute(), source, job_id,
                                                    timeout_sec, profile=self.profile)
            else:
                runner = source.parent / "infer.py"
                shutil.copyfile(_RUNNER, runner)
                args = [self.python.absolute(), "-I", runner, source]
                if self.profile:
                    args.append("--profile")
                run_cli(args, source, job_id, timeout_sec, engine="HOMR")
                if self.profile:
                    self.last_profile = json.loads(source.with_suffix(".json").read_bytes())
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
