"""Offline S4C gate. Use real S4A, MXL, sanitizer, timeline and performance code."""
import subprocess
import sys
from dataclasses import replace
from fractions import Fraction
from io import BytesIO
from pathlib import Path
from uuid import UUID
from zipfile import ZipFile

import numpy as np
import pytest
from PIL import Image

from backend.adapters.local.worker_tasks import recognize_pages
from backend.core import proc_guard
from backend.core.config import Settings
from backend.core.security import SecurityError, safe_parse_xml
from backend.pipeline._mei_bridge import build_bridge
from backend.pipeline.compiler import _mxl
from backend.pipeline.omr import OMRError, homr_engine
from backend.pipeline.omr.audiveris_engine import AudiverisEngine, read_movements
from backend.pipeline.omr.homr_engine import HomrEngine
from backend.pipeline.omr.router import OMRRouter, select_engine
from backend.pipeline.omr.stitcher import stitch_pages
from backend.pipeline.preprocess import preprocess_image
from backend.pipeline.realizer import ScoreRealizer
from backend.pipeline.sanitizer import DeterministicSanitizer, get_musicxml40_schema
from backend.pipeline.text_ocr import OCRToken
from backend.pipeline.unfolder import ScoreUnfolder

HEADER = (b'<!DOCTYPE score-partwise PUBLIC "-//Recordare//DTD MusicXML 4.0.3 Partwise//EN" '
          b'"http://www.musicxml.org/dtds/partwise.dtd">')
METER = "<time><beats>3</beats><beat-type>4</beat-type></time>"
BASS = "<clef><sign>F</sign><line>4</line></clef>"
KEY = "<key><fifths>-2</fifths></key>"
OPEN = '<barline location="left"><repeat direction="forward"/></barline>'
CLOSE = '<barline location="right"><repeat direction="backward"/></barline>'


def note(step="C", duration=4, *, tie="", voice=1, extra="", chord=False):
    mark = f'<tie type="{tie}"/>' if tie else ""
    return (f'<note>{"<chord/>" if chord else ""}<pitch><step>{step}</step>'
            f'<octave>4</octave></pitch><duration>{duration}</duration>{mark}{extra}'
            f'<voice>{voice}</voice></note>')


def measure(content, number=1):
    return f'<measure number="{number}">{content}</measure>'


def score(*parts):
    definitions, tracks = [], []
    for pid, name, bars in parts:
        definitions.append(f'<score-part id="{pid}"><part-name>{name}</part-name>'
                           f'<score-instrument id="{pid}-i"><instrument-name>{name}</instrument-name>'
                           '</score-instrument></score-part>')
        tracks.append(f'<part id="{pid}">{bars}</part>')
    return (f'<score-partwise version="4.0"><part-list>{"".join(definitions)}</part-list>'
            f'{"".join(tracks)}</score-partwise>').encode()


def page(content, pid="P1"):
    return score((pid, "Piano", measure(content)))


def restored(lines, *, positions=None, connect=False):
    positions = positions or [65 + 90 * i for i in range(len(lines))]
    image = np.full((positions[-1] + 115, 640), 255, dtype=np.uint8)
    for y, count in zip(positions, lines, strict=True):
        for i in range(count):
            image[y + i * 10, 30:-30] = 0
    if connect:
        image[positions[0]:positions[-1], 30:33] = 0
    result, = preprocess_image(image)
    assert [s.lines for s in result.staves] == list(lines)
    return result


@pytest.mark.parametrize("lines,engine", [
    ((5,), "homr"), ((5, 5), "homr"), ((5, 5, 5), "audiveris"),
    ((1,), "audiveris"), ((5, 1), "audiveris"), ((1, 5), "audiveris"),
])
def test_s4a_structure(lines, engine):
    assert select_engine(restored(lines)) == engine


def test_two_systems_vs_one_connected_system():
    for connected, engine in [(False, "homr"), (True, "audiveris")]:
        p = restored((5,) * 4, positions=[65, 155, 310, 400], connect=connected)
        assert select_engine(p) == engine


def test_mixed_engine_capture_order_and_gray_clean():
    pages = [restored((5, 1)), restored((5,))]
    calls = []

    class Engine:
        def __init__(self, name):
            self.name = name

        def recognize(self, job_id, image, *, timeout_sec):
            i = len(calls)
            calls.append((job_id, self.name, timeout_sec))
            gray = Image.open(BytesIO(image))
            assert gray.mode == "L"
            np.testing.assert_array_equal(np.asarray(gray), pages[i].gray_clean)
            return page(note("CD"[i]), f"local{i}")

    router = OMRRouter(Settings(omr_timeout_cpu_sec=32), audiveris=Engine("A"), homr=Engine("H"))
    result = safe_parse_xml(router.recognize_pages("job", iter(pages)))
    assert calls == [("job", "A", 32), ("job", "H", 32)]
    assert result.xpath("//pitch/step/text()") == ["C", "D"]
    assert result.xpath("//measure/@number") == ["1", "2"]


def test_audiveris_real_mxl_containers_natural_order_and_guard(monkeypatch):
    directories = []

    def run(args, *, job_id, timeout_sec, cwd, env):
        assert UUID(cwd.name).hex == cwd.name and str(cwd).isascii()
        directories.append(cwd)
        assert job_id == "ảnh" and timeout_sec == 180
        assert args[0] == Path(sys.executable).resolve()
        assert args[-1].parent == cwd and args[-1].read_bytes() == b"input"
        assert "-batch" in args and "-export" in args
        assert args[args.index("-option") + 1] == (
            "org.audiveris.omr.sheet.ProcessingSwitches.indentations=false")
        assert "org.audiveris.omr.sheet.ProcessingSwitches.oneLineStaves=true" in args
        assert env["_JAVA_OPTIONS"].split() == [
            "-Xms64m", "-Xmx1536m", "-XX:MaxMetaspaceSize=512m",
            "-XX:ActiveProcessorCount=2", "-XX:+UseSerialGC"]
        root = args[args.index("-output") + 1] / "book"
        root.mkdir()
        for suffix, pitch in [(".mvt10", "E"), (".mvt2", "D"), ("", "A"), (".mvt1", "C")]:
            (root / f"page{suffix}.mxl").write_bytes(_mxl(HEADER + page(note(pitch, 2))))
        (root / "book.omr").write_bytes(b"ignored")
        return subprocess.CompletedProcess(args, 0)

    monkeypatch.setattr(proc_guard, "run_guarded", run)
    monkeypatch.setattr("backend.pipeline.omr.audiveris_engine.available_ram_gib", lambda: .5)
    engine = AudiverisEngine(Settings(audiveris_cli_path=sys.executable))
    xml = safe_parse_xml(engine.recognize("ảnh", b"input", timeout_sec=180))
    assert xml.xpath("//pitch/step/text()") == ["A", "C", "D", "E"]
    assert len(xml.findall("part/measure")) == 4
    assert len(directories) == 1 and not directories[0].exists()
    get_musicxml40_schema().assertValid(xml)


@pytest.mark.parametrize("mode,code", [("timeout", "E311"), ("exit", "E312"), ("empty", "E301")])
def test_cli_failures_clean_work_tree(monkeypatch, mode, code):
    paths = []

    def run(args, **kwargs):
        paths.append(kwargs["cwd"])
        if mode == "timeout":
            raise subprocess.TimeoutExpired(args, 3)
        return subprocess.CompletedProcess(args, int(mode == "exit"))

    monkeypatch.setattr(proc_guard, "run_guarded", run)
    with pytest.raises(OMRError, match=code):
        AudiverisEngine(Settings(audiveris_cli_path=sys.executable)).recognize(
            "job", b"x", timeout_sec=3)
    assert len(set(paths)) == len(paths) == (2 if mode == "exit" else 1)
    assert not any(p.exists() for p in paths)


def test_noir_triplet_forward_in_lower_staff_with_grace_and_tie():
    attrs = ('<attributes><divisions>3</divisions><staves>2</staves>'
             '<clef number="1"><sign>G</sign></clef><clef number="2"><sign>F</sign></clef>'
             '</attributes>')
    upper = note(duration=12, tie="start").replace("</note>", "<staff>1</staff></note>")
    lower = note("D", 11, voice=5).replace("</note>", "<staff>2</staff></note>")
    grace = ('<note><grace/><pitch><step>E</step><octave>4</octave></pitch>'
             '<voice>1</voice><type>eighth</type><staff>1</staff></note>')
    bar = (attrs + grace + upper + "<backup><duration>12</duration></backup>"
           "<forward><duration>1</duration></forward>" + lower)
    xml = stitch_pages([page(bar), page(bar.replace('type="start"', 'type="stop"'))])
    clean = DeterministicSanitizer().sanitize(xml)
    bridge = build_bridge(clean)
    assert len(set(bridge.mei_ids.values())) == len(safe_parse_xml(clean).xpath("//note"))
    assert {k.onset_fraction for k in bridge.keys.values() if k.staff_num == 2} == {Fraction(1, 3)}


class PageEngine:
    def __init__(self, xml):
        self.xml = xml

    def recognize(self, job_id, image, *, timeout_sec):
        return self.xml


def test_alternating_two_staff_systems_keep_separate_simultaneous_instruments(monkeypatch):
    p = restored((5, 5, 5, 5), positions=[65, 155, 310, 400])
    monkeypatch.setattr("backend.pipeline.omr.stitcher.headings", lambda *_: [])
    tracks = []
    for i in range(4):
        bars = ""
        for system in range(2):
            active = (i // 2 == system)
            visibility = "yes" if active else "no"
            attrs = (f'<print new-system="yes"/><attributes><staff-details print-object="{visibility}"/>'
                     '</attributes>')
            body = note("CDEF"[i]) if active else '<note><rest measure="yes"/><duration>4</duration></note>'
            bars += measure(attrs + body, system+1)
        tracks.append((f"P{i+1}", ["Violin", "Cello"][i % 2], bars))
    result = OMRRouter(homr=PageEngine(score(*tracks))).recognize_pages("duo", [p])
    root = safe_parse_xml(DeterministicSanitizer().sanitize(result))
    assert root.xpath("//score-part/part-name/text()") == ["Violin", "Cello"]
    assert [t.xpath(".//pitch/step/text()") for t in root.findall("part")] == [["C", "E"], ["D", "F"]]


def test_binary_leading_forward_in_first_voice_is_not_dropped():
    first = '<forward><duration>1</duration><voice>1</voice></forward>' + note(duration=3)
    second = '<backup><duration>4</duration></backup>' + note("D", 4, voice=2)
    clean = DeterministicSanitizer().sanitize(page(first + second))
    hit = build_bridge(clean)
    assert sorted(k.onset_fraction for k in hit.keys.values() if not k.is_rest) == [0, 1]
    assert not hit.warnings


@pytest.mark.parametrize("text,bpm", [("Poco moto", 70), ("♩ = 115", 115),
                                      ("Andante", 84), ("Allegro", 132)])
def test_s4b_initial_tempo_reaches_midi(text, bpm):
    p = restored((5,))
    y = p.staves[0].source_bbox[1]
    p = replace(p, text_boxes=(OCRToken(text, (.2, y-.06, .4, y-.01)),))
    raw = OMRRouter(homr=PageEngine(page(note()))).recognize_pages("tempo", [p])
    assert safe_parse_xml(raw).xpath("//measure[1]//sound/@tempo") == [str(bpm)]
    assert ScoreRealizer().realize(raw).tempo_map[0].us_per_qn == round(60000000 / bpm)


def test_crush_repeated_systems_ocr_and_grand_staff():
    p = restored((5, 5, 1, 1) * 2)
    names = ["Mộc cầm Marimba", "Tiếng vỗ tay", "Concert Bass Drum"]
    labels = []
    for y, name in zip([.15, .28, .39], names, strict=True):
        labels.append(OCRToken(name, (.01, y-.01, .18, y+.01)))
    staves = tuple(replace(s, source_bbox=(.22, top, .96, top + height))
                   for s, top, height in zip(p.staves, [.08,.18,.28,.39,.55,.65,.75,.86],
                                            [.04,.04,.002,.002]*2, strict=True))
    p = replace(p, staves=staves, text_boxes=tuple(labels))
    tracks = []
    for i in range(6):
        bars = ""
        for system in range(2):
            active = i // 3 != system
            show = "yes" if active else "no"
            lines = 5 if i % 3 == 0 else 1
            attrs = ('<print new-system="yes"/><attributes>' + ('<staves>2</staves>' if lines == 5 else '')
                     + f'<staff-details print-object="{show}"><staff-lines>{lines}</staff-lines>'
                       '</staff-details></attributes>')
            body = note() if active else '<note><rest measure="yes"/><duration>4</duration></note>'
            bars += measure(attrs + body, system+1)
        tracks.append((f"P{i+1}", "Voice", bars))
    router = OMRRouter(audiveris=PageEngine(score(*tracks)))
    raw = router.recognize_pages("crush", [p, p])
    root = safe_parse_xml(DeterministicSanitizer().sanitize(raw))
    assert root.xpath("//score-part/part-name/text()") == names
    assert root.xpath("//part[1]/measure[1]/attributes/staves/text()") == ["2"]
    assert [len(t.xpath("measure/note[pitch or unpitched]")) for t in root.findall("part")] == [4]*3
    assert root.xpath("//score-part[1]/midi-instrument/midi-program/text()") == ["13"]
    assert root.xpath("//midi-unpitched/text()") == ["40", "36"]
    assert root.xpath("//midi-channel/text()") == ["1", "10", "10"]


def test_bad_movement_is_not_silently_skipped(tmp_path):
    (tmp_path / "a.mvt1.mxl").write_bytes(_mxl(page(note())))
    bad = tmp_path / "a.mvt2.mxl"
    bad.write_bytes(_mxl(HEADER.replace(b"www.musicxml.org", b"untrusted.invalid") + page(note())))
    with pytest.raises(OMRError, match="E104"):
        read_movements(tmp_path)
    bad.write_bytes(_mxl(HEADER + b'<!ENTITY bad "text">' + page(note())))
    with pytest.raises(OMRError, match="E104"):
        read_movements(tmp_path)
    with ZipFile(bad, "w") as archive:
        archive.writestr("../escape.xml", page(note()))
    with pytest.raises(SecurityError, match="E103"):
        read_movements(tmp_path)


@pytest.mark.parametrize("isolated", [True, False])
def test_homr_execution_modes(monkeypatch, isolated):
    work = []

    def infer(source):
        work.append(source.parent)
        assert source.read_bytes() == b"gray"
        source.with_suffix(".musicxml").write_bytes(page(note()))

    def run(args, *, cwd, timeout_sec, job_id):
        assert isolated and job_id == "j" and timeout_sec == 47
        assert args[:2] == [Path(sys.executable).resolve(), "-I"]
        assert args[2].is_file() and args[2].parent == args[3].parent == cwd
        infer(args[3])
        return subprocess.CompletedProcess(args, 0)

    if not isolated:
        monkeypatch.setattr(homr_engine, "infer", infer)
    monkeypatch.setattr(proc_guard, "run_guarded", run)
    engine = HomrEngine(Settings(homr_python_path=sys.executable if isolated else None))
    assert safe_parse_xml(engine.recognize("j", b"gray", timeout_sec=47)).find(".//pitch") is not None
    assert len(work) == 1 and not work[0].exists()


def test_open_repeat_tie_tempo_clef_key_meter_across_pages():
    first = page(OPEN + f"<attributes><divisions>2</divisions>{KEY}{METER}{BASS}</attributes>"
                 + '<sound tempo="80"/>' + note("F", 6, tie="start"))
    second = page("<attributes><divisions>3</divisions></attributes>"
                  + note("F", 9) + CLOSE, pid="Other")
    merged = stitch_pages([first, second])
    root = safe_parse_xml(merged)
    get_musicxml40_schema().assertValid(root)
    a, b = root.findall("part/measure")
    assert b.findtext("attributes/clef/sign") == "F"
    assert b.findtext("attributes/key/fifths") == "-2"
    assert b.findtext("attributes/time/beats") == "3"
    assert root.xpath("//divisions/text()") == ["6", "6"]
    assert root.xpath("//duration/text()") == ["18", "18"]
    for bar, kind in ((a, "start"), (b, "stop")):
        assert bar.find("note/tie").get("type") == kind
        assert bar.find("note/notations/tied").get("type") == kind
    timeline = ScoreUnfolder().unfold(DeterministicSanitizer().sanitize(merged))
    assert [m.number for m in timeline.measures] == ["1", "2", "1", "2"]
    assert [n.duration_q for n in timeline.notes] == [6, 6]
    assert all(len(n.tied_visual_segments) == 2 for n in timeline.notes)
    assert [t.us_per_qn for t in ScoreRealizer().realize(timeline).tempo_map] == [750000]


def test_explicit_changes_win_and_wrong_voice_is_not_tied():
    a = page(f"<attributes>{KEY}{BASS}</attributes>" + note(tie="start"))
    b = page('<attributes><key><fifths>1</fifths></key><clef><sign>G</sign></clef>'
             '</attributes><sound tempo="90"/>' + note(voice=2))
    root = safe_parse_xml(stitch_pages([a, b]))
    bar = root.findall("part/measure")[1]
    assert bar.xpath("attributes/clef/sign/text()") == ["G"]
    assert bar.xpath("attributes/key/fifths/text()") == ["1"]
    assert not bar.xpath("note/tie")


@pytest.mark.parametrize("internal", [True, False])
def test_mid_measure_break_handles_chord_and_two_voices(internal):
    left = (f"<attributes>{METER}</attributes>" + note("C", 2) + note("E", 2, chord=True)
            + "<backup><duration>2</duration></backup>" + note("F", 1, voice=2))
    right = note("G", 1)
    if internal:
        bars = measure(left) + measure('<print new-system="yes"/>' + right, 2)
        pages = [score(("P", "Piano", bars + measure(note("A", 3), 3)))]
    else:
        pages = [page(left), page(right)]
    root = safe_parse_xml(stitch_pages(pages))
    get_musicxml40_schema().assertValid(root)
    assert len(root.findall("part/measure")) == (2 if internal else 1)
    assert root.findtext("part/measure/forward/duration") == "1"
    timeline = ScoreUnfolder().unfold(DeterministicSanitizer().sanitize(
        stitch_pages(pages)))
    assert timeline.measures[0].duration_q == 3
    assert next(n.onset_q for n in timeline.notes if n.node.findtext("pitch/step") == "G") == 2


def test_repeat_barline_protects_complementary_measures():
    root = safe_parse_xml(stitch_pages([page(note(duration=1) + CLOSE),
                                       page(OPEN + note(duration=3))]))
    assert len(root.findall("part/measure")) == 2
    assert root.xpath("//repeat/@direction") == ["backward", "forward"]


def test_part_list_reordered_between_engines_and_dynamic_divisions():
    first = score(("P1", "Violin", measure(note("A"))), ("P2", "Flute", measure(note("B"))))
    attrs = "<attributes><divisions>2</divisions></attributes>"
    other = "<attributes><divisions>3</divisions></attributes>"
    second = score(("P1", "Flute", measure(note("B", extra='<instrument id="P1-i"/>'))),
                   ("X", "Violin", measure(attrs + note("C", 2) + other +
                    '<sound tempo="90"><offset>1</offset></sound>' + note("D", 9) +
                    '<backup><duration>12</duration></backup><forward><duration>12</duration></forward>')))
    root = safe_parse_xml(stitch_pages([first, second]))
    get_musicxml40_schema().assertValid(root)
    violin, flute = root.findall("part")
    assert violin.xpath(".//pitch/step/text()") == ["A", "C", "D"]
    assert violin.xpath(".//duration/text()") == ["24", "6", "18", "24", "24"]
    assert violin.findtext(".//sound/offset") == "2"
    assert flute.find(".//instrument").get("id") == "P2-i"
    assert flute.xpath(".//pitch/step/text()") == ["B", "B"]


def test_cross_staff_key_vote_excludes_transposed_instruments():
    def track(i, fifths, transpose=""):
        attrs = f"<attributes><key><fifths>{fifths}</fifths></key>{transpose}</attributes>"
        return f"P{i}", f"Voice {i}", measure(attrs + note())

    root = safe_parse_xml(stitch_pages([score(
        track(1, -2), track(2, 0), track(3, -2),
        track(4, 0, "<transpose><chromatic>-2</chromatic></transpose>"))]))
    assert root.xpath("//fifths/text()") == ["-2", "-2", "-2", "0"]
    get_musicxml40_schema().assertValid(root)


def test_numbered_piano_clefs_and_voting_tie_break():
    first = page(f'<attributes>{KEY}<staves>2</staves><clef number="1"><sign>G</sign></clef>'
                 '<clef number="2"><sign>F</sign></clef></attributes>' + note())
    second = page('<attributes><key number="1"><fifths>0</fifths></key>'
                  '<key number="2"><fifths>-2</fifths></key></attributes>' + note())
    root = safe_parse_xml(stitch_pages([first, second]))
    get_musicxml40_schema().assertValid(root)
    bar = root.findall("part/measure")[1]
    assert bar.xpath("attributes/key/fifths/text()") == ["-2", "-2"]
    assert bar.xpath("attributes/clef/sign/text()") == ["G", "F"]


def test_consecutive_partial_pages_never_consume_the_same_fragment_twice():
    root = safe_parse_xml(stitch_pages([page(note(p, 2)) for p in "CDEF"]))
    assert [bar.xpath("note/pitch/step/text()") for bar in root.findall("part/measure")] == [
        ["C", "D"], ["E", "F"]]


def test_pickup_repeat_before_end_of_last_page():
    first = score(("P", "Piano", measure(OPEN + note("C", 1)) + measure(note("D"), 2)))
    last = score(("P", "Piano", measure(note("C", 3) + CLOSE) + measure(note("E"), 2)))
    clean = DeterministicSanitizer().sanitize(stitch_pages([first, last]))
    result = ScoreUnfolder().unfold(clean)
    assert [m.number for m in result.measures] == ["1", "2", "3", "1", "2", "3", "4"]
    assert [m.duration_q for m in result.measures[:3]] == [1, 4, 3]


def test_full_measure_rest_rewinds_to_zero_after_rhythm_audit():
    bar = ('<attributes><divisions>4</divisions></attributes>'
           '<note><rest measure="yes"/><duration>21</duration><voice>1</voice></note>'
           '<backup><duration>21</duration></backup>' + note("E", 16, voice=2))
    clean = DeterministicSanitizer().sanitize(stitch_pages([page(bar)]))
    assert safe_parse_xml(clean).findtext(".//backup/duration") == "16"
    assert ScoreUnfolder().unfold(clean).notes[0].onset_q == 0


def test_cross_part_percussion_reference_uses_local_midi_key():
    definitions, tracks = [], []
    for pid in ("P3", "P6"):
        definitions.append(f'<score-part id="{pid}"><part-name>Voice</part-name>'
                           f'<score-instrument id="{pid}-I39"><instrument-name>Drum</instrument-name>'
                           f'</score-instrument><midi-instrument id="{pid}-I39">'
                           '<midi-channel>10</midi-channel><midi-unpitched>39</midi-unpitched>'
                           '</midi-instrument></score-part>')
        tracks.append(f'<part id="{pid}"><measure number="1"><note><unpitched/>'
                      '<duration>4</duration><instrument id="P6-I39"/></note></measure></part>')
    raw = ('<score-partwise><part-list>' + ''.join(definitions) + '</part-list>' +
           ''.join(tracks) + '</score-partwise>').encode()
    root = safe_parse_xml(stitch_pages([raw]))
    get_musicxml40_schema().assertValid(root)
    assert root.xpath("//note/instrument/@id") == ["P3-I39", "P6-I39"]


def test_worker_images_report_progress_and_stitch_before_audit(monkeypatch):
    def infer(self, job_id, image, *, timeout_sec):
        assert job_id == "worker"
        return page(note(duration=2))

    monkeypatch.setattr(HomrEngine, "recognize", infer)
    png = BytesIO()
    Image.fromarray(restored((5,)).gray_clean).save(png, "PNG")
    events = []
    result = recognize_pages([png.getvalue()] * 2, None, lambda *event: events.append(event),
                             settings=Settings(), jid="worker", kind="png")
    assert [event[1] for event in events] == [15, 35, 35, 55]
    assert len(safe_parse_xml(result).findall("part/measure")) == 1


def test_new_instrument_and_page_local_ids_do_not_collide():
    first = (f'<score-partwise><part-list><score-part id="P"><part-name>Piano</part-name>'
             f'</score-part></part-list><part id="P">{measure(note())}</part></score-partwise>').encode()
    second = page(note(extra='<instrument id="A-i"/>'), "A").replace(
        b"</score-part>", b'<midi-instrument id="A-i"><midi-program>1</midi-program>'
                         b'</midi-instrument></score-part>')
    pages = [raw.replace(b"<note>", b'<note id="n1">') for raw in [first, second]]
    root = safe_parse_xml(stitch_pages(pages))
    get_musicxml40_schema().assertValid(root)
    assert len(set(root.xpath("//note/@id"))) == 2
    iid = root.find(".//note/instrument").get("id")
    assert root.find(".//score-instrument").get("id") == root.find(".//midi-instrument").get("id") == iid


def test_missing_numbered_key_follows_other_piano_staff():
    attrs = '<attributes><key number="1"><fifths>3</fifths></key><staves>2</staves></attributes>'
    result = safe_parse_xml(stitch_pages([page(attrs + note())]))
    assert result.xpath("//key/@number") == ["1", "2"]
    assert result.xpath("//fifths/text()") == ["3", "3"]


def test_cli_cancellation_propagates_and_removes_input(monkeypatch):
    paths = []

    def stop(args, **kwargs):
        paths.append(kwargs["cwd"])
        raise proc_guard.JobCancelled(kwargs["job_id"])

    monkeypatch.setattr(proc_guard, "run_guarded", stop)
    with pytest.raises(proc_guard.JobCancelled, match="cancelled"):
        HomrEngine(Settings(homr_python_path=sys.executable)).recognize(
            "cancelled", b"image", timeout_sec=5)
    assert not paths[0].exists()
