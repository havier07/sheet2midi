"""Run local CLI tools without a shell. Cancellation is local to the owning worker."""
import math
import os
import signal
import subprocess
import tempfile
from collections.abc import Sequence
from pathlib import Path
from threading import Lock, Thread
from uuid import uuid4

if os.name == "nt":
    import ctypes
    from ctypes.wintypes import BOOL, DWORD, HANDLE

    _kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    _kernel.CreateJobObjectW.argtypes = (ctypes.c_void_p, ctypes.c_wchar_p)
    _kernel.CreateJobObjectW.restype = HANDLE
    _kernel.OpenProcess.argtypes = (DWORD, BOOL, DWORD)
    _kernel.OpenProcess.restype = HANDLE
    _kernel.AssignProcessToJobObject.argtypes = (HANDLE, HANDLE)
    _kernel.TerminateJobObject.argtypes = (HANDLE, DWORD)
    _kernel.CloseHandle.argtypes = (HANDLE,)

    def _attach_job(pid: int) -> int:
        # A job retains descendants even after a CLI launcher exits. At that
        # point taskkill /T can no longer look up the launcher by its PID.
        job = _kernel.CreateJobObjectW(None, None)
        if not job:
            raise ctypes.WinError(ctypes.get_last_error())
        handle = _kernel.OpenProcess(0x100 | 0x01, False, pid)  # SET_QUOTA | TERMINATE
        try:
            if not handle or not _kernel.AssignProcessToJobObject(job, handle):
                error = ctypes.get_last_error()
                _kernel.CloseHandle(job)
                raise ctypes.WinError(error)
            return job
        finally:
            if handle:
                _kernel.CloseHandle(handle)


def to_ascii_work_path() -> Path:
    """Create a private directory. The caller owns its lifetime."""
    base = Path(tempfile.gettempdir()) / "s2m"
    base.mkdir(exist_ok=True)
    if os.name == "nt" and not str(base).isascii():
        buf = ctypes.create_unicode_buffer(32768)
        length = ctypes.windll.kernel32.GetShortPathNameW(str(base), buf, len(buf))
        if 0 < length < len(buf):
            base = Path(buf.value)
    if not str(base).isascii():
        raise ValueError("Configure an ASCII TEMP directory for external tools")
    path = base / uuid4().hex
    path.mkdir(mode=0o700)
    return path


class JobCancelled(Exception):
    pass


class ProcessTree:
    def __init__(self, process: subprocess.Popen):
        self.process = process
        self.cancelled = False
        self.job = None
        if os.name == "nt":
            try:
                self.job = _attach_job(process.pid)
            except OSError:
                if process.poll() is None:
                    self.kill()
                    raise

    def kill(self) -> None:
        if os.name == "nt":
            try:
                if self.process.poll() is None:
                    subprocess.run(
                        ["taskkill.exe", "/F", "/T", "/PID", str(self.process.pid)],
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                        timeout=5, creationflags=subprocess.CREATE_NO_WINDOW, check=False,
                    )
            except (OSError, subprocess.TimeoutExpired):
                pass  # Fall through to the kernel job.
            finally:
                if self.job:
                    try:
                        if not _kernel.TerminateJobObject(self.job, 1):
                            raise ctypes.WinError(ctypes.get_last_error())
                    finally:
                        _kernel.CloseHandle(self.job)
                        self.job = None
                elif self.process.poll() is None:
                    self.process.kill()
        else:
            try:
                os.killpg(self.process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        self.process.wait(timeout=5)


_active: dict[str, ProcessTree] = {}
_lock = Lock()


def _exchange(tree: ProcessTree, payload: bytes, job_id: str, timeout_sec: float):
    """A single line over a reusable child's pipes. The owner reaps it on failure."""
    proc = tree.process
    replies = []

    def communicate():
        try:
            proc.stdin.write(payload)
            proc.stdin.flush()
            replies.append(proc.stdout.readline(8192))
        except (OSError, ValueError):
            pass  # EOF and a broken pipe both indicate a crash unless cancelled.

    with _lock:
        if job_id in _active:
            raise ValueError("Job already has an active process")
        _active[job_id] = tree
    try:
        # Anonymous pipes on Windows cannot be polled with select().
        reader = Thread(target=communicate, daemon=True)
        reader.start()
        reader.join(timeout_sec)
    finally:
        with _lock:
            del _active[job_id]
    if tree.cancelled:
        raise JobCancelled(job_id)
    if reader.is_alive():
        raise subprocess.TimeoutExpired(proc.args, timeout_sec)
    if not replies or not replies[0].endswith(b"\n"):
        return subprocess.CompletedProcess(proc.args, proc.poll() or 1, b"", b"Broken worker pipe")
    return subprocess.CompletedProcess(proc.args, 0, replies[0], b"")


def cancel_job(job_id: str) -> bool:
    with _lock:
        tree = _active.get(job_id)
        if tree is None or tree.process.poll() is not None:
            return False
        tree.cancelled = True
        tree.kill()
        return True


def run_guarded(args: Sequence[str | Path], *, job_id: str, timeout_sec: float,
                cwd: Path | None = None, env: dict[str, str] | None = None,
                pipe: ProcessTree | None = None, payload: bytes = b"") -> subprocess.CompletedProcess:
    """One active command per job. Capture output without pipe backpressure."""
    if (not math.isfinite(timeout_sec) or timeout_sec <= 0
            or not job_id or not args or isinstance(args, (str, bytes))):
        raise ValueError("Expected an argv sequence, job ID and positive timeout")
    if pipe is not None:
        return _exchange(pipe, payload, job_id, timeout_sec)
    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
        with _lock:
            if job_id in _active:
                raise ValueError("Job already has an active process")
            proc = subprocess.Popen(
                list(args), cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=out, stderr=err,
                start_new_session=os.name != "nt",
                creationflags=(subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW
                               if os.name == "nt" else 0),
            )
            tree = _active[job_id] = ProcessTree(proc)
        try:
            proc.wait(timeout=timeout_sec)
        finally:
            with _lock:
                del _active[job_id]
                if not tree.cancelled:
                    tree.kill()
        if tree.cancelled:
            raise JobCancelled(job_id)
        # External OCR engines can print a transcription for every glyph.
        # Bound log memory even if the child unexpectedly floods stderr.
        for stream in (out, err):
            stream.seek(max(0, stream.seek(0, os.SEEK_END) - 1024 * 1024))
        return subprocess.CompletedProcess(proc.args, proc.returncode, out.read(), err.read())
