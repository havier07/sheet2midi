"""One short-lived connection per operation, safe to pass adapters to spawn."""
import logging
import sqlite3
from contextlib import closing, contextmanager
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from backend.core.errors import problem
from backend.core.schemas import Job, JobStatus, ProgressEvent, StructuredError

from .library import LibraryStore, TABLE, remember


class _Database:
    def __init__(self, path: Path | str):
        self.path = Path(path).resolve()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._connection(write=True) as db:
            for statement in self.schema:
                db.execute(statement)

    schema: tuple[str, ...]

    @contextmanager
    def _connection(self, *, write: bool = False):
        with closing(sqlite3.connect(self.path, timeout=10, isolation_level=None)) as db:
            db.execute("PRAGMA busy_timeout=10000")
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("PRAGMA synchronous=NORMAL")
            db.execute("PRAGMA foreign_keys=ON")
            with db:
                if write:
                    db.execute("BEGIN IMMEDIATE")
                yield db


class SQLiteJobStore(LibraryStore, _Database):
    schema = (
        TABLE,
        """CREATE TABLE IF NOT EXISTS jobs (
            job_id TEXT PRIMARY KEY, status TEXT NOT NULL, payload TEXT NOT NULL
        )""",
        """CREATE TABLE IF NOT EXISTS job_cache (
            content_hash TEXT PRIMARY KEY, job_id TEXT UNIQUE NOT NULL
            REFERENCES jobs(job_id) ON DELETE CASCADE
        )""",
        """CREATE TABLE IF NOT EXISTS upload_cache (
            lookup TEXT PRIMARY KEY, content_hash TEXT REFERENCES job_cache(content_hash)
            ON DELETE CASCADE
        )""",
        """CREATE TABLE IF NOT EXISTS request_keys (
            key TEXT PRIMARY KEY, content_hash TEXT REFERENCES job_cache(content_hash)
            ON DELETE CASCADE
        )""",
    )

    def cached_upload(self, lookup):
        with self._connection() as db:
            return bool(db.execute(
                "SELECT 1 FROM upload_cache JOIN job_cache USING(content_hash) JOIN jobs USING(job_id) "
                "WHERE lookup=? AND status IN (?,?)",
                (lookup, JobStatus.COMPLETED, JobStatus.COMPLETED_WITH_WARNINGS)).fetchone())

    def create_or_get(self, content_hash: str, key: str | None = None, *,
                      original_filename="", upload_lookup=None, cache_version=None,
                      source=None, page_range="") -> tuple[Job, bool]:
        with self._connection(write=True) as db:
            if key:
                prior = db.execute("SELECT content_hash FROM request_keys WHERE key=?", (key,)).fetchone()
                if prior and prior[0] != content_hash:
                    raise ValueError("Idempotency-Key conflict")
            row = db.execute(
                "SELECT payload FROM job_cache JOIN jobs USING(job_id) WHERE content_hash=?",
                (content_hash,),
            ).fetchone()
            if row:
                if upload_lookup:
                    db.execute("INSERT OR REPLACE INTO upload_cache VALUES (?, ?)", (upload_lookup, content_hash))
                if key:
                    db.execute("INSERT OR IGNORE INTO request_keys VALUES (?, ?)", (key, content_hash))
                return Job.model_validate_json(row[0]), False
            job = Job(job_id=uuid4().hex, content_hash=content_hash, original_filename=original_filename,
                      updated_at=datetime.now(UTC))
            db.execute("INSERT INTO jobs VALUES (?, ?, ?)",
                       (job.job_id, job.status, job.model_dump_json()))
            db.execute("INSERT INTO job_cache VALUES (?, ?)", (content_hash, job.job_id))
            if upload_lookup:
                db.execute("INSERT OR REPLACE INTO upload_cache VALUES (?, ?)", (upload_lookup, content_hash))
            if key:
                db.execute("INSERT INTO request_keys VALUES (?, ?)", (key, content_hash))
            remember(db, job, cache_version, source, page_range, upload_lookup)
            return job, True

    def publish_score(self, job_id: str, expected: int, staged: Path) -> bool:
        """Only expose a complete revision after the WAL transaction commits."""
        with self._connection(write=True) as db:
            row = db.execute("SELECT payload FROM jobs WHERE job_id=?", (job_id,)).fetchone()
            job = Job.model_validate_json(row[0])
            if job.score_version != expected:
                return False
            lookup = db.execute("SELECT MAX(lookup) FROM upload_cache JOIN job_cache USING(content_hash) "
                                "WHERE job_id=?", (job_id,)).fetchone()
            remember(db, job, lookup=lookup[0])
            job.score_version += 1
            job.updated_at = datetime.now(UTC)
            destination = staged.parent / f"v{job.score_version}"
            if destination.exists():
                # A process may have died after rename but before COMMIT.
                destination.rename(staged.parent / f"unpublished-{uuid4().hex}")
            staged.rename(destination)
            db.execute("UPDATE jobs SET payload=? WHERE job_id=?", (job.model_dump_json(), job_id))
            db.execute("DELETE FROM job_cache WHERE job_id=?", (job_id,))
            return True

    def invalidate_missing(self, root: Path):
        with self._connection(write=True) as db:
            for (jid,) in db.execute("SELECT job_id FROM job_cache").fetchall():
                if not all((root / jid / name).is_file() for name in
                           ("output.mid", "output_strict.mid", "sync_map.json", "output.mei", "clean.mxl", "timeline.json")):
                    db.execute("DELETE FROM job_cache WHERE job_id=?", (jid,))

    def advance(self, event: ProgressEvent) -> bool:
        """Serialize cancellation, progress and completion in the same WAL transaction."""
        with self._connection(write=True) as db:
            row = db.execute("SELECT payload FROM jobs WHERE job_id=?", (event.job_id,)).fetchone()
            job = Job.model_validate_json(row[0])
            if job.status not in (JobStatus.RUNNING, JobStatus.QUEUED):
                return False
            if event.status == JobStatus.CANCELLED:
                last = db.execute("SELECT payload FROM job_events WHERE job_id=? "
                                  "ORDER BY seq_id DESC LIMIT 1", (event.job_id,)).fetchone()
                if last:
                    prior = ProgressEvent.model_validate_json(last[0])
                    delta = max(0., (event.created_at-prior.created_at).total_seconds())
                    event.elapsed_seconds = round(prior.elapsed_seconds + delta, 2)
                    event.total_estimated_seconds = prior.total_estimated_seconds
                    event.stage_estimates = prior.stage_estimates
                    for row in event.stage_estimates:
                        if row.status == "running":
                            row.status = "cancelled"
                            row.elapsed_seconds = round(row.elapsed_seconds + delta, 2)
            self._transition(db, job, event.status, event.error)
            SQLiteEventBus.append(db, event)
            return True

    def get(self, job_id: str) -> Job | None:
        with self._connection() as db:
            row = db.execute("SELECT payload FROM jobs WHERE job_id=?", (job_id,)).fetchone()
            return Job.model_validate_json(row[0]) if row else None

    @staticmethod
    def _transition(db: sqlite3.Connection, job: Job, status: JobStatus,
                    error: StructuredError | None) -> Job:
        if job.status not in (JobStatus.QUEUED, JobStatus.RUNNING):
            raise ValueError("Job is already terminal")
        if status == JobStatus.QUEUED:
            raise ValueError("Cannot requeue an existing job")
        job.status = status
        job.error = error
        job.updated_at = datetime.now(UTC)
        db.execute("UPDATE jobs SET status=?, payload=? WHERE job_id=?",
                   (status, job.model_dump_json(), job.job_id))
        if status in (JobStatus.CANCELLED, JobStatus.FAILED):
            db.execute("DELETE FROM job_cache WHERE job_id=?", (job.job_id,))
        return job

    def set_status(self, job_id: str, status: JobStatus,
                   error: StructuredError | None = None) -> Job:
        with self._connection(write=True) as db:
            row = db.execute("SELECT payload FROM jobs WHERE job_id=?", (job_id,)).fetchone()
            if not row:
                raise KeyError(job_id)
            return self._transition(db, Job.model_validate_json(row[0]), JobStatus(status), error)

    def recover_stale_jobs(self, storage=None) -> int:
        """Run once at local startup, before admitting jobs or starting workers."""
        with self._connection(write=True) as db:
            rows = db.execute("SELECT payload FROM jobs WHERE status IN (?, ?)",
                              (JobStatus.QUEUED, JobStatus.RUNNING)).fetchall()
            for (payload,) in rows:
                error = problem("E303", subcode="E303_WORKER_INTERRUPTED", stage="worker",
                                message="Máy chủ đã khởi động lại khi đang xử lý.",
                                action="Tải lại tệp để bắt đầu một tác vụ mới.")
                job = self._transition(db, Job.model_validate_json(payload), JobStatus.FAILED, error)
                if storage:
                    try:
                        storage.put(f"{job.job_id}/diagnostic.json", error.model_dump_json(indent=2).encode())
                    except OSError:
                        logging.getLogger(__name__).exception("Cannot store diagnostic for %s", job.job_id)
                if db.execute("SELECT 1 FROM sqlite_master WHERE name='job_events'").fetchone():
                    SQLiteEventBus.append(db, ProgressEvent(job_id=job.job_id, status=job.status,
                        stage="FAILED", progress=100, message=error.user_message, error=error))
            return len(rows)


class SQLiteEventBus(_Database):
    schema = (
        """CREATE TABLE IF NOT EXISTS job_events (
            seq_id INTEGER PRIMARY KEY AUTOINCREMENT,
            job_id TEXT NOT NULL, payload TEXT NOT NULL
        )""",
        "CREATE INDEX IF NOT EXISTS events_cursor ON job_events(job_id, seq_id)",
    )

    def publish(self, event: ProgressEvent) -> int:
        with self._connection(write=True) as db:
            return self.append(db, event)

    def latest(self, job_id: str) -> ProgressEvent | None:
        with self._connection() as db:
            row = db.execute("SELECT seq_id, payload FROM job_events WHERE job_id=? "
                             "ORDER BY seq_id DESC LIMIT 1", (job_id,)).fetchone()
            if row:
                return ProgressEvent.model_validate_json(row[1]).model_copy(update={"seq_id": row[0]})
            return None

    @staticmethod
    def append(db, event: ProgressEvent) -> int:
        cursor = db.execute("INSERT INTO job_events(job_id, payload) VALUES (?, ?)",
                            (event.job_id, event.model_dump_json(exclude={"seq_id"})))
        return cursor.lastrowid

    def read(self, job_id: str, after_id: int = 0, limit: int = 100) -> list[ProgressEvent]:
        if after_id < 0 or limit < 1:
            raise ValueError("Invalid event cursor or limit")
        with self._connection() as db:
            rows = db.execute(
                """SELECT seq_id, payload FROM job_events
                   WHERE job_id=? AND seq_id>? ORDER BY seq_id LIMIT ?""",
                (job_id, after_id, limit),
            )
            return [ProgressEvent.model_validate_json(data).model_copy(update={"seq_id": seq})
                    for seq, data in rows]
