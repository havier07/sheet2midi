"""OPT-2. Exercise page-local evidence and exact MusicXML through Verovio."""
from dataclasses import replace
from fractions import Fraction
from pathlib import Path

import cv2
import numpy as np
import pytest
from lxml import etree

from backend.pipeline._mei_bridge import build_bridge
from backend.pipeline.cv_verifier import image_position, rebase_strip, verify_page
from backend.pipeline.ingestion import parse_musicxml
from backend.pipeline.omr._notation import _glyph
from backend.pipeline.omr.stitcher import stitch_pages
from backend.pipeline.preprocess import RestoredPage, Staff, preprocess_pdf
from backend.pipeline.realizer import ScoreRealizer
from backend.pipeline.sanitizer import DeterministicSanitizer, repair_omr
from backend.pipeline.unfolder import ScoreUnfolder


def score(*bars, divisions=12):
    header = (f"<attributes><divisions>{divisions}</divisions><time><beats>4</beats>"
              "<beat-type>4</beat-type></time></attributes>")
    body = "".join(f'<measure number="{i}">{header if i == 1 else ""}{bar}</measure>'
                   for i, bar in enumerate(bars, 1))
    return ('<score-partwise version="4.0"><identification><encoding><software>homr</software>'
            '</encoding></identification><part-list><score-part id="P1"><part-name>Piano</part-name>'
            f'</score-part></part-list><part id="P1">{body}</part></score-partwise>').encode()


def note(x=None, *, y=110, step="C", d=12, kind="quarter", grace=False,
         chord=False, ratio=False, beams=(), mark="", tie=""):
    start = ("<grace/>" if grace else "") + ("<chord/>" if chord else "")
    dur = "" if grace else f"<duration>{d}</duration>"
    mod = ("<time-modification><actual-notes>3</actual-notes><normal-notes>2</normal-notes>"
           "</time-modification>" if ratio else "")
    lines = "".join(f'<beam number="{i}">{value}</beam>' for i, value in enumerate(beams, 1))
    ties = f'<tie type="{tie}"/>' if tie else ""
    symbols = (f'<tuplet type="{mark}"/>' if mark else "") + (f'<tied type="{tie}"/>' if tie else "")
    notation = f"<notations>{symbols}</notations>" if symbols else ""
    pos = "" if x is None else f"<!-- imgpos: {x}, {y} -->"
    return (f"<note>{start}<pitch><step>{step}</step><octave>4</octave></pitch>{dur}{ties}"
            f"<voice>1</voice><type>{kind}</type>{mod}<staff>1</staff>{lines}{notation}{pos}</note>")


def raster():
    gray = np.full((240, 640), 255, np.uint8)
    gray[80:161:20, :] = 0
    return RestoredPage(gray, gray.copy(), (Staff(5, (0, 1/3, 1, 2/3)),),
                        20, "screenshot", 0, False, False, 0, "none", 0)


def draw(page, x, *, small=False, slash=False):
    size = (7, 6) if small else (13, 10)
    gray = page.gray_clean
    cv2.ellipse(gray, (x, 110), size, -18, 0, 360, 0, -1)
    stem = x + size[0]-1
    cv2.line(gray, (stem, 110), (stem, 66), 0, 2)
    cv2.line(gray, (stem, 66), (stem+14, 81), 0, 3)
    if slash:
        cv2.line(gray, (stem-8, 97), (stem+14, 75), 0, 2)


def verified(data, page):
    root = parse_musicxml(data)
    log = repair_omr(root, verify_page(root, page))
    sanitizer = DeterministicSanitizer()
    result = sanitizer.sanitize(etree.tostring(root))
    return etree.fromstring(result), log, sanitizer


def total(bar):
    div = int(bar.findtext("attributes/divisions"))
    return sum(Fraction(n.findtext("duration"))/div
               for n in bar.xpath("note[not(chord) and not(grace)]"))


@pytest.mark.parametrize("divisions", [1, 12])
def test_six_quarters_exact_triplets_and_rewind(divisions):
    raw = score(note(d=divisions)*6 + f"<backup><duration>{6*divisions}</duration></backup>"
                + note(d=4*divisions, kind="whole").replace("<voice>1", "<voice>2"),
                divisions=divisions)
    sanitizer = DeterministicSanitizer()
    xml = sanitizer.sanitize(raw, omr=True)
    bar = etree.fromstring(xml).find("part/measure")
    assert not sanitizer.rhythm_warning
    assert total(bar) == 8
    assert int(bar.findtext("backup/duration")) == 4*int(bar.findtext("attributes/divisions"))
    assert bar.xpath("note/time-modification/actual-notes/text()") == ["3"]*6
    assert bar.xpath("note/time-modification/normal-notes/text()") == ["2"]*6
    assert bar.xpath('.//tuplet[@number="1" and @bracket="yes"]/@type') == ["start", "stop"]*2
    assert sanitizer.sanitize(xml, omr=True) == xml


def test_duplicated_chord_markers_survive_as_two_visible_mei_brackets():
    body = "".join(note(d=8, ratio=True, mark=mark) +
                   note(d=8, step="E", chord=True, ratio=True, mark=mark)
                   for mark in ["start", "", "stop"]*2)
    clean = DeterministicSanitizer().sanitize(score(body))
    root = etree.fromstring(clean)
    assert total(root.find("part/measure")) == 4
    assert not root.xpath("//note[chord]//tuplet")
    mei = etree.fromstring(build_bridge(clean).mei)
    groups = mei.xpath('//*[local-name()="tuplet" and @bracket.visible="true" and @num="3"]')
    assert [len(g.findall("{*}chord")) for g in groups] == [3, 3]


@pytest.mark.parametrize("partial", [True, False])
def test_incomplete_or_double_beamed_triplet(partial):
    if partial:
        run = (note(d=4, kind="eighth", ratio=True, beams=["begin"], mark="start")
               + "<forward><duration>6</duration></forward>" + note(grace=True, kind="eighth")
               + note(d=4, kind="eighth", ratio=True, beams=["continue"], mark="stop")
               + note(d=6, kind="eighth", beams=["end"]))
        lower = ("<backup><duration>56</duration></backup><forward><duration>8</duration></forward>"
                 + note(d=48, kind="whole").replace("<voice>1", "<voice>5"))
    else:
        run = "".join(note(d=2, kind="16th", ratio=True, beams=[beam]*2, mark=mark)
                      for beam, mark in zip(["begin", "continue", "end"], ["start", "", "stop"]))
        lower = ""
    sanitizer = DeterministicSanitizer()
    root = etree.fromstring(sanitizer.sanitize(score(note() + run + note()*2 + lower), omr=True))
    assert not sanitizer.rhythm_warning
    assert root.xpath("//note[beam]/type/text()") == ["eighth"]*3
    assert root.xpath("//note[beam]/duration/text()") == ["4"]*3
    assert root.xpath("//beam/@number") == ["1"]*3
    assert not root.xpath("//forward")
    assert root.xpath("//note[beam='end']/notations/tuplet/@type") == ["stop"]


def test_slash_requires_crossing_stroke_and_shortens_midi():
    page = raster()
    for x in (85, 215, 345):
        draw(page, x, small=True, slash=x != 215)
    graces = "".join(note(x, grace=True, kind="eighth") for x in (85, 215, 345))
    root, _, _ = verified(score(graces + note()*4), page)
    assert [g.get("slash") for g in root.iter("grace")] == ["yes", None, "yes"]
    perf = ScoreRealizer().realize(ScoreUnfolder().unfold(etree.tostring(root)))
    assert [n.end_tick-n.start_tick for n in perf.notes if n.is_grace] == [60, 120, 60]


@pytest.mark.parametrize("extra", [6, 12])
def test_small_head_requires_exact_duration(extra):
    page = raster()
    for x in (85, 215, 345, 475, 575):
        draw(page, x, small=x == 215)
    body = note(85) + note(215, d=6, kind="eighth") + note(345) + note(475)
    root, _, sanitizer = verified(score(body + note(575, d=extra)), page)
    assert not sanitizer.rhythm_warning
    assert total(root.find("part/measure")) == 4
    assert len(root.xpath("//note[not(duration)]/grace[@slash='yes']")) == int(extra == 12)


def test_phantom_removal_and_grace_does_not_steal_barline_tie(caplog):
    page = raster()
    for x in (85, 215, 475, 575):
        draw(page, x)
    body = (note(85) + note(215) + note(345, d=6, kind="eighth") + note(475)
            + note(575, tie="start") + note(575, chord=True, tie="start"))
    following = note(grace=True, kind="eighth", tie="stop") + note(tie="stop") + note()*3
    with caplog.at_level("INFO"):
        root, log, sanitizer = verified(score(body, following), page)
    assert "PHANTOM_NOTE_REMOVED" in caplog.text and len(log) == 1
    assert not sanitizer.rhythm_warning
    assert not root.xpath("//note[grace or chord]//tie | //note[grace or chord]//tied")
    assert root.xpath("//tie/@type") == ["start", "stop"]
    timeline = ScoreUnfolder().unfold(etree.tostring(root))
    assert [len(n.tied_visual_segments) for n in timeline.notes if n.tied_visual_segments] == [2]


@pytest.mark.parametrize("count", [3, 5, 6, 7])
def test_digit_and_bracket_override_an_ambiguous_partition(count):
    page = raster()
    gray = page.gray_clean
    glyph = _glyph(chr(0xE880+count), 80)[0]
    gray[16:42, 309:331] = 255-cv2.resize(glyph, (22, 26), interpolation=cv2.INTER_AREA)
    for a, b in ((100, 303), (540, 337)):
        cv2.line(gray, (a, 29), (b, 29), 0, 2)
        cv2.line(gray, (a, 29), (a, 40), 0, 2)
    group = "".join(note(round(x)) for x in np.linspace(110, 530, count))
    root = parse_musicxml(score(group + (note()*2 if count == 3 else "")))
    ev = verify_page(root, page)
    assert list(ev.tuplet_hints.values()) == [count]
    repair_omr(root, ev)
    assert root.xpath("//actual-notes/text()") == [str(count)]*count
    assert total(root.find("part/measure")) == 4


def test_native_and_ambiguous_or_implicit_bars_are_preserved():
    data = score(note()*6)
    assert b"time-modification" not in DeterministicSanitizer().sanitize(data)
    for raw in (data.replace(b'<measure ', b'<measure implicit="yes" '),
                score(note()*4 + note(d=6, kind="eighth"))):
        sanitizer = DeterministicSanitizer()
        xml = sanitizer.sanitize(raw, omr=True)
        assert b"time-modification" not in xml and sanitizer.rhythm_warning


def test_noir_scan_brackets_and_slash_with_displaced_homr_coordinates():
    # Raw engine coordinates only. No dependency on a local tmp_out tree.
    pages = preprocess_pdf(Path(__file__).parent / "fixtures" / "Noir.pdf")
    next(pages)
    page = next(pages)
    pages.close()
    positions = [(1077, 2788), (1176, 2775), (1269, 2808),
                 (1392, 2793), (1498, 2800), (1572, 2805)]
    raw = score("".join(note(x, y=y) for x, y in positions),
                note(1449, y=1085, kind="eighth", grace=True) + note()*4)
    root = parse_musicxml(raw)
    ev = verify_page(root, page)
    assert list(ev.tuplet_hints.values()) == [3, 3]
    assert root.xpath("//grace/@slash") == ["yes"]


def test_recovered_strip_and_blank_watermark_preserve_other_onsets():
    data = score(note(85) + note(215) + note(345) + note(475))
    strip = parse_musicxml(rebase_strip(data, 200))
    assert image_position(strip.find(".//note")) == (85, 310)
    page = replace(raster(), watermark_boxes=((.49, .42, .56, .52),))
    for x in (85, 215, 475):
        draw(page, x)
    clean, log, sanitizer = verified(data, page)
    assert log == [{"action": "PHANTOM_NOTE_REMOVED", "measure": "1"}]
    assert clean.xpath('//note[3][@print-object="no"]/rest')
    assert not sanitizer.rhythm_warning
    assert total(clean.find("part/measure")) == 4


def test_correct_sounding_duration_missing_only_tuplet_notation():
    raw = score(note(d=8, ratio=True)*6)
    root = parse_musicxml(raw)
    ev = verify_page(root, raster())
    heads = root.findall("part/measure/note")
    ev.tuplet_hints = {heads[0]: 3, heads[3]: 3}
    repair_omr(root, ev)
    assert root.xpath('//tuplet[@bracket="yes"]/@type') == ["start", "stop"]*2
    assert root.xpath("//duration/text()") == ["8"]*6


def test_legitimate_delayed_entrance_and_unmarked_grace_are_unchanged():
    page = raster()
    draw(page, 85, small=True, slash=True)
    grace = note(85, grace=True).replace("<grace/>", '<grace slash="no"/>')
    raw = score(grace + note()*4 + "<backup><duration>48</duration></backup>"
                + "<forward><duration>12</duration></forward>"
                + note().replace("<voice>1", "<voice>2")*3)
    clean, _, sanitizer = verified(raw, page)
    assert not sanitizer.rhythm_warning
    assert clean.xpath("//grace/@slash") == ["no"]
    assert clean.xpath("//forward/duration/text()") == ["12"]


def test_partial_correction_preserves_unison_and_reports_uncertain_half_beat():
    eighth = note(d=6, kind="eighth")
    upper = eighth + "<forward><duration>12</duration></forward>" + note() + note(step="D") + note()*2
    lower = ("<forward><duration>8</duration></forward>" + note()
             + "<forward><duration>10</duration></forward>" + note(step="D") + note()*2)
    lower = lower.replace("<voice>1", "<voice>5").replace("<staff>1", "<staff>2")
    data = score(upper + "<backup><duration>66</duration></backup>" + lower)
    sanitizer = DeterministicSanitizer()
    clean = sanitizer.sanitize(data, omr=True)
    events = ScoreUnfolder().unfold(clean).events
    assert [e.onset_q for e in events if e.node.findtext("pitch/step") == "D"] == [Fraction(3, 2)]*2
    assert [w["actual_q"] for w in sanitizer.sanitization_log if w.get("rhythm_warning")] == ["9/2"]*2


def test_weak_slash_requires_same_score_consensus_across_pages():
    page1 = score(note(grace=True) + note()*4)
    page2 = score((note(grace=True) + note())*4)
    result = stitch_pages([page1, page2], slash_votes=[{0: .72}, {i: .96 for i in range(4)}])
    assert etree.fromstring(result).xpath("//grace/@slash") == ["yes"]*5
    other = stitch_pages([page1], slash_votes=[{0: .72}])
    assert not etree.fromstring(other).xpath("//grace/@slash")

