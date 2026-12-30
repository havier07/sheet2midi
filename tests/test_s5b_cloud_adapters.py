"""Run offline with requirements-core, requirements-omr and requirements-cloud-test."""
import hashlib
import inspect
import json
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from datetime import UTC, datetime, timedelta
from io import BytesIO
from itertools import chain, repeat
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, Mock
from urllib.parse import parse_qs, urlsplit

import asyncpg
import fakeredis
import httpx
import pytest
from fastapi.testclient import TestClient

from backend.adapters.cloud import (
    BudgetGuard,
    ModalGPUOMREngine,
    NeonJobStore,
    R2Storage,
    RedisREST,
    UpstashEventBus,
    runtime,
)
from backend.adapters.local import LocalDiskStorage, SQLiteEventBus, SQLiteJobStore
from backend.api import main
from backend.core import ports
from backend.core.config import Settings
from backend.core.schemas import JobStatus, ProgressEvent
from backend.pipeline.omr import OMRError

SCORE = (Path(__file__).parent / "golden/g06.musicxml").read_bytes()
SHA = hashlib.sha256(SCORE).hexdigest()
AUTH = {"X-API-Key": "test"}
PRESIGN = "/api/v1/uploads/presign"


@pytest.fixture
def config(tmp_path):
    return Settings(_env_file=None, app_mode="cloud", data_dir=tmp_path, api_key="test",
                    neon_database_url="postgresql://example.invalid/jobs",
                    r2_endpoint_url="https://example.invalid", r2_bucket="music",
                    r2_access_key_id="id", r2_secret_access_key="secret",
                    upstash_redis_rest_url="https://redis.invalid",
                    upstash_redis_rest_token="token")


@pytest.fixture
def redis(config):
    fake = fakeredis.FakeRedis(decode_responses=True)

    def request(req):
        assert req.headers["authorization"] == "Bearer token"
        assert req.method == "POST"
        args = json.loads(req.content)
        result = fake.execute_command(*args)
        if args[0] in ("XRANGE", "XREVRANGE"):
            result = [[key, ["event", fields["event"]]] for key, fields in result]
        return httpx.Response(200, json={"result": result})

    with closing(RedisREST(config, transport=httpx.MockTransport(request))) as client:
        yield client


@pytest.mark.parametrize(("port", "adapter"), [
    (ports.StoragePort, R2Storage), (ports.JobStorePort, NeonJobStore),
    (ports.EventBusPort, UpstashEventBus), (ports.OMREnginePort, ModalGPUOMREngine),
])
def test_sync_port_signatures(port, adapter):
    for name, method in vars(port).items():
        if name.startswith("_") or not inspect.isfunction(method):
            continue
        implementation = getattr(adapter, name)
        assert not inspect.iscoroutinefunction(implementation)
        expected = inspect.signature(method)
        actual = inspect.signature(implementation)
        assert actual.return_annotation == expected.return_annotation
        for param in expected.parameters.values():
            assert actual.parameters[param.name] == param
        assert all(p.default is not p.empty for n, p in actual.parameters.items()
                   if n not in expected.parameters)


def test_r2_roundtrip_ttl_and_paths(config):
    s3 = Mock()
    store = R2Storage(config, s3)
    store.put("a/output.mid", b"MThd")
    s3.put_object.assert_called_once_with(Bucket="music", Key="sheet2midi/a/output.mid", Body=b"MThd")
    s3.get_object.return_value = {"Body": BytesIO(b"MThd")}
    assert store.get("a/output.mid") == b"MThd"
    assert s3.get_object.return_value["Body"].closed
    store.delete("a/output.mid")
    with pytest.raises(ValueError):
        store.get("../x")
    now = datetime.now(UTC)
    s3.get_paginator.return_value.paginate.return_value = [
        {"Contents": [{"Key": "sheet2midi/old", "LastModified": now - timedelta(days=2)}]},
        {"Contents": [{"Key": "sheet2midi/new", "LastModified": now}]}]
    assert store.cleanup_expired() == 1
    s3.delete_object.assert_called_with(Bucket="music", Key="sheet2midi/old")


def test_upstash_stream_replay_and_limits(redis):
    bus = UpstashEventBus(redis)
    event = ProgressEvent(job_id="a", status="running", progress=20, message="Đọc")
    assert bus.latest("a") is None
    assert [bus.publish(event) for _ in range(3)] == [1, 2, 3]
    assert bus.read("a", 1, 1)[0].seq_id == 2
    assert bus.latest("a").message == "Đọc"
    assert bus.latest("a").seq_id == 3
    assert bus.read("b") == bus.read("a", 3) == []
    assert bus.poll_interval >= 1.5
    assert redis.command("TTL", "s2m:events:a") > 0
    with pytest.raises(ValueError):
        bus.read("a", -1)


def test_neon_reconnect_dedup_and_transition(config, monkeypatch):
    db, pool = MagicMock(), MagicMock()
    pool.acquire.return_value.__aenter__ = AsyncMock(
        side_effect=chain([asyncpg.ConnectionDoesNotExistError("idle")], repeat(db)))
    db.transaction.return_value = MagicMock()
    pool.close = AsyncMock()
    pool.expire_connections = AsyncMock()
    db.execute = AsyncMock()
    db.fetchval = AsyncMock(return_value=None)
    db.fetch = AsyncMock(return_value=[])
    monkeypatch.setattr(asyncpg, "create_pool", AsyncMock(return_value=pool))
    events = Mock()
    with closing(NeonJobStore(config, events, Mock())) as jobs:
        pool.expire_connections.assert_awaited_once()
        job, created = jobs.create_or_get(SHA)
        assert created
        db.fetchval.return_value = job.model_dump_json()
        assert jobs.get(job.job_id) == job
        assert jobs.create_or_get(SHA) == (job, False)
        db.fetchrow = AsyncMock(return_value={"payload": job.model_dump_json(), "seq": 0})
        updated = jobs.set_status(job.job_id, JobStatus.COMPLETED)
        assert updated.status == "completed"
        assert events.publish.call_args.args[0].seq_id == 1
        db.fetchrow.return_value = {"payload": updated.model_dump_json(), "seq": 1}
        with pytest.raises(ValueError):
            jobs.set_status(job.job_id, JobStatus.RUNNING)
        assert jobs.recover_stale_jobs() == 0
    pool.close.assert_awaited_once()


def test_atomic_budget_across_workers_and_months(config, redis):
    config.gpu_monthly_budget_sec = 100
    guard = BudgetGuard(config, redis)
    with ThreadPoolExecutor(6) as pool:
        assert sum(pool.map(lambda _: guard.charge("2026-12", 10), range(20))) == 8
    assert guard.charge("2027-01", 10)
    assert redis.command("GET", "s2m:gpu:{2026-12}:seconds") == "80"


@pytest.mark.parametrize("gpu", ["T4", "L4"])
def test_dollar_cutoff_before_spawn(config, redis, gpu):
    config.modal_gpu = gpu
    fn = Mock()
    engine = ModalGPUOMREngine(config, redis, function=fn)
    key = "s2m:gpu:{" + datetime.now(UTC).strftime("%Y-%m") + "}:micro_usd"
    redis.command("SET", key, 27_000_000 - 30 * engine.guard.rate)
    with pytest.raises(OMRError, match="E501"):
        engine.recognize("j", b"png", timeout_sec=180)
    fn.spawn.assert_not_called()


def test_gpu_success_and_timeout(config, redis, monkeypatch):
    fn = Mock()
    call = fn.spawn.return_value
    call.get.return_value = SCORE
    engine = ModalGPUOMREngine(config, redis, function=fn)
    monkeypatch.setattr("backend.adapters.cloud.gpu.monotonic", Mock(side_effect=[0, 4.9, 10]))
    assert engine.recognize("j", b"png", timeout_sec=180) == SCORE
    fn.spawn.assert_called_once_with(b"png")
    call.get.assert_called_once_with(timeout=30)
    key = "s2m:gpu:{" + datetime.now(UTC).strftime("%Y-%m") + "}:seconds"
    assert redis.command("GET", key) == "5"
    call.get.side_effect = TimeoutError
    with pytest.raises(OMRError, match="E311"):
        engine.recognize("j", b"png", timeout_sec=12)
    call.cancel.assert_called_once()
    assert not engine.cancel("j")
    assert redis.command("GET", key) == "17"


def test_redis_outage_uses_audiveris(config, monkeypatch):
    from backend.pipeline.omr.router import OMRRouter
    fn, redis, cpu = Mock(), Mock(), Mock()
    redis.command.side_effect = httpx.ConnectError("offline")
    cpu.recognize.return_value = SCORE
    router = OMRRouter(config, homr=ModalGPUOMREngine(config, redis, function=fn), audiveris=cpu)
    monkeypatch.setattr(router, "_png", lambda *args: b"png")
    messages = []
    assert router._recognize("j", SimpleNamespace(staves=[]), "homr", 180, messages.append) == SCORE
    assert "E501" in messages[0]
    cpu.recognize.assert_called_once_with("j", b"png", timeout_sec=180)
    fn.spawn.assert_not_called()


def test_local_cloud_local_and_presign(config, monkeypatch, redis):
    storage = R2Storage(config)
    db = Mock(spec=NeonJobStore)
    bus = UpstashEventBus(redis)

    @contextmanager
    def services(settings):
        runtime.validate(settings)
        yield db, bus, storage

    monkeypatch.setattr(runtime, "services", services)
    params = {"content_length": len(SCORE), "sha256": SHA}
    for mode in ["local", "cloud", "local"]:
        monkeypatch.setenv("APP_MODE", mode)
        current = Settings(_env_file=None, **config.model_dump(exclude={"app_mode"}))
        monkeypatch.setattr(main, "settings", current)
        with TestClient(main.app) as client:
            assert client.get("/api/health").json()["mode"] == mode
            state = main.app.state
            if mode == "local":
                assert isinstance(state.storage, LocalDiskStorage)
                assert isinstance(state.jobs, SQLiteJobStore)
                assert isinstance(state.events, SQLiteEventBus)
                assert client.post(PRESIGN, json=params, headers=AUTH).status_code == 404
                continue
            assert (state.jobs, state.events, state.storage) == (db, bus, storage)
            assert client.post(PRESIGN, json=params).status_code == 401
            for invalid in ({"sha256": "bad"}, {"content_length": -1}, {"key": "../key"}):
                res = client.post(PRESIGN, json=params | invalid, headers=AUTH)
                assert res.status_code == 422 and res.json()["detail"]["code"] == "E106"
            assert client.post(PRESIGN, json=params | {"content_length": 10**9}, headers=AUTH).status_code == 413
            ticket = client.post(PRESIGN, json=params, headers=AUTH).json()
            query = parse_qs(urlsplit(ticket["url"]).query)
            assert query["X-Amz-Expires"] == ["900"]
            assert query["X-Amz-SignedHeaders"] == ["content-length;host;x-amz-meta-sha256"]
            assert ticket["headers"]["x-amz-meta-sha256"] == SHA
            assert ticket["upload_key"].startswith("incoming/")
            assert client.post("/api/v1/jobs", files={"upload_key": (None, "../secret")},
                               headers=AUTH).status_code == 400


def test_cloud_requires_credentials(tmp_path):
    with pytest.raises(RuntimeError, match="NEON_DATABASE_URL"):
        runtime.validate(Settings(_env_file=None, app_mode="cloud", data_dir=tmp_path))


@pytest.mark.parametrize("tampered", [None, b"short", b"x" * len(SCORE)])
def test_direct_worker_verifies_before_compiling(config, monkeypatch, tampered):
    storage = R2Storage(config, Mock())
    storage.client.head_object.return_value = {"Metadata": {"sha256": SHA}, "ContentLength": len(SCORE)}
    storage.client.get_object.return_value = {"Body": BytesIO(tampered or SCORE)}
    jobs = Mock()
    jobs.get.return_value.status = JobStatus.QUEUED
    events = Mock()

    @contextmanager
    def services(*args, **kwargs):
        yield jobs, events, storage

    monkeypatch.setattr(runtime, "services", services)
    upload = storage.inspect("incoming/" + "a"*32)
    runtime.run_cloud_job(config, "test", [upload], "direct", None, {})
    event = jobs.advance.call_args.args[0]
    if tampered:
        assert event.status == "failed" and event.error.code == "E106"
        storage.client.put_object.assert_not_called()
    else:
        assert event.status.startswith("completed")
        keys = {call.kwargs["Key"] for call in storage.client.put_object.call_args_list}
        assert {"sheet2midi/test/output.mid", "sheet2midi/test/edit.json"} <= keys


def test_legato_l4_abc_conversion(config, redis):
    config.modal_gpu = "L4"
    fn = Mock()
    fn.spawn.return_value.get.return_value = "X:1\nM:4/4\nL:1/4\nK:C\nC D E F|\n"
    result = ModalGPUOMREngine(config, redis, function=fn).recognize("j", b"png", timeout_sec=30)
    assert b"<score-partwise" in result and result.count(b"<pitch>") == 4


def test_cancel_inflight_modal(config, redis):
    from threading import Event

    from backend.core.proc_guard import JobCancelled

    started, released = Event(), Event()
    fn = Mock()
    call = fn.spawn.return_value

    def wait(timeout):
        started.set()
        assert released.wait(timeout)
        return SCORE

    call.get.side_effect = wait
    call.cancel.side_effect = released.set
    engine = ModalGPUOMREngine(config, redis, function=fn)
    with ThreadPoolExecutor(1) as pool:
        result = pool.submit(engine.recognize, "j", b"png", timeout_sec=5)
        assert started.wait(3)
        assert engine.cancel("j")
        with pytest.raises(JobCancelled):
            result.result()
    call.cancel.assert_called_once()
    assert not engine.cancel("j")
