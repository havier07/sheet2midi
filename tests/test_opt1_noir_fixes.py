"""OPT-1. Exercise the raster handed to OMR and the stitched MusicXML."""

from dataclasses import replace
from fractions import Fraction
from io import BytesIO
from pathlib import Path

import cv2
import numpy as np
import pytest
from lxml import etree
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject
from pypdf.generic import NameObject as Name

from backend.pipeline import preprocess as cv
from backend.pipeline.omr.router import OMRRouter
from backend.pipeline.omr.stitcher import apply_page_context, stitch_pages
from backend.pipeline.pdf_triage import TextBox, triage_pdf
from backend.pipeline.realizer import ScoreRealizer
from backend.pipeline.sanitizer import get_musicxml40_schema

NOIR = Path(__file__).parent / "fixtures" / "Noir.pdf"
HEADER = (
    '<attributes><divisions>4</divisions><key><fifths>-1</fifths></key>'
    '<time><beats>4</beats><beat-type>4</beat-type></time><staves>2</staves>'
    '<part-symbol>brace</part-symbol><clef number="1"><sign>G</sign><line>2</line></clef>'
    '<clef number="2"><sign>F</sign><line>4</line></clef></attributes>'
)
REST = '<note><rest/><duration>16</duration><type>whole</type></note>'


def score(*bars):
    measures = "".join(f'<measure number="{i}">{body}</measure>'
                       for i, body in enumerate(bars, 1))
    return ('<score-partwise version="4.0"><part-list><score-part id="P1">'
            '<part-name>Piano</part-name></score-part></part-list>'
            f'<part id="P1">{measures}</part></score-partwise>').encode()


def test_erase_music_watermark_preserves_every_line_and_other_ink():
    image = np.full((400, 600), 255, np.uint8)
    for y in range(150, 231, 20):
        image[y:y+2, 10:-10] = 25
        image[y+2, 10:-10] = 177
    cv2.circle(image, (320, 165), 9, 0, -1)
    image[45:60, 20:100] = 0  # tempo, never erase
    expected = image.copy()
    image[140:244, 180:260:6] = 0
    image[20:30, 270:330] = 0
    image[360:370, 170:430] = 0
    boxes = [TextBox("音乐", (.3, .35, .45, .61)), TextBox("-2-", (.45, .05, .55, .075)),
             TextBox("Copyright", (.25, .9, .75, .925)), TextBox("=88", (0, .1, .2, .2))]
    cv.erase_non_music(image, boxes, [cv.Staff(5, (0, .375, 1, .58))], 20)
    np.testing.assert_array_equal(image, expected)


def test_noir_actual_scan_before_omr_and_tempo():
    source = NOIR if NOIR.exists() else NOIR.parents[2] / "tmp_samples" / "Noir.pdf"
    raw = next(triage_pdf(source))
    assert raw.kind == "scan" and not raw.text_boxes
    page = next(cv.preprocess_pdf(source))
    png = cv2.imdecode(np.frombuffer(OMRRouter._png(page, "homr"), np.uint8),
                       cv2.IMREAD_GRAYSCALE)
    h, w = png.shape
    # Last line of the lower staff of system four intersects the watermark.
    y = round(page.staves[7].source_bbox[3]*h)
    band = png[y-5:y+2, round(.51*w):round(.54*w)]
    assert np.any(band.max(axis=1) < 150)
    assert png[y+2:y+39, round(.51*w):round(.54*w)].min() > 235
    result = etree.fromstring(apply_page_context(score(HEADER + REST), page, "opt1"))
    assert result.xpath("part/measure[1]//metronome/beat-unit/text()") == ["quarter"]
    assert result.xpath("part/measure[1]//metronome/per-minute/text()") == ["88"]
    assert result.xpath("//sound/@tempo") == ["88"]


def _vector():
    writer = PdfWriter()
    page = writer.add_blank_page(300, 200)
    font = DictionaryObject({Name("/Type"): Name("/Font"), Name("/Subtype"): Name("/Type1"),
                             Name("/BaseFont"): Name("/Helvetica")})
    page[Name("/Resources")] = DictionaryObject({
        Name("/Font"): DictionaryObject({Name("/F"): writer._add_object(font)})})
    content = " ".join(f"10 {y} m 290 {y} l S" for y in range(80, 101, 5))
    content += (" BT /F 10 Tf 130 87 Td (Watermark) Tj ET"
                " BT /F 10 Tf 130 170 Td (-3-) Tj ET"
                " BT /F 7 Tf 42 106 Td (=88) Tj ET"
                " 32 104 6 4 re f 37 105 1 15 re f")
    stream = DecodedStreamObject()
    stream.set_data(content.encode())
    page[Name("/Contents")] = writer._add_object(stream)
    buf = BytesIO()
    writer.write(buf)
    return buf.getvalue()


def test_vector_skips_scan_filters_and_keeps_glyph(monkeypatch):
    def fail(*args, **kwargs):
        pytest.fail("Expensive scan filter on vector input")

    for name in ("_uvdoc", "_deskew", "flatten_background", "sauvola_threshold", "wolf_threshold"):
        monkeypatch.setattr(cv, name, fail)
    data = _vector()
    raw = next(triage_pdf(data))
    assert any(b.text.strip() == "Watermark" for b in raw.text_boxes)
    page, = cv.preprocess_pdf(data)
    assert page.source_kind == "vector" and 18 <= page.staffspace <= 22
    h, w = page.gray_clean.shape
    assert page.gray_clean[round(.08*h):round(.17*h)].min() > 230
    assert page.gray_clean[round(.557*h):round(.568*h), round(.42*w):round(.62*w)].min() > 230
    assert page.gray_clean[round(.4*h):round(.49*h), round(.1*w):round(.13*w)].min() < 50
    root = etree.fromstring(apply_page_context(score(REST), page, "vector"))
    assert root.xpath("//metronome/beat-unit/text()") == ["quarter"]
    assert root.xpath("//sound/@tempo") == ["88"]


def beat_page(unit, dot, text):
    image = np.full((300, 600), 255, np.uint8)
    image[150:231:20, 30:570] = 0
    if unit:
        cv2.ellipse(image, (100, 124), (12, 8), -20, 0, 360, 0, 3 if unit == "half" else -1)
        cv2.line(image, (110, 123), (110, 60), 0, 3)
        if unit == "eighth":
            cv2.polylines(image, [np.array([(110, 60), (123, 79), (124, 89)])], False, 0, 5)
        if dot:
            cv2.circle(image, (129, 124), 4, 0, -1)
    return cv.RestoredPage(image, image.copy(), (cv.Staff(5, (.05, .5, .95, .77)),),
                           20, "vector", 0, False, False, 0, "none", 0,
                           (TextBox(text, (.24, .32, .38, .4)),))


@pytest.mark.parametrize("unit,dot,text,qpm", [
    ("quarter", False, "=88", "88"), ("half", False, "= 88", "176"),
    ("eighth", False, "= 97", "48.5"), ("quarter", True, "=88", "132"),
    ("half", True, "= 88", "264"), ("eighth", True, "= 97", "72.75"),
    (None, False, "BPM 88", "88"), (None, False, "88 bpm", "88"),
    (None, False, "= 88", "88"),
])
def test_beat_unit_dot_sound_and_midi_tempo(unit, dot, text, qpm):
    page = beat_page(unit, dot, text)
    xml = apply_page_context(score(REST), page, "glyph")
    # Reapplying context must not duplicate a tempo supplied by another engine.
    root = etree.fromstring(apply_page_context(xml, page, "glyph"))
    get_musicxml40_schema().assertValid(root)
    assert root.xpath("//metronome/beat-unit/text()") == [unit or "quarter"]
    assert len(root.xpath("//beat-unit-dot")) == int(dot)
    assert root.xpath("//sound/@tempo") == [qpm]
    assert ScoreRealizer().realize(xml).tempo_map[0].us_per_qn == round(60_000_000/Fraction(qpm))


def test_tempo_follows_system_and_horizontal_measure():
    page = beat_page(None, False, "= 88")
    page = replace(page, staves=(cv.Staff(5, (.05, .02, .95, .2)), *page.staves),
                   text_boxes=(TextBox("= 88", (.61, .32, .76, .4)),))
    xml = score(REST, '<print new-system="yes"/>' + REST, REST)
    root = etree.fromstring(apply_page_context(xml, page, "second"))
    assert root.xpath("//measure[.//metronome]/@number") == ["3"]


def test_repeated_page_headers_vanish_but_mid_measure_changes_survive():
    def change(sign, line):
        return ('<attributes><clef number="2">'
                f"<sign>{sign}</sign><line>{line}</line></clef></attributes>")

    first = score(HEADER + REST, REST)
    second = score(HEADER + REST, REST + change("F", 4))
    third = score(HEADER + REST, REST + change("G", 2), REST + change("F", 4))
    root = etree.fromstring(stitch_pages([first, second, third]))
    get_musicxml40_schema().assertValid(root)
    assert root.xpath("//measure[attributes]/@number") == ["1", "6", "7"]
    assert root.xpath("//clef[@number='2']/sign/text()") == ["F", "G", "F"]
    assert len(root.xpath("//measure/note/following-sibling::attributes/clef")) == 2
    assert len(root.xpath("//time")) == len(root.xpath("//key")) == 1


def test_actual_key_meter_and_octave_changes_and_unrelated_attributes():
    changed = ('<attributes><key><fifths>2</fifths></key>'
               '<time><beats>6</beats><beat-type>8</beat-type></time>'
               '<clef number="1"><sign>G</sign><line>2</line>'
               '<clef-octave-change>-1</clef-octave-change></clef>'
               '<transpose><chromatic>2</chromatic></transpose></attributes>')
    root = etree.fromstring(stitch_pages([score(HEADER+REST, changed+REST, changed+REST)]))
    assert root.xpath("//fifths/text()") == ["-1", "2"]
    assert root.xpath("//beats/text()") == ["4", "6"]
    assert root.xpath("//clef-octave-change/text()") == ["-1"]
    assert len(root.xpath("//transpose")) == 2


def test_missing_header_on_an_ordinary_page_is_inherited_without_reprinting():
    root = etree.fromstring(stitch_pages([score(HEADER + REST), score(REST)]))
    assert not root.xpath("part/measure[2]/attributes")


def test_printed_mark_without_sound_gets_one_tempo_command():
    printed = ("<direction><direction-type><metronome><beat-unit>quarter</beat-unit>"
               "<per-minute>88</per-minute></metronome></direction-type></direction>")
    page = beat_page(None, False, "88 BPM")
    root = etree.fromstring(apply_page_context(score(printed+REST), page, "tempo"))
    get_musicxml40_schema().assertValid(root)
    assert len(root.xpath("//metronome")) == 1
    assert root.xpath("//sound/@tempo") == ["88"]


def test_local_moments_and_wolf_against_direct_windows():
    gray = np.random.default_rng(83).integers(20, 235, (72, 84), dtype=np.uint8)
    padded = np.pad(gray, 7, mode="reflect")
    windows = np.lib.stride_tricks.sliding_window_view(padded, (15, 15))
    mean = windows.mean(axis=(2, 3))
    std = windows.std(axis=(2, 3))
    actual_mean, actual_std = cv._moments(gray, 15)
    np.testing.assert_allclose(actual_mean, mean, atol=1e-4)
    np.testing.assert_allclose(actual_std, std, atol=1e-4)
    limit = mean + .5*(std/std.max()-1)*(mean-gray.min())
    np.testing.assert_array_equal(cv.wolf_threshold(gray, 6), np.where(gray < limit, 0, 255))
