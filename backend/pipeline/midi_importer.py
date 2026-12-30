"""Bounded SMF 0/1 import. Quantize absolute endpoints to a 32nd-note grid."""
from bisect import bisect_right
from collections import defaultdict, deque
from decimal import Decimal
from fractions import Fraction

from lxml import etree as xml

from ._lexicon import DATA
from .midi_writer import read_smf

DIV = 8
TYPES = {32: "whole", 16: "half", 8: "quarter", 4: "eighth", 2: "16th", 1: "32nd"}


def _put(parent, tag, value):
    xml.SubElement(parent, tag).text = str(value)


def _decode(raw):
    smf = read_smf(raw, importing=True, allow_running=True)
    parts = defaultdict(list)
    meters, tempos = {0: (4, 4)}, {0: 500000}
    total = 0
    for track in smf.tracks:
        port = 0
        programs = defaultdict(int)
        held = defaultdict(deque)
        for e in track:
            t = round(Fraction(e.tick * DIV, smf.ppqn))
            kind, channel = divmod(e.status, 16)
            if e.meta == 0x58:
                beats, power = e.data[:2]
                if not 1 <= beats <= 64 or power > 5:
                    raise ValueError("Unsupported MIDI meter")
                meters[t] = beats, 1 << power
            elif e.meta == 0x51:
                tempos[t] = int.from_bytes(e.data, "big")
            elif e.meta == 0x21:
                port = e.data[0]
            elif kind == 12:
                programs[port, channel] = e.data[0]
            elif kind in (8, 9):
                pitch, velocity = e.data
                queue = held[port, channel, pitch]
                if kind == 9 and velocity:
                    queue.append((t, velocity, programs[port, channel]))
                elif queue:
                    start, velocity, program = queue.popleft()
                    if channel != 9 and pitch < 12:
                        raise ValueError("Pitch below MusicXML octave 0")
                    parts[port, channel, program].append((start, max(start+1, t), pitch, velocity))
                    total += 1
                    if total > 50000 or len(parts) > 128:
                        raise ValueError("MIDI score too large")
        if any(held.values()):
            raise ValueError("Missing MIDI note-off")
    if not parts:
        raise ValueError("No MIDI notes")
    return parts, meters, tempos


def _bars(end, meters, part_count):
    changes = deque(sorted(meters))
    start, bars = 0, []
    while start < end:
        if changes and changes[0] == start:
            meter = meters[changes.popleft()]
        beats, unit = meter
        length = beats * 4 * DIV // unit
        stop = min(start + length, changes[0]) if changes else start + length
        bars.append((start, stop, meter, stop-start < length))
        if len(bars) * part_count > 12000:
            raise ValueError("Excessive MIDI timeline")
        start = stop
    return bars


def _voices(notes, split):
    # Identical spans form chords. Other overlaps need independent cursors.
    groups = defaultdict(list)
    for start, stop, pitch, velocity in notes:
        staff = 2 if split and pitch < 60 else 1
        groups[staff, start, stop].append((pitch, velocity))
    ends = defaultdict(list)
    for (staff, start, stop), chord in sorted(groups.items()):
        slots = ends[staff]
        slot = next((i for i, end in enumerate(slots) if end <= start), len(slots))
        if slot >= 16:
            raise ValueError("Too many independent MIDI voices")
        if slot == len(slots):
            slots.append(stop)
        slots[slot] = stop
        yield staff, slot+1, start, stop, sorted(chord)


def _segment(bar, staff, voice, start, stop, chord=(), *, before=False, after=False, drums=None):
    while start < stop:
        size = next(v for v in TYPES if v <= stop-start)
        dot = size >= 2 and stop-start == 3*size//2
        duration = size + (size//2 if dot else 0)
        for i, (pitch, velocity) in enumerate(chord or [(None, 0)]):
            note = xml.SubElement(bar, "note")
            if i:
                xml.SubElement(note, "chord")
            if pitch is None:
                xml.SubElement(note, "rest")
            else:
                note.set("dynamics", str(round(Fraction(velocity*100, 90))))
                if drums:
                    pos = xml.SubElement(note, "unpitched")
                    _put(pos, "display-step", "C")
                    _put(pos, "display-octave", 5)
                else:
                    pos = xml.SubElement(note, "pitch")
                    _put(pos, "step", "CCDDEFFGGAAB"[pitch % 12])
                    if pitch % 12 in (1, 3, 6, 8, 10):
                        _put(pos, "alter", 1)
                    _put(pos, "octave", pitch//12-1)
            _put(note, "duration", duration)
            ties = []
            if chord:
                if before:
                    ties.append("stop")
                if after or start+duration < stop:
                    ties.append("start")
                for mark in ties:
                    xml.SubElement(note, "tie", type=mark)
                if drums:
                    xml.SubElement(note, "instrument", id=drums[pitch])
            _put(note, "voice", voice + (staff-1)*16)
            _put(note, "type", TYPES[size])
            if dot:
                xml.SubElement(note, "dot")
            _put(note, "staff", staff)
            if ties:
                notation = xml.SubElement(note, "notations")
                for mark in ties:
                    xml.SubElement(notation, "tied", type=mark)
        start += duration
        before = True


def _instrument(roster, pid, address, pitches):
    port, channel, program = address
    spec = xml.SubElement(roster, "score-part", id=pid)
    name = "Percussion" if channel == 9 else DATA["gm_programs"][str(program)]
    _put(spec, "part-name", name)
    ids = {}
    for i, key in enumerate(sorted(pitches) if channel == 9 else [None], 1):
        ids[key] = f"{pid}-I{i}"
        item = xml.SubElement(spec, "score-instrument", id=ids[key])
        _put(item, "instrument-name", DATA["gm_percussion"].get(str(key), name))
    xml.SubElement(spec, "midi-device", port=str(port+1))
    for key, iid in ids.items():
        midi = xml.SubElement(spec, "midi-instrument", id=iid)
        _put(midi, "midi-channel", channel+1)
        _put(midi, "midi-program", program+1)
        if key is not None:
            _put(midi, "midi-unpitched", key+1)
    return ids if channel == 9 else None


def midi_to_musicxml(raw: bytes) -> bytes:
    parts, meters, tempos = _decode(raw)
    end = max(note[1] for notes in parts.values() for note in notes)
    bars = _bars(end, meters, len(parts))
    starts = [b[0] for b in bars]
    changes = defaultdict(list)
    for t, us in sorted(tempos.items()):
        if t < end:
            changes[bisect_right(starts, t)-1].append((t, us))
    score = xml.Element("score-partwise", version="4.0")
    roster = xml.SubElement(score, "part-list")
    budget = 100000
    for index, (address, notes) in enumerate(parts.items(), 1):
        pid = f"P{index}"
        pitches = {n[2] for n in notes}
        drums = _instrument(roster, pid, address, pitches)
        split = len(parts) == 1 and not drums and address[2] < 8 and min(pitches) < 60 <= max(pitches)
        clefs = ["G", "F"] if split else ["percussion" if drums else "F" if max(pitches)<60 else "G"]
        part = xml.SubElement(score, "part", id=pid)
        lanes = defaultdict(lambda: defaultdict(list))
        for staff, voice, start, stop, chord in _voices(notes, split):
            for j in range(bisect_right(starts, start)-1, bisect_right(starts, stop-1)):
                budget -= len(chord)
                if budget < 0:
                    raise ValueError("Too many tied MIDI notes")
                lanes[j][staff, voice].append((start, stop, chord))
        for j, (left, right, meter, partial) in enumerate(bars):
            bar = xml.SubElement(part, "measure", number=str(j+1))
            if partial:
                bar.set("implicit", "yes")
            if not j or left in meters:
                attr = xml.SubElement(bar, "attributes")
                _put(attr, "divisions", DIV)
                time = xml.SubElement(attr, "time")
                _put(time, "beats", meter[0])
                _put(time, "beat-type", meter[1])
                if not j:
                    _put(attr, "staves", len(clefs))
                    for k, sign in enumerate(clefs, 1):
                        clef = xml.SubElement(attr, "clef", number=str(k))
                        _put(clef, "sign", sign)
                        _put(clef, "line", {"G": 2, "F": 4, "percussion": 3}[sign])
            if index == 1:
                for t, us in changes[j]:
                    bpm = round(Decimal(60000000) / us, 6)
                    sound = xml.SubElement(bar, "sound", tempo=str(bpm))
                    if t > left:
                        _put(sound, "offset", t-left)
            for staff in range(1, len(clefs)+1):
                lanes[j].setdefault((staff, 1), [])
            for k, ((staff, voice), items) in enumerate(sorted(lanes[j].items())):
                if k:
                    _put(xml.SubElement(bar, "backup"), "duration", right-left)
                cursor = left
                for start, stop, chord in items:
                    _segment(bar, staff, voice, cursor, start)
                    cursor = min(stop, right)
                    _segment(bar, staff, voice, max(left, start), cursor, chord,
                             before=start < left, after=stop > right, drums=drums)
                _segment(bar, staff, voice, cursor, right)
    return xml.tostring(score, encoding="UTF-8", xml_declaration=True)
