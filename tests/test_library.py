import hashlib
import sqlite3

import pytest
from fastapi.testclient import TestClient

from backend.api import main
from backend.core.config import Settings
from backend.core.schemas import JobStatus, ProgressEvent

API = "/api/jobs"


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "settings", Settings(data_dir=tmp_path, api_key="test"))
    with TestClient(main.app, headers={"X-API-Key": "test"}) as http:
        yield http


def seed(name, version="opt5.1", status=JobStatus.COMPLETED):
    state = main.app.state
    sha = hashlib.sha256(name.encode()).hexdigest()
    job, _ = state.jobs.create_or_get(sha, name, original_filename=name,
                                      upload_lookup=version+":"+sha+"[0, 1]")
    jid = job.job_id
    if status != JobStatus.QUEUED:
        state.jobs.advance(ProgressEvent(job_id=jid, status=status, progress=100, message=name))
    state.storage.put(jid+"/preview.png", b"abc")
    state.storage.put(jid+"/preview-2.png", b"def")
    state.storage.put(jid+"/stems/one.mid", b"gh")
    return jid, state.storage.root/jid, API+"/cache-check?content_hash="+sha+"&page_range=1-2"


def test_metadata_and_delete(client):
    jid, folder, check = seed("Noir.pdf")
    path = API+"/"+jid
    assert client.get(check).json()["cache_hit"]
    assert client.patch(path+"/meta", json={"title": "  "}).status_code == 422
    assert client.patch(path+"/meta", json={"title": "  Thu  Đông "}).json()["title"] == "Thu Đông"
    data = client.get(API+"/cache").json()
    item, = data["items"]
    assert item["title"] == "Thu Đông" and item["filename"] == "Noir.pdf"
    assert item["disk_bytes"] == data["total_bytes"] == 8
    assert item["source_type"] == "OMR" and item["page_count"] == 2
    assert item["page_range"] == "1, 2" and not item["is_stale"]
    assert item["version"] == 1 and item["updated_at"] >= item["created_at"]
    assert client.delete(path).json() == dict(deleted=1, freed_bytes=8, job_ids=[jid])
    assert not folder.exists() and not client.get(check).json()["cache_hit"]
    assert client.delete(path).status_code == 404
    with sqlite3.connect(main.app.state.jobs.path) as db:
        for table in ("jobs", "job_events", "library_meta", "job_cache", "request_keys", "upload_cache"):
            assert db.execute("SELECT count(*) FROM "+table).fetchone() == (0,)


def test_scopes_and_active_guard(client):
    active = [seed(s.value, status=s) for s in (JobStatus.RUNNING, JobStatus.QUEUED)]
    old, a, _ = seed("old.mid", "opt2")
    new, b, _ = seed("new.mxl")
    staged = b/"stage"
    staged.mkdir()
    (staged/"clean.mxl").write_bytes(b"123")
    assert main.app.state.jobs.publish_score(new, 1, staged)
    assert client.delete(API+"/cache").status_code == 422
    assert client.delete(API+"/cache?scope=stale").json()["job_ids"] == [old]
    assert not a.exists() and b.exists()
    item, = client.get(API+"/cache").json()["items"]
    assert item["version"] == 2 and item["source_type"] == "MusicXML"
    assert client.delete(API+"/cache?scope=all").json()["freed_bytes"] == 11
    assert not b.exists() and not client.get(API+"/cache").json()["items"]
    for jid, folder, _ in active:
        assert client.delete(API+"/"+jid).status_code == 409
        assert folder.exists() and main.app.state.jobs.get(jid)


def test_recovery_and_invalid_path(client):
    jid, folder, _ = seed("score.mid")
    dest = folder.with_name(".deleting-"+jid)
    folder.rename(dest)
    state = main.app.state
    state.jobs.recover_deletions(state.storage.root)
    assert folder.is_dir()
    with sqlite3.connect(state.jobs.path) as db:
        db.execute("UPDATE jobs SET job_id='..',payload=replace(payload,?, '..') WHERE job_id=?", (jid, jid))
    assert client.delete(API+"/cache?scope=all").status_code == 409
    assert folder.exists()


def test_interrupted_cleanup_and_symbolic_pages(client, monkeypatch):
    from backend.adapters.local import library
    jid, folder, check = seed("Study.musicxml")
    for path in folder.glob("preview*.png"):
        path.unlink()
    (folder/"sync_map.json").write_text('{"mei_id_to_page":{"foo":2, "bar":3}}')
    item, = client.get(API+"/cache").json()["items"]
    assert item["page_count"] == 3
    with monkeypatch.context() as patch:
        def locked(path):
            raise PermissionError("locked")
        patch.setattr(library.shutil, "rmtree", locked)
        assert client.delete(API+"/"+jid).status_code == 503
    assert not client.get(check).json()["cache_hit"]
    assert not folder.exists()
    main.app.state.jobs.recover_deletions(folder.parent)
    assert not list(folder.parent.iterdir())


def test_batch_rollback_on_conflict(client):
    _, first, check = seed("first.mid")
    jid, second, _ = seed("second.mid")
    second.with_name(".deleting-"+jid).mkdir()
    assert client.delete(API+"/cache?scope=all").status_code == 409
    assert first.exists() and second.exists()
    assert client.get(check).json()["cache_hit"]
    assert len(client.get(API+"/cache").json()["items"]) == 2
