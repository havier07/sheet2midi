import asyncio
import hmac
import multiprocessing
import secrets
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from contextlib import AsyncExitStack, asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from backend.adapters.local import LocalDiskStorage, SQLiteEventBus, SQLiteJobStore
from backend.adapters.local.worker import LocalWorkerPool
from backend.core.config import Settings
from backend.core.errors import problem
from backend.core.eta_estimator import EtaEstimator
from backend.core.rate_limit import TokenBucket
from backend.pipeline._mei_bridge import _toolkit
from backend.pipeline.sanitizer import get_musicxml40_schema

from .routes_jobs import library, router, uploads

settings = Settings()


@asynccontextmanager
async def local_lifespan(app, config):
    async with AsyncExitStack() as stack:
        await start_services(app, config, stack)
        yield


async def start_services(app, config, stack):
    get_musicxml40_schema()
    state = app.state
    state.config = config
    state.musescore = asyncio.Semaphore(1)
    state.secret = secrets.token_bytes(32)
    state.limit = TokenBucket(config.rate_limit_burst, config.rate_limit_per_minute)
    if config.app_mode == "cloud":
        from backend.adapters.cloud.runtime import services
        state.jobs, state.events, state.storage = await asyncio.to_thread(
            stack.enter_context, services(config))
    else:
        root = config.storage_root
        state.storage = LocalDiskStorage(root / "artifacts", config.artifact_ttl_hours)
        state.jobs = SQLiteJobStore(root / "jobs.db")
        state.events = SQLiteEventBus(root / "jobs.db")
        state.jobs.recover_deletions(state.storage.root)
        state.jobs.recover_stale_jobs(state.storage)
        state.storage.cleanup_expired()
        state.jobs.invalidate_missing(state.storage.root)
    executor = ProcessPoolExecutor(max_workers=config.max_concurrent_omr_jobs,
                                   mp_context=multiprocessing.get_context("spawn"))
    state.pool = LocalWorkerPool(executor, state.jobs, config)
    # Warm the same thread-local Verovio instance used by score patches.
    state.editor = stack.enter_context(ThreadPoolExecutor(max_workers=1, thread_name_prefix="score-editor"))
    stack.push_async_callback(state.pool.close)
    await asyncio.get_running_loop().run_in_executor(state.editor, _toolkit)


def lifespan(app):
    return local_lifespan(app, settings)


app = FastAPI(title="Sheet2Midi", lifespan=lifespan)
app.include_router(router)
app.include_router(library)
app.include_router(uploads)


def request_error(status, message, headers=None):
    error = problem("E106", subcode=f"E106_HTTP_{status}", message=message,
                    action="Kiểm tra khóa API hoặc mã tác vụ rồi thử lại.",
                    context={"http_status": status})
    return JSONResponse({"detail": error.model_dump()}, status, headers=headers)


@app.exception_handler(StarletteHTTPException)
async def http_error(request: Request, exc: StarletteHTTPException):
    if isinstance(exc.detail, dict) or not request.url.path.startswith("/api/v1/"):
        return JSONResponse({"detail": exc.detail}, exc.status_code, headers=exc.headers)
    message = "Không tìm thấy tác vụ hoặc tệp." if exc.status_code == 404 else str(exc.detail)
    return request_error(exc.status_code, message, exc.headers)


@app.exception_handler(RequestValidationError)
async def invalid_parameters(request: Request, exc: RequestValidationError):
    fields = [".".join(map(str, item["loc"])) for item in exc.errors()]
    error = problem("E106", stage="request", subcode="E106_INVALID_PARAMETER",
                    context={"fields": fields}, action="Kiểm tra các tham số của yêu cầu.")
    return JSONResponse({"detail": error.model_dump()}, 422)


@app.middleware("http")
async def protect(request: Request, call_next):
    if request.url.path.startswith(("/api/v1/", "/api/jobs/")):
        state = request.app.state
        key = state.config.api_key.get_secret_value()
        supplied = request.headers.get("X-API-Key", "")
        request.state.authenticated = bool(key and hmac.compare_digest(key.encode(), supplied.encode()))
        if key and not request.state.authenticated and not request.url.path.endswith("/events"):
            return request_error(401, "Cần khóa API hợp lệ.")
        client = "authenticated" if request.state.authenticated else (
            request.client.host if request.client else "local")
        if not state.limit.allow(client):
            return JSONResponse({"detail": problem("E502").model_dump()}, 429)
    return await call_next(request)


app.add_middleware(CORSMiddleware, allow_origins=settings.allowed_origins,
                   allow_methods=["GET", "POST", "DELETE", "PATCH"],
                   allow_headers=["X-API-Key", "If-Match", "If-None-Match", "Idempotency-Key",
                                  "Last-Event-ID", "Content-Type"], expose_headers=["ETag", "Content-Disposition", "X-Score-Version"])


@app.get("/api/health")
def health(request: Request):
    config = request.app.state.config

    def seconds(source, count):
        return EtaEstimator(config.storage_root, source=source, page_count=count,
                            cpu_timeout=config.omr_timeout_cpu_sec).snapshot()["total_estimated_seconds"]

    return {"status": "ok", "mode": config.app_mode,
            "limits": {"max_pages": config.max_pages_per_job, "max_images": config.max_pages_per_job,
                       "max_upload_bytes": config.max_upload_mb * 1024**2,
                       "supported_extensions": "mid midi musicxml xml mxl mei abc krn kern mscz mscx gp gp3 gp4 gp5 gpx pdf png jpg jpeg tif tiff webp heic heif".split()},
            "eta": {"symbolic": seconds("symbolic", 0), "pdf": seconds("pdf", 1),
                    "image": seconds("png", 1)}}


@app.get("/api/jobs/cache-check")
def cache_check(request: Request, content_hash: str, page_range: str = ""):
    from .routes_jobs import cache_check as check
    return check(request, content_hash, page_range)
