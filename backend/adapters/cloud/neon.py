"""Synchronous worker port backed by an asyncpg pool on one AnyIO loop."""
import asyncio
import logging
from datetime import UTC, datetime
from uuid import uuid4

import asyncpg
from anyio.from_thread import start_blocking_portal

from backend.core.errors import problem
from backend.core.schemas import Job, JobStatus, ProgressEvent, StructuredError

from .upstash import REDIS_ERRORS

log = logging.getLogger(__name__)
_ACTIVE = (JobStatus.QUEUED, JobStatus.RUNNING)
_SCHEMA = """
CREATE TABLE IF NOT EXISTS s2m_jobs (
    jid text PRIMARY KEY, digest text UNIQUE, payload text NOT NULL,
    updated_at timestamptz NOT NULL, seq bigint NOT NULL DEFAULT 0, latest text
);
CREATE TABLE IF NOT EXISTS s2m_uploads (
    lookup text PRIMARY KEY, jid text NOT NULL REFERENCES s2m_jobs ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS s2m_keys (
    key text PRIMARY KEY, jid text NOT NULL REFERENCES s2m_jobs ON DELETE CASCADE
);
"""


class NeonJobStore:
    def __init__(self, config, events, storage, *, initialize=True):
        self.events = events
        self.storage = storage
        self.ttl = config.artifact_ttl_hours * 3600
        self._context = start_blocking_portal()
        self.portal = self._context.__enter__()
        try:
            self.pool = self.portal.call(self._open, config.neon_database_url.get_secret_value())
            if initialize:
                self._run(lambda db: db.execute(_SCHEMA))
        except BaseException:
            self.close()
            raise

    @staticmethod
    async def _open(dsn):
        return await asyncpg.create_pool(dsn, min_size=0, max_size=4, timeout=10,
                                         command_timeout=30, statement_cache_size=0,
                                         max_inactive_connection_lifetime=60)

    def close(self):
        try:
            if hasattr(self, "pool"):
                self.portal.call(self.pool.close)
        finally:
            self._context.__exit__(None, None, None)

    def _run(self, operation):
        async def transaction():
            for attempt in range(2):
                committing = False
                try:
                    async with self.pool.acquire(timeout=15) as db:
                        async with db.transaction():
                            result = await operation(db)
                            committing = True
                        return result
                except (asyncpg.PostgresConnectionError, asyncpg.CannotConnectNowError,
                        ConnectionError, TimeoutError):
                    # A lost COMMIT acknowledgement has an ambiguous outcome.
                    if attempt or committing:
                        raise
                    await self.pool.expire_connections()
                    await asyncio.sleep(.15)
        return self.portal.call(transaction)

    def cached_upload(self, lookup):
        raw = self._run(lambda db: db.fetchval(
            "SELECT payload FROM s2m_uploads JOIN s2m_jobs USING(jid) "
            "WHERE lookup=$1 AND digest IS NOT NULL", lookup))
        if not raw:
            return False
        job = Job.model_validate_json(raw)
        return (job.status in (JobStatus.COMPLETED, JobStatus.COMPLETED_WITH_WARNINGS)
                and (datetime.now(UTC) - job.updated_at).total_seconds() < self.ttl)

    def create_or_get(self, content_hash: str, key=None, *, original_filename="", upload_lookup=None) -> tuple[Job, bool]:
        async def create(db):
            # Transaction-scoped locks also work with the Neon pooled endpoint.
            if key:
                await db.execute("SELECT pg_advisory_xact_lock(1, hashtext($1))", key)
                prior = await db.fetchval("SELECT digest FROM s2m_keys JOIN s2m_jobs USING(jid) "
                                          "WHERE key=$1", key)
                if prior and prior != content_hash:
                    raise ValueError("Idempotency-Key conflict")
            await db.execute("SELECT pg_advisory_xact_lock(2, hashtext($1))", content_hash)
            raw = await db.fetchval("SELECT payload FROM s2m_jobs WHERE digest=$1 FOR UPDATE", content_hash)
            if raw:
                job = Job.model_validate_json(raw)
                if (job.status not in _ACTIVE and
                        (datetime.now(UTC) - job.updated_at).total_seconds() >= self.ttl):
                    await self._detach(db, job.job_id)
                    raw = None
            if not raw:
                job = Job(job_id=uuid4().hex, content_hash=content_hash, original_filename=original_filename,
                          updated_at=datetime.now(UTC))
                await db.execute("INSERT INTO s2m_jobs(jid,digest,payload,updated_at) VALUES($1,$2,$3,$4)",
                                 job.job_id, content_hash, job.model_dump_json(), job.updated_at)
            if upload_lookup:
                await db.execute("INSERT INTO s2m_uploads VALUES($1,$2) ON CONFLICT(lookup) "
                                 "DO UPDATE SET jid=excluded.jid", upload_lookup, job.job_id)
            if key:
                await db.execute("INSERT INTO s2m_keys VALUES($1,$2) ON CONFLICT DO NOTHING", key, job.job_id)
            return job, not raw
        return self._run(create)

    @staticmethod
    async def _detach(db, jid):
        await db.execute("UPDATE s2m_jobs SET digest=NULL WHERE jid=$1", jid)
        await db.execute("DELETE FROM s2m_keys WHERE jid=$1", jid)

    def get(self, job_id: str) -> Job | None:
        raw = self._run(lambda db: db.fetchval("SELECT payload FROM s2m_jobs WHERE jid=$1", job_id))
        return Job.model_validate_json(raw) if raw else None

    def latest(self, job_id):
        raw = self._run(lambda db: db.fetchval("SELECT latest FROM s2m_jobs WHERE jid=$1", job_id))
        return ProgressEvent.model_validate_json(raw) if raw else None

    def _transition(self, event):
        async def change(db):
            row = await db.fetchrow("SELECT payload,seq FROM s2m_jobs WHERE jid=$1 FOR UPDATE", event.job_id)
            if not row:
                raise KeyError(event.job_id)
            job = Job.model_validate_json(row["payload"])
            if job.status not in _ACTIVE:
                return None
            if event.status == JobStatus.QUEUED:
                raise ValueError("Cannot requeue an existing job")
            job.status, job.error, job.updated_at = event.status, event.error, datetime.now(UTC)
            event.seq_id = row["seq"] + 1
            await db.execute("UPDATE s2m_jobs SET payload=$2, updated_at=$3, seq=$4, latest=$5 WHERE jid=$1",
                             job.job_id, job.model_dump_json(), job.updated_at, event.seq_id, event.model_dump_json())
            if job.status in (JobStatus.FAILED, JobStatus.CANCELLED):
                await self._detach(db, job.job_id)
            return job

        job = self._run(change)
        if job:
            try:
                self.events.publish(event)
            except REDIS_ERRORS as exc:
                # Neon retains the latest event in the same transaction as status.
                log.warning("Redis event delivery failed for %s (%s)", job.job_id, type(exc).__name__)
        return job

    def advance(self, event: ProgressEvent) -> bool:
        return self._transition(event) is not None

    def set_status(self, job_id: str, status: JobStatus, error: StructuredError | None = None) -> Job:
        status = JobStatus(status)
        job = self._transition(ProgressEvent(job_id=job_id, status=status, error=error, stage=status.name,
                                             message=error.user_message if error else status.name,
                                             progress=0 if status in _ACTIVE else 100))
        if not job:
            raise ValueError("Job is already terminal")
        return job

    def recover_stale_jobs(self) -> int:
        # One coordinator per database, as with the local spawn pool.
        rows = self._run(lambda db: db.fetch(
            "SELECT jid FROM s2m_jobs WHERE payload::jsonb->>'status' IN ('queued','running')"))
        error = problem("E303", stage="worker", subcode="E303_WORKER_INTERRUPTED")
        for row in rows:
            self.set_status(row["jid"], JobStatus.FAILED, error)
        self._run(lambda db: db.execute(
            "DELETE FROM s2m_jobs WHERE updated_at < now() - $1 * interval '1 second'", self.ttl))
        return len(rows)

    def publish_score(self, job_id, expected, staged):
        async def commit(db):
            raw = await db.fetchval("SELECT payload FROM s2m_jobs WHERE jid=$1 FOR UPDATE", job_id)
            job = Job.model_validate_json(raw)
            if job.score_version != expected:
                return False
            job.score_version += 1
            await asyncio.to_thread(self.storage.publish, f"{job_id}/v{job.score_version}", staged)
            job.updated_at = datetime.now(UTC)
            await db.execute("UPDATE s2m_jobs SET payload=$2,updated_at=$3 WHERE jid=$1",
                             job_id, job.model_dump_json(), job.updated_at)
            await self._detach(db, job_id)
            return True
        return self._run(commit)
