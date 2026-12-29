"""Small synthetic scores exercising the S1A ingestion and normalization boundary."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
from fractions import Fraction
import io
import json
import subprocess
from threading import Barrier
from time import perf_counter_ns
import unicodedata
from zipfile import ZipFile

from hypothesis import given, settings as hypothesis_settings, strategies as st
from lxml import etree
import pytest

from backend.core import proc_guard
from backend.core.config import ROOT, Settings
from backend.core.schemas import StructuredError
from backend.core.security import SecurityError, detect_format, safe_parse_xml
from backend.pipeline import ingestion
from backend.pipeline.ingestion import ingest
from backend.pipeline.sanitizer import (
    DeterministicSanitizer, LocalXsdResolver, get_musicxml40_schema, lyric_id,
)


def archive(**members):
    data = io.BytesIO()
    with ZipFile(data, "w") as z:
        for name, content in members.items():
            z.writestr(name, content)
    return data.getvalue()


def score(*measures, part="P1"):
    return (f'<score-partwise version="4.0"><part-list><score-part id="{part}">'
            f'<part-name>Piano</part-name></score-part></part-list><part id="{part}">'
            + "".join(measures) + "</part></score-partwise>").encode()


def bar(body="", n=1, extra=""):
    return f'<measure number="{n}" {extra}>{body}</measure>'


def meter(beats="4", unit=4, div=1):
    return (f"<attributes><divisions>{div}</divisions><time><beats>{beats}</beats>"
            f"<beat-type>{unit}</beat-type></time></attributes>")


def note(step="C", d=1, *, alter=0, octave=4, staff=1, voice=1, ties=(),
         chord=False, before_staff="", after="", prefix="", attrs=""):
    ties = "".join(f'<tie type="{kind}"/>' for kind in ties)
    return (f'<note {attrs}>{prefix}{"<chord/>" if chord else ""}<pitch><step>{step}</step>'
            f'<alter>{alter}</alter><octave>{octave}</octave></pitch><duration>{d}</duration>'
            f'{ties}<voice>{voice}</voice>{before_staff}<staff>{staff}</staff>{after}</note>')


def clean(raw):
    s = DeterministicSanitizer()
    first = s.sanitize(raw)
    root = etree.fromstring(first)
    get_musicxml40_schema().assertValid(root)
    assert DeterministicSanitizer().sanitize(first) == first
    return root, s


def test_offline_schema_and_startup_cache(monkeypatch, tmp_path):
    from backend import main
    from backend.pipeline import sanitizer

    monkeypatch.setattr(sanitizer, "_schema", None)
    monkeypatch.setattr(main, "settings", Settings(data_dir=tmp_path))
    resolved = []
    original = LocalXsdResolver.resolve

    def track(self, url, public_id, context):
        resolved.append(url.rsplit("/", 1)[-1])
        return original(self, url, public_id, context)

    monkeypatch.setattr(LocalXsdResolver, "resolve", track)
    assert b"Version 4.0" in (ROOT / "backend/schemas/musicxml40/musicxml.xsd").read_bytes()
    async def startup():
        async with main.lifespan(main.app):
            return sanitizer._schema

    first = asyncio.run(startup())
    assert isinstance(first, etree.XMLSchema)
    assert sorted(resolved) == ["xlink.xsd", "xml.xsd"]
    monkeypatch.setattr(sanitizer, "_SCHEMA_DIR", tmp_path / "does-not-exist")
    start = perf_counter_ns()
    second = get_musicxml40_schema()
    elapsed = perf_counter_ns() - start
    assert first is second and elapsed < 10_000_000
    with ThreadPoolExecutor(4) as pool:
        assert all(x is first for x in pool.map(lambda _: get_musicxml40_schema(), range(8)))
    with pytest.raises(OSError):
        LocalXsdResolver().resolve("https://invalid.example/test.xsd", None, None)


def test_idempotence_lyric_identity_and_nfc():
    text = "Tiếng Việt · Été · 한글 · こんにちは · 你好 · Україна"
    nfd = unicodedata.normalize("NFD", text)
    lyrics = (f'<lyric number="2" name="{nfd}"><text>{nfd}</text></lyric>'
              '<lyric number="3"><text>Ho&#x300;a</text></lyric>')
    xml = score(bar(meter() + note(d=4, after=lyrics, attrs='id="old"'), 42))
    raw = ingest(xml)
    assert isinstance(raw, bytes) and unicodedata.is_normalized("NFC", raw.decode())
    root, s = clean(xml)
    assert s.sanitize(s.sanitize(raw)) == s.sanitize(raw)
    assert root.find(".//note").get("id") == "n_P1_m0_s1_v1_0000"
    assert root.find(".//lyric").attrib == {"number": "2", "name": text}
    assert root.xpath("//lyric/text/text()") == [text, "Hòa"]
    assert s.lyric_ids == {lyric_id("n_P1_m0_s1_v1_0000", i) for i in (2, 3)}
    assert not s.rhythm_warning


def test_s1a_local_lexicon():
    raw = (ROOT / "backend/data/multilingual_lexicon.json").read_text(encoding="utf-8")
    assert unicodedata.is_normalized("NFC", raw)
    lexicon = json.loads(raw)
    assert lexicon["gm_program_base"] == 0 and lexicon["percussion_channel"] == 9
    assert lexicon["german_pitch_classes"]["H"] == 11
    assert lexicon["german_pitch_classes"]["B"] == 10
    assert set(lexicon["languages"]) == set("en it de fr es vi zh ja ko ru pl pt".split())
    for terms in lexicon["languages"].values():
        assert all(terms[k] for k in ("tempo", "dynamics", "articulation", "mute", "pizz"))
        assert 0 in terms["instruments"].values()
        assert all(0 <= v < 128 for v in terms["instruments"].values())
        assert 38 in terms["percussion"].values()


PUBLIC_31 = (b'<!DOCTYPE score-partwise PUBLIC "-//Recordare//DTD MusicXML 3.1 Partwise//EN"'
             b'\n  "http://www.musicxml.org/dtds/partwise.dtd">')


def test_musicxml_public_header_is_stripped_before_parsing(tmp_path):
    body = score(bar(meter() + note(d=4)))
    raw = b'\xef\xbb\xbf<?xml version="1.0" encoding="UTF-8"?>\n' + PUBLIC_31 + body
    path = tmp_path / "standard.musicxml"
    path.write_bytes(raw)
    assert detect_format(raw) == "musicxml"
    assert not safe_parse_xml(raw).getroottree().docinfo.doctype
    assert ingest(path) == ingest(body)
    assert clean(raw)[0].findtext(".//pitch/step") == "C"


@pytest.mark.parametrize("header", [
    PUBLIC_31[:-1] + b' [<!ENTITY x SYSTEM "file:///secret">]>',
    PUBLIC_31[:-1] + b' [<!ELEMENT score-partwise ANY>]>',
    PUBLIC_31.replace(b"http://www.musicxml.org", b"https://example.org"),
    PUBLIC_31.replace(b"Partwise", b"Timewise"),
    PUBLIC_31 + PUBLIC_31,
    PUBLIC_31 + b'<!ENTITY x "text">',
    b'<!DOCTYPE score-partwise SYSTEM "file:///secret">',
])
def test_unsafe_score_headers_still_blocked(header):
    with pytest.raises(SecurityError, match="E104"):
        safe_parse_xml(header + score(bar()))


def test_public_header_cannot_be_used_for_other_roots():
    with pytest.raises(SecurityError, match="E104"):
        safe_parse_xml(PUBLIC_31 + b"<mei/>")


@pytest.mark.parametrize("encoding", ["utf-16", "utf-32"])
def test_wide_musicxml_declaration(encoding):
    prolog = f'<?xml version="1.0" encoding="{encoding}"?>'
    xml = prolog + PUBLIC_31.decode() + "<score-partwise>Điệu</score-partwise>"
    assert safe_parse_xml(xml.encode(encoding)).text == "Điệu"
    with pytest.raises(SecurityError, match="E104"):
        safe_parse_xml(xml.replace(".dtd\">", '.dtd" [<!ENTITY a "x">]>').encode(encoding))


@pytest.mark.parametrize("kind", ["xml", "musicxml", "mxl"])
def test_timewise_and_mxl_manifest_order(tmp_path, kind):
    xml = ('<score-timewise><part-list><score-part id="P1"><part-name>A</part-name>'
           '</score-part><score-part id="P2"><part-name>B</part-name></score-part>'
           '</part-list><measure number="0" implicit="yes" id="bar0">'
           f'<part id="P2">{note("F")}</part><part id="P1">{note("D")}</part>'
           '</measure></score-timewise>').encode()
    header = PUBLIC_31.replace(b"partwise", b"timewise").replace(b"Partwise", b"Timewise")
    xml = header.replace(b'"', b"'").replace(b"http:", b"https:") + xml
    if kind == "mxl":
        xml = archive(**{"decoy.xml": b"<x/>", "sheet/score.xml": xml,
                         "META-INF/container.xml": '<container xmlns="urn:test"><rootfiles>'
                         '<rootfile full-path="sheet/score.xml"/></rootfiles></container>'})
    source = tmp_path / f"Bản nhạc.{kind}"
    source.write_bytes(xml)
    root, s = clean(ingest(source))
    assert root.tag == "score-partwise" and root.get("version") == "4.0"
    assert root.xpath("//part/@id") == ["P1", "P2"]
    assert root.xpath("//pitch/step/text()") == ["D", "F"]
    assert root.xpath("//measure/@implicit") == ["yes", "yes"] and not s.rhythm_warning


@pytest.mark.parametrize("raw", [
    "X:1\nT:Điệu\nM:4/4\nL:1/4\nK:C\nC4|]\n",
    "!!!OTL: Điệu\n**kern\n*M4/4\n=1\n1c\n==\n*-\n",
])
def test_converter21_formats(raw):
    data = unicodedata.normalize("NFD", raw).encode()
    first = ingest(data)
    assert isinstance(first, bytes) and "Điệu" in first.decode() and b"<!DOCTYPE" not in first
    root, _ = clean(first)
    assert root.findtext(".//pitch/step") == "C"
    assert clean(ingest(data))[0].xpath("//note/@id") == root.xpath("//note/@id")


def test_mei_thread_local_export():
    template = ('<mei xmlns="http://www.music-encoding.org/ns/mei" meiversion="5.1">'
                '<music><body><mdiv><score><scoreDef meter.count="4" meter.unit="4">'
                '<staffGrp><staffDef n="1" lines="5" clef.shape="G" clef.line="2"/>'
                '</staffGrp></scoreDef><section><measure n="1"><staff n="1"><layer n="1">'
                '<note pname="{}" oct="4" dur="1"/></layer></staff></measure>'
                '</section></score></mdiv></body></music></mei>')
    barrier = Barrier(2, timeout=10)

    def convert(step):
        barrier.wait()
        data = template.format(step).encode()
        root, _ = clean(ingest(data))
        toolkit = ingestion._local.toolkit
        assert root.findtext(".//pitch/step") == step.upper()
        assert clean(ingest(data))[0].findtext(".//pitch/step") == step.upper()
        assert toolkit is ingestion._local.toolkit
        return toolkit

    with ThreadPoolExecutor(2) as pool:
        a, b = pool.map(convert, ["c", "f"])
    assert a is not b


@pytest.mark.parametrize("compressed", [False, True])
def test_musescore_error_and_guard(monkeypatch, tmp_path, compressed):
    data = b'<museScore version="4.0"><Score/></museScore>'
    if compressed:
        data = archive(**{"test.mscx": data})
    result = ingest(data, settings=Settings(musescore_cli_path=None))
    assert isinstance(result, StructuredError) and result.code == "E303"
    assert "MUSESCORE_CLI_PATH" in result.message
    cli = tmp_path / "MuseScore4.exe"
    cli.touch()
    dirs = []

    def guarded(args, *, job_id, timeout_sec, cwd):
        dirs.append(cwd)
        assert str(cwd).isascii() and args[0] == cli and args[1] == "-o"
        assert args[3].suffix == (".mscz" if compressed else ".mscx")
        assert args[3].is_file() and job_id == "j" and timeout_sec > 0
        args[2].write_bytes(b'<!DOCTYPE score-partwise PUBLIC "-//Recordare//DTD MusicXML '
                            b'4.0 Partwise//EN" "http://www.musicxml.org/dtds/partwise.dtd">'
                            + score(bar(note(d=4))))
        return subprocess.CompletedProcess(args, 0)

    monkeypatch.setattr(proc_guard, "run_guarded", guarded)
    raw = ingest(data, settings=Settings(musescore_cli_path=cli), job_id="j")
    assert isinstance(raw, bytes) and clean(raw)[0].find("part") is not None
    assert len(dirs) == 1 and not dirs[0].exists()


@pytest.mark.parametrize(("raw", "code"), [
    (b"<!DOCTYPE score-partwise><score-partwise/>", "E104"),
    (archive(**{"../test.mscx": ""}), "E103"),
    (archive(**{"test.mscx": "<!ENTITY a 'a'><museScore/>"}), "E104"),
    (archive(**{"META-INF/container.xml": "<!DOCTYPE a><a/>", "score.xml": ""}), "E104"),
    (b"X:1\n%%abc-include test.abc\nK:C\nC", "E104"),
    (b"random", "E101"),
])
def test_unsafe_inputs(raw, code):
    assert ingest(raw).code == code
    with pytest.raises(SecurityError):
        DeterministicSanitizer().sanitize(b"<!DOCTYPE score-partwise><score-partwise/>")


def test_forward_repeat_precedes_attributes_and_style_precedes_repeat():
    repeat = ('<barline location="right"><repeat direction="forward"/>'
              '<bar-style>heavy-light</bar-style></barline>')
    root, _ = clean(score(bar(meter() + note(d=4) + repeat)))
    line = root.find("part/measure")[0]
    assert line.tag == "barline" and line.get("location") == "left"
    assert [x.tag for x in line] == ["bar-style", "repeat"]


def test_accidentals_by_octave_staff_courtesy_key_and_barline():
    key = ("<attributes><key><key-step>F</key-step><key-alter>1</key-alter>"
           "</key></attributes>")
    phrase = (note("F", alter=1) + note("F") + note("F")
              + note("F", before_staff='<accidental cautionary="yes">natural</accidental>')
              + note("F", octave=5) + note("F", staff=2))
    root, _ = clean(score(bar(key + phrase), bar(note("F", alter=1, d=4), 2)))
    pitches = root.xpath("//note[pitch]")
    assert [n.findtext("accidental") for n in pitches] == [
        None, "natural", None, "natural", "natural", "natural", None]
    assert pitches[3].find("accidental").get("cautionary") == "yes"


def test_tie_chord_across_voices_and_fresh_accidental_after_continuation():
    m1 = (meter() + note(d=4, alter=1, ties=("start",))
          + note("E", d=4, chord=True, ties=("start",))
          + "<backup><duration>4</duration></backup>"
          + note(d=3, voice=2, alter=1) + "<forward><duration>1</duration></forward>")
    m2 = (note(alter=1, ties=("start", "stop")) + note("E", chord=True)
          + note(alter=1, ties=("stop",)) + note(alter=1, d=2))
    root, _ = clean(score(bar(m1), bar(m2, 2)))
    notes = root.findall("part/measure[@number='2']/note")
    assert [n.xpath("tie/@type") for n in notes] == [["stop", "start"], ["stop"], ["stop"], []]
    assert [n.findtext("accidental") for n in notes] == [None, None, None, "sharp"]
    assert not root.xpath("//note[voice=2]/tie")


def test_cues_and_ossia_are_out_of_band():
    data = ('<attributes><staves>2</staves><staff-details number="2">'
            '<staff-type>ossia</staff-type></staff-details></attributes>'
            + note(prefix="<cue/>") + note(attrs='size="cue"') + note(d=2, staff=2))
    root, s = clean(score(bar(data)))
    assert len(root.xpath("//cue")) == 2 and not root.xpath("//note/@size")
    assert s.cue_note_ids == set(root.xpath("//note[cue]/@id"))
    assert s.ossia_staves == {("P1", "2")}
    assert s.ossia_note_ids == set(root.xpath("//note[staff=2 and pitch]/@id"))


def style(mark):
    return f"<attributes><measure-style>{mark}</measure-style></attributes>"


@pytest.mark.parametrize("existing", [0, 3, 7])
def test_expand_eight_rests_without_doubling(existing):
    first = bar(meter("3+2+2", 8, 2) + style("<multiple-rest>8</multiple-rest>"))
    bars = [bar("", i+2) for i in range(existing)]
    root, s = clean(score(first, *bars, bar(note(d=7), 9)))
    assert root.xpath("//measure/@number") == list(map(str, range(1, 10)))
    assert root.xpath("//note[rest]/duration/text()") == ["7"] * 8
    assert not root.xpath("//multiple-rest") and not s.rhythm_warning


@pytest.mark.parametrize("width", [1, 2])
def test_percent_repeat_with_distinct_stop_and_divisions(width):
    pattern = [bar(meter() + note(step, d=4), i+1) for i, step in enumerate("CF"[:width])]
    start = style(f'<measure-repeat type="start">{width}</measure-repeat>')
    repeats = [bar(meter(div=2) + start + '<note><rest measure="yes"/><duration>8</duration></note>',
                   width+1)]
    repeats.extend(bar("", i) for i in range(width+2, 2*width+1))
    stop = bar(style('<measure-repeat type="stop"/>') + note("B", d=8), 2*width+1)
    root, s = clean(score(*pattern, *repeats, stop))
    assert root.xpath("//pitch/step/text()") == list("CF"[:width]*2 + "B")
    assert root.xpath("//note/duration/text()") == ["4"]*width + ["8"]*(width+1)
    assert not root.xpath("//measure-repeat") and not s.rhythm_warning
    assert len(set(root.xpath("//note/@id"))) == 2*width + 1


def test_split_pickup_empty_and_cadenza():
    cadenza = "<direction><direction-type><words>Cadenza</words></direction-type></direction>"
    senza = "<attributes><time><senza-misura/></time></attributes>"
    root, s = clean(score(bar(meter() + note(), 0), bar("", 1), bar(note(), 2),
                          bar(note(d=3), "2b", 'implicit="yes"'), bar(cadenza+note(d=9), 3),
                          bar(senza+note(d=7), 4)))
    assert not s.rhythm_warning
    assert root.xpath('//note[@print-object="no"]/rest/@measure') == ["yes"]
    assert root.xpath("//note/duration/text()") == ["1", "4", "1", "3", "9", "7"]


def test_full_rests_additive_and_polymeter():
    times = ('<attributes><divisions>2</divisions><time number="1"><beats>3+2+2</beats>'
             '<beat-type>8</beat-type></time><time number="2"><beats>3</beats>'
             '<beat-type>4</beat-type></time><staves>2</staves></attributes>')
    rest = '<note><rest measure="yes"/><duration>1</duration><staff>{}</staff></note>'
    root, s = clean(score(bar(times + rest.format(1) + '<backup><duration>7</duration></backup>'
                              + rest.format(2))))
    assert root.xpath("//duration/text()") == ["7", "7", "6"] and not s.rhythm_warning


def test_one_voice_across_staves_and_unvoiced_forward():
    data = (meter() + note(d=1) + note("D", staff=2, d=2)
            + "<forward><duration>1</duration></forward>")
    root, s = clean(score(bar(data)))
    assert not s.rhythm_warning and not root.xpath("//rest")


def test_nontraditional_and_traditional_keys_are_scoped_to_staff():
    keys = ('<attributes><key number="1"><fifths>1</fifths></key>'
            '<key number="2"><key-step>C</key-step><key-alter>-0.5</key-alter></key>'
            '<staves>2</staves></attributes>')
    data = (keys + note("F", alter=1) + note("F") + note("C", staff=2, alter="-0.5")
            + note("C", staff=2))
    root, s = clean(score(bar(data)))
    assert not s.rhythm_warning and root.xpath("//accidental/text()") == ["natural", "natural"]


@pytest.mark.parametrize(("d", "mod"), [(4, ""), (2, "<time-modification><actual-notes>2"
                                                   "</actual-notes><normal-notes>1</normal-notes>"
                                                   "</time-modification>")])
def test_paired_tremolo_one_notated_value(d, mod):
    def tremolo(kind):
        return note(d=d, before_staff="<type>whole</type>"+mod, after=(
            f'<notations><ornaments><tremolo type="{kind}">3</tremolo></ornaments></notations>'))
    root, s = clean(score(bar(meter()+tremolo("start")+tremolo("stop"))))
    assert not s.rhythm_warning and len(root.xpath("//tremolo")) == 2
    assert sum(map(Fraction, root.xpath("//note/duration/text()"))) == 4


@pytest.mark.parametrize("separator", ["", "<backup><duration>4</duration></backup>"])
def test_splits_unequal_simultaneous_lengths_and_pads_only_short_voice(separator):
    root, s = clean(score(bar(meter() + note(d=4) + separator + note("D", d=2, chord=not separator))))
    assert root.xpath("//note[pitch]/voice/text()") == ["1", "2"]
    assert root.xpath("//note[rest]/voice/text()") == ["2"]
    assert root.xpath("//note[rest]/duration/text()") == ["2"]
    assert s.rhythm_warning and not root.xpath("//chord")
    assert root.xpath("//backup/duration/text()") == ["4"]


def test_split_chord_and_other_voice_share_one_accidental_after_reordering():
    data = (note(d=4) + note("E", d=2, chord=True, alter=1)
            + "<backup><duration>4</duration></backup>" + note("E", d=4, voice=2, alter=1))
    root, _ = clean(score(bar(data)))
    assert root.xpath("//note[pitch/step='E']/accidental/text()") == ["sharp"]


def test_unequal_short_voices_are_not_a_pickup():
    m1 = note(d=3) + "<backup><duration>3</duration></backup>" + note(d=2, voice=2)
    m2 = note(d=4) + "<backup><duration>4</duration></backup>" + note(d=5, voice=2)
    root, s = clean(score(bar(m1), bar(m2, 2)))
    assert root.xpath("//measure[1]/note[rest]/duration/text()") == ["1", "2"]
    assert [e["actual_q"] for e in s.sanitization_log] == ["3", "2", "5"]


def test_only_one_complementary_voice_does_not_split_two_overfull_bars():
    data = note(d=5) + "<backup><duration>5</duration></backup>" + note(d=2, voice=2)
    root, s = clean(score(bar(data), bar(data, 2)))
    assert root.xpath("//note[rest]/voice/text()") == ["2", "2"]
    assert [e["actual_q"] for e in s.sanitization_log] == ["5", "2", "5", "2"]


def test_compact_rest_and_two_bar_repeat_without_stop():
    compact = (style("<multiple-rest>3</multiple-rest>")
               + "<note><rest/><duration>12</duration></note>")
    root, s = clean(score(bar(compact), bar(note("C", d=4), 4), bar(note("D", d=4), 5),
                          bar(style('<measure-repeat type="start">2</measure-repeat>'), 6)))
    assert root.xpath("//measure/@number") == list("1234567")
    assert root.xpath("//pitch/step/text()") == list("CDCD")
    assert root.xpath("//note[rest]/duration/text()") == ["4", "4", "4"]
    assert not s.rhythm_warning


def test_orphan_tie_does_not_cross_an_unrelated_note():
    data = note(ties=("start",)) + note("F") + note(d=2, ties=("stop",))
    root, s = clean(score(bar(data)))
    assert not root.xpath("//tie")
    assert [e["action"] for e in s.sanitization_log] == ["orphan_symbol"] * 2


def test_log_noise_orphans_and_time_modifications_preserves_other_directions():
    def mod(a, b):
        return (f"<time-modification><actual-notes>{a}</actual-notes>"
                f"<normal-notes>{b}</normal-notes></time-modification>")
    marks = '<notations><slur type="stop"/></notations>'
    directions = ('<direction><direction-type><words>###???</words></direction-type>'
                  '<direction-type><words>Rất chậm</words></direction-type></direction>')
    data = (directions + note("G", octave=9, alter=1) + note(before_staff=mod(1, 1))
            + note(before_staff=mod(0, 3), after=marks) + note(before_staff=mod(3, 2)))
    root, s = clean(score(bar(data)))
    assert root.xpath("//words/text()") == ["Rất chậm"]
    assert root.xpath("//time-modification/actual-notes/text()") == ["3"]
    assert not root.xpath("//slur | //pitch[octave=9]")
    assert len(root.xpath("//note[rest]")) == 1
    assert sorted(e["action"] for e in s.sanitization_log) == [
        "invalid_time_modification", "invalid_time_modification", "ocr_noise",
        "orphan_symbol", "pitch_out_of_range"]


def test_dynamic_divisions_and_overflow_cursor():
    changes = "<attributes><divisions>7</divisions></attributes>"
    root, s = clean(score(bar(meter(div=3)+note(d=1)+changes+note(d=7)), bar(note(d=35), 2)))
    assert s.rhythm_warning
    assert [entry["actual_q"] for entry in s.sanitization_log] == ["4/3", "5"]
    short, long = root.findall("part/measure")
    assert short.findtext("note[rest]/duration") == "8"
    assert long.findtext("backup/duration") == "7" and long.findtext("note/duration") == "35"


@hypothesis_settings(max_examples=40, deadline=None)
@given(divisions=st.integers(1, 97), fraction=st.integers(1, 3))
def test_fraction_audit_is_exact_and_idempotent(divisions, fraction):
    duration = fraction * divisions - (divisions - 1)
    root, s = clean(score(bar(meter(div=divisions)+note(d=duration))))
    assert s.rhythm_warning
    assert root.find(".//note[rest]").get("print-object") == "no"
    assert sum(map(Fraction, root.xpath("//note/duration/text()"))) == 4*divisions
