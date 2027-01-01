"""OPT-3. Real isolated Python pipes, page order and conservative gap repair."""
import sys
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from time import monotonic, sleep

import cv2
import numpy as np
import pytest
from lxml import etree

from backend.core import proc_guard
from backend.core.config import Settings
from backend.pipeline import preprocess
from backend.pipeline.ingestion import parse_musicxml
from backend.pipeline.omr import OMRError, homr_engine, router, stitcher
from backend.pipeline.omr._healing import heal_measures
from backend.pipeline.preprocess import RestoredPage, Staff
from backend.pipeline.sanitizer import DeterministicSanitizer


def raster(count=3):
    width = count*300 + 20
    gray = np.full((240, width), 255, np.uint8)
    gray[80:161:20, 10:-9] = 0
    for x in range(10, width, 300):
        gray[80:161, x:x+2] = 0
    for i in range(count):
        for x in range(55+i*300, 300+i*300, 65):
            cv2.ellipse(gray, (x, 110), (13, 10), -18, 0, 360, 0, -1)
            cv2.line(gray, (x+11, 110), (x+11, 53), 0, 2)
    return RestoredPage(gray, gray.copy(), (Staff(5, (0, 1/3, 1, 2/3)),),
                        20, "screenshot", 0, False, False, 0, "none", 0)


def score(*, gaps=(1,), units=12, count=3, extra="", lead=False):
    header = (f"<attributes><divisions>{units}</divisions><time><beats>4</beats>"
              "<beat-type>4</beat-type></time></attributes>")
    parts = []
    for i in range(count):
        notes = [f"<note><pitch><step>{step}</step><octave>4</octave></pitch>"
                 f"<duration>{units}</duration><voice>1</voice><type>quarter</type>"
                 f"<staff>1</staff><!-- imgpos: {55+i*300+65*j}, 110 --></note>"
                 for j, step in enumerate("CDEF")]
        if i in gaps:
            notes.insert(0 if lead else 2, f"<forward><duration>{units//2}</duration></forward>")
        if i == 1:
            notes.append(extra)
        parts.append(f'<measure number="{i+1}">{header if i == 0 else ""}{"".join(notes)}</measure>')
    return ('<score-partwise version="4.0"><identification><encoding><software>homr</software>'
            '</encoding></identification><part-list><score-part id="P1"><part-name>Test</part-name>'
            f'</score-part></part-list><part id="P1">{"".join(parts)}</part></score-partwise>').encode()


def test_router_rereads_once_and_keeps_original_notes_and_neighbors(monkeypatch):
    page = raster()
    raw = score()
    alternate = score(gaps=(), units=6).replace(b"<step>C", b"<step>A", 1)
    calls = []

    class Engine:
        def recognize(self, job_id, image, *, timeout_sec):
            decoded = cv2.imdecode(np.frombuffer(image, np.uint8), 0)
            calls.append((decoded.shape, timeout_sec))
            return raw if len(calls) == 1 else alternate

    monkeypatch.setattr(stitcher, "headings", lambda *_: [])
    client = router.OMRRouter(Settings(app_mode="local"), homr=Engine())
    original = parse_musicxml(stitcher.apply_page_context(raw, page, "j"))
    sanitized = DeterministicSanitizer()
    sanitized.sanitize(etree.tostring(original))
    assert sanitized.rhythm_warning
    result = client.recognize_page("j", page)
    assert len(calls) == 2 and 0 < calls[1][1] <= 30
    assert calls[1][0] == tuple(round(v*1.15) for v in page.gray_clean.shape)
    # Removing only the intended cursor is exactly the expected output.
    bar = original.find("part/measure[2]")
    bar.remove(bar.find("forward"))
    assert etree.tostring(parse_musicxml(result)) == etree.tostring(original)
    sanitized.sanitize(result)
    assert not sanitized.rhythm_warning


@pytest.mark.parametrize("reason", ["printed", "delayed", "missing_head", "extra_head", "no_position",
                                    "voiced", "implicit", "no_meter", "other_engine", "no_warning"])
def test_reject_unsafe_or_unnecessary_reread(reason):
    raw = score()
    page = raster()
    if reason == "printed":
        raw = score(extra="<note><rest/><duration>6</duration><voice>1</voice>"
                          "<type>eighth</type><staff>1</staff></note>")
    if reason == "delayed":
        raw = score(lead=True)
    if reason == "missing_head":
        page.gray_clean[95:125, 335:375] = 255
    if reason == "extra_head":
        cv2.ellipse(page.gray_clean, (585, 139), (13, 10), -18, 0, 360, 0, -1)
    if reason == "no_position":
        raw = raw.replace(b"imgpos: 355", b"unknown: 355")
    if reason == "voiced":
        raw = raw.replace(b"</forward>", b"<voice>1</voice></forward>")
    if reason == "implicit":
        raw = raw.replace(b'number="2"', b'number="2" implicit="yes"')
    if reason == "no_meter":
        raw = raw.replace(b"<time><beats>4</beats><beat-type>4</beat-type></time>", b"")
    if reason == "other_engine":
        raw = raw.replace(b"homr", b"Audiveris")
    if reason == "no_warning":
        raw = score(gaps=())
    root = parse_musicxml(raw)
    before = etree.tostring(root)
    heal_measures(root, page, lambda _: pytest.fail(reason))
    assert etree.tostring(root) == before


@pytest.mark.parametrize("alternate", [
    score(), score(gaps=(), count=2), score(gaps=()).replace(b"<step>D", b"<step>F"),
    score(gaps=()).replace(b"<duration>12", b"<duration>6"), None, b"<broken>",
])
def test_wrong_pitch_length_or_unavailable_fallback_keeps_warning(alternate):
    root = parse_musicxml(score())
    before = etree.tostring(root)
    heal_measures(root, raster(), lambda _: alternate)
    assert etree.tostring(root) == before


def test_six_warning_cap_one_call_per_system():
    root = parse_musicxml(score(count=8, gaps=range(8)))
    calls = []

    def read(image):
        calls.append(image.shape)
        return score(gaps=(), count=8)

    heal_measures(root, raster(8), read)
    assert root.xpath("//measure[forward]/@number") == ["7", "8"]
    assert len(calls) == 1


def test_repair_updates_full_rewind_without_moving_another_voice():
    def two_voices(bad):
        root = parse_musicxml(score(gaps=(1,) if bad else ()))
        bar = root.find("part/measure[2]")
        rewind = 54 if bad else 48
        bar.append(etree.fromstring(f"<backup><duration>{rewind}</duration></backup>"))
        bar.append(etree.fromstring("<note><rest/><duration>48</duration><voice>2</voice>"
                                    "<type>whole</type><staff>1</staff></note>"))
        return root

    root = two_voices(True)
    expected = etree.tostring(two_voices(False))
    heal_measures(root, raster(), lambda _: expected)
    assert etree.tostring(root) == expected


def test_preprocess_overlaps_omr_and_preserves_spread_order(monkeypatch):
    ready = Event()
    closed = Event()

    def pages(*args, **kwargs):
        try:
            yield from range(4)
        finally:
            closed.set()

    def prepare(i):
        if i == 1:
            ready.set()
        return [2*i, 2*i+1]

    monkeypatch.setattr(preprocess, "triage_pdf", pages)
    monkeypatch.setattr(preprocess, "_prepare_pdf_page", prepare)
    stream = preprocess.preprocess_pdf(b"pdf")
    assert next(stream) == 0 and ready.wait(3)
    assert list(stream) == list(range(1, 8))
    assert closed.is_set()
    closed.clear()
    stream = preprocess.preprocess_pdf(b"pdf")
    next(stream)
    stream.close()
    assert closed.is_set()


@pytest.fixture
def isolated(tmp_path, monkeypatch):
    # Exercise the actual worker protocol without requiring HOMR weights on CI.
    # The recognizer records every inference. There is no artificial startup delay.
    runner = tmp_path / "run.py"
    started = tmp_path / "started"
    runner.write_text(f"""
import os, runpy, time
from pathlib import Path
def recognize(source):
    command = source.read_bytes()
    with Path({str(started)!r}).open("a") as f:
        print(os.getpid(), file=f)
    if command == b"hang":
        time.sleep(30)
    if command == b"oom":
        raise MemoryError()
    if command == b"crash":
        os._exit(2)
    print("native stdout must not corrupt pipe", flush=True)
    source.with_suffix(".musicxml").write_bytes({score(gaps=())!r})
runpy.run_path({str(homr_engine._RUNNER)!r})["serve"](recognize)
""", encoding="utf8")
    worker = homr_engine.HomrWorker(runner=runner)
    monkeypatch.setattr(homr_engine, "_worker", worker)
    settings = Settings(homr_python_path=sys.executable)

    def request(image, timeout=10):
        engine = homr_engine.HomrEngine(settings, persistent=True)
        xml = engine.recognize("test-job", image, timeout_sec=timeout)
        return xml, engine.last_profile

    try:
        yield worker, started, request
    finally:
        worker.close()


def test_daemon_exact_repeat_is_at_least_three_times_faster(isolated):
    worker, calls, request = isolated
    t = monotonic()
    first, profile = request(b"page")
    cold = monotonic()-t
    tree = worker.tree
    t = monotonic()
    repeated, hit = request(b"page")
    warm = monotonic()-t
    assert repeated == first and not profile and hit["cache_hit"]
    assert cold >= 3*warm, (cold, warm)
    assert not request(b"other page")[1]
    assert tree is worker.tree
    pids = calls.read_text().splitlines()
    assert len(pids) == 2 and pids[0] == pids[1]


def test_cache_is_bounded_and_sensitive_to_image_bytes(isolated):
    _, calls, request = isolated
    for image in (b"a", b"b", b"c", b"d"):
        assert not request(image)[1]
    assert request(b"b")[1]["cache_hit"]
    assert not request(b"a")[1]
    assert len(calls.read_text().splitlines()) == 5


@pytest.mark.parametrize("command", [b"oom", b"crash", b"hang"])
def test_daemon_discards_failed_process_and_restarts(isolated, command):
    worker, calls, request = isolated
    request(b"ok")
    old = worker.tree.process
    with pytest.raises(OMRError) as exc:
        request(command, .5 if command == b"hang" else 10)
    assert exc.value.code == ("E311" if command == b"hang" else "E312")
    assert exc.value.context["attempt"] == (1 if command == b"hang" else 2)
    assert old.poll() is not None and worker.tree is None
    assert not request(b"ok")[1]
    assert len(set(calls.read_text().splitlines())) >= 2


def test_daemon_cancel_and_idle_reap(isolated):
    worker, calls, request = isolated
    with ThreadPoolExecutor(1) as executor:
        pending = executor.submit(request, b"hang")
        until = monotonic()+8
        while not calls.exists() and monotonic() < until:
            sleep(.01)
        assert not proc_guard.cancel_job("unrelated")
        assert proc_guard.cancel_job("test-job")
        with pytest.raises(proc_guard.JobCancelled):
            pending.result(timeout=5)
    worker.idle_sec = .15
    request(b"ok")
    proc = worker.tree.process
    work = worker.work
    until = monotonic()+6
    while work.exists() and monotonic() < until:
        sleep(.02)
    assert proc.poll() is not None and not work.exists()
    assert not request(b"ok")[1]
