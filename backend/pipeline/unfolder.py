"""Expand a partwise score in quarter notes, before performance timing or ticks."""
from bisect import bisect_right
from collections import defaultdict
from dataclasses import dataclass, field, replace
from fractions import Fraction as Q
from itertools import accumulate, pairwise
import re
from typing import Mapping

from lxml import etree

from ._lexicon import label
from ._rhythm import ZERO, _meter, voice_of
from .ingestion import parse_musicxml
from .sanitizer import _SEMITONES, lyric_id


@dataclass(frozen=True)
class Lyric:
    verse: int
    text: str
    line_role: str
    lyric_id: str
    mei_syl_id: str | None


@dataclass(frozen=True)
class Segment:
    musicxml_note_id: str
    mei_xml_id: str
    onset_q: Q
    duration_q: Q
    measure_seq_idx: int


@dataclass
class ScoreEvent:
    node: etree._Element
    part_id: str
    measure_seq_idx: int
    onset_q: Q
    duration_q: Q
    staff: str
    voice: str
    divisions: Q
    repeat_pass: int = 1
    musicxml_note_id: str = ""
    mei_xml_id: str = ""
    lyrics: tuple[Lyric, ...] = ()
    tied_visual_segments: tuple[Segment, ...] = ()
    let_ring: bool = False

    @property
    def global_onset_q(self):
        return self.onset_q

    @property
    def end_q(self):
        return self.onset_q + self.duration_q


@dataclass(frozen=True)
class MeasureVisit:
    measure_seq_idx: int
    number: str
    repeat_pass: int
    onset_q: Q
    duration_q: Q


@dataclass
class UnfoldedScore:
    root: etree._Element
    measures: list[MeasureVisit]
    events: list[ScoreEvent]  # includes rests and all notation on tie continuations
    notes: list[ScoreEvent]   # playable attacks, with tied durations coalesced
    measure_duration_q: dict[tuple[str, int], Q]
    local_scale: dict[tuple[str, int], Q]
    warnings: list[str]

    @property
    def duration_q(self):
        return sum((m.duration_q for m in self.measures), ZERO)

    def checkpoints(self):
        """Map each visit to a rewind target, including its initial entry."""
        targets = {b.measure_seq_idx for a, b in pairwise(self.measures)
                   if b.measure_seq_idx <= a.measure_seq_idx}
        return {m.onset_q: m.measure_seq_idx for m in self.measures if m.measure_seq_idx in targets}


@dataclass
class _Bar:
    xml: etree._Element
    index: int
    part_id: str
    meter: Q | None
    duration: Q
    events: list[ScoreEvent]


def _read_part(part, *, include_silent=False):
    pid = part.get("id")
    divisions, meter = Q(1), Q(4)
    staff_types = {}
    for i, bar in enumerate(part.iterfind("measure")):
        events = []
        cursor = last = extent = ZERO
        for j, node in enumerate(bar):
            kind = node.tag
            staff, voice = voice_of(node)
            start, length = cursor, ZERO
            if kind == "attributes":
                divisions = Q(node.findtext("divisions", str(divisions)))
                if divisions <= 0:
                    raise ValueError("Nonpositive divisions")
                for time in node.iterfind("time"):
                    if time.get("number", "1") == "1":
                        meter = _meter(time)
                for details in node.iterfind("staff-details"):
                    if (value := details.findtext("staff-type")):
                        staff_types[details.get("number", "1")] = value
            elif kind in {"backup", "forward"}:
                delta = Q(node.findtext("duration")) / divisions
                cursor += delta if kind == "forward" else -delta
                if cursor < 0:
                    raise ValueError("Backup before measure start")
                extent = max(extent, cursor)
                continue
            elif kind == "note":
                if node.find("grace") is None:
                    length = Q(node.findtext("duration")) / divisions
                    if length <= 0:
                        raise ValueError("Nonpositive duration")
                if node.find("chord") is not None:
                    start = last
                else:
                    last = start
                    cursor += length
                extent = max(extent, start + length)
                if not include_silent and (node.find("cue") is not None
                                           or staff_types.get(staff) in {"cue", "ossia"}):
                    continue
            elif kind in {"direction", "sound", "harmony"}:
                offset = node.findtext("sound/offset", node.findtext("offset", "0"))
                start += Q(offset) / divisions
            elif kind == "barline":
                if node.get("location") == "left":
                    start = ZERO
            else:
                continue
            event = ScoreEvent(node, pid, i, start, length, staff, voice, divisions)
            if kind == "note":
                event.musicxml_note_id = node.get("id", f"n_{pid}_m{i}_{j}")
            events.append(event)
        duration = extent or meter or Q(4)
        for e in events:
            if e.node.tag == "barline" and e.node.get("location", "right") == "right":
                e.onset_q = duration
        yield _Bar(bar, i, pid, meter, duration, events)


def _numbers(value):
    return frozenset(map(int, re.findall(r"\d+", value or "")))


@dataclass
class _Slot:
    number: str
    duration: Q
    events: list[ScoreEvent] = field(default_factory=list)
    forward: bool = False
    backward: int = 0
    ending: frozenset[int] = frozenset()
    close: bool = False
    segno: str = ""
    coda: str = ""
    jump: str = ""
    jump_passes: frozenset[int] = frozenset()
    with_repeats: bool = False
    fine: bool = False
    to_coda: str = ""

    def marks(self, bar, last):
        """Navigation belongs to the start or end of a source measure."""
        for line in bar.iterfind("barline"):
            for mark in line.iterfind("repeat"):
                if mark.get("direction") == "forward":
                    self.forward = True
                else:
                    last.backward = max(last.backward, int(mark.get("times", "2")))
            for mark in line.iterfind("ending"):
                if mark.get("type") == "start":
                    self.ending = self.ending | _numbers(mark.get("number"))
                else:
                    last.close = True
            self.segno = line.get("segno") or self.segno
            self.coda = line.get("coda") or self.coda
        if bar.find(".//segno") is not None:
            self.segno = self.segno or "segno"
        if bar.find(".//coda") is not None:
            self.coda = self.coda or "coda"
        for mark in bar.iter("words"):
            text = label(mark.text or "")
            compact = text.replace(" ", "")
            last.with_repeats |= "with repeats" in text
            if re.match(r"^d\s*c\b|^da capo\b", text):
                last.jump = "dc"
            elif re.match(r"^d\s*s\s*s\b|^dal segno segno\b", text):
                last.jump = "dss"
            elif re.match(r"^d\s*s\b|^dal segno\b", text):
                last.jump = "ds"
            elif compact == "fine":
                last.fine = True
            elif compact in {"tocoda", "alcoda"}:
                last.to_coda = "coda"
            elif compact in {"segno", "coda"}:
                setattr(self, compact, compact)
        for sound in bar.iter("sound"):
            self.segno = sound.get("segno") or self.segno
            self.coda = sound.get("coda") or self.coda
            last.fine |= bool(sound.get("fine"))
            last.to_coda = sound.get("tocoda") or last.to_coda
            if sound.get("dacapo") == "yes" or sound.get("dalsegno"):
                last.jump = "dc" if sound.get("dacapo") else "ds:" + sound.get("dalsegno")
                last.jump_passes = _numbers(sound.get("time-only"))


def _slots(parts, aligned):
    scales = {}
    if aligned:
        slots = [_Slot(b.xml.get("number"), b.duration) for b in parts[0]]
    else:
        # Split at the union of the barlines. Notes crossing another part's
        # barline keep their full span and are emitted just once.
        points = sorted({q for bars in parts
                         for q in accumulate((b.duration for b in bars), initial=ZERO)})
        slots = [_Slot(str(i + 1), b - a) for i, (a, b) in enumerate(pairwise(points))]
    for bars in parts:
        position = ZERO
        for bar in bars:
            if aligned:
                first = last = bar.index
                scale = slots[first].duration / bar.duration
            else:
                first = bisect_right(points, position) - 1
                last = bisect_right(points, position + bar.duration) - 2
                scale = Q(1)
            scales[bar.part_id, bar.index] = scale
            slots[first].marks(bar.xml, slots[last])
            for e in bar.events:
                target = first
                local = e.onset_q * scale
                if not aligned:
                    target = max(first, min(last, bisect_right(points, position + local) - 1))
                    local += position - points[target]
                slots[target].events.append(replace(e, onset_q=local, duration_q=e.duration_q * scale))
            position += bar.duration
    active = frozenset()
    for slot in slots:
        active = slot.ending or active
        slot.ending = active
        if slot.close:
            active = frozenset()
    return slots, scales


@dataclass(frozen=True)
class _Repeat:
    head: int
    tail: int
    through: int
    times: int


def _repeats(slots, pickup_meter):
    starts, blocks = [], []
    through = -1
    for i, s in enumerate(slots):
        if i <= through:
            continue
        if s.forward:
            starts.append(i)
        if not s.backward:
            continue
        head = starts.pop() if starts else 0
        if head <= 1 and pickup_meter and i:
            head = int(slots[0].duration + s.duration != pickup_meter)
        # Multiple consecutive endings may each carry a backward sign. They
        # belong to one repeat, with a single counter shared by all branches.
        through = tail = i
        times = max(s.backward, max(s.ending, default=0) + 1)
        while through + 1 < len(slots) and slots[through + 1].ending and not slots[through + 1].forward:
            through += 1
            branch = slots[through]
            times = max(times, max(branch.ending))
            if branch.backward:
                tail = through
                times = max(times, branch.backward, max(branch.ending) + 1)
        if times > 1024:
            raise ValueError("Repeat count exceeds playback limit")
        blocks.append(_Repeat(head, tail, through, times))
    return blocks


def _route(slots, pickup_meter):
    blocks = _repeats(slots, pickup_meter)
    tails = {b.tail: b for b in blocks}
    exits = {b.through: b.tail for b in blocks}
    owners = {}
    # Inner repeats close first, and own the local verse number.
    for block in blocks:
        for pos in range(block.head, block.through + 1):
            owners.setdefault(pos, block)
    segnos = {s.segno: i for i, s in enumerate(slots) if s.segno}
    codas = {s.coda: i for i, s in enumerate(slots) if s.coda}
    passes, jumps, seen = {}, set(), set()
    pos, skip = 0, False
    while pos < len(slots):
        state = pos, (frozenset(jumps), skip), tuple(sorted(passes.items()))
        if state in seen or len(seen) >= 100_000:
            raise ValueError("Infinite or excessive playback route")
        seen.add(state)
        slot = slots[pos]
        owner = owners.get(pos)
        turn = (owner.times if skip else passes.get(owner.tail, 1)) if owner else 1
        play = not slot.ending or turn in slot.ending
        if play:
            yield pos, turn
            if jumps and slot.fine:
                return
            if jumps and slot.to_coda and codas:
                target = codas.get(slot.to_coda, next(iter(codas.values())))
                if target > pos:
                    pos = target
                    continue
        block = tails.get(pos)
        if block and not skip and passes.get(pos, 1) < block.times:
            passes[pos] = passes.get(pos, 1) + 1
            for key in list(passes):
                if block.head <= key < pos:
                    del passes[key]
            pos = block.head
            continue
        if pos in exits:
            passes.pop(exits[pos], None)
        if play and slot.jump and pos not in jumps and (
                not slot.jump_passes or turn in slot.jump_passes):
            jumps.add(pos)
            skip = not slot.with_repeats
            passes.clear()
            if slot.jump == "dc":
                pos = 0
            elif slot.jump == "dss":
                targets = [i for i, s in enumerate(slots) if s.segno]
                pos = targets[min(1, len(targets) - 1)] if targets else 0
            else:
                pos = segnos.get(slot.jump.partition(":")[2], next(iter(segnos.values()), 0))
            continue
        pos += 1


def _lines(note):
    primary = 1
    for i, line in enumerate(note.iterfind("lyric"), 1):
        number = line.get("number", str(i))
        name = label(line.get("name", "") + " " + number)
        if re.search(r"roman|translit|pinyin|romaji|phonetic|phiên âm", name):
            role = "romanization"
        elif re.search(r"translation|translated|dịch|翻译|翻訳", name):
            role = "translation"
        else:
            role = "primary"
        match = re.search(r"\d+", number)
        if role == "primary":
            primary = int(match[0]) if match else i
        verse = primary if role == "primary" or number.isdecimal() or not match else int(match[0])
        yield verse, role, number, "".join(t.text or "" for t in line.iter("text"))


def _segment(e):
    return Segment(e.musicxml_note_id, e.mei_xml_id, e.onset_q, e.duration_q, e.measure_seq_idx)


def _tie_key(e):
    pitch = e.node.find("pitch")
    if pitch is not None:
        value = (12 * int(pitch.findtext("octave")) + _SEMITONES[pitch.findtext("step")]
                 + Q(pitch.findtext("alter", "0")))
    else:
        value = (e.node.findtext("unpitched/display-step"), e.node.findtext("unpitched/display-octave"))
    instrument = e.node.find("instrument")
    return e.part_id, e.staff, e.voice, value, instrument.get("id") if instrument is not None else None


def _tie_chain(events, warnings):
    pending, latest, attacks = {}, {}, []
    for e in events:
        if not e.musicxml_note_id or e.node.find("rest") is not None:
            continue
        marks = {m.get("type") for m in e.node.iter("tie", "tied")
                 if not m.get("time-only") or e.repeat_pass in _numbers(m.get("time-only"))}
        key = _tie_key(e)
        previous = pending.get(key)
        if previous is None and "stop" in marks:
            # Inside alternate endings the previous note in document order
            # may be on another pass. Infer a missing start only in play order.
            previous = latest.get(key)
        if previous is not None and previous.end_q == e.onset_q and e.duration_q:
            attack = previous
            pending.pop(key, None)
            segments = attack.tied_visual_segments or (_segment(attack),)
            attack.tied_visual_segments = segments + (_segment(e),)
            attack.duration_q += e.duration_q
        else:
            if key in pending and e.duration_q:
                pending.pop(key).let_ring = True
            attack = replace(e)
            attacks.append(attack)
        if e.duration_q:
            latest[key] = attack
        if "start" in marks or "continue" in marks:
            pending[key] = attack
        elif "let-ring" in marks:
            attack.let_ring = True
    for attack in pending.values():
        attack.let_ring = True
    if any(e.let_ring for e in attacks):
        warnings.append("OPEN_TIE_UNMATCHED")
    return attacks


class ScoreUnfolder:
    """Read NFC MusicXML bytes, optionally with mappings from the MEI bridge."""

    def unfold(self, xml: bytes | str, *, mei_ids: Mapping[str, str] | None = None,
               mei_syl_ids: Mapping[str, str] | None = None) -> UnfoldedScore:
        root = parse_musicxml(xml.encode() if isinstance(xml, str) else xml)
        parts = [list(_read_part(p)) for p in root.iterfind("part")]
        if not parts or not all(parts):
            raise ValueError("Score requires measures in every part")
        aligned = (len({len(bars) for bars in parts}) == 1
                   and all(b.xml.get("non-controlling") != "yes" for bars in parts for b in bars))
        warnings = [] if aligned else ["E405_NON_ALIGNED_POLYMETER"]
        durations = {(b.part_id, b.index): b.duration for bars in parts for b in bars}
        slots, scales = _slots(parts, aligned)
        first = parts[0][0]
        inferred = (len(parts[0]) > 1 and first.meter and first.duration < first.meter
                    and parts[0][1].duration == first.meter)
        pickup = first.meter if (first.xml.get("number") == "0"
                                 or first.xml.get("implicit") == "yes" or inferred) else None
        verses = defaultdict(lambda: 1)
        lines = {}
        for slot in slots:
            for e in slot.events:
                if e.musicxml_note_id:
                    key = e.part_id, e.measure_seq_idx
                    lines[e.node] = list(_lines(e.node))
                    for verse, role, _, _ in lines[e.node]:
                        if role == "primary":
                            verses[key] = max(verses[key], verse)
        visits, events = [], []
        position = ZERO
        for i, turn in _route(slots, pickup):
            slot = slots[i]
            visits.append(MeasureVisit(i, slot.number, turn, position, slot.duration))
            for e in slot.events:
                note = e.musicxml_note_id
                selected = min(turn, verses[e.part_id, e.measure_seq_idx])
                lyrics = []
                for verse, role, number, text in lines.get(e.node, ()):
                    if verse == selected:
                        lid = lyric_id(note, number)
                        lyrics.append(Lyric(verse, text, role, lid, (mei_syl_ids or {}).get(lid)))
                events.append(replace(e, onset_q=max(ZERO, position + e.onset_q),
                                      repeat_pass=turn, lyrics=tuple(lyrics),
                                      mei_xml_id=(mei_ids or {}).get(note, note)))
            position += slot.duration
        events.sort(key=lambda e: e.onset_q)
        notes = _tie_chain(events, warnings)
        return UnfoldedScore(root, visits, events, notes, durations, scales, warnings)
