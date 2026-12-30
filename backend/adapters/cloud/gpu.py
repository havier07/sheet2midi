"""Reserve before dispatch. An uncertain remote outcome keeps its full charge."""
import logging
from datetime import UTC, datetime
from math import ceil
from threading import Event, Lock
from time import monotonic

from modal.exception import Error as ModalError

from backend.core import proc_guard
from backend.core.schemas import StructuredError
from backend.core.security import detect_format
from backend.pipeline.ingestion import ingest, parse_musicxml
from backend.pipeline.omr import OMRError

from .upstash import REDIS_ERRORS

log = logging.getLogger(__name__)

# Compare both limits and charge both counters in one Redis transaction.
# The shared hash tag keeps them in one slot. Use integer microdollars.
_CHARGE = """
local seconds = tonumber(ARGV[1])
local cost = tonumber(ARGV[2])
local used = tonumber(redis.call('GET', KEYS[1]) or '0')
local spent = tonumber(redis.call('GET', KEYS[2]) or '0')
if seconds > 0 and ((used + seconds)*10 >= tonumber(ARGV[3])*9
    or (spent + cost)*10 >= tonumber(ARGV[4])*9) then return 0 end
if used + seconds < 0 or spent + cost < 0 then return 0 end
redis.call('INCRBY', KEYS[1], seconds)
redis.call('INCRBY', KEYS[2], cost)
redis.call('EXPIRE', KEYS[1], 5356800)
redis.call('EXPIRE', KEYS[2], 5356800)
return 1
"""


class BudgetGuard:
    def __init__(self, config, redis):
        self.redis = redis
        self.rate = config.gpu_t4_micro_usd_sec if config.modal_gpu == "T4" else config.gpu_l4_micro_usd_sec
        self.limits = config.gpu_monthly_budget_sec, config.gpu_monthly_budget_usd * 1_000_000

    def charge(self, month, seconds):
        key = "s2m:gpu:{" + month + "}"
        return self.redis.command("EVAL", _CHARGE, 2, key + ":seconds", key + ":micro_usd",
                                  seconds, seconds * self.rate, *self.limits) == 1


class ModalGPUOMREngine:
    def __init__(self, config, redis, *, function=None):
        self.config = config
        self.guard = BudgetGuard(config, redis)
        self.function = function
        self.client = None
        self.lock = Lock()
        self.running = {}

    def close(self):
        if self.client:
            self.client.close()

    def _function(self):
        if self.function is None:
            import modal

            self.client = modal.Client.from_credentials(self.config.modal_token_id.get_secret_value(),
                                                        self.config.modal_token_secret.get_secret_value())
            self.function = modal.Function.from_name(self.config.modal_app, self.config.modal_function,
                                                     client=self.client)
        return self.function

    def recognize(self, job_id: str, image: bytes, *, timeout_sec: int) -> bytes:
        timeout = min(timeout_sec, self.config.omr_timeout_gpu_sec)
        if timeout < 1:
            raise ValueError("Invalid GPU timeout")
        month = datetime.now(UTC).strftime("%Y-%m")
        cancelled = Event()
        call = None
        with self.lock:
            self.running[job_id] = (cancelled, None)
        try:
            try:
                allowed = self.guard.charge(month, timeout)
            except REDIS_ERRORS as exc:
                log.warning("GPU budget unavailable (%s)", type(exc).__name__)
                allowed = False
            if not allowed:
                raise OMRError("E501", "GPU budget exhausted or unavailable")
            start = monotonic()
            if cancelled.is_set():
                raise proc_guard.JobCancelled(job_id)
            call = self._function().spawn(image)
            with self.lock:
                self.running[job_id] = (cancelled, call)
            if cancelled.is_set():
                call.cancel()
                raise proc_guard.JobCancelled(job_id)
            result = call.get(timeout=timeout)
            if cancelled.is_set():
                raise proc_guard.JobCancelled(job_id)
            elapsed = max(1, ceil(monotonic() - start))
            if elapsed < timeout:
                try:
                    self.guard.charge(month, elapsed - timeout)
                except REDIS_ERRORS as exc:
                    log.warning("Keeping GPU reservation for %s (%s)", job_id, type(exc).__name__)
            if self.config.modal_gpu == "L4" and isinstance(result, str):
                abc = result.encode("utf-8")
                if detect_format(abc) != "abc":
                    raise ValueError("Expected Legato ABC")
                result = ingest(abc)
                if isinstance(result, StructuredError):
                    raise ValueError("Legato conversion failed")
            parse_musicxml(result)
            return result
        except OMRError:
            raise
        except Exception as exc:
            if call is not None and not cancelled.is_set():
                try:
                    call.cancel()
                except (ModalError, OSError, RuntimeError) as cancel_error:
                    log.warning("Modal cancellation failed for %s (%s)", job_id, type(cancel_error).__name__)
            if cancelled.is_set():
                raise proc_guard.JobCancelled(job_id) from exc
            code = "E311" if isinstance(exc, TimeoutError) else "E303"
            raise OMRError(code, "Modal recognition unavailable") from exc
        finally:
            with self.lock:
                self.running.pop(job_id, None)

    def cancel(self, job_id: str) -> bool:
        with self.lock:
            active = self.running.get(job_id)
            if not active:
                return False
            flag, call = active
            flag.set()
        if call is not None:
            call.cancel()
        return True
