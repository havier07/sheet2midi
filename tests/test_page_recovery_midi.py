from io import BytesIO
from types import SimpleNamespace

import numpy as np
import pytest
from fastapi.testclient import TestClient
from lxml import etree
from PIL import Image

from backend.api import main
from backend.core import proc_guard
from backend.core.config import ROOT, Settings
from backend.core.eta_estimator import EtaEstimator
from backend.pipeline.ingestion import ingest
from backend.pipeline.midi_importer import midi_to_musicxml
from backend.pipeline.midi_writer import Event, encode_smf, read_smf
from backend.pipeline.omr import OMRError, router
from backend.pipeline.omr.stitcher import count_systems
from backend.pipeline.preprocess import _dark_screen, preprocess_image
from backend.pipeline.sanitizer import get_musicxml40_schema


def piano():
    events = [Event(0, 255, (600000).to_bytes(3, "big"), 0x51)]
    for t, end, pitch in [(1, 961, 48), (0, 479, 60), (0, 479, 64), (240, 720, 72), (1440, 2400, 67)]:
        events.extend([Event(t, 144, bytes([pitch, 80])), Event(end, 128, bytes([pitch, 0]))])
    return encode_smf(480, [events])


def test_midi_upload_and_compile(monkeypatch, tmp_path):
    monkeypatch.setattr(main, "settings", Settings(data_dir=tmp_path, api_key=""))
    with TestClient(main.app) as client:
        for ext, fmt in [("mid", 0), ("midi", 1)]:
            raw = bytearray(piano())
            raw[9] = fmt
            result = client.post("/api/v1/jobs", files={"file": ("Đàn."+ext, bytes(raw))})
            assert result.status_code == 202
            job = result.json()
            assert "COMPLETED" in client.get(job["sse_url"]).text
            url = job["status_url"] + "/export/"
            root = etree.fromstring(client.get(url+"musicxml").content)
            get_musicxml40_schema().assertValid(root)
            assert root.xpath("//clef/sign/text()") == ["G", "F"]
            assert root.xpath("string(//note[pitch/octave='3']/staff)") == "2"
            assert root.xpath("string(//note[pitch/octave='4']/staff)") == "1"
            assert root.find(".//chord") is not None and root.find(".//tie") is not None
            smf = read_smf(client.get(url+"midi").content)
            assert sum(e.status >> 4 == 9 and e.data[1] > 0 for tr in smf.tracks for e in tr) == 5
            assert b"<mei" in client.get(url+"mei").content


def test_midi_running_status_drums_and_bounds():
    payload = bytes.fromhex("00 99 24 7f 60 24 00 00 ff 2f 00")
    raw = bytes.fromhex("4d546864 00000006 0000 0001 0060 4d54726b") + len(payload).to_bytes(4, "big") + payload
    score = etree.fromstring(midi_to_musicxml(raw))
    get_musicxml40_schema().assertValid(score)
    assert score.findtext(".//midi-unpitched") == "37"
    assert score.findtext(".//note/duration") == "8"
    for bad in [raw[:-2], raw[:12]+b"\xff\x00"+raw[14:], piano()[:9]+b"\x02"+piano()[10:],
                encode_smf(1, [[Event(0,144,b"<P"),Event(0xfffffff,128,b"<\0")]])]:
        with pytest.raises(ValueError):
            midi_to_musicxml(bad)


def sample_bar():
    return ingest(encode_smf(480, [[Event(0,144,b"<P"),Event(480,128,b"<\0")]]))


@pytest.mark.parametrize("code", ["E311", "E312"])
def test_per_page_recovery(monkeypatch, code):
    page, = preprocess_image(ROOT / "tmp_samples/PDFhavePinkHighlight.png")
    seen = []
    score = sample_bar()

    def recognize(job, image, *, timeout_sec):
        with Image.open(BytesIO(image)) as png:
            seen.append(("A", png.width, png.info.get("dpi")))
        if len(seen) < 3:
            raise OMRError(code, "failed")
        return score

    def fallback(job, image, *, timeout_sec):
        seen.append(("H", Image.open(BytesIO(image)).width, None))
        return score

    monkeypatch.setattr(router, "apply_page_context", lambda data, *_: data)
    engine = SimpleNamespace(recognize=recognize)
    omr = router.OMRRouter(audiveris=engine, homr=SimpleNamespace(recognize=fallback))
    result = omr.recognize_pages("job", [page, page])
    assert len(etree.fromstring(result).findall("part/measure")) == 2
    assert [s[0] for s in seen] == ["A", "A", "H", "A"]
    assert seen[1][1] == round(seen[0][1]*.8)
    assert seen[1][2][0] == pytest.approx(240, abs=.1)
    assert seen[0][1] == seen[2][1] == seen[3][1]

    def cancel(*args, **kwargs):
        raise proc_guard.JobCancelled("job")

    engine.recognize = cancel
    with pytest.raises(proc_guard.JobCancelled):
        omr.recognize_page("job", page)
    assert len(seen) == 4


def test_incomplete_dark_export_recovered_in_order(monkeypatch):
    page, = preprocess_image(ROOT / "tmp_samples/FurElise_darkmode.png")
    assert len(router._paired_rows(page)) == 7
    score = sample_bar()
    heights = []

    def recognize(job, image, *, timeout_sec):
        heights.append(Image.open(BytesIO(image)).height)
        return score

    monkeypatch.setattr(router, "apply_page_context", lambda data, *_: data)
    engine = SimpleNamespace(recognize=recognize)
    raw = router.OMRRouter(audiveris=engine, homr=engine).recognize_page("job", page)
    assert len(heights) == 7 and sum(heights[1:]) == heights[0]
    assert count_systems(raw) == len(etree.fromstring(raw).findall("part/measure")) == 6


def test_trim_edge_icons_and_overrun(tmp_path):
    gray = np.full((600, 400), 210, np.uint8)
    gray[5:15, 10:35] = gray[-16:-6, 180:220] = 40
    for y in (80, 470):
        gray[y:y+50:10, 10:-10] = 40
    trimmed = _dark_screen(gray)
    assert trimmed.shape == (569, 400)
    assert np.count_nonzero(trimmed == 0) == 3800
    now = [0.]
    eta = EtaEstimator(tmp_path, source="pdf", page_count=1, factor=1., clock=lambda: now[0])
    eta.begin("preprocess_cv", 1)
    now[0] = 600
    first = eta.snapshot()["stage_estimates"][0]
    assert first.elapsed_seconds > first.estimated_seconds
