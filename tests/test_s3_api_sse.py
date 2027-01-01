import hashlib
import hmac
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.api import main
from backend.adapters.local import worker
from backend.core.config import Settings
from backend.core.errors import MESSAGES
from backend.core.schemas import ErrorCode
from backend.pipeline.compiler import _mxl

BASE = "/api/v1/jobs"
KEY = {"X-API-Key": "test"}
MXL = _mxl((Path(__file__).parent / "golden/g06.musicxml").read_bytes())
UPLOAD = {"file": ("Bản nhạc Dây và bộ gõ.mxl", MXL)}


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "settings", Settings(data_dir=tmp_path, api_key="test",
                        webhook_secret="secret", max_pages_per_job=2, max_upload_mb=1))
    with TestClient(main.app) as client:
        yield client


def read(response):
    assert response.status_code == 200
    assert response.headers["x-accel-buffering"] == "no"
    assert response.headers["cache-control"] == "no-cache, no-transform"
    assert response.headers["content-type"].startswith("text/event-stream")
    assert "content-encoding" not in response.headers
    return [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]


def test_upload_replay_and_cache(client):
    assert client.post(BASE, files=UPLOAD).status_code == 401
    health = client.get("/api/health").json()
    assert health["limits"]["max_pages"] == health["limits"]["max_images"] == 2
    assert health["limits"]["max_upload_bytes"] == 1024**2
    assert health["eta"]["pdf"] > health["eta"]["symbolic"] > 0
    probe = "/api/jobs/cache-check?content_hash=" + hashlib.sha256(MXL).hexdigest()
    assert client.get(probe).status_code == 401
    assert client.get(probe + "!", headers=KEY).status_code == 400
    assert client.get(probe, headers=KEY).json() == {"cache_hit": False}
    headers = {**KEY, "Idempotency-Key": "example"}
    result = client.post(BASE, files=UPLOAD, headers=headers)
    assert result.status_code == 202, result.text
    info = result.json()
    assert not info["cache_hit"]
    url, stream = info["status_url"], info["sse_url"]
    assert client.get(url + "/events").status_code == 401
    assert client.get(stream.replace(info["job_id"], "another")).status_code == 401
    events = read(client.get(stream))
    assert [e["stage"] for e in events] == [
        "INGESTION", "PREPROCESSING", "OMR_RECOGNITION", "TEXT_AND_MERGE",
        "SANITIZATION", "COMPILATION", "COMPLETED"], events
    assert [e["progress"] for e in events] == [0, 15, 35, 55, 70, 85, 100]
    assert client.get(probe, headers=KEY).json() == {"cache_hit": True}
    assert not client.get(probe + "&page_range=1", headers=KEY).json()["cache_hit"]
    for header in (headers, KEY):
        cached = client.post(BASE, files=UPLOAD, headers=header).json()
        assert cached["cache_hit"] and cached["job_id"] == info["job_id"]
    assert client.post(BASE, files=UPLOAD, headers=headers,
        data={"compiler_options": '{"default_bpm":90}'}).status_code == 409
    cursor = events[2]["seq_id"]
    assert read(client.get(stream, headers={"Last-Event-ID": str(cursor)})) == events[3:]
    assert read(client.get(url + "/events?after_id=" + str(cursor), headers=KEY)) == events[3:]
    status = client.get(url, headers=KEY)
    assert client.get(url, headers={**KEY, "If-None-Match": status.headers["etag"]}).status_code == 304
    for name in ("output.mid", "output_strict.mid", "output.mei", "clean.mxl", "sync_map.json", "timeline.json", "stems/track_001.mid"):
        assert client.get(url + "/artifacts/" + name, headers=KEY).status_code == 200
    for name in ("%2e%2e%5cjobs.db", "%2e%2e%2foutput.mid", "stems/%2e%2e/output.mid"):
        assert client.get(url + "/artifacts/" + name, headers=KEY).status_code == 404
    assert client.delete(url, headers=KEY).json()["status"] == "completed"


def test_cancel(client):
    info = client.post(BASE, files=UPLOAD, headers=KEY).json()
    assert client.delete(info["status_url"], headers=KEY).json()["status"] == "cancelled"
    assert read(client.get(info["sse_url"]))[-1]["stage"] == "CANCELLED"
    assert not client.post(BASE, files=UPLOAD, headers=KEY).json()["cache_hit"]


@pytest.mark.parametrize("host", ["169.254.169.254", "127.0.0.1"])
def test_ssrf(client, host):
    res = client.post(BASE, files=UPLOAD, headers=KEY, data={"webhook_url": "http://" + host})
    assert res.status_code == 400 and res.json()["detail"]["code"] == "E503"


def test_webhook(client, monkeypatch):
    from threading import Event
    sent = Event()
    calls = []

    class Connection:
        def __init__(self, *args, **kwargs):
            pass

        def request(self, method, path, body, headers):
            calls.append((method, path, body, headers))

        def getresponse(self):
            self.status = 500 if len(calls) < 4 else 204
            return self

        def close(self):
            if len(calls) == 4:
                sent.set()

    monkeypatch.setattr(worker, "HTTPSConnection", Connection)
    monkeypatch.setattr(worker, "time", type("Timer", (), {"sleep": lambda _: None}))
    res = client.post(BASE, headers=KEY, files=UPLOAD, data={"webhook_url": "https://8.8.8.8/hook"})
    assert res.status_code == 202 and sent.wait(20)
    assert len(calls) == 4
    for method, path, body, headers in calls:
        assert (method, path) == ("POST", "/hook")
        assert json.loads(body)["job_id"] == res.json()["job_id"]
        assert headers["X-Sheet2Midi-Signature"] == hmac.digest(b"secret", body, "sha256").hex()


def test_limits_and_s4(client):
    assert set(MESSAGES) == set(ErrorCode)
    page = ("files[]", ("ảnh.jpg", b"\xff\xd8\xff"))
    for files, code in [([page]*3, "E105"), ({"file": ("x", bytes(1048577))}, "E102"),
                        ([page, ("file", UPLOAD["file"])], "E106")]:
        assert client.post(BASE, files=files, headers=KEY).json()["detail"]["code"] == code
    info = client.post(BASE, files=[page]*2, headers=KEY).json()
    assert read(client.get(info["sse_url"]))[-1]["error"]["code"] == "E303"


def test_rate_limit(client):
    from backend.core.rate_limit import TokenBucket
    main.app.state.limit = TokenBucket(1, 1)
    assert client.get(BASE + "/unknown", headers=KEY).status_code == 404
    res = client.get(BASE + "/unknown", headers=KEY)
    assert res.status_code == 429 and res.json()["detail"]["code"] == "E502"


def test_recovery_and_expiry(client):
    from backend.core.schemas import JobStatus
    state = main.app.state
    stale, _ = state.jobs.create_or_get("a" * 64)
    state.jobs.set_status(stale.job_id, JobStatus.RUNNING)
    state.jobs.recover_stale_jobs()
    assert state.jobs.get(stale.job_id).status == JobStatus.FAILED
    assert state.events.read(stale.job_id)[-1].stage == "FAILED"
    done, _ = state.jobs.create_or_get("b" * 64)
    state.jobs.set_status(done.job_id, JobStatus.COMPLETED)
    state.jobs.invalidate_missing(state.storage.root)
    assert state.jobs.create_or_get(done.content_hash)[1]


def test_page_range_multipart_and_dedup(client, monkeypatch):
    submitted = []
    monkeypatch.setattr(main.app.state.pool, "submit", lambda *args: submitted.append(args))
    files = {"file": ("sheet.pdf", b"%PDF-1.7")}
    for value, status in [("1-3", 413), ("0", 400), ("2-1", 400), ("1,1", 400)]:
        response = client.post(BASE, files=files, headers=KEY, data={"page_range": value})
        assert response.status_code == status
    assert client.post(BASE, files=UPLOAD, headers=KEY, data={"page_range": "1"}).status_code == 400
    for value in ("1,3", "1, 3", "1-2", ""):
        response = client.post(BASE, files=files, headers=KEY, data={"page_range": value})
        assert response.status_code == 202
        assert response.json()["cache_hit"] == (value == "1, 3")
    assert [args[-1].get("_pdf_indices") for args in submitted] == [[0, 2], [0, 1], None]
