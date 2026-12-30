import asyncio
import hashlib
import json
import re
from contextlib import asynccontextmanager
from subprocess import TimeoutExpired
from time import monotonic
from zipfile import BadZipFile

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import FileResponse, StreamingResponse
from starlette.datastructures import UploadFile
from starlette.formparsers import MultiPartException, MultiPartParser

from backend.adapters.local.worker_tasks import IMAGES
from backend.core.errors import problem
from backend.core.schemas import JobStatus
from backend.core.security import (
    SecurityError,
    detect_format,
    safe_relative_path,
    sign_stream_token,
    validate_webhook_url_ssrf,
    verify_stream_token,
)
from backend.pipeline.compiler import CompilerConfig

from .exports import (
    FORMATS,
    available_formats,
    download_headers,
    export_mscz,
    unpack_score,
)

router = APIRouter(prefix="/api/v1/jobs")
ACTIVE = {JobStatus.QUEUED, JobStatus.RUNNING}
SUCCESS = {JobStatus.COMPLETED, JobStatus.COMPLETED_WITH_WARNINGS}


def reject(code="E106", status=400):
    raise HTTPException(status, detail=problem(code).model_dump())


def prepare(pages, multi, corners, options, webhook):
    try:
        kinds = [detect_format(data) for data in pages]
        if multi and not set(kinds) <= IMAGES:
            reject("E201")
        if webhook:
            validate_webhook_url_ssrf(webhook)
        if not isinstance(options, dict) or not isinstance(options.get("written_octaves", True), bool):
            reject()
        CompilerConfig(**options)
        if corners is not None and not isinstance(corners, (list, dict)):
            reject()
        metadata = json.dumps([corners, options], sort_keys=True, allow_nan=False).encode()
    except SecurityError as exc:
        reject(exc.code)
    except (ValueError, TypeError, OverflowError):
        reject()
    digest = hashlib.sha256(metadata)
    if kinds[0] in IMAGES or kinds[0] == "pdf":
        # Old OMR artifacts lack the staff grouping and OCR performance marks.
        digest.update(b"omr-s4c-page-recovery-v3\0")
    for data in pages:
        digest.update(len(data).to_bytes(8, "big"))
        digest.update(data)
    return kinds[0], digest.hexdigest()


@asynccontextmanager
async def upload_form(request, max_pages, limit):
    # Bound chunked uploads before spooling. Allow 1 MiB for headers and JSON.
    async def bounded():
        remaining = limit + 1024 * 1024
        async for chunk in request.stream():
            remaining -= len(chunk)
            if remaining < 0:
                reject("E102", 413)
            yield chunk

    if not request.headers.get("content-type", "").lower().startswith("multipart/form-data"):
        reject()
    parser = MultiPartParser(request.headers, bounded(), max_files=max_pages, max_fields=8)
    try:
        form = await parser.parse()
    except MultiPartException as exc:
        if "Too many files" in str(exc):
            reject("E105", 413)
        reject()
    try:
        yield form
    finally:
        await form.close()


@router.post("", status_code=202)
async def submit(request: Request):
    state = request.app.state
    config = state.config
    limit = config.max_upload_mb * 1024 * 1024
    length = request.headers.get("content-length")
    if length and int(length) > limit + 1024 * 1024:
        reject("E102", 413)
    key = request.headers.get("Idempotency-Key")
    if key and len(key) > 256:
        reject()
    async with upload_form(request, config.max_pages_per_job, limit) as form:
        if set(form) - {"file", "files[]", "manual_corners", "compiler_options", "webhook_url"}:
            reject()
        single, multi = form.getlist("file"), form.getlist("files[]")
        files = single or multi
        if (bool(single) == bool(multi) or len(single) > 1
                or any(not isinstance(f, UploadFile) for f in files)):
            reject()
        if sum(f.size or 0 for f in files) > limit:
            reject("E102", 413)
        pages = [await f.read() for f in files]
        try:
            corners = json.loads(form.get("manual_corners", "null"))
            options = json.loads(form.get("compiler_options", "{}"))
        except (TypeError, ValueError, RecursionError):
            reject()
        webhook = form.get("webhook_url")
        if webhook and not isinstance(webhook, str):
            reject()
    kind, digest = await asyncio.to_thread(prepare, pages, bool(multi), corners, options, webhook)
    if webhook and not config.webhook_secret.get_secret_value():
        reject()
    try:
        filename = (files[0].filename or "").replace("\\", "/").split("/")[-1]
        job, created = await asyncio.to_thread(state.jobs.create_or_get, digest, key,
                                               original_filename=filename)
    except ValueError:
        reject("E106", 409)
    jid = job.job_id
    if created:
        state.pool.submit(jid, pages, kind, corners, options)
    if webhook:
        state.pool.webhook(jid, webhook)
    base = f"/api/v1/jobs/{jid}"
    token = sign_stream_token(jid, state.secret)
    return {"job_id": jid, "status_url": base, "sse_url": f"{base}/events?token={token}",
            "status": job.status, "cache_hit": not created, "export_formats": available_formats(config)}


async def lookup(state, jid):
    job = await asyncio.to_thread(state.jobs.get, jid)
    if not job:
        raise HTTPException(404, "Không tìm thấy tác vụ.")
    return job


@router.get("/{job_id}")
async def status(request: Request, job_id: str):
    state = request.app.state
    job = await lookup(state, job_id)
    event = await asyncio.to_thread(state.events.latest, job_id)
    data = job.model_dump(mode="json")
    if event:
        data.update(event.model_dump(mode="json"))
    else:
        data.update(stage="QUEUED", progress=0, message="Đang chờ")
    data["export_formats"] = available_formats(state.config) if data["status"] in SUCCESS else []
    body = json.dumps(data).encode()
    tag = '"' + hashlib.sha256(body).hexdigest() + '"'
    headers = {"ETag": tag, "Cache-Control": "no-cache"}
    if any(t.strip() in (tag, "*", "W/" + tag) for t in request.headers.get("If-None-Match", "").split(",")):
        return Response(status_code=304, headers=headers)
    return Response(body, headers=headers, media_type="application/json")


@router.delete("/{job_id}")
async def cancel(request: Request, job_id: str):
    state = request.app.state
    await lookup(state, job_id)
    return await state.pool.cancel(job_id)


@router.get("/{job_id}/artifacts/{filename:path}")
async def artifact(request: Request, job_id: str, filename: str):
    state = request.app.state
    job = await lookup(state, job_id)
    if filename == "diagnostic.json" and job.status == JobStatus.FAILED:
        diagnostic = state.storage._path(f"{job_id}/diagnostic.json")
        if diagnostic.is_file():
            return FileResponse(diagnostic, filename=filename, headers={"Cache-Control": "no-store"})
    if (job.status not in SUCCESS or not safe_relative_path(filename)
            or not re.fullmatch(r"output(?:_strict)?\.mid|output\.mei|clean\.mxl|(?:sync_map|timeline)\.json|stems/[^/\\]+\.mid", filename)):
        raise HTTPException(404)
    try:
        path = state.storage._path(f"{job_id}/{filename}")
    except ValueError:
        raise HTTPException(404)
    if not path.is_file():
        raise HTTPException(404)
    return FileResponse(path, filename=path.name)


@router.get("/{job_id}/export/{format}")
async def export_score(request: Request, job_id: str, format: str):
    state = request.app.state
    job = await lookup(state, job_id)
    if job.status not in SUCCESS or format not in available_formats(state.config):
        raise HTTPException(404, detail=problem("E303", stage="export").model_dump())
    artifact_name, suffix, mime = FORMATS[format]
    try:
        path = state.storage._path(f"{job_id}/{artifact_name}")
        if not path.is_file():
            raise HTTPException(404)
        headers = download_headers(job.original_filename, suffix)
        if format == "musicxml":
            data = await asyncio.to_thread(unpack_score, path)
        elif format == "mscz":
            async with state.musescore:
                data = await asyncio.to_thread(export_mscz, path, state.config.musescore_cli_path)
        else:
            return FileResponse(path, media_type=mime, headers=headers)
    except (OSError, TimeoutExpired, ValueError, BadZipFile, KeyError) as exc:
        code = "E303" if format == "mscz" else "E401"
        raise HTTPException(502, detail=problem(code, stage="export", detail=type(exc).__name__,
                                               context={"format": format}).model_dump()) from exc
    return Response(data, media_type=mime, headers=headers)


@router.get("/{job_id}/events")
async def events(request: Request, job_id: str, token: str = "", after_id: int = 0):
    state = request.app.state
    if not request.state.authenticated and not verify_stream_token(token, job_id, state.secret):
        raise HTTPException(401, "Token không hợp lệ hoặc đã hết hạn.")
    await lookup(state, job_id)
    try:
        cursor = max(after_id, int(request.headers.get("Last-Event-ID", "0")))
        if not 0 <= cursor < 2**63:
            reject()
    except ValueError:
        reject()

    async def stream(cursor):
        ping = monotonic() + 20
        while True:
            # Read state first so a concurrent commit cannot hide the last event.
            job = await lookup(state, job_id)
            batch = await asyncio.to_thread(state.events.read, job_id, cursor)
            for item in batch:
                cursor = item.seq_id
                yield f"id: {cursor}\ndata: {item.model_dump_json()}\n\n"
                if item.status not in ACTIVE:
                    return
            if len(batch) == 100:
                # A completed multipage job may have several replay batches
                # of ETA ticks before its terminal event.
                continue
            if job.status not in ACTIVE:
                return
            if monotonic() >= ping:
                yield ": ping\n\n"
                ping = monotonic() + 20
            await asyncio.sleep(.12)

    return StreamingResponse(stream(cursor), media_type="text/event-stream",
        headers={"X-Accel-Buffering": "no", "Cache-Control": "no-cache, no-transform"})
