import asyncio
import logging
import socket
import time
from http.client import HTTPConnection, HTTPException, HTTPSConnection
from urllib.parse import urlsplit

from backend.core.errors import problem
from backend.core.schemas import JobStatus as Status
from backend.core.security import sign_webhook_hmac, validate_webhook_url_ssrf

from .worker_tasks import IMAGES, fail_job, run_job, terminal

log = logging.getLogger(__name__)


def post_signed(url, body, secret):
    # Pin the socket to the validated address. Keep the hostname for TLS and Host.
    address = validate_webhook_url_ssrf(url)[0]
    parts = urlsplit(url)
    cls = HTTPSConnection if parts.scheme == "https" else HTTPConnection
    conn = cls(parts.hostname, parts.port, timeout=5)
    conn._create_connection = lambda dest, timeout, source: socket.create_connection(
        (address, dest[1]), timeout, source)
    try:
        path = (parts.path or "/") + ("?" + parts.query if parts.query else "")
        conn.request("POST", path, body, {"Content-Type": "application/json",
                     "X-Sheet2Midi-Signature": sign_webhook_hmac(body, secret)})
        return 200 <= conn.getresponse().status < 300
    finally:
        conn.close()


def deliver(url, job, secret):
    body = job.model_dump_json().encode()
    for delay in (0, 1, 2, 4):
        if delay:
            time.sleep(delay)
        try:
            if post_signed(url, body, secret):
                return True
        except (OSError, ValueError, HTTPException):
            pass
    log.warning("Webhook failed for job %s", job.job_id)
    return False


class LocalWorkerPool:
    def __init__(self, executor, jobs, settings):
        self.executor = executor
        self.jobs = jobs
        self.settings = settings
        self.pending = {}
        # Hold the slot through retries and fallback, including JVM teardown.
        self.omr = asyncio.BoundedSemaphore(1)
        self.waiting = set()
        self.callbacks = set()

    def submit(self, jid, pages, kind, corners, options):
        async def dispatch():
            job = await asyncio.to_thread(self.jobs.get, jid)
            if job and job.status == Status.QUEUED:
                target = (run_job, self.jobs)
                if self.settings.app_mode == "cloud":
                    from backend.adapters.cloud.runtime import run_cloud_job
                    target = (run_cloud_job,)
                await asyncio.get_running_loop().run_in_executor(
                    self.executor, *target, self.settings, jid, pages, kind, corners, options)

        async def monitor():
            try:
                # A single gate in the API event loop spans all spawn workers.
                if kind in IMAGES or kind in ("pdf", "direct"):
                    self.waiting.add(jid)
                    async with self.omr:
                        self.waiting.discard(jid)
                        await dispatch()
                else:
                    await dispatch()
            except Exception as exc:
                log.exception("Worker failed for %s", jid)
                if self.settings.app_mode == "cloud":
                    await asyncio.to_thread(terminal, self.jobs, jid, Status.FAILED,
                                            problem("E303", stage="worker", detail=type(exc).__name__))
                else:
                    await asyncio.to_thread(fail_job, self.jobs, self.settings, jid,
                                            problem("E303", stage="worker", detail=exc))
            finally:
                self.waiting.discard(jid)
                self.pending.pop(jid, None)
        self.pending[jid] = asyncio.create_task(monitor())

    def webhook(self, jid, url):
        async def notify():
            while True:
                job = await asyncio.to_thread(self.jobs.get, jid)
                if job.status not in (Status.QUEUED, Status.RUNNING):
                    break
                await asyncio.sleep(1.5 if self.settings.app_mode == "cloud" else .25)
            await asyncio.to_thread(deliver, url, job, self.settings.webhook_secret.get_secret_value())
        task = asyncio.create_task(notify())
        self.callbacks.add(task)
        task.add_done_callback(self.callbacks.discard)

    async def cancel(self, jid):
        await asyncio.to_thread(terminal, self.jobs, jid, Status.CANCELLED)
        if jid in self.waiting:
            # Release uploaded buffers immediately. A dispatched worker
            # retains the semaphore until its process tree has stopped.
            self.pending[jid].cancel()
        return await asyncio.to_thread(self.jobs.get, jid)

    async def close(self):
        await asyncio.gather(*self.pending.values(), *self.callbacks, return_exceptions=True)
        await asyncio.to_thread(self.executor.shutdown, cancel_futures=True)
