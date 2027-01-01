"""OPT-5. Independent visual evidence, exact rewinds and Verovio tie endpoints."""
from fractions import Fraction
from itertools import islice
from pathlib import Path

import cv2
import numpy as np
import pytest
from lxml import etree

from backend.pipeline._mei_bridge import build_bridge
from backend.pipeline._rhythm import RhythmEvidence, _lanes
from backend.pipeline.cv_verifier import verify_page
from backend.pipeline.preprocess import RestoredPage, preprocess_pdf
from backend.pipeline.sanitizer import DeterministicSanitizer, repair_omr


def score(*bars, divisions=12):
    root = etree.fromstring(
        '<score-partwise version="4.0"><identification><encoding><software>homr</software>'
        '</encoding></identification><part-list><score-part id="P1"><part-name>Piano</part-name>'
        '</score-part></part-list><part id="P1"/></score-partwise>')
    for i, content in enumerate(bars, 1):
        m = etree.SubElement(root.find("part"), "measure", number=str(i))
        if i == 1:
            m.append(etree.fromstring(f"<attributes><divisions>{divisions}</divisions><time>"
                                      "<beats>4</beats><beat-type>4</beat-type></time>"
                                      "<staves>2</staves></attributes>"))
        m.extend(content)
    return root


def note(staff=1, duration=12, *, step="C", xy=None, member=False, beam=None):
    kind = {3: "16th", 4: "eighth", 6: "eighth", 8: "quarter", 12: "quarter",
            24: "half", 48: "whole"}[duration]
    pitch = f"<pitch><step>{step}</step><octave>{5-staff}</octave></pitch>" if step else "<rest/>"
    chord = "<chord/>" if member else ""
    n = etree.fromstring(f"<note>{chord}{pitch}<duration>{duration}</duration>"
                         f"<voice>{1 if staff == 1 else 5}</voice><type>{kind}</type>"
                         f"<staff>{staff}</staff></note>")
    if duration in (4, 8):
        n.find("type").addnext(etree.fromstring(
            "<time-modification><actual-notes>3</actual-notes>"
            "<normal-notes>2</normal-notes></time-modification>"))
    if beam:
        for i in ("1", "2"):
            etree.SubElement(n, "beam", number=i).text = beam
    if xy:
        n.append(etree.Comment(f" imgpos: {xy[0]}, {xy[1]} "))
    return n


def move(d, tag="backup"):
    return etree.fromstring(f"<{tag}><duration>{d}</duration></{tag}>")


def grand_staff(upper=12, lower=12):
    chords = []
    for staff, duration, y in ((1, upper, 320), (2, lower, 560)):
        for x in (359, 422, 474):
            chords.extend((note(staff, duration, xy=(x, y)),
                           note(staff, duration, step="E", member=True)))
        if staff == 1:
            chords.extend([note(1, 24), move(3*upper+24)])
        else:
            chords.extend([note(2), note(2, step=None)])
    return score(chords)


def heads(root, staff):
    return root.xpath("//note[not(chord) and staff=$s]", s=str(staff))


def test_sloping_brackets_real_pdf_recover_both_hands_through_verovio():
    pages = preprocess_pdf(next((Path(__file__).parent / "fixtures").glob("C*.pdf")), prefetch=False)
    try:
        page = next(islice(pages, 2, 3))
    finally:
        pages.close()
    root = grand_staff()
    evidence = verify_page(root, page)
    assert evidence.tuplet_hints == {heads(root, 1)[0]: 3, heads(root, 2)[0]: 3}
    assert len(repair_omr(root, evidence)) == 2
    clean = DeterministicSanitizer().sanitize(etree.tostring(root))
    assert clean == DeterministicSanitizer().sanitize(clean)
    m = etree.fromstring(clean).find("part/measure")
    assert [lane[4] for lane in _lanes(m, Fraction(12))] == [4, 4]
    assert m.findtext("backup/duration") == "48"
    assert m.xpath("note[duration=8]/time-modification/actual-notes/text()") == ["3"]*12
    assert not m.xpath("note[chord]//tuplet")
    mei = etree.fromstring(build_bridge(clean).mei)
    groups = mei.findall(".//{*}tuplet[@bracket.visible='true'][@num='3']")
    assert [len(t.findall("{*}chord")) for t in groups] == [3, 3]
    # Removing just one physical bracket must not let the other vote twice.
    page.gray_clean[478:521, 320:520] = 255
    root = grand_staff()
    ev = verify_page(root, page)
    assert ev.tuplet_hints == {heads(root, 1)[0]: 3}
    assert not repair_omr(root, ev)


@pytest.mark.parametrize("upper,lower", [(8, 12), (12, 8), (8, 8)])
def test_correct_ratios_are_not_retimed(upper, lower):
    root = grand_staff(upper, lower)
    ev = RhythmEvidence(tuplet_hints={heads(root, i)[0]: 3 for i in (1, 2)})
    log = repair_omr(root, ev)
    assert len(log) == (upper == 12) + (lower == 12)
    assert root.xpath("//note[duration=8]/time-modification/normal-notes/text()") == ["2"]*12
    assert root.xpath('//tuplet[@number="1" and @bracket="yes"]/@type') == ["start", "stop"]*2


@pytest.mark.parametrize("case", ["none", "offset", "one", "mixed", "meter", "partial",
                                  "ambiguous", "five_unmarked"])
def test_reject_incomplete_or_conflicting_staff_evidence(case):
    root = grand_staff()
    a, b = heads(root, 1), heads(root, 2)
    ev = RhythmEvidence(tuplet_hints={a[0]: 3, b[0]: 3})
    if case == "none":
        ev.tuplet_hints.clear()
    elif case == "offset":
        ev.tuplet_hints = {a[0]: 3, b[1]: 3}
    elif case == "one":
        del ev.tuplet_hints[b[0]]
    elif case == "mixed":
        a[1].find("type").text = "half"
    elif case == "meter":
        root.find(".//beats").text = root.find(".//beat-type").text = "2"
    elif case == "partial":
        root.find(".//backup/duration").text = "48"
    else:
        a[-1].addnext(note())
        a[-1].find("duration").text = "12"
        a[-1].find("type").text = "quarter"
        if case == "ambiguous":
            ev.tuplet_hints.update({a[1]: 3, b[1]: 3})
        else:
            ev.tuplet_hints.clear()
    before = etree.tostring(root)
    assert not repair_omr(root, ev)
    assert etree.tostring(root) == before


@pytest.mark.parametrize("measure,upper", [
    (8, [4, 4, 4, 6, 6, 12, 6, 6, 6]), (10, [4, 4, 4, 6, 12, 6, 6, 6, 6]),
    (22, [6, 6, 6, 6, 6, 4, 4, 4, 6, 6]), (32, [6, 6, 6, 6, 6, 4, 4, 4, 12]),
    (34, [12, 6, 6, 6, 4, 4, 4, 12]), (38, [4, 4, 4, 6, 6, 12, 6, 6, 6]),
])
def test_noir_preserves_nine_halves_and_forward(measure, upper):
    lower = [12, 12, 12, 6, 6] if measure == 32 else [12]*4
    root = score([*(note(1, d) for d in upper), move(54), move(6, "forward"),
                  *(note(2, d) for d in lower)])
    m = root.find("part/measure")
    m.set("number", str(measure))
    ev = RhythmEvidence(tuplet_hints={heads(root, i)[0]: 3 for i in (1, 2)})
    before = etree.tostring(root)
    assert not repair_omr(root, ev)
    assert etree.tostring(root) == before
    assert [lane[4] for lane in _lanes(m, Fraction(12))] == [Fraction(9, 2)]*2


@pytest.mark.parametrize("beams,missing,corrected", [(1, True, True), (2, True, False),
                                                      (0, True, False), (1, False, False),
                                                      ("detached", True, False)])
def test_beam_requires_duration_and_pixels(beams, missing, corrected):
    gray = np.full((520, 520), 255, np.uint8)
    for x, y in [(100, 150), (200, 140)]:
        cv2.line(gray, (x, y), (x, 235), 0, 2)
    for i in range(1 if beams == "detached" else beams):
        cv2.line(gray, (100, 150+17*i), (200, 140+17*i), 0, 9)
    if beams == "detached":
        gray[130:160, 110:128] = 255
    page = RestoredPage(gray, gray, (), 20, "camera", 0, False, False, 0, "none", 0)
    body = [note(1, 3, xy=(100, 230), beam="begin"), note(1, 3, step="E", member=True),
            note(1, 3, xy=(200, 230), beam="end"), note(), note(1, 24)]
    if not missing:
        body.append(note(1, 6))
    root = score(body + [move(42 if missing else 48), note(2, 48)])
    before = etree.tostring(root)
    log = repair_omr(root, verify_page(root, page))
    if corrected:
        assert [r["action"] for r in log] == ["BEAM_LEVEL_CORRECTED"]
        assert root.xpath("//beam/@number") == ["1", "1"]
        assert root.xpath("//note[type='eighth']/duration/text()") == ["6"]*3
        assert root.findtext(".//backup/duration") == "48"
    else:
        assert etree.tostring(root) == before


def mark(n, tag, kind, **attrs):
    if tag == "tie":
        n.find("duration").addnext(etree.Element(tag, type=kind, **attrs))
    else:
        parent = n.find("notations")
        if parent is None:
            parent = etree.SubElement(n, "notations")
        etree.SubElement(parent, tag, type=kind, **attrs)


def test_tie_chain_across_systems_and_chord_keeps_both_segments():
    first, middle, last = [[note(1, 48), note(1, 48, step="E", member=True)] for _ in range(3)]
    for a, b, c in zip(first, middle, last, strict=True):
        mark(a, "tie", "start")
        mark(b, "tied", "start")
        mark(b, "tied", "stop")
        mark(c, "tied", "stop")
    root = score(first, [etree.Element("print", {"new-system": "yes"}), *middle], last)
    clean = DeterministicSanitizer().sanitize(etree.tostring(root))
    root = etree.fromstring(clean)
    for n in root.iter("note"):
        assert n.xpath("tie/@type") == n.xpath("notations/tied/@type")
    for n in root.xpath("//measure[2]/note"):
        assert n.xpath("notations/tied/@type") == ["stop", "start"]
        n.find("notations").insert(0, n.find("notations/tied[@type='start']"))
    for data in (clean, etree.tostring(root)):  # also accept previously cached scores
        bridge = build_bridge(data)
        mei = etree.fromstring(bridge.mei)
        ids = [bridge.mei_ids[n.get("id")] for n in root.iter("note")]
        assert {(t.get("startid"), t.get("endid")) for t in mei.iter("{*}tie")} == {
            ("#"+a, "#"+b) for a, b in zip(ids, ids[2:])}
        assert len(mei.findall(".//{*}tie")) == 4


def test_only_duplicate_slur_and_conflicting_arc_sides_are_removed():
    a, b, c, d = note(), note(), note(step="E"), note(step="F")
    mark(a, "tied", "start", orientation="over")
    mark(b, "tied", "stop", placement="below")
    mark(a, "slur", "start")
    mark(b, "slur", "stop")
    mark(a, "slur", "start", number="2", placement="above")
    mark(c, "slur", "stop", number="2")
    root = etree.fromstring(DeterministicSanitizer().sanitize(etree.tostring(score([a, b, c, d]))))
    assert root.xpath("//slur/@number") == ["2", "2"]
    assert root.xpath("//slur/@placement") == ["above"]
    assert not root.xpath("//tied/@placement | //tied/@orientation")
    assert root.xpath("//tied/@type") == root.xpath("//tie/@type") == ["start", "stop"]
