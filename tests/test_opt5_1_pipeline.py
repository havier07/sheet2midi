"""OPT-5.1. Exercise the reloaded MEI and the actual SVG glyphs."""
from collections import deque
from fractions import Fraction as Q
from pathlib import Path

import cv2
import numpy as np
from lxml import etree as E

from backend.pipeline import cv_symbols as cv
from backend.pipeline._mei_bridge import _toolkit, build_bridge
from backend.pipeline.preprocess import preprocess_pdf
from backend.pipeline.sanitizer import DeterministicSanitizer, _set_ties
from backend.pipeline.unfolder import _read_part


def _score():
    return E.fromstring(
        '<score-partwise version="4.0"><part-list><score-part id="P1">'
        '<part-name>Piano</part-name></score-part></part-list><part id="P1"/></score-partwise>')


def _bar(root):
    part = root.find("part")
    bar = E.SubElement(part, "measure", number=str(len(part)+1))
    if len(part) == 1:
        bar.append(E.fromstring(
            "<attributes><divisions>12</divisions><key><fifths>2</fifths></key>"
            "<time><beats>4</beats><beat-type>4</beat-type></time>"
            "<staves>2</staves><clef number='1'><sign>G</sign><line>2</line></clef>"
            "<clef number='2'><sign>F</sign><line>4</line></clef></attributes>"))
    return bar


def _note(bar, name, units, staff=1, *, member=False, xy=None):
    note = E.SubElement(bar, "note")
    if member:
        E.SubElement(note, "chord")
    if name:
        pitch = E.SubElement(note, "pitch")
        E.SubElement(pitch, "step").text = name[0]
        if "#" in name:
            E.SubElement(pitch, "alter").text = "1"
        E.SubElement(pitch, "octave").text = name[-1]
    else:
        E.SubElement(note, "rest")
    E.SubElement(note, "duration").text = str(units)
    E.SubElement(note, "voice").text = "1" if staff == 1 else "5"
    E.SubElement(note, "type").text = {6: "eighth", 12: "quarter", 24: "half", 48: "whole"}[units]
    E.SubElement(note, "staff").text = str(staff)
    if xy:
        note.append(E.Comment(f" imgpos: {xy[0]}, {xy[1]} "))
    return note


def _rewind(bar):
    E.SubElement(E.SubElement(bar, "backup"), "duration").text = "48"


def _render(score):
    sanitizer = DeterministicSanitizer()
    clean = sanitizer.sanitize(E.tostring(score))
    assert not any(row.get("rhythm_warning") for row in sanitizer.sanitization_log)
    bridge = build_bridge(clean, omr=True)
    tk = _toolkit()
    pages = [E.fromstring(tk.renderToSVG(i+1).encode()) for i in range(tk.getPageCount())]
    groups = {g.get("id"): g for page in pages for g in page.iter("{*}g") if g.get("id")}
    return E.fromstring(bridge.mei), groups, pages


def _svg(groups, node):
    return groups[node.get("{http://www.w3.org/XML/1998/namespace}id")]


def test_twelve_up_arrows_and_one_visible_tempo(monkeypatch):
    score = _score()
    for i in range(12):
        m = _bar(score)
        if not i:
            m.append(E.fromstring(
                '<direction><direction-type><metronome><beat-unit>quarter</beat-unit>'
                '<per-minute>120</per-minute></metronome></direction-type>'
                '<sound tempo="120"/></direction>'))
        for j, pitch in enumerate(("G5", "D5", "B5") if i % 3 == 0 else ("E5", "C#5", "A4")):
            n = _note(m, pitch, 48, member=j > 0, xy=(120, 150+j*30))
            if i % 3 and j == 0:
                E.SubElement(E.SubElement(n, "notations"), "arpeggiate")
        _rewind(m)
        _note(m, "G2", 48, 2)
    # OPT-4 tests the arrow detector separately. Here inject its vote into
    # both clean chords and chords with a pre-existing directionless mark.
    monkeypatch.setattr(cv, "_arrow", lambda *args: "up")
    gray = np.full((300, 300), 255, dtype=np.uint8)
    for bar in _read_part(score.find("part")):
        cv._arpeggios(bar.events, gray, 20)
    assert score.xpath("//arpeggiate/@direction") == ["up"] * 36
    mei, groups, pages = _render(score)
    arrows = mei.findall(".//{*}arpeg")
    assert len(arrows) == 12
    for a in arrows:
        assert (a.get("order"), a.get("arrow")) == ("up", "true")
        g = _svg(groups, a)
        assert g.get("transform").startswith("rotate(-90 ")
        glyphs = [u.get("{http://www.w3.org/1999/xlink}href") for u in g.iter("{*}use")]
        assert len(glyphs) >= 2 and glyphs[-1].startswith("#EAAD")
        assert g.getroottree().xpath("//*[@id=$key]", key=glyphs[-1][1:])
    assert len(mei.findall(".//{*}tempo")) == 1
    assert len(pages[0].xpath('//*[contains(text(),"120")]')) == 1


def test_continued_cresc_has_one_row_after_reflow():
    score = _score()
    for _ in range(4):
        m = _bar(score)
        for _ in range(8):
            _note(m, "G4", 6)
        _rewind(m)
        _note(m, "G2", 48, 2)
    a, b, c, d = _read_part(score.find("part"))
    cv._put(a, Q(0), "dashes", "start", 1, "cresc.")
    cv._put(b, Q(0), "dashes", "continue", 1, "(cresc.)")
    cv._put(b, Q(4), "dashes", "stop", 1)
    cv._span((c, Q(0)), (d, Q(4)), "dashes", "start", 1, "cresc.")
    mei, groups, _ = _render(score)
    first, repeat, plain = mei.findall(".//*[@lform='dashed']")
    assert [n.get("tstamp2") for n in (first, repeat, plain)] == ["1m+1", "0m+5", "1m+5"]
    assert "".join(repeat.itertext()).strip() == "(cresc.)"
    rows = [[(int(r.get("x")), int(r.get("y"))) for r in _svg(groups, n).iter("{*}rect")]
            for n in (first, repeat)]
    assert all(len({y for x, y in row}) == 1 for row in rows)
    assert max(x for x, y in rows[0]) < min(x for x, y in rows[1])


def test_pedal_bass_anchor_and_release_before_next_attack():
    score = _score()
    # M100 and M102 HOMR attention points. The upper staff jumps back on beat 3.
    for treble, bass in [
        ([738, 821, 855, 862, 1017, 1054], [724, 760, 829, 881, 965, 945]),
        ([1539, 1612, 1653, 1555, 1817], [1532, 1578, 1627, 1725, 1774, 1821]),
    ]:
        m = _bar(score)
        for x, length in zip(treble, [12, 6, 6, 12] + ([12] if len(treble) == 5 else [6, 6])):
            _note(m, "F#5", length, xy=(x, 1815))
        _rewind(m)
        for x, length in zip(bass, [6, 6, 12, 6, 6, 12]):
            _note(m, "G3", length, 2, xy=(x, 2015))
    bars = list(_read_part(score.find("part")))
    cv._pedal_spans(cv._System(bars, [700, 1100, 1900]),
                    [(729, 864), (918, 1098), (1537, 1672), (1726, 1848)])
    for m in bars:
        positions = [int(n.findtext("offset", 0)) for n in m.xml.xpath("direction[direction-type/pedal]")]
        assert positions[0] == 0 < positions[1] < positions[2] == 24 < positions[3] < 48
    mei, _, _ = _render(score)
    assert [p.get("tstamp") for p in mei.findall(".//{*}pedal[@dir='down']")] == ["1", "3"]*2


def _last_chords():
    score = _score()
    m = _bar(score)
    for i, (x, duration) in enumerate([(1767, 6), (1845, 6), (1947, 12), (2081, 24)]):
        for j, (pitch, y) in enumerate([("F#4", 379), ("B4", 330), ("D5", 302)][:2 if not i else 3]):
            n = _note(m, pitch, duration, member=j > 0, xy=(x, y))
            if not j and i < 2:
                E.SubElement(n, "beam", number="1").text = ("begin", "end")[i]
            if i:
                _set_ties(n, ({"start"}, {"start", "stop"}, {"stop"})[i-1])
            if (i, pitch) in ((0, "B4"), (1, "D5")):
                notation = n.find("notations")
                if notation is None:
                    notation = E.SubElement(n, "notations")
                E.SubElement(notation, "slur", type=("start", "stop")[i], number="1")
    _rewind(m)
    _note(m, "B2", 48, 2)
    return score


def test_m176_requires_two_arcs_and_clear_paper_over_beam():
    pdf = next((Path(__file__).parent/"fixtures").glob("*Waiting*pdf"))
    page, = deque(preprocess_pdf(pdf), maxlen=1)
    for case in ("original", "overbeam", "missing_arc", "different_pitch", "no_slur"):
        score = _last_chords()
        gray = page.gray_clean.copy()
        if case == "overbeam":
            cv2.ellipse(gray, (1815, 270), (40, 16), 0, 180, 360, 0, 3)
        if case == "missing_arc":
            gray[397:419, 1773:1838] = 255
        if case == "different_pitch":
            score.find("part/measure/note[2]/pitch/step").text = "A"
        if case == "no_slur":
            for slur in score.xpath("//slur"):
                slur.getparent().remove(slur)
        bar, = _read_part(score.find("part"))
        cv._chord_ties(bar.events, gray, round(page.staffspace))
        if case != "original":
            assert len(score.xpath("//slur")) == (0 if case == "no_slur" else 2)
            assert len(score.xpath("//tie")) == 12
            continue
        assert not score.xpath("//slur")
        assert len(score.xpath("//tie")) == len(score.xpath("//tied")) == 16
        mei, groups, _ = _render(score)
        ties = mei.findall(".//{*}tie")
        assert len(ties) == 8 and not mei.findall(".//{*}slur")
        assert all(_svg(groups, t).find(".//{*}path") is not None for t in ties)


def test_m174_trailing_eighth_survives_both_staves():
    score = _score()
    m = _bar(score)
    _note(m, "B4", 48)
    _rewind(m)
    for name, duration in [("G3", 6), (None, 6), (None, 12), (None, 12), (None, 6), ("D3", 6)]:
        _note(m, name, duration, 2)
    bar, = _read_part(score.find("part"))
    last = [e for e in bar.events if e.staff == "2" and e.node.find("pitch") is not None][-1]
    assert last.onset_q == Q(7, 2) and last.end_q == 4
    mei, groups, _ = _render(score)
    n = mei.find(".//{*}staff[@n='2']//{*}note[@pname='d'][@oct='3']")
    assert n.get("dur") == "8" and _svg(groups, n).find(".//{*}use") is not None


def test_cache_probe_excludes_pre_opt51_uploads():
    from backend.api.routes_jobs import _upload_lookup

    digest = "a"*64
    assert _upload_lookup(digest, None) != digest + str(None)
    assert _upload_lookup(digest, [1]) != _upload_lookup(digest, [2])
