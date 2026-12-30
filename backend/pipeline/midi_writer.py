"""Explicit-status SMF 1 codec and verified performance export. No MIDI dependencies."""
from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
from dataclasses import dataclass, replace
from fractions import Fraction as Q
from math import lcm
from pathlib import Path
from struct import pack, unpack_from
from typing import TYPE_CHECKING
from unicodedata import normalize

from backend.core.schemas import TempoChange
from ._tempo import TempoIntegral, select_ppqn

if TYPE_CHECKING:
    from .realizer import MidiNote, Performance

_TEXT = range(1, 10)
_LENGTHS = {0x00: 2, 0x20: 1, 0x21: 1, 0x2F: 0, 0x51: 3, 0x54: 5, 0x58: 4, 0x59: 2}
_RPN = ((101, 0), (100, 0), (6, 2), (38, 0), (101, 127), (100, 127))
_CLEAN = ((11, 127), (64, 0), (66, 0), (67, 0), (123, 0))


def encode_vlq(value: int) -> bytes:
    if type(value) is not int or not 0 <= value <= 0x0FFF_FFFF:
        raise ValueError("Out of range SMF VLQ")
    data = bytearray([value & 127])
    while value > 127:
        value >>= 7
        data.append(128 | (value & 127))
    return bytes(reversed(data))


def decode_vlq(data: bytes, pos=0) -> tuple[int, int]:
    value = 0
    for _ in range(4):
        if not 0 <= pos < len(data):
            raise ValueError("Truncated VLQ")
        octet = data[pos]
        pos += 1
        value = value * 128 + (octet & 127)
        if octet < 128:
            return value, pos
    raise ValueError("VLQ exceeds four bytes")


@dataclass(frozen=True)
class Event:
    tick: int
    status: int
    data: bytes
    meta: int | None = None

    @classmethod
    def text(cls, tick, tag, value):
        if tag not in _TEXT:
            raise ValueError("Invalid text meta type")
        return cls(tick, 0xFF, normalize("NFC", value).encode("utf-8"), tag)

    @property
    def string(self):
        return self.data.decode("utf-8") if self.meta in _TEXT else None

    @property
    def order(self):
        if self.meta == 0x2F:
            return 6
        if self.status == 0xFF:
            return 0
        kind = self.status >> 4
        if kind == 0xC or (kind == 0xB and self.data[0] in {0, 32}):
            return 1
        if kind == 0x9 and not self.data[1]:
            return 4
        return {0xE: 3, 0x8: 4, 0x9: 5}.get(kind, 2)

    def validate(self):
        if self.tick < 0:
            raise ValueError("Negative tick")
        if self.status == 0xFF:
            if self.meta is None or not 0 <= self.meta <= 127:
                raise ValueError("Invalid meta type")
            if _LENGTHS.get(self.meta, len(self.data)) != len(self.data):
                raise ValueError("Invalid meta length")
            if self.meta in _TEXT and normalize("NFC", self.string) != self.string:
                raise ValueError("Text is not NFC")
            if self.meta == 0x51 and not int.from_bytes(self.data, "big"):
                raise ValueError("Zero tempo")
            if self.meta == 0x21 and self.data[0] > 127:
                raise ValueError("Invalid MIDI port")
        elif self.meta is not None:
            raise ValueError("Unexpected meta type")
        elif self.status not in (0xF0, 0xF7):
            size = 1 if self.status >> 4 in (0xC, 0xD) else 2
            if not 128 <= self.status < 240 or len(self.data) != size or any(b > 127 for b in self.data):
                raise ValueError("Invalid channel message")


@dataclass(frozen=True)
class Smf:
    ppqn: int
    tracks: tuple[tuple[Event, ...], ...]

    def integral(self):
        return TempoIntegral(self.ppqn, [
            TempoChange(tick=e.tick, us_per_qn=int.from_bytes(e.data, "big"))
            for e in self.tracks[0] if e.meta == 0x51])


def _chunk(events):
    payload = bytearray()
    previous = 0
    for e in events:
        e.validate()
        payload.extend(encode_vlq(e.tick - previous))
        previous = e.tick
        payload.append(e.status)  # never elide a status byte
        if e.meta is not None:
            payload.append(e.meta)
        if e.status in (0xFF, 0xF0, 0xF7):
            payload.extend(encode_vlq(len(e.data)))
        payload.extend(e.data)
    return b"MTrk" + pack(">I", len(payload)) + payload


def encode_smf(ppqn, tracks) -> bytes:
    if not 0 < ppqn < 32768 or not 0 < len(tracks) < 65536:
        raise ValueError("Invalid SMF 1 division or track count")
    output = bytearray(pack(">4sIHHH", b"MThd", 6, 1, len(tracks), ppqn))
    for events in tracks:
        ordered = sorted(events, key=lambda e: (e.tick, e.order))
        endings = [i for i, e in enumerate(ordered) if e.meta == 0x2F]
        if not endings:
            ordered.append(Event(ordered[-1].tick if ordered else 0, 0xFF, b"", 0x2F))
        elif endings != [len(ordered) - 1]:
            raise ValueError("Misplaced end of track")
        output.extend(_chunk(ordered))
    return bytes(output)


def _parse_track(raw, allow_running, *, importing=False):
    pos = tick = 0
    running = None
    while pos < len(raw):
        delta, pos = decode_vlq(raw, pos)
        tick += delta
        if pos == len(raw):
            raise ValueError("Missing status")
        status = raw[pos]
        if status >= 128:
            pos += 1
            running = status if status < 240 else None
        elif allow_running and running is not None:
            status = running
        else:
            raise ValueError("Unexpected running status")
        meta = None
        if status == 0xFF:
            if pos >= len(raw):
                raise ValueError("Missing meta type")
            meta = raw[pos]
            pos += 1
        if status in (0xFF, 0xF0, 0xF7):
            size, pos = decode_vlq(raw, pos)
        else:
            size = 1 if status >> 4 in (0xC, 0xD) else 2
        if pos + size > len(raw):
            raise ValueError("Truncated SMF event")
        event = Event(tick, status, raw[pos:pos+size], meta)
        pos += size
        if importing and meta in _TEXT:
            # Text encodings in external MIDI are unspecified. No metadata
            # is used to construct the score or filenames.
            continue
        event.validate()
        yield event
        if meta == 0x2F:
            if pos != len(raw):
                raise ValueError("Trailing data after end of track")
            return
    raise ValueError("Missing end of track")


def read_smf(source: bytes | Path, *, allow_running=False, importing=False) -> Smf:
    raw = source.read_bytes() if isinstance(source, Path) else source
    if len(raw) < 14:
        raise ValueError("Truncated SMF header")
    magic, size, fmt, count, ppqn = unpack_from(">4sIHHH", raw)
    format_ok = fmt == 1 or (importing and fmt == 0 and count == 1)
    if (magic, size) != (b"MThd", 6) or not format_ok or not count or not 0 < ppqn < 32768:
        raise ValueError("Expected SMF format 1 with PPQN division")
    pos, tracks = 14, []
    remaining = 500_000
    for _ in range(count):
        if pos + 8 > len(raw) or raw[pos:pos+4] != b"MTrk":
            raise ValueError("Missing MTrk")
        length = unpack_from(">I", raw, pos+4)[0]
        pos += 8
        if pos + length > len(raw):
            raise ValueError("Truncated MTrk")
        events = []
        for event in _parse_track(raw[pos:pos+length], allow_running, importing=importing):
            remaining -= 1
            if importing and remaining < 0:
                raise ValueError("Too many MIDI events")
            events.append(event)
        tracks.append(tuple(events))
        pos += length
    if pos != len(raw):
        raise ValueError("Trailing SMF data")
    return Smf(ppqn, tuple(tracks))


@dataclass(frozen=True)
class Span:
    port: int
    channel: int
    pitch: int
    start_tick: int
    end_tick: int
    sources: tuple[int, ...] = ()

    @property
    def key(self):
        return self.port, self.channel, self.pitch


def resolve_overlaps(spans, gap=1) -> list[Span]:
    """Shorten the previous attack. Coalesce unisons without room to retrigger."""
    if gap not in (1, 2):
        raise ValueError("Re-trigger gap must be one or two ticks")
    result = []
    last = {}
    for s in sorted(spans, key=lambda s: s.start_tick):
        if not 0 <= s.start_tick < s.end_tick:
            raise ValueError("Invalid note span")
        if s.key in last:
            i = last[s.key]
            old = result[i]
            cut = s.start_tick - gap
            if cut <= old.start_tick:
                result[i] = replace(old, end_tick=max(s.end_tick, old.end_tick),
                                    sources=old.sources + s.sources)
                continue
            if old.end_tick > cut:
                result[i] = replace(old, end_tick=cut)
        last[s.key] = len(result)
        result.append(s)
    return result


def _tick(performance, q, end=False):
    count = (bisect_left if end else bisect_right)(performance.caesura_positions, q)
    return round((q + count * performance.caesura_gap_q) * performance.ppqn)


def _meter_event(tick, groups):
    unit = lcm(*(u for _, u in groups))
    beats = sum(n * (unit // u) for n, u in groups)
    if unit <= 0 or unit & (unit - 1) or not 1 <= beats <= 255:
        raise ValueError("Meter is not representable in SMF")
    click = 36 if unit == 8 and beats in {6, 9, 12} else 24
    return Event(tick, 0xFF, bytes([beats, unit.bit_length() - 1, click, 8]), 0x58)


def _conductor(perf, title):
    events = [Event.text(0, 3, title)]
    for t in perf.tempo_map:
        events.append(Event(t.tick, 0xFF, t.us_per_qn.to_bytes(3, "big"), 0x51))
    meters = {}
    for m in perf.meters:
        meters.setdefault(_tick(perf, m.onset_q), m.groups)
    meters.setdefault(0, ((4, 4),))
    events.extend(_meter_event(tick, groups) for tick, groups in meters.items())
    return events


def _cc(tick, ch, cc, value):
    return Event(tick, 0xB0 | ch, bytes((cc, value)))


def _bend(tick, ch, value):
    return Event(tick, 0xE0 | ch, bytes(((8192+value) & 127, (8192+value) >> 7)))


@dataclass
class WrittenMidi:
    data: bytes
    stems: dict[str, bytes]
    notes: list["MidiNote"]
    spans: list[Span]
    score: Smf
    max_error_ms: Q


def _retime(perf, span, integral):
    source = perf.notes[span.sources[0]]
    segments = []
    for i, seg in enumerate(source.tied_visual_segments):
        start = span.start_tick if not i else max(span.start_tick, _tick(perf, seg.onset_q))
        end = (span.end_tick if i+1 == len(source.tied_visual_segments)
               else min(span.end_tick, _tick(perf, seg.onset_q + seg.duration_q, end=True)))
        if end > start:
            segments.append(replace(seg, start_ms=integral.ms(start), end_ms=integral.ms(end)))
    return replace(source, start_tick=span.start_tick, end_tick=span.end_tick,
                   start_ms=integral.ms(span.start_tick), end_ms=integral.ms(span.end_tick),
                   lyrics=tuple(line for idx in span.sources for line in perf.notes[idx].lyrics),
                   tied_visual_segments=tuple(segments))


def _schedule(perf):
    spans = []
    # On a legato MPE handoff, reset and new bend share a tick. Release
    # the old voice one tick earlier so it never hears the replacement bend.
    zero = {(b.port, b.channel, b.tick) for b in perf.pitch_bends if b.value == 0}
    handoffs = zero & {(b.port, b.channel, b.tick) for b in perf.pitch_bends if b.value}
    for i, n in enumerate(perf.notes):
        start = _tick(perf, n.onset_q)
        # A let-ring includes an absolute-time tail set by the realizer.
        end = n.end_tick if n.let_ring else _tick(perf, n.onset_q + n.duration_q, end=True)
        if (n.port, n.channel, end) in handoffs and end - start > 1:
            end -= 1
        spans.append(Span(n.port, n.channel, n.pitch, start, max(start + 1, end), (i,)))
    return resolve_overlaps(spans)


def verify_smf(source, notes=None, expected_text=None):
    """Reparse every track and pair actual wire events, independent of event sorting."""
    smf = read_smf(source)
    clock = smf.integral()
    pairs, strings, lyrics = [], [], []
    for index, track in enumerate(smf.tracks):
        active, controls, bends = {}, {}, {}
        used, seen_rpn = set(), defaultdict(list)
        port = 0
        previous = (-1, -1)
        for e in track:
            if (e.tick, e.order) < previous:
                raise ValueError("E403: invalid same-tick ordering")
            previous = e.tick, e.order
            if e.meta in _TEXT:
                strings.append((index, e.tick, e.meta, e.string))
                if e.meta == 5:
                    lyrics.append((e.tick, e.string))
            if e.meta == 0x21:
                port = e.data[0]
            if e.meta == 0x51 and index != 0:
                raise ValueError("E403: tempo outside conductor track")
            if e.status >= 0xF0:
                continue
            if index == 0:
                raise ValueError("E403: channel message on conductor track")
            kind, ch = e.status >> 4, e.status & 15
            used.add(ch)
            key = port, ch, e.data[0]
            if kind == 0x9 and e.data[1]:
                if key in active:
                    raise ValueError("E403: overlapping note")
                active[key] = e.tick
            elif kind in (0x8, 0x9):
                if key not in active or active[key] >= e.tick:
                    raise ValueError("E403: unmatched or zero-length note-off")
                pairs.append((*key, active.pop(key), e.tick))
            elif kind == 0xB:
                cc, value = e.data
                controls[ch, cc] = value
                if not e.tick and cc in {101, 100, 6, 38}:
                    seen_rpn[ch].append((cc, value))
            elif kind == 0xE:
                bends[ch] = e.data[0] + 128 * e.data[1] - 8192
        if active or any(bends.values()):
            raise ValueError("E403: stuck note or pitch bend")
        for ch in bends:
            if tuple(seen_rpn[ch]) != _RPN:
                raise ValueError("E403: missing pitch bend sensitivity")
        for ch in used:
            if any(controls.get((ch, cc)) != value for cc, value in _CLEAN):
                raise ValueError("E403: controller leak or missing reset")
    if expected_text is not None and strings != expected_text:
        raise ValueError("E403: UTF-8 metadata mismatch")
    released = {}
    for port, ch, pitch, start, end in sorted(pairs):
        if released.get((port, ch, pitch), -1) >= start:
            raise ValueError("E403: missing pitch re-trigger gap")
        released[port, ch, pitch] = end
    error = Q(0)
    if notes is not None:
        actual = sorted(pairs)
        expected = sorted(notes, key=lambda n: (n.port, n.channel, n.pitch, n.start_tick, n.end_tick))
        if len(actual) != len(expected):
            raise ValueError("E403: unexpected note count")
        if Counter(lyrics) != Counter((n.start_tick, normalize("NFC", line.text))
                                     for n in notes for line in n.lyrics):
            raise ValueError("E403: lyric mismatch")
        for (port, ch, pitch, start, end), n in zip(actual, expected):
            if (port, ch, pitch, start, end) != (n.port, n.channel, n.pitch, n.start_tick, n.end_tick):
                raise ValueError("E403: note mismatch")
            error = max(error, abs(clock.ms(start) - n.start_ms), abs(clock.ms(end) - n.end_ms))
            for seg in n.tied_visual_segments:
                for ms in (seg.start_ms, seg.end_ms):
                    if not n.start_ms <= ms <= n.end_ms:
                        raise ValueError("E403: segment outside note")
                    error = max(error, abs(clock.ms(clock.tick_at_ms(ms)) - ms))
    if error >= Q(1, 2):
        raise ValueError(f"E403: timing error {error} ms")
    return error


def _texts(tracks):
    return [(i, e.tick, e.meta, e.string) for i, track in enumerate(tracks)
            for e in sorted(track, key=lambda e: (e.tick, e.order)) if e.meta in _TEXT]


class MidiWriter:
    """One playable track per part and port, and one conductor per file."""

    def write(self, performance: "Performance", *, names=None, title="Conductor",
              stems=True) -> WrittenMidi:
        perf = performance
        names = names or {}
        if perf.ppqn not in (960, 1680, 3360):
            raise ValueError("Unsupported PPQN")
        conductor = _conductor(perf, title)
        spans = _schedule(perf)
        reference = TempoIntegral(perf.ppqn, perf.tempo_map)
        notes = [_retime(perf, s, reference) for s in spans]
        parts = defaultdict(list)
        channels = defaultdict(set)
        by_track = defaultdict(list)
        harmony = {(n.part_id, n.port, n.channel) for n in notes if n.is_harmony}

        def key(item):
            return (item.part_id, item.port, (item.part_id, item.port, item.channel) in harmony)

        def add(item, event):
            parts[key(item)].append(event)
            channels[key(item)].add(item.channel)

        for p in perf.program_changes:
            add(p, _cc(p.tick, p.channel, 0, p.bank >> 7))
            add(p, _cc(p.tick, p.channel, 32, p.bank & 127))
            add(p, Event(p.tick, 0xC0 | p.channel, bytes([p.program])))
        for cc in perf.control_changes:
            add(cc, _cc(cc.tick, cc.channel, cc.controller, cc.value))
        bends = defaultdict(list)
        for b in perf.pitch_bends:
            bends[b.port, b.channel].append(b)
        for (_, ch), sequence in bends.items():
            for cc, value in _RPN:
                add(sequence[0], _cc(0, ch, cc, value))
            for i, b in enumerate(sequence):
                tick = b.tick
                if b.value == 0:
                    # Leave the old bend in place through its note-off. On
                    # immediate reuse the reset precedes the next bend.
                    if i + 1 == len(sequence) or sequence[i+1].tick > tick:
                        tick += 1
                add(b, _bend(tick, ch, b.value))
        for n in notes:
            by_track[key(n)].append(n)
            for line in n.lyrics:
                add(n, Event.text(n.start_tick, 5, line.text))
            add(n, Event(n.start_tick, 0x90 | n.channel, bytes((n.pitch, n.velocity))))
            add(n, Event(n.end_tick, 0x80 | n.channel, bytes((n.pitch, 0))))
        # A score consisting entirely of rests is still a timed Format 1 file.
        if not parts:
            parts[next(iter(names), "Rest"), 0, False] = []
        finish = max([_tick(perf, perf.duration_q), *(e.tick for e in conductor),
                      *(e.tick for track in parts.values() for e in track)]) + 1
        conductor.append(Event(finish, 0xFF, b"", 0x2F))
        tracks, files = [conductor], {}
        for i, (track_key, events) in enumerate(parts.items(), 1):
            pid, port, accompaniment = track_key
            name = names.get(pid, pid) + (" – Harmony" if accompaniment else "")
            events[:0] = [Event.text(0, 3, name), Event(0, 0xFF, bytes([port]), 0x21)]
            for ch in sorted(channels[track_key]):
                events.extend(_cc(finish, ch, cc, value) for cc, value in _CLEAN)
            events.append(Event(finish, 0xFF, b"", 0x2F))
            tracks.append(events)
            if stems:
                pair = [conductor, events]
                data = encode_smf(perf.ppqn, pair)
                verify_smf(data, by_track[track_key], _texts(pair))
                files[f"track_{i:03}.mid"] = data
        data = encode_smf(perf.ppqn, tracks)
        error = verify_smf(data, notes, _texts(tracks))
        parsed = read_smf(data)
        integral = parsed.integral()
        if integral.tempo_map != perf.tempo_map:
            raise ValueError("E403: altered tempo stream")
        notes = [_retime(perf, s, integral) for s in spans]
        return WrittenMidi(data, files, notes, spans, parsed, error)
