from pathlib import Path
import tempfile
import time

from backend.core.security import safe_relative_path


class LocalDiskStorage:
    """Use a dedicated artifact root, separate from SQLite and package data."""

    def __init__(self, root: Path | str, ttl_hours: int = 24):
        if ttl_hours <= 0:
            raise ValueError("TTL must be positive")
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.ttl_seconds = ttl_hours * 3600

    def _path(self, key: str) -> Path:
        if not safe_relative_path(key):
            raise ValueError("Invalid storage key")
        target = self.root / key.replace("\\", "/")
        resolved = target.resolve()
        if not resolved.is_relative_to(self.root) or resolved != target:
            raise ValueError("Storage key crosses a link")
        return target

    def put(self, key: str, data: bytes) -> None:
        target = self._path(key)
        target.parent.mkdir(parents=True, exist_ok=True)
        stream = tempfile.NamedTemporaryFile(dir=target.parent, delete=False)
        tmp = Path(stream.name)
        try:
            with stream:
                stream.write(data)
            tmp.replace(target)
        finally:
            tmp.unlink(missing_ok=True)

    def get(self, key: str) -> bytes:
        return self._path(key).read_bytes()

    def delete(self, key: str) -> None:
        self._path(key).unlink(missing_ok=True)

    def cleanup_expired(self) -> int:
        cutoff = time.time() - self.ttl_seconds
        removed = 0
        for path in self.root.rglob("*"):
            try:
                if path.is_file() and path.resolve() == path and path.stat().st_mtime < cutoff:
                    path.unlink()
                    removed += 1
            except FileNotFoundError:
                continue  # Concurrent deletion
        return removed
