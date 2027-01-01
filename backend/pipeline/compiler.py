"""Compile a local symbolic score, validating the staged bytes before publication."""
import json
from collections import Counter
from contextlib import nullcontext
from dataclasses import dataclass, replace
from fractions import Fraction as Q
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from backend.core.schemas import (StructuredError, SyncEvent, SyncLyric, SyncMapRoot,
                                  SyncNote, VisualSegment)
from ._mei_bridge import Bridge, build_bridge
from .ingestion import ingest
from .midi_writer import _tick, MidiWriter, WrittenMidi, encode_smf, read_smf, verify_smf
from .realizer import CompilerConfig, ScoreRealizer
from .sanitizer import DeterministicSanitizer
from .unfolder import ScoreUnfolder, _read_part


@dataclass(frozen=True)
class Compilation:
    output_dir: Path
    sync_map: SyncMapRoot
    bridge: Bridge
    max_error_ms: Q
    midi: bytes = b""
    timeline: dict | None = None


def _obsolete_stems(out, names):
    """Only retire files identical to stems of the previous full mix."""
    previous = out / "output.mid"
    if not previous.is_file() or (out / "stems").is_symlink():
        return []
    try:
        old = read_smf(previous)
    except ValueError:
        return []
    obsolete = []
    for i, track in enumerate(old.tracks[1:], 1):
        path = out / "stems" / f"track_{i:03}.mid"
        if path.name in names or not path.is_file() or path.is_symlink():
            continue
        if path.read_bytes() == encode_smf(old.ppqn, [old.tracks[0], track]):
            obsolete.append(path)
    return obsolete


def _mxl(clean):
    data = BytesIO()
    with ZipFile(data, "w") as archive:
        archive.writestr(ZipInfo("mimetype"), b"application/vnd.recordare.musicxml")
        archive.writestr(ZipInfo("META-INF/container.xml"),
                         b'<?xml version="1.0" encoding="UTF-8"?>'
                         b'<container><rootfiles><rootfile full-path="score.musicxml" '
                         b'media-type="application/vnd.recordare.musicxml+xml"/>'
                         b'</rootfiles></container>', compress_type=ZIP_DEFLATED)
        archive.writestr(ZipInfo("score.musicxml"), clean, compress_type=ZIP_DEFLATED)
    return data.getvalue()


def _sync(written: WrittenMidi, bridge, performance, root, version):
    clock = written.score.integral()
    lengths = {e.musicxml_note_id: e.duration_q for p in root.iterfind("part")
               for b in _read_part(p, include_silent=True) for e in b.events if e.musicxml_note_id}
    sync = SyncMapRoot(score_version=version, ppqn=written.score.ppqn, tempo_map=clock.tempo_map,
                       mei_id_to_page=bridge.mei_id_to_page, musicxml_to_mei=bridge.mei_ids,
                       lyric_id_to_mei_syl_id=bridge.mei_syl_ids,
                       mei_syl_id_to_lyric_id={v: k for k, v in bridge.mei_syl_ids.items()},
                       warnings=[*bridge.warnings, *performance.warnings])

    def interval(start, end):
        return dict(start_tick=start, end_tick=end, start_ms=float(clock.ms(start)),
                    end_ms=float(clock.ms(end)))

    for i, (note, span) in enumerate(zip(written.notes, written.spans, strict=True)):
        when = interval(note.start_tick, note.end_tick)
        segments = [VisualSegment(
            musicxml_note_id=s.musicxml_note_id, mei_xml_id=s.mei_xml_id,
            measure_seq_idx=s.measure_seq_idx, onset_fraction=s.onset_q,
            duration_fraction=s.duration_q,
            **interval(clock.tick_at_ms(s.start_ms), clock.tick_at_ms(s.end_ms)))
            for s in note.tied_visual_segments]
        sync.events.append(SyncEvent(
            part_id=note.part_id, port=note.port, channel=note.channel, channel_abs=note.channel_abs,
            pitch=note.pitch, velocity=note.velocity, program=note.program,
            musicxml_note_id=note.musicxml_note_id or None, mei_xml_id=note.mei_xml_id or None,
            repeat_pass=note.repeat_pass, is_harmony=note.is_harmony,
            tied_visual_segments=segments, **when))
        # A simultaneous unison has one physical attack but multiple visual IDs.
        for source in span.sources:
            n = performance.notes[source]
            if n.is_harmony:
                continue
            key = bridge.keys[n.musicxml_note_id]
            sync.notes.append(SyncNote(
                musicxml_note_id=n.musicxml_note_id, mei_xml_id=n.mei_xml_id,
                mei_syl_id=n.lyrics[0].mei_syl_id if n.lyrics else None,
                duration_fraction=lengths[n.musicxml_note_id], channel_abs=note.channel_abs,
                microtone_cents=float(n.microtone_cents), tied_visual_segments=segments,
                **key._asdict(), **when))
            for line in n.lyrics:
                sync.lyrics.append(SyncLyric(
                    event_idx=i, lyric_id=line.lyric_id, musicxml_note_id=n.musicxml_note_id,
                    mei_xml_id=n.mei_xml_id, mei_syl_id=line.mei_syl_id, verse=line.verse,
                    text=line.text, line_role=line.line_role, **when))
    return sync


def verify_sync(midi: bytes | Path, sync: SyncMapRoot) -> Q:
    """Check serialized sync timing against the reader's Track 0 and wire events."""
    verify_smf(midi)
    parsed = read_smf(midi)
    clock = parsed.integral()
    if clock.tempo_map != sync.tempo_map or parsed.ppqn != sync.ppqn:
        raise ValueError("E403: conductor mismatch")
    starts, ends, lyrics = Counter(), Counter(), Counter()
    for track in parsed.tracks[1:]:
        port = 0
        for e in track:
            if e.meta == 0x21:
                port = e.data[0]
            elif e.meta == 5:
                lyrics[e.tick, e.string] += 1
            elif e.status >> 4 == 9:
                starts[port, e.status & 15, e.data[0], e.tick, e.data[1]] += 1
            elif e.status >> 4 == 8:
                ends[port, e.status & 15, e.data[0], e.tick] += 1
    if (starts != Counter((e.port, e.channel, e.pitch, e.start_tick, e.velocity) for e in sync.events)
            or ends != Counter((e.port, e.channel, e.pitch, e.end_tick) for e in sync.events)
            or lyrics != Counter((s.start_tick, s.text) for s in sync.lyrics)):
        raise ValueError("E403: serialized events differ from SMF")
    error = Q(0)
    for item in (*sync.events, *sync.notes, *sync.lyrics):
        if isinstance(item, SyncLyric):
            event = sync.events[item.event_idx]
            if (item.start_tick, item.end_tick) != (event.start_tick, event.end_tick):
                raise ValueError("E403: misplaced lyric")
        for point in (item, *getattr(item, "tied_visual_segments", ())):
            if not item.start_tick <= point.start_tick < point.end_tick <= item.end_tick:
                raise ValueError("E403: invalid segment bounds")
            error = max(error, abs(clock.ms(point.start_tick) - Q(str(point.start_ms))),
                        abs(clock.ms(point.end_tick) - Q(str(point.end_ms))))
    if error >= Q(1, 2):
        raise ValueError(f"E403: sync_map timing drift {error} ms")
    return error


def _player_timeline(timeline, perf, smf):
    """Preserve empty bars, repeat passes, rehearsal marks and caesura gaps for the web player."""
    labels = {}
    for part in timeline.root.findall("part"):
        for i, measure in enumerate(part.findall("measure")):
            for mark in measure.findall("direction/direction-type/rehearsal"):
                if (label := (mark.text or "").strip()):
                    labels.setdefault(i, {})[label] = None
    key = timeline.root.find("part/measure/attributes/key")
    signature = {}
    if key is not None and (fifths := key.findtext("fifths")) is not None:
        signature = {"key": {"fifths": int(fifths), "mode": key.findtext("mode")}}
    return {
        **signature,
        "bars": [{"tick": _tick(perf, m.onset_q), "number": m.number,
                  "pass": m.repeat_pass, "marks": list(labels.get(m.measure_seq_idx, ()))}
                 for m in timeline.measures],
        "end": _tick(perf, timeline.duration_q),
        "gaps": [[g.start_tick, g.end_tick] for g in perf.caesura_gaps],
        "time_signatures": [{"tick": e.tick, "beats": e.data[0], "unit": 2 ** e.data[1]}
                            for e in smf.tracks[0] if e.meta == 0x58],
        "stems": [next((e.string for e in track if e.meta == 3), f"Track {i}")
                  for i, track in enumerate(smf.tracks[1:], 1)],
    }


class DeterministicMidiCompiler:
    def __init__(self, config: CompilerConfig | None = None):
        self.config = config or CompilerConfig()

    def compile(self, source: Path | str | bytes, out_dir: Path | str, *, score_version=1) -> Compilation:
        if isinstance(source, str):
            source = source.encode("utf-8") if source.lstrip().startswith("<") else Path(source)
        raw = ingest(source)
        if isinstance(raw, StructuredError):
            raise ValueError(f"{raw.code.value}: {raw.message}")
        clean = DeterministicSanitizer().sanitize(raw)
        return self.compile_clean(clean, out_dir, score_version=score_version)

    def compile_clean(self, clean: bytes, out_dir: Path | str, *, score_version=1,
                      player=False, omr=False, private_stage=False, editor=None) -> Compilation:
        """Compile MusicXML already validated by the job sanitizer."""
        bridge = build_bridge(clean, omr=omr)
        score = ScoreUnfolder().unfold(clean, mei_ids=bridge.mei_ids, mei_syl_ids=bridge.mei_syl_ids)
        names = {p.get("id"): p.findtext("part-name") or p.get("id")
                 for p in score.root.iterfind("part-list/score-part")}
        title = (score.root.findtext("work/work-title") or score.root.findtext("movement-title")
                 or "Conductor")
        writer = MidiWriter()

        def render(mode, stems):
            perf = ScoreRealizer(replace(self.config, mode=mode)).realize(score)
            return perf, writer.write(perf, names=names, title=title, stems=stems)

        perf, output = render("expressive", True)
        _, strict = render("strict_quantized", False)
        sync = _sync(output, bridge, perf, score.root, score_version)
        out = Path(out_dir)
        timeline = _player_timeline(score, perf, output.score) if player else None
        if editor:
            timeline["editor"] = editor(bridge, sync)
        # HITL already owns a private directory and will atomically publish
        # the whole tree. Avoid a second staging tree and per-file renames.
        if private_stage and (not out.is_dir() or any(out.iterdir())):
            raise ValueError("Expected an empty staging directory")
        if not private_stage:
            out.mkdir(parents=True, exist_ok=True)
        with (nullcontext(out) if private_stage else TemporaryDirectory(dir=out)) as folder:
            stage = Path(folder)
            (stage / "stems").mkdir()
            for name, blob in output.stems.items():
                (stage / "stems" / name).write_bytes(blob)
            (stage / "output.mid").write_bytes(output.data)
            (stage / "output_strict.mid").write_bytes(strict.data)
            (stage / "output.mei").write_bytes(bridge.mei)
            (stage / "clean.mxl").write_bytes(_mxl(clean))
            metadata = stage / "sync_map.json"
            metadata.write_bytes(sync.model_dump_json(indent=2).encode("utf-8"))
            saved = SyncMapRoot.model_validate_json(metadata.read_bytes())
            error = verify_sync(stage / "output.mid", saved)
            verify_smf(stage / "output_strict.mid", strict.notes)
            if timeline is not None:
                (stage / "timeline.json").write_text(json.dumps(timeline, ensure_ascii=False), encoding="utf-8")
            if private_stage:
                return Compilation(out, saved, bridge, max(error, output.max_error_ms, strict.max_error_ms),
                                   output.data, timeline)
            if player:
                (stage / "timeline.json").replace(out / "timeline.json")
            destination = out / "stems"
            destination.mkdir(exist_ok=True)
            obsolete = _obsolete_stems(out, output.stems)
            for path in (stage / "stems").iterdir():
                verify_smf(path)
                path.replace(destination / path.name)
            for path in obsolete:
                path.unlink()
            for name in ("output.mid", "output_strict.mid", "output.mei", "clean.mxl", "sync_map.json"):
                (stage / name).replace(out / name)
        return Compilation(out, saved, bridge, max(error, output.max_error_ms, strict.max_error_ms),
                           output.data, timeline)
