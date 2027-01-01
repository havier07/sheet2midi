"""Local library metadata survives HITL invalidation of deduplication keys."""
import json
import re
import shutil
import stat
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path

from backend.core.schemas import Job, JobStatus

SUCCESS = (JobStatus.COMPLETED, JobStatus.COMPLETED_WITH_WARNINGS)
TABLE = """CREATE TABLE IF NOT EXISTS library_meta (
    job_id TEXT PRIMARY KEY REFERENCES jobs(job_id) ON DELETE CASCADE,
    created_at TEXT, title TEXT, cache_version TEXT, source TEXT, page_range TEXT
)"""


def source_type(kind, filename):
    kind = (kind or Path(filename).suffix.lstrip(".")).lower()
    if kind in "pdf png jpg jpeg tif tiff webp heic heif image".split():
        return "OMR"
    if kind in ("xml", "mxl", "musicxml"):
        return "MusicXML"
    if kind in ("mid", "midi"):
        return "MIDI"
    return kind.upper() or "MusicXML"


def legacy(lookup):
    if not lookup:
        return None, ""
    prefix, _, body = lookup.rpartition(":")
    try:
        pages = json.loads(body[64:])
        return prefix or "legacy", ", ".join(str(i+1) for i in pages)
    except (ValueError, TypeError):
        return prefix or "legacy", ""


def remember(db, job, version=None, source=None, pages="", lookup=None):
    old_version, old_pages = legacy(lookup)
    db.execute("""INSERT INTO library_meta VALUES (?,?,NULL,?,?,?)
                  ON CONFLICT(job_id) DO UPDATE SET
                  cache_version=coalesce(library_meta.cache_version, excluded.cache_version),
                  page_range=coalesce(nullif(library_meta.page_range,''), excluded.page_range)""",
               (job.job_id, job.updated_at.isoformat(), version or old_version,
                source_type(source, job.original_filename), pages or old_pages))


def _folder(root, jid, deleting=False):
    if not re.fullmatch("[0-9a-f]{32}", jid):
        raise ValueError("Invalid job directory")
    folder = root / ((".deleting-" if deleting else "") + jid)
    if folder.resolve() != folder or folder.parent != root or folder.is_symlink():
        raise ValueError("Unsafe artifact directory")
    return folder


def _measure(folder):
    size = previews = 0
    if not folder.exists():
        return size, previews
    stack = [folder]
    while stack:
        path = stack.pop()
        info = path.lstat()
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise ValueError("Linked artifact")
        if stat.S_ISDIR(info.st_mode):
            stack.extend(path.iterdir())
        else:
            size += info.st_size
            if path.parent == folder and re.fullmatch(r"preview(?:-\d+)?\.png", path.name):
                previews += 1
    return size, previews


@lru_cache(maxsize=256)
def _score_pages(file, mtime_ns):
    # Old timelines have no page count. The compiler already assigned MEI pages.
    try:
        pages = json.loads(file.read_bytes()).get("mei_id_to_page", {})
        return max(pages.values(), default=1)
    except (FileNotFoundError, ValueError, AttributeError, TypeError):
        return None


def _rows(db, current, jid=None):
    sql = """SELECT j.job_id,j.status,j.payload,m.created_at,m.title,m.cache_version,m.source,m.page_range,
             (SELECT MAX(lookup) FROM upload_cache u JOIN job_cache c USING(content_hash)
              WHERE c.job_id=j.job_id)
             FROM jobs j LEFT JOIN library_meta m ON m.job_id=j.job_id"""
    rows = db.execute(sql+" WHERE j.job_id=?", (jid,)) if jid else db.execute(
        sql+" WHERE j.status IN (?,?)", SUCCESS)
    for key, status, payload, created, title, version, source, pages, lookup in rows.fetchall():
        if status not in SUCCESS:
            raise ValueError("Not a completed score")
        job = Job.model_validate_json(payload)
        if key != job.job_id or job.status != status:
            raise ValueError("Inconsistent job")
        old_version, old_pages = legacy(lookup)
        version = version or old_version
        name = job.original_filename
        yield dict(job_id=key, title=title or Path(name).stem or key, filename=name,
                   source_type=source or source_type(None, name), page_range=pages or old_pages,
                   created_at=created or job.updated_at.isoformat(), updated_at=job.updated_at.isoformat(),
                   cache_version=version, is_stale=bool(version and version != current),
                   version=job.score_version, renamed=bool(title))


class LibraryStore:
    def library(self, root, current):
        with self._connection() as db:
            rows = list(_rows(db, current))
        result = []
        for item in rows:
            folder = _folder(root, item["job_id"])
            try:
                size, pages = _measure(folder)
            except FileNotFoundError:
                continue  # concurrent delete
            if not size:
                continue  # expired by the artifact TTL
            if not pages:
                revision = folder if item["version"] == 1 else folder / f"v{item['version']}"
                sync = revision / "sync_map.json"
                if sync.is_file() and sync.resolve() == sync:
                    try:
                        pages = _score_pages(sync, sync.stat().st_mtime_ns)
                    except FileNotFoundError:
                        continue
            item.update(disk_bytes=size, page_count=pages or None)
            result.append(item)
        result.sort(key=lambda item: item["created_at"], reverse=True)
        return dict(items=result, total_bytes=sum(item["disk_bytes"] for item in result))

    def rename(self, jid, title):
        with self._connection(write=True) as db:
            row = db.execute("SELECT payload,status FROM jobs WHERE job_id=?", (jid,)).fetchone()
            if not row:
                raise KeyError(jid)
            if row[1] not in SUCCESS:
                raise ValueError("Not completed")
            job = Job.model_validate_json(row[0])
            remember(db, job)
            job.updated_at = datetime.now(UTC)
            db.execute("UPDATE library_meta SET title=? WHERE job_id=?", (title, jid))
            db.execute("UPDATE jobs SET payload=? WHERE job_id=?", (job.model_dump_json(), jid))
            return dict(job_id=jid, title=title, updated_at=job.updated_at)

    def recover_deletions(self, root):
        # An interrupted rename is reversible until the database commit.
        with self._connection(write=True) as db:
            for path in root.glob(".deleting-*"):
                jid = path.name.removeprefix(".deleting-")
                if not re.fullmatch("[0-9a-f]{32}", jid):
                    continue
                folder = _folder(root, jid, True)
                if db.execute("SELECT 1 FROM jobs WHERE job_id=?", (jid,)).fetchone():
                    folder.rename(_folder(root, jid))
                else:
                    _measure(folder)
                    shutil.rmtree(folder)

    def remove_scores(self, root, current, scope, jid=None):
        if not ((scope == "single" and jid) or (scope in ("all", "stale") and jid is None)):
            raise ValueError("Invalid removal scope")
        moved, deleted = [], []
        freed = 0
        try:
            with self._connection(write=True) as db:
                for item in _rows(db, current, jid):
                    if scope == "stale" and not item["is_stale"]:
                        continue
                    key = item["job_id"]
                    folder = _folder(root, key)
                    size, _ = _measure(folder)
                    if folder.exists():
                        destination = _folder(root, key, True)
                        if destination.exists():
                            raise ValueError("Pending removal")
                        folder.rename(destination)
                        moved.append((folder, destination))
                    db.execute("DELETE FROM job_events WHERE job_id=?", (key,))
                    # FK cascade clears job_cache, upload_cache, request_keys and library_meta.
                    db.execute("DELETE FROM jobs WHERE job_id=?", (key,))
                    if size or jid:
                        deleted.append(key)
                    freed += size
                if jid and not deleted:
                    raise KeyError(jid)
        except BaseException:
            for folder, destination in reversed(moved):
                destination.rename(folder)
            raise
        # Try every directory even when a Windows reader holds one file open.
        # In that case startup recovery retries the remaining tombstone.
        failure = None
        for _, destination in moved:
            try:
                shutil.rmtree(destination)
            except OSError as exc:
                failure = exc
        if failure:
            raise failure
        return dict(deleted=len(deleted), job_ids=deleted, freed_bytes=freed)
