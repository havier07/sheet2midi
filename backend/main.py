"""Local startup and health probe."""
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from backend.adapters.local import LocalDiskStorage, SQLiteEventBus, SQLiteJobStore
from backend.core.config import Settings
from backend.pipeline.sanitizer import get_musicxml40_schema

settings = Settings()


@asynccontextmanager
async def lifespan(app: FastAPI):
    if settings.app_mode != "local":
        raise RuntimeError("Cloud adapters are scheduled for S5B")
    get_musicxml40_schema()
    root = settings.storage_root
    app.state.storage = LocalDiskStorage(root / "artifacts", settings.artifact_ttl_hours)
    app.state.jobs = SQLiteJobStore(root / "jobs.db")
    app.state.events = SQLiteEventBus(root / "jobs.db")
    app.state.jobs.recover_stale_jobs()
    app.state.storage.cleanup_expired()
    yield


app = FastAPI(title="Sheet2Midi", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=settings.allowed_origins)


@app.get("/api/health")
def health():
    return {"status": "ok", "mode": settings.app_mode}
