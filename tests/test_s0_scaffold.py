import asyncio
from concurrent.futures import ThreadPoolExecutor
from fractions import Fraction
import io
import multiprocessing
import os
import socket
import subprocess
import sys
import time
from uuid import UUID
import zipfile

from pydantic import ValidationError
import pytest

from backend.adapters.local import LocalDiskStorage, SQLiteEventBus, SQLiteJobStore
from backend.core.config import ROOT, Settings
from backend.core.proc_guard import JobCancelled, cancel_job, run_guarded, to_ascii_work_path
from backend.core.schemas import ErrorCode, JobStatus, ProgressEvent, SyncMapRoot
from backend.core.security import (
    SecurityError, compute_content_hash, detect_format, safe_parse_xml,
    sign_stream_token, sign_webhook_hmac, validate_webhook_url_ssrf,
    validate_zip, verify_stream_token,
)


def archive(*names, data=b"score", compressed=False):
    buffer = io.BytesIO()
    compression = zipfile.ZIP_DEFLATED if compressed else zipfile.ZIP_STORED
    with zipfile.ZipFile(buffer, "w", compression) as z:
        for name in names:
            z.writestr(name, data)
    return buffer.getvalue()


@pytest.mark.parametrize("name", [
    "../escape", "/root", r"C:\data", r"a\..\b", r"\\server\share", "C:rel",
    "a/.. /escape", "x:stream", "NUL.txt",
])
def test_zip_slip(name):
    with pytest.raises(SecurityError, match="E103_ARCHIVE_BOMB"):
        detect_format(archive(name))


@pytest.mark.parametrize("limit", ["ratio", "count", "size"])
def test_archive_bomb(limit):
    if limit == "ratio":
        raw = archive("a", data=b"A" * 200_000, compressed=True)
    elif limit == "count":
        raw = archive(*(str(i) for i in range(501)))
    else:
        raw = archive("a", "b", data=bytes(25 * 1024 * 1024 + 1))
    with pytest.raises(SecurityError) as exc:
        validate_zip(raw)
    assert exc.value.code == "E103"


def test_archive_boundary():
    assert len(validate_zip(archive(*(str(i) for i in range(500))))) == 500


@pytest.mark.parametrize("encoding", ["utf-8", "utf-16", "utf-32-be"])
def test_billion_laughs(encoding):
    entities = ['<!ENTITY lol0 "lol">']
    for i in range(1, 10):
        entities.append(f'<!ENTITY lol{i} "' + f"&lol{i-1};" * 10 + '">')
    raw = ("<!DOCTYPE lolz [" + "".join(entities) + "]><lolz>&lol9;</lolz>").encode(encoding)
    with pytest.raises(SecurityError, match="E104"):
        safe_parse_xml(raw)


@pytest.mark.parametrize("payload", [
    b'<!ENTITY x SYSTEM "file:///secret">', b'<!DOCTYPE x SYSTEM "http://bad"><x/>',
    b"<broken>", b"random",
])
def test_malformed_and_unsafe_xml(payload):
    with pytest.raises(SecurityError, match="E104"):
        safe_parse_xml(payload)


@pytest.mark.parametrize(("kind", "raw"), [
    ("musicxml", b"\xef\xbb\xbf<score-partwise/>"),
    ("musicxml", b"<score-timewise/>"),
    ("mei", b'<mei xmlns="http://www.music-encoding.org/ns/mei"/>'),
    ("mxl", archive("META-INF/container.xml", "score.musicxml")),
    ("mscz", archive("META-INF/container.xml", "piece.mscx")),
    ("gp", archive("Content/score.gpif")),
    ("gpx", b"BCFZ"), ("gpx", b"BCFS"),
    ("gp3", b"\x18FICHIER GUITAR PRO v3.00"),
    ("gp4", b"\x18FICHIER GUITAR PRO v4.06"),
    ("gp5", b"\x18FICHIER GUITAR PRO v5.10"),
    ("abc", b"X:1\nT:test\nK:C\n"), ("krn", b"!!!test\n**kern\t**text\n"),
    ("pdf", b"%PDF-1.7"), ("png", b"\x89PNG\r\n\x1a\n"),
    ("jpg", b"\xff\xd8\xff"), ("webp", b"RIFF1234WEBP"),
    ("heic", b"\x00\x00\x00\x18ftypheic"), ("heif", b"\x00\x00\x00\x18ftypmif1"),
    ("tiff", b"II*\0"), ("tiff", b"MM\0*"),
])
def test_magic_bytes(kind, raw):
    assert detect_format(raw) == kind


@pytest.mark.parametrize("raw", [
    b"fake.pdf", b"<svg/>", archive("file.exe"), archive("settings.xml"), b"RIFF1234WAVE",
])
def test_unknown_format(raw):
    with pytest.raises(SecurityError, match="E101"):
        detect_format(raw)


def test_schema():
    config = Settings(_env_file=ROOT / ".env.example")
    assert config.max_upload_mb == 25 and config.omr_timeout_cpu_sec == 180
    assert config.homr_python_path is None
    assert {e.value for e in ErrorCode} == {
        f"E{group}{i:02d}" for group, count in enumerate((6, 3, 3, 5, 3), 1)
        for i in range(1, count + 1)
    } | {"E311", "E312"}
    segment = dict(musicxml_note_id="n1", mei_xml_id="m1", measure_seq_idx=0,
                   onset_fraction="1/7", duration_fraction="2/7")
    note = dict(**segment, mei_syl_id="s1", channel_abs=17, part_idx=0, staff_num=2,
                per_staff_layer_rank=1, microtone_cents=25, tied_visual_segments=[segment],
                start_tick=240, end_tick=720, start_ms=71.43, end_ms=214.29)
    root = SyncMapRoot(score_version=1, mei_id_to_page={"m1": 1}, ppqn=1680, notes=[note])
    assert root.version == "2.1"
    assert SyncMapRoot.model_validate_json(root.model_dump_json()) == root
    assert root.notes[0].onset_fraction == Fraction(1, 7)
    for bad in (0.1, "1/0", "-2/3"):
        with pytest.raises(ValidationError):
            SyncMapRoot(score_version=1, mei_id_to_page={}, notes=[dict(note, onset_fraction=bad)])


def test_storage_ttl(tmp_path):
    storage = LocalDiskStorage(tmp_path)
    storage.put("a/old", b"old")
    storage.put("a/new", b"new")
    old = time.time() - 24 * 3600 - 1
    os.utime(tmp_path / "a/old", (old, old))
    assert storage.cleanup_expired() == 1
    assert storage.get("a/new") == b"new"
    assert not (tmp_path / "a/old").exists()
    with pytest.raises(ValueError):
        storage.put("../bad", b"")


def test_startup_recovery_and_ttl(tmp_path, monkeypatch):
    from backend import main

    monkeypatch.setattr(main, "settings", Settings(app_mode="local", data_dir=tmp_path))
    store = SQLiteJobStore(tmp_path / "jobs.db")
    job, _ = store.create_or_get(compute_content_hash(b"pending"))
    stale = tmp_path / "artifacts/old"
    stale.parent.mkdir()
    stale.write_bytes(b"stale")
    os.utime(stale, (1, 1))

    async def startup():
        async with main.lifespan(main.app):
            assert main.health() == {"status": "ok", "mode": "local"}
            assert not stale.exists()
            assert store.get(job.job_id).status == JobStatus.FAILED
            for adapter in (main.app.state.jobs, main.app.state.events):
                with adapter._connection(write=True) as db:
                    assert db.in_transaction
                    assert db.execute("PRAGMA journal_mode").fetchone() == ("wal",)
                    assert db.execute("PRAGMA synchronous").fetchone() == (1,)
                    assert db.execute("PRAGMA busy_timeout").fetchone() == (10000,)

    asyncio.run(startup())


def test_dedup_recovery(tmp_path):
    path = tmp_path / "db"
    store = SQLiteJobStore(path)
    digest = compute_content_hash(b"abc")
    assert digest == "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
    with ThreadPoolExecutor(max_workers=5) as pool:
        results = list(pool.map(store.create_or_get, [digest] * 10))
    assert sum(created for _, created in results) == 1
    assert len({job.job_id for job, _ in results}) == 1
    running = results[0][0]
    store.set_status(running.job_id, JobStatus.RUNNING)
    queued, _ = store.create_or_get(compute_content_hash(b"queued"))
    done, _ = store.create_or_get(compute_content_hash(b"done"))
    store.set_status(done.job_id, JobStatus.COMPLETED)
    store = SQLiteJobStore(path)
    assert store.recover_stale_jobs() == 2
    assert store.recover_stale_jobs() == 0
    for job in (running, queued):
        assert store.get(job.job_id).status == JobStatus.FAILED
    assert store.create_or_get(done.content_hash) == (store.get(done.job_id), False)
    retry, created = store.create_or_get(digest)
    assert created and retry.job_id != running.job_id
    store.set_status(retry.job_id, JobStatus.CANCELLED)
    assert store.create_or_get(digest)[1]
    with pytest.raises(ValueError):
        store.set_status(retry.job_id, JobStatus.COMPLETED)


def _child_publish(bus):
    for job_id, progress in (("a", 25), ("b", 30), ("a", 75)):
        bus.publish(ProgressEvent(job_id=job_id, status=JobStatus.RUNNING,
                                  progress=progress, message="e\u0301"))


def test_spawn_event_replay(tmp_path):
    bus = SQLiteEventBus(tmp_path / "db")
    first = bus.publish(ProgressEvent(job_id="a", status=JobStatus.QUEUED, progress=0))
    child = multiprocessing.get_context("spawn").Process(target=_child_publish, args=(bus,))
    child.start()
    child.join(30)
    if child.is_alive():
        child.kill()
        child.join()
        pytest.fail("spawn worker timed out")
    assert child.exitcode == 0
    batch = bus.read("a", after_id=first)
    assert [e.progress for e in batch] == [25, 75]
    assert batch[0].message == "é"
    assert first < batch[0].seq_id < bus.read("b")[0].seq_id < batch[1].seq_id
    assert bus.read("a", after_id=batch[0].seq_id) == batch[1:]
    assert bus.read("a", after_id=batch[-1].seq_id) == []


@pytest.mark.parametrize("timeout", [True, False], ids=["timeout", "launcher-exits"])
def test_guard_kills_descendants(tmp_path, timeout):
    # Each process owns a TCP listener. Both ports must be released by the guard.
    child = """
import socket, time, pathlib
s = socket.socket()
s.bind(('127.0.0.1', 0))
s.listen()
pathlib.Path('child').write_text(str(s.getsockname()[1]))
time.sleep(30)
"""
    parent = child.replace("time.sleep(30)", "").replace("'child'", "'parent'") + """
import subprocess, sys
proc = subprocess.Popen([sys.executable, '-c', sys.argv[1]])
if sys.argv[2] == 'wait':
    proc.wait()
else:
    while not pathlib.Path('child').exists():
        time.sleep(.02)
"""
    args = [sys.executable, "-c", parent, child, "wait" if timeout else "exit"]
    if timeout:
        with pytest.raises(subprocess.TimeoutExpired):
            run_guarded(args, job_id="slow", timeout_sec=3, cwd=tmp_path)
    else:
        run_guarded(args, job_id="slow", timeout_sec=5, cwd=tmp_path).check_returncode()
    for name in ("parent", "child"):
        port = int((tmp_path / name).read_text())
        with socket.socket() as probe:
            # Termination delivery to descendants can be asynchronous.
            deadline = time.monotonic() + 1
            while True:
                try:
                    probe.bind(("127.0.0.1", port))
                    break
                except OSError:
                    if time.monotonic() > deadline:
                        raise
                    time.sleep(.01)
    assert not cancel_job("slow")


def test_cancel_and_ascii():
    work = to_ascii_work_path()
    try:
        assert str(work).isascii() and UUID(work.name).version == 4
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(run_guarded, [sys.executable, "-c", "import time;time.sleep(30)"],
                                 job_id="cancel", cwd=work, timeout_sec=10)
            for _ in range(100):
                if cancel_job("cancel"):
                    break
                time.sleep(0.02)
            with pytest.raises(JobCancelled):
                future.result(timeout=5)
        result = run_guarded([sys.executable, "-c", "print(7)"], job_id="cancel", timeout_sec=5)
        assert result.stdout.strip() == b"7" and result.returncode == 0
    finally:
        work.rmdir()


@pytest.mark.parametrize("ip", [
    "10.0.0.1", "127.0.0.1", "192.168.1.5", "172.31.0.1", "169.254.169.254",
    "100.100.100.200", "168.63.129.16", "0.0.0.0", "::1", "::", "fe80::1",
    "fd00:ec2::254", "::ffff:127.0.0.1", "224.0.0.1",
])
def test_ssrf_blocks_mixed_dns(monkeypatch, ip):
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **kw: [
        (0, 0, 0, "", ("8.8.8.8", 443)), (0, 0, 0, "", (ip, 443)),
    ])
    with pytest.raises(SecurityError, match="E503_WEBHOOK_SSRF_BLOCKED"):
        validate_webhook_url_ssrf("https://webhook.example/event")


@pytest.mark.parametrize("url", [
    "file:///etc/hosts", "http://127.0.0.1", "http://[::1]/", "http://169.254.169.254/",
    "http://name@8.8.8.8/", "https://example.com:99999", "http://[::1", "http://a\\@b",
])
def test_invalid_webhook_url(url):
    with pytest.raises(SecurityError, match="E503"):
        validate_webhook_url_ssrf(url)


def test_dns_failure_and_success(monkeypatch):
    def fail(*a, **kw):
        raise socket.gaierror
    monkeypatch.setattr(socket, "getaddrinfo", fail)
    with pytest.raises(SecurityError, match="E503"):
        validate_webhook_url_ssrf("https://unknown.invalid")
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **kw: [(0, 0, 0, "", ("8.8.8.8", 443))])
    assert validate_webhook_url_ssrf("https://webhook.example") == ("8.8.8.8",)


def test_signatures():
    assert sign_webhook_hmac(b"Hi There", b"\x0b" * 20) == (
        "b0344c61d8db38535ca8afceaf0bf12b881dc200c9833da726e9376c2e32cff7"
    )
    token = sign_stream_token("a", "secret", now=100)
    assert verify_stream_token(token, "a", "secret", now=999)
    assert not verify_stream_token(token, "a", "secret", now=1000)
    assert not verify_stream_token(token, "b", "secret", now=101)
    assert not verify_stream_token(token, "a", "another", now=101)
    for invalid in ("", "1", "bad.mac", token + "0", "1001." + token.split(".")[1]):
        assert not verify_stream_token(invalid, "a", "secret", now=101)
    with pytest.raises(ValueError):
        sign_stream_token("a", "")
