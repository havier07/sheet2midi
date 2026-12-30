"""Create independent clients on each side of the Windows spawn boundary."""
from contextlib import ExitStack, closing, contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

from backend.adapters.local.worker_tasks import IMAGES, fail_job, run_job
from backend.core.errors import problem
from backend.core.security import SecurityError, detect_format

from . import ModalGPUOMREngine, NeonJobStore, R2Storage, RedisREST, UpstashEventBus


def validate(config):
    missing = [name.upper() for name in (
        "api_key", "neon_database_url", "r2_access_key_id", "r2_secret_access_key",
        "upstash_redis_rest_token") if not getattr(config, name).get_secret_value().strip()]
    for name in ("r2_endpoint_url", "upstash_redis_rest_url"):
        url = urlsplit(getattr(config, name))
        if url.scheme != "https" or not url.hostname or url.username:
            missing.append(name.upper())
    if not config.r2_bucket:
        missing.append("R2_BUCKET")
    if missing:
        raise RuntimeError("Missing or invalid cloud configuration: " + ", ".join(missing))


@contextmanager
def services(config, *, initialize=True):
    validate(config)
    with ExitStack() as stack:
        storage = R2Storage(config)
        stack.callback(storage.client.close)
        redis = stack.enter_context(closing(RedisREST(config)))
        events = UpstashEventBus(redis, config.artifact_ttl_hours)
        jobs = stack.enter_context(closing(NeonJobStore(config, events, storage, initialize=initialize)))
        if initialize:
            jobs.recover_stale_jobs()
            storage.cleanup_expired()
        yield jobs, events, storage


def run_cloud_job(config, jid, pages, kind, corners, options):
    with services(config, initialize=False) as (jobs, events, storage), TemporaryDirectory() as scratch:
        settings = config.model_copy(update={"data_dir": Path(scratch)})
        if kind == "direct":
            try:
                pages = [storage.verified(upload) for upload in pages]
                kinds = [detect_format(data) for data in pages]
                if len(kinds) > 1 and not set(kinds) <= IMAGES:
                    return fail_job(jobs, settings, jid, problem("E201"))
                kind = kinds[0]
            except SecurityError as exc:
                return fail_job(jobs, settings, jid, problem(exc.code))
            except ValueError:
                return fail_job(jobs, settings, jid, problem("E106"))
        gpu = None
        if config.modal_token_id.get_secret_value() and config.modal_token_secret.get_secret_value():
            gpu = ModalGPUOMREngine(config, events.redis)
        try:
            run_job(jobs, settings, jid, pages, kind, corners, options, gpu=gpu, storage=storage)
        finally:
            if gpu:
                gpu.close()
