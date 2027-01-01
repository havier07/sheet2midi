"""Local OMR engines share the worker's cancellation and error contract."""
import logging
import shutil
from contextlib import contextmanager
from functools import wraps
from pathlib import Path
from subprocess import TimeoutExpired
from time import sleep

from backend.core import proc_guard


class OMRError(RuntimeError):
    def __init__(self, code: str, message: str, **context):
        self.code = code
        self.context = context
        super().__init__(f"{code} {message}")


def retry_crash(recognize):
    """Recreate the entire private directory so a partial export cannot leak."""
    @wraps(recognize)
    def guarded(*args, **kwargs):
        for attempt in (1, 2):
            try:
                return recognize(*args, **kwargs)
            except OMRError as exc:
                exc.context["attempt"] = attempt
                if exc.code != "E312" or attempt == 2:
                    raise
    return guarded


@contextmanager
def page_input(image: bytes):
    """Keep user filenames and job IDs out of external commands."""
    work = proc_guard.to_ascii_work_path()
    try:
        source = work / "page.png"
        source.write_bytes(image)
        yield source
    except (FileNotFoundError, PermissionError, ImportError) as exc:
        raise OMRError("E303", str(exc)) from exc
    finally:
        # The Windows launcher can release its last log handle slightly
        # after taskkill returns. Never mask an E311 or cancellation.
        for delay in (0, .05, .15, .35, .75):
            if delay:
                sleep(delay)
            try:
                shutil.rmtree(work)
                break
            except FileNotFoundError:
                break
            except OSError:
                continue
        else:
            logging.getLogger(__name__).warning("OMR workspace still locked: %s", work.name)


def run_cli(args: list[str | Path], source: Path, job_id: str, timeout_sec: int, *, engine: str, **kwargs):
    try:
        result = proc_guard.run_guarded(args, job_id=job_id, timeout_sec=timeout_sec,
                                        cwd=source.parent, **kwargs)
    except TimeoutExpired as exc:
        raise OMRError("E311", f"{engine} timed out after {timeout_sec}s",
                       engine=engine, timeout_seconds=timeout_sec) from exc
    if result.returncode:
        lines = (result.stderr or b"").decode("utf-8", "replace").splitlines()[-5:]
        tail = [line[-512:].replace(str(source.parent), "<work>") for line in lines]
        raise OMRError("E312", f"{engine} exited with {result.returncode}. " + "\n".join(tail),
                       engine=engine, exit_code=result.returncode, stderr_tail=tail)
    return result
