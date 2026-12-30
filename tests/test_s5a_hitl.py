import base64
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from time import perf_counter

import pytest
from fastapi.testclient import TestClient

from backend.api import main
from backend.core.config import Settings
from backend.core.schemas import SyncMapRoot
from backend.pipeline.compiler import verify_sync
from backend.pipeline.hitl import Edit, VoiceTimeline
from backend.pipeline.ingestion import parse_musicxml
from backend.pipeline.sanitizer import DeterministicSanitizer

ROOT = Path(__file__).parent
FIRST = "n_P1_m0_s1_v1_0000"
BASE = "/api/v1/jobs"
FILE = {"file": ("song.musicxml", (ROOT / "golden/g07.musicxml").read_bytes())}


@pytest.fixture
def job(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "settings", Settings(data_dir=tmp_path, api_key="test",
                                                   rate_limit_burst=200))
    with TestClient(main.app, headers={"X-API-Key": "test"}) as client:
        info = client.post(BASE, files=FILE, data={"compiler_options": '{"default_bpm":90}'}).json()
        assert "COMPLETED" in client.get(info["sse_url"]).text
        yield client, info["status_url"]


def test_edit(job):
    client, url = job
    version = 1

    def patch(*changes):
        nonlocal version
        t = perf_counter()
        response = client.patch(url + "/score", json=list(changes), headers={"If-Match": f'"{version}"'})
        print(changes[0]["op"], round((perf_counter()-t)*1000, 2), "ms")
        assert response.status_code == 200, response.text
        data = response.json()
        version += 1
        assert data["score_version"] == data["sync"]["score_version"] == version
        assert data["sync"]["tempo_map"][0]["us_per_qn"] == 666667
        assert verify_sync(base64.b64decode(data["midi"]), SyncMapRoot.model_validate(data["sync"])) < .5
        return data

    op = dict(op="UPDATE_PITCH", note_id=FIRST, pitch=61)
    for headers in ({}, {"If-Match": "0"}):
        r = client.patch(url+"/score", headers=headers, json=[op])
        assert r.status_code == 409 and r.json()["detail"]["code"] == "E404"
    for batch in ([], [op, dict(op, note_id="missing")], [dict(op, pitch=128)],
                  [dict(op="UPDATE_DURATION", note_id=FIRST, duration_q="1/0")]):
        assert client.patch(url+"/score", headers={"If-Match": "1"}, json=batch).status_code == 422
    assert client.get(url).json()["score_version"] == 1
    first = patch(dict(op="TOGGLE_TIE", note_id=FIRST))
    assert len(first["sync"]["events"]) == 3
    assert len(first["sync"]["events"][0]["tied_visual_segments"]) == 2
    data = patch(dict(op="TOGGLE_TIE", note_id=FIRST), op,
                 dict(op="UPDATE_LYRIC", note_id=FIRST, text="Tôi"))
    assert data["sync"]["events"][0]["pitch"] == 61
    assert data["sync"]["lyrics"][0]["text"] == "Tôi"
    assert len(data["sync"]["events"]) == 4
    data = patch(dict(op="UPDATE_DURATION", note_id=FIRST, duration_q="1/2"))
    assert data["timeline"]["editor"][0]["rhythm_warning"]
    data = patch(dict(op="INSERT_REST", note_id=FIRST, duration_q="1/2"))
    rest = data["timeline"]["editor"][1]
    assert rest["rest"] and not rest["rhythm_warning"]
    data = patch(dict(op="DELETE_EVENT", note_id=rest["note_id"]),
                 dict(op="INSERT_NOTE", note_id=FIRST, pitch=69, duration_q="1/2"))
    assert data["sync"]["events"][1]["pitch"] == 69
    assert not any(e["rhythm_warning"] for e in data["timeline"]["editor"])
    assert client.get(url+"/artifacts/edit.json").status_code == 404
    assert client.get(url+"/artifacts/sync_map.json").json() == data["sync"]
    assert client.get(url+"/export/mei").text == data["mei"]
    assert client.get(url+"/export/expressive-midi").content == base64.b64decode(data["midi"])
    assert client.get(url).json()["score_version"] == version
    assert not client.post(BASE, files=FILE, data={"compiler_options": '{"default_bpm":90}'}).json()["cache_hit"]


def test_concurrent_commit(job):
    client, url = job

    def patch(value):
        return client.patch(url+"/score", headers={"If-Match": "1"},
                            json=[dict(op="UPDATE_PITCH", note_id=FIRST, pitch=value)])

    with ThreadPoolExecutor(2) as pool:
        replies = list(pool.map(patch, [63, 65]))
    assert sorted(r.status_code for r in replies) == [200, 409]
    assert client.get(url+"/artifacts/sync_map.json").json() == next(
        r.json()["sync"] for r in replies if r.status_code == 200)


def test_chord_and_backup():
    clean = DeterministicSanitizer().sanitize((ROOT / "golden/g01.musicxml").read_bytes())
    root = parse_musicxml(clean)
    timeline = VoiceTimeline(root)
    head = root.findall("part/measure/note")[2]
    timeline.apply(Edit(op="UPDATE_DURATION", note_id=head.get("id"), duration_q="1/4"))
    assert head.findtext("duration") == head.getnext().findtext("duration") == "0.25"
    assert root.findtext("part/measure/backup/duration") == "1.25"
    timeline.apply(Edit(op="DELETE_EVENT", note_id=head.get("id")))
    assert not root.findall("part/measure/note")[2].findall("chord")


def test_text_and_page_regions(tmp_path, monkeypatch):
    from types import SimpleNamespace

    import numpy as np

    from backend.pipeline.hitl import compile_editor
    from backend.pipeline.omr.editor_regions import preview_regions
    from backend.pipeline.omr.stitcher import stitch_pages
    from backend.pipeline.preprocess import Staff
    from backend.pipeline.text_ocr import OCRToken, ScriptAwareOCR

    raw = (ROOT / "golden/g07.musicxml").read_bytes()
    page = SimpleNamespace(gray_clean=np.full((400, 700), 255, dtype=np.uint8),
                           staffspace=12, staves=[Staff(5, (.05, .25, .92, .45))])
    token = OCRToken("Tiếng Việt", (.1, .48, .19, .54), confidence=.6)
    monkeypatch.setattr(ScriptAwareOCR, "read_page", lambda self, page: [token])
    boxes = [preview_regions(page, raw, tmp_path, i) for i in (1, 2)]
    regions = {}
    joined = stitch_pages([raw, raw], page_regions=boxes, score_regions=regions)
    audit = DeterministicSanitizer()
    clean = audit.sanitize(joined)
    result = compile_editor(clean, tmp_path, audit, options={}, omr=True, regions=regions)
    for n, filename in enumerate(("preview.png", "preview-2.png")):
        assert (tmp_path / filename).exists()
        event = result.timeline["editor"][n*4]
        source = event["source"]
        assert source["preview"] == filename
        assert all(0 <= x <= 1 for x in source["source_bbox"])
        line = event["lyrics"][0]
        assert line["text_warning"] and line["source"]["source_bbox"] == token.source_bbox
        assert "text_warning:" + line["mei_syl_id"] in result.sync_map.warnings
