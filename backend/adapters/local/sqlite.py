"""One short-lived connection per operation, safe to pass adapters to spawn."""
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from pathlib import Path
import sqlite3
from uuid import uuid4

from backend.core.schemas import Job, JobStatus, ProgressEvent, StructuredError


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


class SQLiteJobStore(_Database):
    schema = (
        """CREATE TABLE IF NOT EXISTS jobs (
            job_id TEXT PRIMARY KEY, status TEXT NOT NULL, payload TEXT NOT NULL
        )""",
        """CREATE TABLE IF NOT EXISTS job_cache (
            content_hash TEXT PRIMARY KEY, job_id TEXT UNIQUE NOT NULL
            REFERENCES jobs(job_id) ON DELETE CASCADE
        )""",
    )

    def create_or_get(self, content_hash: str) -> tuple[Job, bool]:
        with self._connection(write=True) as db:
            row = db.execute(
                "SELECT payload FROM job_cache JOIN jobs USING(job_id) WHERE content_hash=?",
                (content_hash,),
            ).fetchone()
            if row:
                return Job.model_validate_json(row[0]), False
            job = Job(job_id=uuid4().hex, content_hash=content_hash,
                      updated_at=datetime.now(timezone.utc))
            db.execute("INSERT INTO jobs VALUES (?, ?, ?)",
                       (job.job_id, job.status, job.model_dump_json()))
            db.execute("INSERT INTO job_cache VALUES (?, ?)", (content_hash, job.job_id))
            return job, True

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
        job.updated_at = datetime.now(timezone.utc)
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

    def recover_stale_jobs(self) -> int:
        """Run once at local startup, before admitting jobs or starting workers."""
        with self._connection(write=True) as db:
            rows = db.execute("SELECT payload FROM jobs WHERE status IN (?, ?)",
                              (JobStatus.QUEUED, JobStatus.RUNNING)).fetchall()
            for (payload,) in rows:
                self._transition(db, Job.model_validate_json(payload), JobStatus.FAILED, None)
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
