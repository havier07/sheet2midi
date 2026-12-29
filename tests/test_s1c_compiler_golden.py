"""Golden integration checks use the real Verovio library and the emitted files."""
from concurrent.futures import ThreadPoolExecutor
from fractions import Fraction as Q
from pathlib import Path
from threading import Barrier
from zipfile import ZipFile

import pytest

from backend.core.schemas import SyncMapRoot
from backend.core.security import safe_parse_xml
from backend.pipeline.compiler import DeterministicMidiCompiler, verify_sync
from backend.pipeline.ingestion import ingest
from backend.pipeline.midi_writer import read_smf, verify_smf
from backend.pipeline.sanitizer import DeterministicSanitizer, get_musicxml40_schema
from tests.golden.generate_golden import cases, attributes, bar, note, score

GOLDEN = Path(__file__).parent / "golden"
ID = "{http://www.w3.org/XML/1998/namespace}id"


def _absolute_ms(track, tick, ppqn):
    # Independent piecewise sum, with no use of the production prefix table.
    elapsed = 0
    previous = 0
    tempo = 500000
    for e in track:
        if e.meta == 0x51 and e.tick <= tick:
            elapsed += (e.tick - previous) * tempo
            previous = e.tick
            tempo = int.from_bytes(e.data, "big")
    return Q(elapsed + (tick-previous) * tempo, 1000*ppqn)


@pytest.mark.parametrize("key", [f"g{i:02}" for i in range(1, 11)])
def test_golden(key, tmp_path):
    path = GOLDEN / f"{key}.musicxml"
    assert path.read_bytes().replace(b"\r\n", b"\n") == dict(cases())[key]
    result = DeterministicMidiCompiler().compile(path, tmp_path)
    assert result.max_error_ms < Q(1, 2)
    assert {p.name for p in tmp_path.iterdir()} == {
        "clean.mxl", "output.mei", "output.mid", "output_strict.mid", "stems", "sync_map.json"}
    with ZipFile(tmp_path/"clean.mxl") as archive:
        assert archive.namelist()[0] == "mimetype"
        xml = archive.read("score.musicxml")
    assert ingest(tmp_path/"clean.mxl") == xml
    root = safe_parse_xml(xml)
    get_musicxml40_schema().assertValid(root)
    mei = safe_parse_xml((tmp_path/"output.mei").read_bytes())
    assert mei.get("meiversion") == "5.1"
    sync = SyncMapRoot.model_validate_json((tmp_path/"sync_map.json").read_bytes())
    assert sync == result.sync_map and sync.version == "2.1"
    source_ids = {n.get("id") for n in root.iter("note")}
    render_ids = {n.get(ID) for n in mei.iter("{*}note", "{*}rest", "{*}mRest")}
    assert source_ids == set(sync.musicxml_to_mei)
    assert set(sync.musicxml_to_mei.values()) == render_ids
    assert not source_ids.intersection(render_ids)
    assert len({k for k in result.bridge.keys.values() if len(k) == 10}) == len(source_ids)
    assert set(sync.lyric_id_to_mei_syl_id.values()) == {n.get(ID) for n in mei.iter("{*}syl")}
    assert sync.mei_syl_id_to_lyric_id == {v: k for k, v in sync.lyric_id_to_mei_syl_id.items()}
    assert render_ids | set(sync.mei_syl_id_to_lyric_id) == set(sync.mei_id_to_page)
    assert min(sync.mei_id_to_page.values()) == 1
    smf = read_smf(tmp_path/"output.mid")
    strict = read_smf(tmp_path/"output_strict.mid")
    assert verify_sync(tmp_path/"output.mid", sync) < Q(1, 2)
    assert verify_smf(tmp_path/"output_strict.mid") == 0
    assert strict.ppqn == smf.ppqn == (3360 if key == "g10" else 960)
    assert len(smf.tracks) > 1
    assert [(e.tick, e.us_per_qn) for e in sync.tempo_map] == [
        (e.tick, int.from_bytes(e.data, "big")) for e in smf.tracks[0] if e.meta == 0x51]
    for event in [*sync.events, *sync.lyrics, *sync.notes]:
        for obj in (event, *getattr(event, "tied_visual_segments", [])):
            assert 0 <= obj.start_tick < obj.end_tick
            for t, ms in ((obj.start_tick, obj.start_ms), (obj.end_tick, obj.end_ms)):
                assert abs(_absolute_ms(smf.tracks[0], t, smf.ppqn) - ms) < 0.5
    tracks = sorted((tmp_path/"stems").glob("*.mid"))
    assert len(tracks) == len(smf.tracks)-1
    for i, stem in enumerate(tracks, 1):
        parsed = read_smf(stem)
        assert parsed.ppqn == smf.ppqn
        assert parsed.tracks == (smf.tracks[0], smf.tracks[i])
        assert verify_smf(stem) == 0
    wire = [e for track in smf.tracks[1:] for e in track]
    assert sum(e.status >> 4 == 9 for e in wire) == len(sync.events)
    assert sum(e.status >> 4 == 8 for e in wire) == len(sync.events)
    events = sync.events
    if key == "g01":
        left, = [n for n in sync.notes if n.staff_num == 2]
        assert "_v5_" in left.musicxml_note_id and left.per_staff_layer_rank == 1
        graces = [n for n in sync.notes if n.is_grace]
        assert [(n.start_tick, n.end_tick, n.chord_pitch_rank) for n in graces] == [(0,120,0),(0,120,1)]
        assert [e.start_tick for e in events if e.pitch in (64, 67)] == [120, 120]
        assert sum(k.is_rest for k in result.bridge.keys.values()) == 1
    elif key == "g02":
        assert [n.measure_seq_idx for n in sync.notes] == [0, 1, 2, 2]*2
        assert events[4].start_tick == 7680
    elif key == "g03":
        assert len(events) == 2 and [s.text for s in sync.lyrics] == ["Một", "Hai"]
        assert [[s.measure_seq_idx for s in n.tied_visual_segments] for n in events] == [[0,1],[0,2]]
        for e, line in zip(events, sync.lyrics):
            a, b = e.tied_visual_segments
            assert a.end_ms == b.start_ms and b.end_ms == e.end_ms == line.end_ms
            assert line.mei_syl_id == sync.lyric_id_to_mei_syl_id[line.lyric_id]
    elif key == "g04":
        assert max(t.us_per_qn for t in sync.tempo_map) == 16_777_215
        assert events[1].start_tick-events[0].end_tick == 480
        assert strict.tracks[0] != smf.tracks[0]
        assert next(e.data for e in smf.tracks[0] if e.meta == 0x58) == bytes([6, 3, 36, 8])
    elif key == "g05":
        assert len(tracks) == len({e.channel_abs for e in events}) == 18
        assert [e.data[0] for e in wire if e.meta == 0x21] == [0]*15 + [1]*3
        assert all(e.channel != 9 for e in events)
    elif key == "g06":
        assert [e.pitch for e in events if e.channel == 9] == [35, 39]
        assert {e.channel for e in events if e.port == 1} == set(range(4))
        for ch in range(4):
            track = next(t for t in smf.tracks if any(e.status == 0xE0+ch for e in t))
            assert [tuple(e.data) for e in track if e.status == 0xB0+ch and e.tick == 0
                    and e.data[0] in {101, 100, 6, 38}] == [
                        (101,0), (100,0), (6,2), (38,0), (101,127), (100,127)]
            bends = [e for e in track if e.status == 0xE0+ch]
            assert bends[0].data != bends[-1].data == b"\x00\x40"
            assert bends[-1].tick > next(e.tick for e in track if e.status == 0x80+ch)
    elif key == "g07":
        assert [e.string for e in wire if e.meta == 5] == [
            "Tiếng Việt", "你好 ピアノ 한글", "سلام שלום", "星"*48]
        assert b"\xff\x05\x81\x10" + ("星"*48).encode() in (tmp_path/"output.mid").read_bytes()
        assert wire[0].string == "Tiếng hát 歌 שלום"
    elif key == "g08":
        for channel in (0, 3):
            controls = [e for e in wire if e.status == 0xB0+channel]
            for cc in (64, 66, 67):
                assert [e.data[1] for e in controls if e.data[0] == cc] == [127, 0]
            assert controls[-1].data == b"\x7b\x00"
    elif key == "g09":
        assert [(e.tick, e.data[0]) for e in wire if e.status == 0xC1] == [(0, 40), (1920, 73)]
        assert [n.start_tick-p.end_tick for p, n in zip(events, events[1:])] == [1, 1]
    elif key == "g10":
        assert [e.start_tick for e in events[:7]] == [480*i for i in range(7)]
        assert events[7].start_tick == 3360 and events[12].start_tick == 6720
        assert events[-1].end_tick == 10080


def test_thread_isolation_and_determinism(tmp_path):
    barrier = Barrier(2)
    xml = dict(cases())["g01"]

    def run(i):
        dest = tmp_path/str(i)
        barrier.wait(timeout=20)
        DeterministicMidiCompiler().compile(xml, dest)
        return {p.relative_to(dest): p.read_bytes() for p in dest.rglob("*") if p.is_file()}

    with ThreadPoolExecutor(2) as pool:
        a, b = pool.map(run, [1, 2])
    assert a == b


def test_reject_sync_drift_and_wrong_utf8_lyric(tmp_path):
    result = DeterministicMidiCompiler().compile(dict(cases())["g07"], tmp_path)
    data = (tmp_path/"output.mid").read_bytes()
    altered = data.replace("星".encode(), "空".encode())
    with pytest.raises(ValueError, match="E403"):
        verify_sync(altered, result.sync_map)
    result.sync_map.lyrics[0].start_ms += 0.5
    with pytest.raises(ValueError, match="E403"):
        verify_sync(data, result.sync_map)


def test_septuplet_and_dynamic_divisions(tmp_path):
    # Two different integer scales within one part and a hidden padded rest.
    xml = score(("Piano", bar(1, attributes(3, div=7) +
                 "".join(note(s+"4", kind="16th") for s in "CDEFGAB") +
                 "<attributes><divisions>2</divisions></attributes>" + note(duration=2)), ""))
    result = DeterministicMidiCompiler().compile(xml, tmp_path)
    assert result.sync_map.ppqn == 1680
    assert result.sync_map.events[-1].start_tick == 1680
    assert len(result.bridge.keys) == 9


def test_numeric_layer_rank_for_named_voices_and_chord_lyric(tmp_path):
    raw = score(("Piano", bar(1, attributes(1) +
                 note("C4", voice="upper", lyrics=("xin",)) +
                 note("E4", voice="upper", chord=True) +
                 "<backup><duration>1</duration></backup>" + note("G3", voice="lower")), ""))
    result = DeterministicMidiCompiler().compile(raw, tmp_path)
    assert {n.per_staff_layer_rank for n in result.sync_map.notes} == {1, 2}
    line, = result.sync_map.lyrics
    assert line.text == "xin"
    assert result.sync_map.lyric_id_to_mei_syl_id[line.lyric_id] == line.mei_syl_id


def test_renew_stems_and_immediate_microtone_reuse(tmp_path):
    compiler = DeterministicMidiCompiler()
    compiler.compile(dict(cases())["g05"], tmp_path)
    unrelated = tmp_path / "stems" / "extra.mid"
    unrelated.write_bytes(b"user file")
    raw = score(("Viola", bar(1, attributes(2)+note(alter=".5")+note("G4", alter="-.5")), ""))
    output = compiler.compile(raw, tmp_path)
    assert unrelated.read_bytes() == b"user file"
    tracks = read_smf(tmp_path/"output.mid").tracks
    assert len(list((tmp_path/"stems").glob("track_*.mid"))) == len(tracks)-1
    assert output.sync_map.events[0].end_tick == 959
    assert [(e.tick, e.data[1]) for track in tracks for e in track if e.status >> 4 == 14] == [
        (0, 80), (960, 64), (960, 48), (1921, 64)]


def test_multiple_pages_and_different_layer_numbers(tmp_path):
    bars = "".join(bar(i, (attributes(4) if i == 1 else "") + note(voice=5)*4) for i in range(1, 125))
    output = DeterministicMidiCompiler().compile(score(("Piano", bars, "")), tmp_path)
    pages = output.sync_map.mei_id_to_page
    assert len(pages) == 496 and max(pages.values()) >= 2
    assert all(n.per_staff_layer_rank == 1 for n in output.sync_map.notes)
    assert pages[output.sync_map.notes[0].mei_xml_id] < pages[output.sync_map.notes[-1].mei_xml_id]
