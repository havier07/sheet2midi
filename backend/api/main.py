from concurrent.futures import ProcessPoolExecutor
from contextlib import asynccontextmanager
import hmac
import multiprocessing
import secrets

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from backend.adapters.local import LocalDiskStorage, SQLiteEventBus, SQLiteJobStore
from backend.adapters.local.worker import LocalWorkerPool
from backend.core.config import Settings
from backend.core.errors import problem
from backend.core.rate_limit import TokenBucket
from backend.pipeline.sanitizer import get_musicxml40_schema
from .routes_jobs import router

settings = Settings()


@asynccontextmanager
async def local_lifespan(app, config):
    if config.app_mode != "local":
        raise RuntimeError("Cloud adapters are scheduled for S5B")
    get_musicxml40_schema()
    state = app.state
    state.config = config
    state.secret = secrets.token_bytes(32)
    state.limit = TokenBucket(config.rate_limit_burst, config.rate_limit_per_minute)
    root = config.storage_root
    state.storage = LocalDiskStorage(root / "artifacts", config.artifact_ttl_hours)
    state.jobs = SQLiteJobStore(root / "jobs.db")
    state.events = SQLiteEventBus(root / "jobs.db")
    state.jobs.recover_stale_jobs()
    state.storage.cleanup_expired()
    state.jobs.invalidate_missing(state.storage.root)
    executor = ProcessPoolExecutor(max_workers=config.max_concurrent_omr_jobs,
                                   mp_context=multiprocessing.get_context("spawn"))
    state.pool = LocalWorkerPool(executor, state.jobs, config)
    try:
        yield
    finally:
        await state.pool.close()


def lifespan(app):
    return local_lifespan(app, settings)


app = FastAPI(title="Sheet2Midi", lifespan=lifespan)
app.include_router(router)


@app.middleware("http")
async def protect(request: Request, call_next):
    if request.url.path.startswith("/api/v1/"):
        state = request.app.state
        key = state.config.api_key.get_secret_value()
        supplied = request.headers.get("X-API-Key", "")
        request.state.authenticated = bool(key and hmac.compare_digest(key.encode(), supplied.encode()))
        if key and not request.state.authenticated and not request.url.path.endswith("/events"):
            return JSONResponse({"detail": "Cần khóa API hợp lệ."}, 401)
        client = "authenticated" if request.state.authenticated else (
            request.client.host if request.client else "local")
        if not state.limit.allow(client):
            return JSONResponse({"detail": problem("E502").model_dump()}, 429)
    return await call_next(request)


app.add_middleware(CORSMiddleware, allow_origins=settings.allowed_origins,
                   allow_methods=["GET", "POST", "DELETE", "PATCH"],
                   allow_headers=["X-API-Key", "If-Match", "If-None-Match", "Idempotency-Key",
                                  "Last-Event-ID", "Content-Type"], expose_headers=["ETag"])


@app.get("/api/health")
def health():
    return {"status": "ok", "mode": settings.app_mode}
