"""OPT-4. Use the committed outline PDF plus small controlled raster negatives."""
from dataclasses import replace
from itertools import islice
from pathlib import Path
from unicodedata import normalize

import cv2
import numpy as np
import pytest
from lxml import etree

from backend.pipeline import cv_symbols as cv
from backend.pipeline.omr import router, stitcher
from backend.pipeline.preprocess import RestoredPage, Staff, preprocess_pdf
from backend.pipeline.realizer import CompilerConfig, ScoreRealizer
from backend.pipeline.sanitizer import get_musicxml40_schema
from backend.pipeline.text_classifier import Annotation, header_metadata, metronome_mark

SOURCE = next((Path(__file__).parent / "fixtures").glob("C*.pdf"))


def page(rows=(200, 400), height=720):
    gray = np.full((height, 800), 255, np.uint8)
    for y in rows:
        gray[y:y+81:20, 40:761] = 0
    for top in rows[::2]:
        gray[top:top+281, [40, 760]] = 0
    staves = tuple(Staff(5, (.05, y/height, .95, (y+81)/height)) for y in rows)
    return RestoredPage(gray, gray, staves, 20, "camera", 0, False, False, 0, "none", 0)


def score(n=1):
    root = etree.fromstring(b'<score-partwise version="4.0"><part-list><score-part id="P1">'
                            b'<part-name>Piano</part-name></score-part></part-list>'
                            b'<part id="P1"/></score-partwise>')
    spec = root.find("part-list/score-part")
    for ref in ("R", "L"):
        inst = etree.SubElement(spec, "score-instrument", id=ref)
        etree.SubElement(inst, "instrument-name").text = "Piano"
    for ref, ch in (("R", "1"), ("L", "4")):
        inst = etree.SubElement(spec, "midi-instrument", id=ref)
        etree.SubElement(inst, "midi-channel").text = ch
        etree.SubElement(inst, "midi-program").text = "1"
    for i in range(n):
        bar = etree.SubElement(root.find("part"), "measure", number=str(i+1))
        if i:
            etree.SubElement(bar, "print", {"new-system": "yes"})
        else:
            bar.append(etree.fromstring(b'<attributes><divisions>2</divisions><staves>2</staves></attributes>'))
        for staff, inst in ((1, "R"), (2, "L")):
            if staff == 2:
                bar.append(etree.fromstring(b"<backup><duration>8</duration></backup>"))
            for x in (120, 300, 480, 660):
                bar.append(etree.fromstring(
                    f'<note><pitch><step>C</step><octave>{5-staff}</octave></pitch>'
                    f'<duration>2</duration><instrument id="{inst}"/><voice>{staff}</voice>'
                    f'<type>quarter</type><staff>{staff}</staff>'
                    f'<!-- imgpos: {x}, {staff*200+30+i*500} --></note>'))
    return root


def test_vector_p5_through_bars_outweigh_white_row_count():
    pages = preprocess_pdf(SOURCE, prefetch=False)
    try:
        first = next(pages)
        fifth = next(islice(pages, 3, 4))
    finally:
        pages.close()
    assert fifth.source_kind == "vector" and not fifth.text_boxes
    assert len(fifth.staves) == 12 and router._largest_system(fifth) == 2
    h = len(fifth.gray_clean)
    gaps = [fifth.binary_wolf[round(a.source_bbox[3]*h):round(b.source_bbox[1]*h)]
            for a, b in zip(fifth.staves[1::2], fifth.staves[2::2])]
    assert any((gap.min(axis=1) > 0).sum() < fifth.staffspace for gap in gaps)
    client = router.OMRRouter()
    assert client.engine_for("piano", first) == client.engine_for("piano", fifth) == "homr"
    assert router.select_engine(fifth) == "homr"


def test_lock_tolerates_broken_bars_but_never_overrides_connected_score_or_percussion():
    p = page((100, 300, 500, 700), 980)
    client = router.OMRRouter()
    assert client.engine_for("a", p) == "homr"
    p.gray_clean[190:220, 760] = 255
    assert client.engine_for("a", p) == "homr"
    assert client.engine_for("b", p) == "audiveris"
    p.gray_clean[190:220, 760] = 0
    assert client.engine_for("b", p) == "homr"
    p.gray_clean[380:501, 40] = 0
    assert client.engine_for("b", p) == "audiveris"
    p.gray_clean[381:500, 40] = 255
    mixed = replace(p, staves=(*p.staves[:-1], replace(p.staves[-1], lines=1)))
    assert client.engine_for("b", mixed) == "audiveris"


def test_actual_header_m1_and_nfc():
    p = next(preprocess_pdf(SOURCE, prefetch=False))
    marks = stitcher.headings(p, "opt4", 2)
    assert header_metadata(marks) == (
        "Cảm Ơn Người Đã Thức Cùng Tôi và Waiting For Love", "Phùng Khánh Linh và Avicii")
    root = score(6)
    for item in root.xpath("//print"):
        item.getparent().remove(item)
    stitcher._metadata(root, marks)
    stitcher._add_tempos(stitcher._parts(root), p, marks, 2)
    assert root.xpath("//measure[.//metronome]/@number") == ["1"]
    assert root.xpath("//sound/@tempo") == ["120"]
    assert root.findtext("work/work-title") == header_metadata(marks)[0]
    get_musicxml40_schema().assertValid(root)


def test_header_keeps_original_metadata_ignores_numbers_and_margin():
    mark = Annotation(1, "title", normalize("NFD", "Hà Nội"), (.35, .05, .65, .10))
    assert header_metadata([mark]) == ("Hà Nội", "")
    assert header_metadata([replace(mark, text="12"), replace(mark, role="composer")]) == ("", "")
    root = score()
    stitcher._metadata(root, [mark])
    stitcher._metadata(root, [replace(mark, text="Later")])
    assert root.xpath("//work-title/text()") == ["Hà Nội"]


@pytest.mark.parametrize("text", ["J = 120", "d=120", "= 120"])
def test_ambiguous_ocr_requires_stem_and_head(text):
    p = page()
    left = 150 if text.startswith("=") else 90
    a = Annotation(3, "tempo", text, (left/800, 100/720, 250/800, 140/720), staff_index=0)
    assert metronome_mark(p, a) is None
    cv2.line(p.gray_clean, (110, 72), (110, 133), 0, 3)
    assert metronome_mark(p, a) is None
    cv2.ellipse(p.gray_clean, (100, 133), (12, 8), -20, 0, 360, 0, -1)
    assert metronome_mark(p, a) == ("quarter", False, 120)
    assert metronome_mark(p, replace(a, text="d = 800")) is None


@pytest.mark.parametrize("reading", ["Ped.", "Led.", "Ted.", "Fed.", "Ped.*"])
def test_pedal_baseline_offsets_broadcast_and_idempotence(monkeypatch, reading):
    p, root = page(), score()
    # Controlled morphology, actual asterisk from the installed SMuFL font.
    cv2.rectangle(p.gray_clean, (100, 510), (168, 551), 0, 6)
    star, _ = cv._glyph("\ue655", 80)
    h, w = star.shape
    p.gray_clean[514:514+h, 462:462+w] = 255-star
    monkeypatch.setattr(cv, "_read", lambda *_: reading)
    cv.restore_symbols(root, p, 2)
    cv.restore_symbols(root, p, 2)
    assert root.xpath("//pedal/@type") == ["start", "stop"]
    assert root.xpath("//direction/staff/text()") == ["2", "2"]
    assert root.xpath("//direction/offset/text()") == ["4"]
    get_musicxml40_schema().assertValid(root)
    perf = ScoreRealizer().realize(etree.tostring(root))
    assert [(c.tick, c.channel, c.value) for c in perf.control_changes if c.controller == 64] == [
        (0, 0, 127), (0, 3, 127), (1920, 0, 0), (1920, 3, 0)]


def test_pedal_rejects_round_dot_or_missing_release(monkeypatch):
    p, root = page(), score()
    cv2.rectangle(p.gray_clean, (100, 510), (168, 551), 0, 6)
    monkeypatch.setattr(cv, "_read", lambda *_: "Led.")
    for radius in (0, 18):
        cv2.circle(p.gray_clean, (440, 530), radius, 0, 4)
        cv.restore_symbols(root, p, 2)
        assert not root.xpath("//pedal")


def test_touching_release_requires_radial_ink_and_a_sustaining_instrument(monkeypatch):
    p, root = page(), score()
    star, _ = cv._glyph("\ue655", 80)
    h, w = star.shape
    cv2.rectangle(p.gray_clean, (185, 510), (254, 551), 0, 6)
    p.gray_clean[555-h:555, 258:258+w] = 255-star
    p.gray_clean[536, 250:268] = 0
    monkeypatch.setattr(cv, "_read", lambda *_: "Ped.*")
    channel = root.find(".//midi-channel")
    channel.text = "10"
    cv.restore_symbols(root, p, 2)
    assert not root.xpath("//pedal")
    channel.text = "1"
    cv.restore_symbols(root, p, 2)
    assert root.xpath("//pedal/@type") == ["start", "stop"]


@pytest.mark.parametrize("direction", ["crescendo", "diminuendo"])
@pytest.mark.parametrize("y", [125, 340, 525])
def test_thin_converging_edges_in_three_bands(direction, y):
    p, root = page(), score()
    x, u = (120, 480) if direction == "crescendo" else (480, 120)
    for delta in (-13, 13):
        cv2.line(p.gray_clean, (x, y), (u, y+delta), 0, 2)
    cv.restore_symbols(root, p, 2)
    assert root.xpath("//wedge/@type") == [direction, "stop"]
    assert root.xpath("//direction/offset/text()") == ["4"]
    get_musicxml40_schema().assertValid(root)


def test_no_wedge_or_dashes_for_slurs_beams_rules_and_unlabeled_dashes(monkeypatch):
    p, root = page(), score()
    cv2.ellipse(p.gray_clean, (300, 350), (120, 20), 0, 180, 360, 0, 3)
    for y in (120, 145):
        cv2.line(p.gray_clean, (100, y), (640, y+10), 0, 6)
    for x in range(180, 680, 38):
        p.gray_clean[530:533, x:x+15] = 0
    monkeypatch.setattr(cv, "_read", lambda *_: "Verse")
    cv.restore_symbols(root, p, 2)
    assert not root.xpath("//wedge|//dashes|//pedal")


@pytest.mark.parametrize("term", ["cresc.", "dim."])
@pytest.mark.parametrize("repeat", [True, False])
def test_dashed_spanner_continues_on_next_system(monkeypatch, term, repeat):
    p, root = page((200, 400, 700, 900), 1140), score(2)
    for y, start in [(340, 480), (840, 200)]:
        for x in range(start, start+280, 38):
            p.gray_clean[y:y+3, x:x+15] = 0
    second = f"({term})" if repeat else ""
    monkeypatch.setattr(cv, "_read", lambda p, box, o: term if box[1] < 500 else second)
    cv.restore_symbols(root, p, 2)
    assert root.xpath("//dashes/@type") == ["start", "continue", "stop"]
    assert root.xpath("//words/text()") == ([term, second] if repeat else [term])
    get_musicxml40_schema().assertValid(root)
    xml = etree.tostring(root)
    perf = ScoreRealizer().realize(xml)
    values = [c.value for c in perf.control_changes if c.controller == 11 and c.channel == 0]
    assert len(values) > 2 and (values[0] < values[-1]) == (term == "cresc.")
    strict = ScoreRealizer(CompilerConfig(mode="strict_quantized")).realize(xml)
    assert not any(c.controller == 11 for c in strict.control_changes)


@pytest.mark.parametrize("direction", ["up", "down", None, "straight"])
@pytest.mark.parametrize("existing", [True, False])
def test_arrow_requires_both_taper_and_wave_and_a_chord(direction, existing):
    p, root = page(), score()
    ink = np.full((160, 80), 255, np.uint8)
    for y in range(35, 140):
        x = 40 + (0 if direction == "straight" else round(3*np.sin(y*.35)))
        cv2.circle(ink, (x, y), 3, 0, -1)
    if direction:
        cv2.fillConvexPoly(ink, np.array([(40, 20), (28, 36), (52, 36)]), 0)
    p.gray_clean[180:340, 30:110] = ink[::-1] if direction == "down" else ink
    cv.restore_symbols(root, p, 2)
    assert not root.xpath("//arpeggiate")
    first = root.find("part/measure/note")
    extra = b"<notations><arpeggiate/></notations>" if existing else b""
    first.addnext(etree.fromstring(
        b"<note><chord/><pitch><step>E</step><octave>4</octave></pitch><duration>2</duration>"
        b"<voice>1</voice><type>quarter</type><staff>1</staff>" + extra +
        b"<!-- imgpos: 120, 290 --></note>"))
    cv.restore_symbols(root, p, 2)
    expected = [direction]*2 if direction in ("up", "down") else []
    assert root.xpath("//arpeggiate/@direction") == expected
    assert len(root.xpath("//arpeggiate")) == (2 if expected else int(existing))
    get_musicxml40_schema().assertValid(root)
