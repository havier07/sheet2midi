import asyncio
import base64
import hashlib
import json
import re
import unicodedata
from contextlib import asynccontextmanager
from pathlib import Path
from subprocess import TimeoutExpired
from tempfile import TemporaryDirectory
from time import monotonic
from typing import Annotated, Literal
from zipfile import BadZipFile

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import FileResponse, StreamingResponse
from lxml import etree
from pydantic import BaseModel, ConfigDict, Field
from starlette.datastructures import UploadFile
from starlette.formparsers import MultiPartException, MultiPartParser

from backend.adapters.local.worker_tasks import IMAGES
from backend.core.errors import problem
from backend.core.schemas import JobStatus, Sha256
from backend.core.security import (
    SecurityError,
    detect_format,
    safe_relative_path,
    sign_stream_token,
    validate_webhook_url_ssrf,
    verify_stream_token,
)
from backend.pipeline.compiler import CompilerConfig
from backend.pipeline.hitl import Edit, recompile

from .exports import (
    FORMATS,
    available_formats,
    download_headers,
    export_mscz,
    unpack_score,
)

uploads = APIRouter(prefix="/api/v1/uploads")
router = APIRouter(prefix="/api/v1/jobs")
ACTIVE = {JobStatus.QUEUED, JobStatus.RUNNING}
SUCCESS = {JobStatus.COMPLETED, JobStatus.COMPLETED_WITH_WARNINGS}


def reject(code="E106", status=400):
    raise HTTPException(status, detail=problem(code).model_dump())


class PresignRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    content_length: int = Field(gt=0, strict=True)
    sha256: Sha256


@uploads.post("/presign")
def presign(request: Request, data: PresignRequest):
    state = request.app.state
    if state.config.app_mode != "cloud":
        reject(status=404)
    if data.content_length > state.config.max_upload_mb * 1024**2:
        reject("E102", 413)
    return state.storage.presign(data.content_length, data.sha256)


def page_indices(value, limit):
    if not isinstance(value, str) or len(value) > 1024:
        reject()
    result = []
    for group in value.split(",") if value.strip() else []:
        match = re.fullmatch(r"\s*([1-9][0-9]{0,6})(?:\s*-\s*([1-9][0-9]{0,6}))?\s*", group)
        if not match:
            reject()
        first, last = int(match[1]), int(match[2] or match[1])
        if first > last or (result and first <= result[-1]+1):
            reject()
        if len(result) + last-first+1 > limit:
            reject("E105", 413)
        result.extend(range(first-1, last))
    return result


def upload_hash(pages, direct):
    hashes = [item.sha256 if direct else hashlib.sha256(item).hexdigest() for item in pages]
    if len(hashes) == 1:
        return hashes[0]
    return hashlib.sha256(bytes.fromhex("".join(hashes))).hexdigest()


_OMR_CACHE_VERSION = "opt5.1"


library = APIRouter(prefix="/api/jobs")


def _local(request):
    state = request.app.state
    if state.config.app_mode != "local":
        raise HTTPException(404, "Thư viện chỉ hỗ trợ lưu trữ cục bộ.")
    return state


def _library_call(operation, *args):
    try:
        return operation(*args)
    except KeyError:
        raise HTTPException(404, "Không tìm thấy bản nhạc.")
    except ValueError:
        raise HTTPException(409, "Tác vụ chưa hoàn tất hoặc thư mục không an toàn.")
    except OSError:
        raise HTTPException(503, "Không thể truy cập tệp. Hãy làm mới thư viện và thử lại.")


@library.get("/cache")
def saved_scores(request: Request, response: Response):
    state = _local(request)
    response.headers["Cache-Control"] = "no-store"
    result = _library_call(state.jobs.library, state.storage.root, _OMR_CACHE_VERSION)
    return {**result, "export_formats": available_formats(state.config)}


class Title(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str = Field(min_length=1, max_length=160)


@library.patch("/{job_id}/meta")
def rename_score(request: Request, job_id: str, data: Title):
    title = unicodedata.normalize("NFC", " ".join(data.title.split()))
    if not title or any(unicodedata.category(c) == "Cc" for c in title):
        raise HTTPException(422, "Tên bản nhạc không hợp lệ.")
    return _library_call(_local(request).jobs.rename, job_id, title)


async def _remove(request, scope, jid=None):
    state = _local(request)
    # Serialize with HITL staging, which runs outside the SQLite write transaction.
    return await asyncio.get_running_loop().run_in_executor(
        state.editor, _library_call, state.jobs.remove_scores, state.storage.root,
        _OMR_CACHE_VERSION, scope, jid)


@library.delete("/cache")
async def clear_scores(request: Request, scope: Literal["stale", "all"]):
    return await _remove(request, scope)


@library.delete("/{job_id}")
async def remove_score(request: Request, job_id: str):
    return await _remove(request, "single", job_id)


def _upload_lookup(sha256, indices):
    # The preflight has only a digest and page selection, no media type.
    return _OMR_CACHE_VERSION + ":" + sha256 + str(indices)


@router.get("/cache-check")
def cache_check(request: Request, content_hash: str, page_range: str = ""):
    if not re.fullmatch("[a-fA-F0-9]{64}", content_hash):
        reject()
    state = request.app.state
    indices = page_indices(page_range, state.config.max_pages_per_job)
    hit = state.jobs.cached_upload(_upload_lookup(content_hash.lower(), indices))
    return Response(json.dumps({"cache_hit": hit}), media_type="application/json",
                    headers={"Cache-Control": "no-store"})


def prepare(pages, multi, corners, options, webhook, direct=False):
    try:
        kinds = ["direct"] if direct else [detect_format(data) for data in pages]
        if multi and not direct and not set(kinds) <= IMAGES:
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
    # All editable jobs need original compiler options and audit repairs.
    digest.update(b"s5a-editor-v1\0")
    if direct or kinds[0] == "pdf" or kinds[0] in IMAGES:
        digest.update(_OMR_CACHE_VERSION.encode("ascii") + b"\0")
    if direct:
        digest.update(b"direct-v1")
        for item in pages:
            digest.update(item.size.to_bytes(8, "big"))
            digest.update(bytes.fromhex(item.sha256))
    else:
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
    parser = MultiPartParser(request.headers, bounded(), max_files=max_pages, max_fields=max_pages + 8)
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
        if set(form) - {"file", "files[]", "upload_key", "filename", "manual_corners",
                        "compiler_options", "webhook_url", "page_range"}:
            reject()
        single, multi = form.getlist("file"), form.getlist("files[]")
        files = single or multi
        direct = form.getlist("upload_key")
        if direct:
            filename = form.get("filename", "")
            if (files or config.app_mode != "cloud" or len(direct) > config.max_pages_per_job
                    or not isinstance(filename, str) or len(filename) > 512
                    or not all(isinstance(item, str) for item in direct)):
                reject()
            try:
                pages = [await asyncio.to_thread(state.storage.inspect, item) for item in direct]
            except ValueError:
                reject()
            if sum(item.size for item in pages) > limit:
                reject("E102", 413)
        else:
            if (bool(single) == bool(multi) or len(single) > 1 or "filename" in form
                    or any(not isinstance(f, UploadFile) for f in files)):
                reject()
            if sum(f.size or 0 for f in files) > limit:
                reject("E102", 413)
            pages = [await f.read() for f in files]
            filename = files[0].filename or ""
        try:
            corners = json.loads(form.get("manual_corners", "null"))
            options = json.loads(form.get("compiler_options", "{}"))
        except (TypeError, ValueError, RecursionError):
            reject()
        indices = page_indices(form.get("page_range", ""), config.max_pages_per_job)
        webhook = form.get("webhook_url")
        if webhook and not isinstance(webhook, str):
            reject()
    kind, digest = await asyncio.to_thread(prepare, pages, bool(multi), corners, options, webhook, bool(direct))
    lookup = None
    if not options and corners is None:
        lookup = _upload_lookup(await asyncio.to_thread(upload_hash, pages, bool(direct)), indices)
    if indices:
        if len(pages) != 1 or kind not in {"pdf", "direct"}:
            reject()
        digest = hashlib.sha256((digest + "/pages/" + str(indices)).encode()).hexdigest()
        options = {**options, "_pdf_indices": indices}
    if webhook and not config.webhook_secret.get_secret_value():
        reject()
    try:
        filename = filename.replace("\\", "/").split("/")[-1]
        meta = {} if direct or config.app_mode == "cloud" else {
            "cache_version": _OMR_CACHE_VERSION, "source": kind, "page_range": form.get("page_range", "").strip()
        }
        job, created = await asyncio.to_thread(state.jobs.create_or_get, digest, key,
                                               original_filename=filename, upload_lookup=lookup, **meta)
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
    latest = state.jobs.latest if state.config.app_mode == "cloud" else state.events.latest
    event = await asyncio.to_thread(latest, job_id)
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


def revision_folder(job):
    return job.job_id if job.score_version == 1 else f"{job.job_id}/v{job.score_version}"


class DraftReplay(BaseModel):
    """Undo across a save boundary. IDs belong to this session's initial revision."""
    model_config = ConfigDict(strict=True, extra="forbid")
    base_version: int = Field(ge=1)
    edits: list[Edit] = Field(max_length=4096)


@router.patch("/{job_id}/score")
async def edit_score(request: Request, job_id: str,
                     changes: Annotated[list[Edit], Field(min_length=1, max_length=4096)] | DraftReplay):
    state = request.app.state
    return await asyncio.get_running_loop().run_in_executor(
        state.editor, _edit_score, state, job_id, changes, request.headers.get("If-Match"))


@router.post("/{job_id}/score/restore")
async def restore_original(request: Request, job_id: str):
    state = request.app.state
    return await asyncio.get_running_loop().run_in_executor(
        state.editor, _edit_score, state, job_id, None, request.headers.get("If-Match"))


def _edit_score(state, job_id, changes, match):
    job = state.jobs.get(job_id)
    if job is None:
        raise HTTPException(404)
    version = job.score_version
    if job.status not in SUCCESS or match not in (str(version), f'"{version}"'):
        reject("E404", 409)
    # v0 is the immutable import (public revision 1). Both stores publish
    # every edit under v2, v3, ... and never overwrite the import artifacts.
    folder = job_id if changes is None else revision_folder(job)
    if isinstance(changes, DraftReplay):
        if changes.base_version >= version:
            reject("E404", 409)
        folder = job_id if changes.base_version == 1 else f"{job_id}/v{changes.base_version}"
        changes = changes.edits or None
    if state.config.app_mode == "cloud":
        source = state.storage._path(f"{folder}/edit.json").parent
        state.storage._path(f"{folder}/clean.mxl")
    else:
        source = state.storage._path(folder)
    if not (source / "edit.json").is_file() or not (source / "clean.mxl").is_file():
        raise HTTPException(410, "Nhập lại bản nhạc để mở trình sửa.")
    try:
        with TemporaryDirectory(dir=source if state.config.app_mode == 'cloud' else state.storage._path(job_id)) as folder:
            staged = Path(folder)
            session_ids = []
            result = recompile(unpack_score(source / "clean.mxl"), source, staged,
                               version + 1, changes, session_ids=session_ids)
            # One response, including the exact playback data of this commit.
            payload = dict(score_version=version + 1, sync=result.sync_map.model_dump(mode="json"),
                           mei=result.bridge.mei.decode("utf8"),
                           timeline=result.timeline, session_ids=session_ids,
                           midi=base64.b64encode(result.midi).decode("ascii"))
            if not state.jobs.publish_score(job_id, version, staged):
                reject("E404", 409)
    except (ValueError, ArithmeticError, etree.DocumentInvalid) as exc:
        raise HTTPException(422, detail=problem("E401", stage="edit", detail=str(exc)).model_dump()) from exc
    return Response(json.dumps(payload, ensure_ascii=False), media_type="application/json",
                    headers={"ETag": f'"{version+1}"', "Cache-Control": "no-store"})


@router.get("/{job_id}/artifacts/{filename:path}")
async def artifact(request: Request, job_id: str, filename: str):
    state = request.app.state
    job = await lookup(state, job_id)
    if filename == "diagnostic.json" and job.status == JobStatus.FAILED:
        if state.config.app_mode == "cloud" and job.error:
            return Response(job.error.model_dump_json(), media_type="application/json",
                            headers={"Cache-Control": "no-store"})
        diagnostic = state.storage._path(f"{job_id}/diagnostic.json")
        if diagnostic.is_file():
            return FileResponse(diagnostic, filename=filename, headers={"Cache-Control": "no-store"})
    if (job.status not in SUCCESS or not safe_relative_path(filename)
            or not re.fullmatch(r"preview(?:-[1-9]\d*)?\.png|output(?:_strict)?\.mid|output\.mei|clean\.mxl|(?:sync_map|timeline)\.json|stems/[^/\\]+\.mid", filename)):
        raise HTTPException(404)
    try:
        folder = job_id if filename.startswith("preview") else revision_folder(job)
        path = await asyncio.to_thread(state.storage._path, f"{folder}/{filename}")
    except ValueError:
        raise HTTPException(404)
    if not path.is_file():
        raise HTTPException(404)
    return FileResponse(path, filename=path.name, headers={"Cache-Control": "private, no-store",
                                                         "X-Score-Version": str(job.score_version)})


@router.get("/{job_id}/export/{format}")
async def export_score(request: Request, job_id: str, format: str):
    state = request.app.state
    job = await lookup(state, job_id)
    if job.status not in SUCCESS or format not in available_formats(state.config):
        raise HTTPException(404, detail=problem("E303", stage="export").model_dump())
    artifact_name, suffix, mime = FORMATS[format]
    try:
        path = await asyncio.to_thread(state.storage._path, f"{revision_folder(job)}/{artifact_name}")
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
            cloud = state.config.app_mode == "cloud"
            try:
                batch = await asyncio.to_thread(state.events.read, job_id, cursor)
            except Exception:
                if not cloud:
                    raise
                batch = []
            if cloud and len(batch) < 100 and (not batch or job.status not in ACTIVE):
                latest = await asyncio.to_thread(state.jobs.latest, job_id)
                if latest and latest.seq_id > (batch[-1].seq_id if batch else cursor):
                    batch.append(latest)
            for item in batch:
                cursor = item.seq_id
                yield f"id: {cursor}\ndata: {item.model_dump_json()}\n\n"
                if item.status not in ACTIVE:
                    return
            if len(batch) == 100:
                if cloud:
                    await asyncio.sleep(state.events.poll_interval)
                # A completed multipage job may have several replay batches
                # of ETA ticks before its terminal event.
                continue
            if job.status not in ACTIVE:
                return
            if monotonic() >= ping:
                yield ": ping\n\n"
                ping = monotonic() + 20
            await asyncio.sleep(state.events.poll_interval if cloud else .12)

    return StreamingResponse(stream(cursor), media_type="text/event-stream",
        headers={"X-Accel-Buffering": "no", "Cache-Control": "no-cache, no-transform"})
