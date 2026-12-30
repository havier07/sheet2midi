"""Offline S4C regression checks. No external binaries or network needed."""
import asyncio
import json
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from fractions import Fraction
from io import BytesIO
from pathlib import Path
from threading import Event
from types import SimpleNamespace
from urllib.parse import quote
from zipfile import ZipFile

import numpy as np
import pytest
from fastapi.testclient import TestClient
from lxml import etree
from PIL import Image, ImageDraw, ImageFont

from backend.adapters.local import SQLiteEventBus, SQLiteJobStore, worker, worker_tasks
from backend.api import main
from backend.core import proc_guard
from backend.core.config import ROOT, Settings
from backend.core.eta_estimator import EtaEstimator, PageProfile, cpu_factor
from backend.core.schemas import JobStatus, ProgressEvent
from backend.pipeline import _mei_bridge as bridge
from backend.pipeline.compiler import DeterministicMidiCompiler
from backend.pipeline.omr._notation import read_header
from backend.pipeline.omr.router import OMRRouter
from backend.pipeline.omr.stitcher import _verify_notation
from backend.pipeline.preprocess import (
    Staff,
    normalize_image,
    preprocess_image,
    remove_highlights,
)
from backend.pipeline.sanitizer import get_musicxml40_schema

BASE = "/api/v1/jobs"
SAMPLE = ROOT / "tests/golden/g06.musicxml"


def test_highlight_pixel_invariants():
    rgb = normalize_image(ROOT / "tmp_samples/PDFhavePinkHighlight.png")
    gray = remove_highlights(rgb)
    for color, expected in [([51, 0, 0], 0), ([13, 0, 0], 0), ([255, 204, 204], 255),
                            ([255, 242, 242], 255), ([0, 0, 0], 0)]:
        mask = (rgb == color).all(axis=2)
        assert mask.any() and np.all(gray[mask] == expected)
    for tint in ([255, 0, 140], [255, 255, 0]):
        original = np.full((90, 170, 3), 255, np.uint8)
        original[20:24, :] = 42
        original[35:39, :] = 0
        original[52:57, :] = 105
        over = original.copy()
        over[:, 40:140] = np.rint(.75 * original[:, 40:140] + .25 * np.array(tint))
        assert np.max(np.abs(remove_highlights(over).astype(int) - original[:, :, 0])) <= 1


@pytest.mark.parametrize("sharps", [0, 3, 4])
def test_read_header_evidence(sharps):
    from importlib.resources import files
    font = ImageFont.truetype(str(files("verovio") / "data/fonts/Bravura.woff2"), 80)
    im = Image.new("L", (700, 240), 255)
    draw = ImageDraw.Draw(im)
    for y in range(80, 161, 20):
        draw.line((25, y, 675, y), fill=0, width=2)
    draw.text((60, 140), "\ue050", font=font, fill=0, anchor="ls")
    for i, dy in enumerate([0, 30, -10, 20][:sharps]):
        draw.text((138 + 20*i, 80 + dy), "\ue262", font=font, fill=0, anchor="ls")
    for y in (100, 140):
        draw.text((135 + 20*sharps, y), "\ue084", font=font, fill=0, anchor="ls")
    data = SimpleNamespace(gray_clean=np.asarray(im), staffspace=20)
    result = read_header(data, Staff(5, (25/700, 79/240, 675/700, 163/240)))
    assert result.clef == "G" and result.sharps == sharps and result.common_meter


def test_confirmed_clef_and_head_repair(monkeypatch):
    from backend.pipeline.omr import stitcher
    from backend.pipeline.omr._notation import Header
    evidence = iter([Header("G", 3, True), Header("G", 3), Header("F", 3)])
    monkeypatch.setattr(stitcher, "read_header", lambda _, s: next(evidence) if s.lines == 5 else Header())
    page = SimpleNamespace(staves=[Staff(5, (0., 0., 1., 1.))]*3)
    track = etree.fromstring(b"""<part id="P"><measure number="1">
        <attributes><clef><sign>G</sign></clef></attributes>
        <note><pitch><step>C</step><octave>4</octave></pitch><notehead>x</notehead></note>
        <note><pitch><step>F</step><octave>4</octave></pitch><accidental>natural</accidental>
        <notehead>diamond</notehead><notations><technical><harmonic/></technical></notations></note>
        </measure><measure number="5"><print new-system="yes"/>
        <attributes><clef><sign>F</sign></clef></attributes></measure>
        <measure number="9"><print new-system="yes"/>
        <attributes><clef><sign>F</sign></clef></attributes></measure></part>""")
    _verify_notation([(None, track)], page, 1, {0: 0})
    assert track.xpath(".//key/fifths/text()") == ["3"]
    assert track.xpath(".//time/*/text()") == ["4", "4"]
    assert track.xpath(".//pitch/alter/text()") == ["1"]
    assert track.xpath(".//notehead/text()") == ["diamond"]
    assert not track.xpath("measure[@number='5']//clef")
    assert track.xpath("measure[@number='9']//clef/sign/text()") == ["F"]
    percussion = etree.fromstring(b"<part><measure><note><unpitched/><notehead>x</notehead></note></measure></part>")
    _verify_notation([(None, percussion)], SimpleNamespace(staves=[Staff(1, (0, 0, 1, 1))]), 1, {0: 0})
    assert percussion.findtext(".//notehead") == "x"


def test_bounded_nearest_and_lookup_context():
    k = bridge.StructuralKey(0, 4, 2, 1, Fraction(1), False, 0, False, 60, 0)
    note = etree.Element("note", id="n1")
    near = k._replace(onset_fraction=Fraction(13, 12), per_staff_layer_rank=3)
    target = etree.Element("note")
    _, aligned, warnings = bridge._align_keys({k: note}, {near: target}, omr=True)
    assert aligned[k] is target and warnings and "n1" in warnings[0]
    for key, allow in [(near, False), (near._replace(staff_num=1), True),
                       (near._replace(pitch_or_unpitched_key=61), True),
                       (near._replace(onset_fraction=Fraction(2)), True)]:
        with pytest.raises(bridge.BridgeError) as error:
            bridge._align_keys({k: note}, {key: target}, omr=allow)
        assert error.value.subcode == "E402_ID_LOOKUP"
        assert [error.value.context[s] for s in ("part", "staff", "measure")] == [1, 2, 5]


def test_same_pitch_cluster_preserves_order_and_reports_first_count_difference():
    k = bridge.StructuralKey(0, 1, 1, 1, Fraction(1, 8), False, 0, False, 65, 0)
    source = {k: etree.Element("note", id="a"),
              k._replace(onset_fraction=Fraction(3, 8)): etree.Element("note", id="b")}
    target = {k._replace(onset_fraction=Fraction(3, 16)): etree.Element("note", id="y"),
              k._replace(onset_fraction=Fraction(0)): etree.Element("note", id="x")}
    _, aligned, warnings = bridge._align_keys(source, target, omr=True)
    assert [aligned[key].get("id") for key in source] == ["x", "y"]
    assert len(warnings) == 2
    # The second bar has unequal onsets but equal counts. The missing
    # token in bar six should be the diagnostic's count discrepancy.
    source[k._replace(measure_seq_idx=5)] = etree.Element("note", id="c")
    with pytest.raises(bridge.BridgeError) as error:
        bridge._align_keys(source, target, omr=False)
    assert error.value.context["first_mismatched_measure"] == 6


def test_count_mismatch_silent_cues_and_layout_duplicates():
    k = bridge.StructuralKey(0, 7, 1, 1, Fraction(1), False, 0, False, 65, 0)
    cue = etree.fromstring(b"<note><grace/><cue/></note>")
    source, target, _ = bridge._align_keys({k._replace(is_grace=True): cue}, {}, omr=True)
    assert not source and not target
    with pytest.raises(bridge.BridgeError) as error:
        bridge._align_keys({k: etree.Element("note")}, {}, omr=True)
    assert error.value.subcode == "E402_COUNT_MISMATCH"
    ctx = error.value.context
    assert (ctx["musicxml_count"], ctx["mei_count"], ctx["first_mismatched_measure"]) == (1, 0, 8)
    k = k._replace(measure_seq_idx=0, onset_fraction=Fraction(), is_rest=True,
                   pitch_or_unpitched_key=None)
    xml = etree.fromstring(b"""<mei xmlns="http://www.music-encoding.org/ns/mei"><measure>
        <staff n="1"><layer n="1"><space xml:id="s1"/></layer>
        <layer n="2"><space xml:id="s2"/></layer></staff></measure></mei>""")
    hits = bridge._target(xml, [(0, 1)], {k: etree.fromstring(b'<note print-object="no"><rest/></note>')})
    assert list(hits) == [k] and hits[k].get(bridge._ID) == "s1"


def test_hardware_benchmark_and_ema(tmp_path):
    cpu_factor.cache_clear()
    start = time.perf_counter()
    value = cpu_factor()
    assert time.perf_counter() - start < .2
    assert value == cpu_factor() and cpu_factor.cache_info().hits == 1
    now = [10.]
    def make():
        return EtaEstimator(tmp_path, source="pdf", page_count=2, factor=1., clock=lambda: now[0])
    eta = make()
    eta.begin("preprocess_cv", 1)
    now[0] += 2.
    eta.describe(1, PageProfile("vector", 16, "audiveris"))
    eta.describe(2, PageProfile("camera", 2, "homr"))
    eta.begin("omr_recognition", 1)
    initial = eta.snapshot()
    rows = initial["stage_estimates"]
    assert len(rows) == 7 and rows[0].elapsed_seconds == 2
    assert "1/2 (Audiveris)" in rows[1].label and "2/2 (HOMR)" in rows[4].label
    assert rows[1].estimated_seconds > rows[4].estimated_seconds
    now[0] += 12.
    assert eta.snapshot()["eta_seconds"] == pytest.approx(initial["eta_seconds"] - 12)
    eta.finish()
    assert eta.snapshot()["eta_seconds"] == 0
    prior = (tmp_path / "eta_calibration.json").read_bytes()
    after = make()
    after.describe(1, PageProfile("vector", 16, "audiveris"))
    assert after.snapshot()["stage_estimates"][1].estimated_seconds < rows[1].estimated_seconds
    after.begin("omr_recognition", 1)
    now[0] += 300
    after.finish("failed")
    assert (tmp_path / "eta_calibration.json").read_bytes() == prior


@pytest.mark.parametrize("pages,configured,limit", [(1, 180, 120), (4, 180, 210), (2, 32, 32)])
def test_eta_respects_engine_deadline(tmp_path, pages, configured, limit):
    plan = EtaEstimator(tmp_path, source="pdf", page_count=pages, factor=2, cpu_timeout=configured)
    plan.describe(1, PageProfile("vector", 60, "audiveris"))
    assert plan.snapshot()["stage_estimates"][1].estimated_seconds == limit


def test_engine_deadline_and_retry_success(tmp_path, monkeypatch):
    calls = []
    page, = preprocess_image(ROOT / "tmp_samples/PDFhavePinkHighlight.png")
    def run(args, **kw):
        calls.append((kw["cwd"], kw["timeout_sec"]))
        if len(calls) == 1:
            return subprocess.CompletedProcess(args, 7, stderr=b"bad exit")
        from backend.pipeline.compiler import _mxl
        (kw["cwd"] / "out" / "page.mxl").write_bytes(_mxl(SAMPLE.read_bytes()))
        return subprocess.CompletedProcess(args, 0)
    monkeypatch.setattr(proc_guard, "run_guarded", run)
    monkeypatch.setattr("backend.pipeline.omr.router.apply_page_context", lambda raw, *a: raw)
    router = OMRRouter(Settings(data_dir=tmp_path, audiveris_cli_path=sys.executable,
                                omr_timeout_cpu_sec=180))
    router.recognize_page("job", page, page_count=4)
    assert [n for _, n in calls] == [210, 210]
    assert calls[0][0] != calls[1][0] and not any(p.exists() for p, _ in calls)


def test_windows_log_handle_release_keeps_timeout(monkeypatch):
    from backend.pipeline import omr
    calls = []
    remove = omr.shutil.rmtree

    def release(path):
        calls.append(path)
        if len(calls) == 1:
            raise PermissionError("pending log handle")
        remove(path)

    monkeypatch.setattr(omr.shutil, "rmtree", release)
    with pytest.raises(omr.OMRError, match="E311"), omr.page_input(b"test"):
        raise omr.OMRError("E311", "timeout")
    assert len(calls) == 2 and not calls[-1].exists()


@pytest.mark.parametrize("mode", ["exit", "timeout"])
def test_failure_contract_and_persistence(tmp_path, monkeypatch, mode):
    settings = Settings(data_dir=tmp_path, audiveris_cli_path=sys.executable)
    jobs = SQLiteJobStore(tmp_path / "jobs.db")
    events = SQLiteEventBus(tmp_path / "jobs.db")
    jid = jobs.create_or_get("d"*64)[0].job_id
    def crash(args, **kw):
        if mode == "timeout":
            raise subprocess.TimeoutExpired(args, 120)
        return subprocess.CompletedProcess(args, 97, stderr=b"old\na\nb\nc\nd\ne\n")
    monkeypatch.setattr(proc_guard, "run_guarded", crash)
    data = (ROOT / "tmp_samples/PDFhavePinkHighlight.png").read_bytes()
    worker_tasks.run_job(jobs, settings, jid, [data], "png", None, {})
    last = events.latest(jid)
    assert last.status == JobStatus.FAILED
    error = last.error
    assert error == jobs.get(jid).error
    assert error.stage == "omr_recognition" and error.user_action and error.user_message
    assert error.technical_detail and error.context["engine"] == "Audiveris"
    if mode == "timeout":
        assert error.subcode == "E311_OMR_TIMEOUT"
        assert error.context["timeout_seconds"] == 120 and error.context["attempt"] == 1
    else:
        assert error.subcode == "E312_OMR_CRASH"
        assert error.context["exit_code"] == 97 and error.context["attempt"] == 2
        assert error.context["stderr_tail"] == list("abcde")
    assert last.stage_estimates[1].status == "failed" and last.eta_seconds == 0
    diagnostic = tmp_path / "artifacts" / jid / "diagnostic.json"
    assert json.loads(diagnostic.read_bytes()) == error.model_dump(mode="json")


def test_one_omr_at_a_time_and_cancel_during_queue(tmp_path, monkeypatch):
    started, release = Event(), Event()
    calls = []
    def run(jobs, settings, jid, *_):
        calls.append(jid)
        started.set()
        assert release.wait(5)
    monkeypatch.setattr(worker, "run_job", run)
    async def exercise():
        jobs = SQLiteJobStore(tmp_path / "jobs.db")
        SQLiteEventBus(tmp_path / "jobs.db")
        pool = worker.LocalWorkerPool(ThreadPoolExecutor(3), jobs, Settings(data_dir=tmp_path))
        ids = [jobs.create_or_get(k*64)[0].job_id for k in "abc"]
        for jid in ids:
            pool.submit(jid, [], "png", None, {})
        assert await asyncio.to_thread(started.wait, 3)
        await pool.cancel(ids[1])
        await asyncio.sleep(.05)
        assert calls == ids[:1]
        release.set()
        await pool.close()
        assert calls == ids[::2]
    asyncio.run(exercise())


@pytest.fixture
def api(monkeypatch, tmp_path):
    monkeypatch.setattr(main, "settings", Settings(data_dir=tmp_path, musescore_cli_path=None,
                                                  api_key="local-test"))
    with TestClient(main.app, headers={"X-API-Key": "local-test"}) as client:
        yield client


def test_export_contract_follows_latest_compilation(api, monkeypatch):
    name = "Bản nhạc số 1"
    info = api.post(BASE, files={"file": (name+".musicxml", SAMPLE.read_bytes())}).json()
    events = api.get(info["sse_url"])
    assert '"status":"completed"' in events.text
    url = info["status_url"]
    job = api.get(url).json()
    root = main.app.state.storage.root / info["job_id"]
    assert job["stage_estimates"][-1]["status"] == "completed"
    assert job["eta_seconds"] == 0
    cached = api.post(BASE, files={"file": ("khác.musicxml", SAMPLE.read_bytes())}).json()
    assert cached["cache_hit"] and cached["status"] == "completed"
    assert cached["job_id"] == info["job_id"]
    assert set(job["export_formats"]) == {"midi", "expressive-midi", "mxl", "mei", "musicxml"}
    for fmt, suffix, filename in [("midi", ".mid", "output_strict.mid"),
                                  ("expressive-midi", "_expressive.mid", "output.mid"),
                                  ("mxl", ".mxl", "clean.mxl"), ("mei", ".mei", "output.mei"),
                                  ("musicxml", ".musicxml", None)]:
        response = api.get(url+"/export/"+fmt)
        assert response.status_code == 200
        assert "filename*=UTF-8''"+quote("Bản nhạc số 1"+suffix) in response.headers["content-disposition"]
        if filename:
            assert response.content == (root / filename).read_bytes()
        else:
            with ZipFile(root / "clean.mxl") as archive:
                assert response.content == archive.read("score.musicxml")
            get_musicxml40_schema().assertValid(etree.fromstring(response.content))
    for unsupported in ("mscz", "unknown", "diagnostic.json", "..%2Fjobs.db"):
        assert api.get(url+"/export/"+unsupported).status_code == 404
    main.app.state.config.musescore_cli_path = Path(sys.executable)
    assert "mscz" in api.get(url).json()["export_formats"]
    archive = BytesIO()
    with ZipFile(archive, "w") as z:
        z.writestr("score.mscx", b"<museScore/>")
    expected = api.get(url+"/export/musicxml").content
    def run(args, **kwargs):
        assert args[1] == "-o" and args[3].read_bytes() == expected
        args[2].write_bytes(archive.getvalue())
        return subprocess.CompletedProcess(args, 0)
    monkeypatch.setattr(proc_guard, "run_guarded", run)
    assert api.get(url+"/export/mscz").content == archive.getvalue()
    changed = DeterministicMidiCompiler().compile(ROOT / "tests/golden/g04.musicxml", root, score_version=2)
    assert api.get(url+"/export/mei").content == changed.bridge.mei
    assert api.get(url+"/export/midi").content == (root/"output_strict.mid").read_bytes()


def test_latest_status_beyond_first_batch_and_failed_artifact(api):
    state = main.app.state
    job = state.jobs.create_or_get("e"*64)[0]
    jid = job.job_id
    for _ in range(101):
        state.jobs.advance(ProgressEvent(job_id=jid, status="running", progress=20))
    error = worker_tasks.problem("E311", stage="omr_recognition", context={"engine": "HOMR"})
    worker_tasks.fail_job(state.jobs, state.config, jid, error)
    url = f"{BASE}/{jid}"
    assert api.get(url).json()["error"] == error.model_dump(mode="json")
    assert api.get(url+"/artifacts/diagnostic.json").json() == error.model_dump(mode="json")
    assert api.get(url+"/export/midi").status_code == 404
    replay = [json.loads(row[6:]) for row in api.get(url+"/events").text.splitlines()
              if row.startswith("data: ")]
    assert len(replay) == 102 and replay[-1]["status"] == "failed"


def test_recovery_diagnostics_and_cancel_timing(api):
    state = main.app.state
    jid = state.jobs.create_or_get("a"*64)[0].job_id
    state.jobs.recover_stale_jobs(state.storage)
    url = f"{BASE}/{jid}"
    error = api.get(url).json()["error"]
    assert error["subcode"] == "E303_WORKER_INTERRUPTED"
    assert api.get(url+"/artifacts/diagnostic.json").json() == error
    jid = state.jobs.create_or_get("b"*64)[0].job_id
    state.jobs.advance(ProgressEvent(job_id=jid, status="running", progress=30,
        total_estimated_seconds=25, elapsed_seconds=7, eta_seconds=18,
        stage_estimates=[{"stage": "omr_recognition", "label": "HOMR", "estimated_seconds": 23,
                          "elapsed_seconds": 5, "status": "running"}]))
    api.delete(f"{BASE}/{jid}")
    event = state.events.latest(jid)
    assert event.stage_estimates[0].status == "cancelled"
    assert event.elapsed_seconds >= 7 and event.eta_seconds == 0


def test_api_rejections_have_the_same_diagnostic_keys(api):
    for path, status in [(BASE + "/absent", 404), (BASE + "/abc/events?after_id=bad", 422)]:
        response = api.get(path)
        assert response.status_code == status
        assert {"code", "subcode", "stage", "user_message", "user_action", "technical_detail",
                "context"} <= response.json()["detail"].keys()


@pytest.mark.parametrize("subcode", ["E402_COUNT_MISMATCH", "E402_ID_LOOKUP"])
def test_bridge_error_reaches_job_and_replay(tmp_path, monkeypatch, subcode):
    settings = Settings(data_dir=tmp_path)
    jobs = SQLiteJobStore(tmp_path / "jobs.db")
    bus = SQLiteEventBus(tmp_path / "jobs.db")
    jid = jobs.create_or_get("f"*64)[0].job_id
    key = bridge.StructuralKey(1, 4, 2, 1, Fraction(0), False, 0, False, 60, 0)
    def mismatch(*args, **kwargs):
        raise bridge.BridgeError("unmatched", key=key, subcode=subcode,
                                 musicxml_count=10, mei_count=9, first_mismatched_measure=5)
    monkeypatch.setattr(DeterministicMidiCompiler, "compile_clean", mismatch)
    worker_tasks.run_job(jobs, settings, jid, [SAMPLE.read_bytes()], "musicxml", None, {})
    error = jobs.get(jid).error
    assert error == bus.read(jid)[-1].error
    assert error.code == "E402" and error.stage == "compile_mei" and error.subcode == subcode
    assert error.context["part"] == 2 and error.context["staff"] == 2 and error.context["measure"] == 5
    assert error.context["mei_count"] == 9 and error.context["musicxml_count"] == 10

