"""Realize unfolded MusicXML into exact performance spans and timed MIDI events."""
from bisect import bisect_right
from collections import defaultdict
from copy import deepcopy
from dataclasses import dataclass, field, replace
from fractions import Fraction as Q
from itertools import groupby
from typing import Literal

from backend.core.schemas import TempoChange, exact_fraction
from ._harmony import voicing
from ._instruments import Instrument, PartInstruments, PitchState, drum_pitch
from ._lexicon import DATA, words
from ._rhythm import ZERO
from ._tempo import Gap, PerformanceClock, us_per_qn
from .unfolder import Lyric, ScoreEvent, ScoreUnfolder, UnfoldedScore


@dataclass(frozen=True)
class CompilerConfig:
    mode: Literal["expressive", "strict_quantized"] = "expressive"
    caesura_gap_q: Q = Q(1, 2)
    default_bpm: Q = Q(120)
    # Set False for exporters which encode performed octaves in <pitch>.
    written_octaves: bool = True

    def __post_init__(self):
        if self.mode not in ("expressive", "strict_quantized"):
            raise ValueError("Unknown compiler mode")
        for name in ("caesura_gap_q", "default_bpm"):
            value = exact_fraction(getattr(self, name))
            if not value:
                raise ValueError(f"{name} must be positive")
            object.__setattr__(self, name, value)


@dataclass(frozen=True)
class VisualSegment:
    mei_xml_id: str
    start_ms: Q
    end_ms: Q
    musicxml_note_id: str
    measure_seq_idx: int
    onset_q: Q
    duration_q: Q


@dataclass
class MidiNote:
    part_id: str
    musicxml_note_id: str
    mei_xml_id: str
    staff: str
    voice: str
    repeat_pass: int
    onset_q: Q
    duration_q: Q
    start_tick: int
    end_tick: int
    start_ms: Q
    end_ms: Q
    pitch: int
    velocity: int
    port: int
    channel: int
    program: int
    bank: int
    microtone_cents: Q
    is_grace: bool
    lyrics: tuple[Lyric, ...]
    tied_visual_segments: tuple[VisualSegment, ...]
    let_ring: bool
    is_harmony: bool

    @property
    def channel_abs(self):
        return self.port * 16 + self.channel


@dataclass(frozen=True)
class ControlChange:
    tick: int
    part_id: str
    port: int
    channel: int
    controller: int
    value: int


@dataclass(frozen=True)
class ProgramChange:
    tick: int
    part_id: str
    port: int
    channel: int
    bank: int
    program: int


@dataclass(frozen=True)
class PitchBend:
    tick: int
    part_id: str
    port: int
    channel: int
    bend_cents: Q

    @property
    def value(self):
        # Signed 14-bit bend for the writer's +/- 2 semitone sensitivity.
        return round(self.bend_cents * 8192 / 200)


@dataclass(frozen=True)
class MeterChange:
    onset_q: Q
    part_id: str
    groups: tuple[tuple[int, int], ...]


@dataclass
class Performance:
    ppqn: int
    tempo_map: list[TempoChange]
    caesura_gaps: list[Gap]
    warnings: list[str]
    notes: list[MidiNote] = field(default_factory=list)
    control_changes: list[ControlChange] = field(default_factory=list)
    program_changes: list[ProgramChange] = field(default_factory=list)
    pitch_bends: list[PitchBend] = field(default_factory=list)
    meters: list[MeterChange] = field(default_factory=list)
    caesura_positions: tuple[Q, ...] = ()
    caesura_gap_q: Q = ZERO
    duration_q: Q = ZERO


@dataclass
class _Attack:
    event: ScoreEvent
    inst: Instrument
    start: Q
    end: Q
    pitch: Q
    velocity: int
    upper: Q = ZERO
    lower: Q = ZERO
    swing: Q = ZERO
    gate: Q = Q(1)
    harmony: bool = False

    @property
    def voice(self):
        return self.event.part_id, self.event.staff, self.event.voice

    @property
    def grace(self):
        return self.event.node.find("grace") is not None


_GATE = {"staccato": Q(1, 2), "staccatissimo": Q(1, 4), "detached-legato": Q(3, 4),
         "tenuto": Q(1), "legato": Q(1), "breath-mark": Q(7, 8)}
_PEDALS = {"damper-pedal": 64, "sostenuto-pedal": 66, "soft-pedal": 67}


def _clamp(value):
    return max(1, min(127, round(value)))


class _Part:
    """Mutable score instructions, kept independent across parts and runs."""

    def __init__(self, spec, index):
        self.instruments = PartInstruments(spec, index)
        self.pitch = PitchState()
        self.swing = ZERO
        self.velocity = 76
        self.emphasis = 0
        self.expression = 127
        self.wedges = {}
        self.pizz = self.mute = False
        self.gate = Q(1)
        self.pedals = {}
        self.pedal_number = {}

    def technique(self, name, staff):
        if name in ("pizz", "arco"):
            self.pizz = name == "pizz"
        elif name in ("mute", "unmute"):
            self.mute = name == "mute"
        elif name in ("swing", "straight"):
            self.swing = Q(2, 3) if name == "swing" else ZERO
        elif name in _GATE:
            self.gate = _GATE[name]
        elif name in ("8va", "8vb", "15ma", "15mb", "loco"):
            if name == "loco":
                self.pitch.shifts = {k: v for k, v in self.pitch.shifts.items() if k[0] != staff}
            else:
                self.pitch.shifts[staff, "words"] = {"8va": 1, "8vb": -1, "15ma": 2, "15mb": -2}[name]

    def reset_expression(self, q, controls):
        if self.expression != 127:
            # A new dynamic can precede the scheduled piano phase of fp.
            controls[:] = [c for c in controls if c[0] <= q or c[1] != 11]
            controls.append((q, 11, 127))
            self.expression = 127

    def dynamic(self, term, q, controls):
        self.reset_expression(q, controls)
        value = DATA["dynamics"][term]
        self.emphasis = 0
        if term in {"sf", "sfz", "fz", "fp"}:
            self.emphasis = value
            if term == "fp":
                self.velocity = DATA["dynamics"]["p"]
                self.expression = 48
                controls.append((q + Q(1, 8), 11, self.expression))
        else:
            self.velocity = value

    def wedge(self, node, q, controls):
        key, kind = (node.tag, node.get("number", "1")), node.get("type")
        if node.tag == "dashes" and kind == "start":
            # Only explicit dynamic extenders control expression. Keep
            # their numbering independent of concurrent wedge spanners.
            direction = node.getparent().getparent()
            label = (direction.findtext("direction-type/words") or "").strip(" ().").casefold()
            kind = {"cresc": "crescendo", "dim": "diminuendo"}.get(label)
        if kind in ("crescendo", "diminuendo"):
            start = min(76, self.expression) if kind == "crescendo" else self.expression
            self.wedges[key] = q, start, kind
        elif kind == "stop" and key in self.wedges:
            onset, start, direction = self.wedges.pop(key)
            end = min(127, start + 48) if direction == "crescendo" else max(1, start - 48)
            steps = min(64, max(1, round((q - onset) * 8)))
            for i in range(steps + 1):
                controls.append((onset + (q - onset) * i / steps, 11,
                                 start + round(Q((end - start) * i, steps))))
            self.expression = end

    def direct(self, e, controls, expressive):
        q = e.onset_q
        for node in e.node.iter("sound", "pedal", "octave-shift", "words", "dynamics", "wedge",
                                "dashes", "string-mute", "swing"):
            if node.tag == "sound":
                self.instruments.change(node, e.node.findtext("staff", "*"))
                if node.get("dynamics"):
                    self.reset_expression(q, controls)
                    self.velocity = _clamp(Q(node.get("dynamics")) * 90 / 100)
                if node.get("pizzicato"):
                    self.pizz = node.get("pizzicato") == "yes"
                for name, cc in _PEDALS.items():
                    if (text := node.get(name)):
                        value = 127 if text == "yes" else 0 if text == "no" else round(Q(text) * 127 / 100)
                        self.pedals[cc] = min(127, max(0, value))
                        controls.append((q, cc, self.pedals[cc]))
            elif node.tag == "pedal":
                kind = node.get("type")
                number = node.get("number", "1")
                cc = self.pedal_number.get(number, 64)
                if kind in {"change", "stop", "discontinue"}:
                    controls.append((q, cc, 0))
                    self.pedals[cc] = 0
                    self.pedal_number.pop(number, None)
                if kind in {"start", "change", "resume", "sostenuto"}:
                    cc = 66 if kind == "sostenuto" else cc
                    self.pedal_number[number] = cc
                    controls.append((q, cc, 127))
                    self.pedals[cc] = 127
            elif node.tag == "octave-shift":
                self.pitch.shift(node, e.staff)
            elif node.tag == "words":
                for term in words(node.text or ""):
                    if term in DATA["dynamics"]:
                        self.dynamic(term, q, controls)
                    else:
                        self.technique(term, e.staff)
            elif node.tag == "dynamics":
                for child in node:
                    if child.tag in DATA["dynamics"]:
                        self.dynamic(child.tag, q, controls)
            elif node.tag in {"wedge", "dashes"} and expressive:
                self.wedge(node, q, controls)
            elif node.tag == "string-mute":
                self.mute = node.get("type") == "on"
            elif node.tag == "swing":
                a, b = Q(node.findtext("first", "0")), Q(node.findtext("second", "1"))
                self.swing = a / (a + b) if a + b else ZERO

    def attack(self, e, config):
        node = e.node
        inst = self.instruments.resolve(e)
        if inst.channel == 9:
            pitch = upper = lower = Q(drum_pitch(inst, node))
        else:
            if node.find("pitch") is None or node.findtext("notehead") in {"x", "slash", "cross"}:
                return None
            pitch, upper, lower = self.pitch.pitches(e, config.written_octaves)
            if self.pizz and 40 <= inst.program <= 51:
                inst = replace(inst, program=45)
            if self.mute and inst.program == 56:
                inst = replace(inst, program=59)
        velocity = self.emphasis or self.velocity
        if node.get("dynamics"):
            velocity = Q(node.get("dynamics")) * 90 / 100
        gate = self.gate
        if config.mode == "expressive":
            for mark in node.iterfind("notations/articulations/*"):
                gate = _GATE.get(mark.tag, gate)
                velocity += {"accent": 14, "strong-accent": 24, "soft-accent": 8}.get(mark.tag, 0)
            if self.mute:
                velocity *= Q(4, 5)
        else:
            gate = Q(1)
        return _Attack(e, inst, e.onset_q, e.end_q, pitch, _clamp(velocity),
                       upper, lower, self.swing, gate)


def _swing(attacks):
    def shift(t, ratio):
        return t + ratio - Q(1, 2) if t % 1 == Q(1, 2) else t
    for a in attacks:
        if a.swing and (a.end - a.start == Q(1, 2) or a.grace):
            a.start, a.end = shift(a.start, a.swing), shift(a.end, a.swing)


def _graces(attacks, caesuras):
    """Steal once per cluster, not once per pitch of a grace chord."""
    voices = defaultdict(list)
    for attack in attacks:
        voices[attack.voice].append(attack)
    for voice in voices.values():
        previous = ZERO
        for q, group in groupby(voice, lambda a: a.start):
            clusters, main = [], []
            for a in group:
                if not a.grace:
                    main.append(a)
                elif clusters and a.event.node.find("chord") is not None:
                    clusters[-1].append(a)
                else:
                    clusters.append([a])
            if clusters:
                span = min((n.end - q for n in main), default=Q(1))
                # A slashed grace takes half the usual time. Preserve the
                # existing on-beat cap and keep all pitches of a chord together.
                lengths = [Q(1, 16) if c[0].event.node.find("grace").get("slash") == "yes"
                           else Q(1, 8) for c in clusters]
                total = sum(lengths, ZERO)
                steal = min(span / 2, total)
                on_beat = q - steal < previous or not q or q in caesuras
                start = q if on_beat else q - steal
                if on_beat:
                    for n in main:
                        n.start += steal
                for cluster, length in zip(clusters, lengths, strict=True):
                    end = start + steal * length / total
                    for n in cluster:
                        n.start, n.end = start, end
                    start = end
            previous = max(previous, max((n.end for n in main), default=q))


def _arpeggios(attacks):
    groups = defaultdict(list)
    for a in attacks:
        for mark in a.event.node.iterfind("notations/arpeggiate"):
            groups[a.event.part_id, a.start, mark.get("number", "1")].append((a, mark))
    for group in groups.values():
        reverse = any(m.get("direction") == "down" for _, m in group)
        ordered = sorted((a for a, _ in group), key=lambda a: a.pitch, reverse=reverse)
        step = min(Q(1, 24), min(a.end - a.start for a in ordered) / (2 * len(group)))
        for i, a in enumerate(ordered):
            a.start += i * step


def _pulses(attack, pitches, count):
    width = (attack.end - attack.start) / count
    for i in range(count):
        yield replace(attack, start=attack.start + width * i, end=attack.start + width * (i + 1),
                      pitch=pitches[i % len(pitches)])


def _ornaments(attacks):
    pending, pairs, consumed = {}, {}, set()
    for a in attacks:
        for mark in a.event.node.iter("tremolo", "glissando", "slide"):
            key = a.voice, mark.tag, mark.get("number", "1")
            if mark.get("type") == "start":
                pending[key] = a
            elif mark.get("type") == "stop" and key in pending:
                pairs[id(pending.pop(key))] = a
                if mark.tag == "tremolo":
                    consumed.add(id(a))
    for a in attacks:
        if id(a) in consumed:
            continue
        if a.event.tied_visual_segments:
            # A release articulation can only shorten the final component.
            tail = a.event.tied_visual_segments[-1]
            a.end = tail.onset_q + tail.duration_q * a.gate
        elif not a.event.let_ring:
            a.end = a.start + (a.end - a.start) * a.gate
        p, up, down = a.pitch, a.upper, a.lower
        duration = a.end - a.start
        node = a.event.node
        tremolo = node.find("notations/ornaments/tremolo")
        target = pairs.get(id(a))
        if tremolo is not None:
            if tremolo.get("type") in {"start", "stop"} and target is None:
                yield a
                continue
            pitches = [p]
            if target:
                pitches.append(target.pitch)
                a.end = target.end
            rate = 2 ** min(8, max(1, int(tremolo.text or "3")))
            count = max(2, min(4096, round((a.end - a.start) * rate)))
            yield from _pulses(a, pitches, count)
        elif target:
            diff = int(target.pitch - p)
            pitches = list(range(int(p), int(target.pitch), 1 if diff >= 0 else -1))
            if pitches:
                yield from _pulses(a, pitches, len(pitches))
            else:
                yield a
        elif node.find("notations/ornaments/trill-mark") is not None:
            yield from _pulses(a, [p, up], max(2, min(4096, round(duration * 8))))
        elif (mark := next(node.iter("mordent", "inverted-mordent", "turn", "delayed-turn",
                                     "inverted-turn", "delayed-inverted-turn"), None)) is not None:
            if "inverted" in mark.tag:
                up, down = down, up
            if "mordent" in mark.tag:
                span = min(duration / 4, Q(1, 12))
                yield from _pulses(replace(a, end=a.start + 2 * span), [p, down], 2)
                yield replace(a, start=a.start + 2 * span)
            else:
                if "delayed" in mark.tag:
                    yield replace(a, end=a.start + duration / 2)
                    a.start += duration / 2
                yield from _pulses(a, [up, p, down, p], 4)
        else:
            yield a


def _accompaniment(chords, duration, occupied):
    for pid, events in chords.items():
        address = next((p, c) for p in range(128) for c in range(16)
                       if c != 9 and (p, c) not in occupied)
        occupied.add(address)
        previous = ()
        for i, event in enumerate(events):
            end = events[i + 1].onset_q if i + 1 < len(events) else duration
            pitches = voicing(event.node, previous)
            if not pitches or end <= event.onset_q:
                continue
            previous = pitches[1:]
            for pitch in pitches:
                yield _Attack(event, Instrument(*address), event.onset_q, end, Q(pitch),
                              58, harmony=True)


def _split_at_gaps(attack, positions):
    """Keep the conductor pause silent even under sustained notes in other parts."""
    i = bisect_right(positions, attack.start)
    while i < len(positions) and positions[i] < attack.end:
        cut = positions[i]
        yield replace(attack, end=cut)
        attack = replace(attack, start=cut)
        i += 1
    yield attack


def _release_at_gaps(result):
    held = {}
    pauses = []
    controls = iter(sorted(result.control_changes, key=lambda c: c.tick))
    mark = next(controls, None)
    for gap in result.caesura_gaps:
        while mark is not None and mark.tick < gap.start_tick:
            if mark.controller in (64, 66):
                held[mark.port, mark.channel, mark.controller] = mark
            mark = next(controls, None)
        for pedal in held.values():
            if pedal.value:
                pauses.append(replace(pedal, tick=gap.start_tick, value=0))
                pauses.append(replace(pedal, tick=gap.end_tick))
    result.control_changes[:0] = pauses


def _render(a, clock, sung):
    e = a.event
    start = clock.tick(a.start)
    end = max(start + 1, clock.tick(a.end, end=True))
    if e.let_ring and a.end >= e.end_q:
        end = clock.tick_at_ms(clock.ms(end) + 250)
        i = bisect_right(clock.positions, a.start)
        if i < len(clock.gaps):
            end = min(end, clock.gaps[i].start_tick)
    # Truncate towards zero so +1/2 and -1/2 use stable, opposite bends.
    written = e.node.find("pitch")
    alter = Q(written.findtext("alter", "0")) if written is not None else ZERO
    pitch = int(a.pitch) if alter >= 0 else -int(-a.pitch // 1)
    if not 0 <= pitch <= 127:
        raise ValueError("Transposed pitch outside MIDI range")
    segments = []
    for i, s in enumerate(e.tied_visual_segments):
        left = start if i == 0 else max(start, clock.tick(s.onset_q))
        right = end if i == len(e.tied_visual_segments) - 1 else min(
            end, clock.tick(s.onset_q + s.duration_q, end=True))
        if left < right:
            segments.append(VisualSegment(s.mei_xml_id, clock.ms(left), clock.ms(right),
                                          s.musicxml_note_id, s.measure_seq_idx, s.onset_q, s.duration_q))
    inst = a.inst
    lyrics = ()
    if e.lyrics and id(e) not in sung:
        lyrics = e.lyrics
        sung.add(id(e))
    return MidiNote(
        part_id=e.part_id, musicxml_note_id=e.musicxml_note_id, mei_xml_id=e.mei_xml_id,
        staff=e.staff, voice=e.voice, repeat_pass=e.repeat_pass, onset_q=a.start,
        duration_q=a.end - a.start, start_tick=start, end_tick=end,
        start_ms=clock.ms(start), end_ms=clock.ms(end), pitch=pitch, velocity=a.velocity,
        port=inst.port, channel=inst.channel, program=inst.program, bank=inst.bank,
        microtone_cents=(a.pitch - pitch) * 100, is_grace=a.grace, lyrics=lyrics,
        tied_visual_segments=tuple(segments), let_ring=e.let_ring, is_harmony=a.harmony,
    )


@dataclass
class _Channel:
    parent: tuple[str, int, int]
    bend_cents: Q
    bank: int
    program: int
    active_count: int = 0


def _allocate(result, overflow_port):
    """Process releases before reuse. Share a bend only for identical parent state."""
    pool = {}
    active = {}
    values = defaultdict(lambda: {11: 127, 64: 0, 66: 0, 67: 0})
    timeline = [(cc.tick, 1, cc) for cc in result.control_changes]
    for n in result.notes:
        if n.microtone_cents:
            timeline.extend(((n.start_tick, 2, n), (n.end_tick, 0, n)))
    for tick, kind, item in sorted(timeline, key=lambda x: x[:2]):
        if kind == 0:
            ch = active.pop(id(item))
            entry = pool[ch]
            entry.active_count -= 1
            if not entry.active_count:
                result.pitch_bends.append(PitchBend(tick, item.part_id, overflow_port, ch, ZERO))
                for cc in (64, 66, 67):
                    if values[entry.parent][cc]:
                        result.control_changes.append(ControlChange(tick, item.part_id, overflow_port,
                                                                    ch, cc, 0))
                del pool[ch]
            continue
        parent = item.part_id, item.port, item.channel
        if kind == 1:
            values[parent][item.controller] = item.value
            for ch, entry in pool.items():
                if entry.parent == parent:
                    result.control_changes.append(replace(item, port=overflow_port, channel=ch))
            continue
        entry = _Channel(parent, item.microtone_cents, item.bank, item.program)
        ch = next((c for c in range(16) if c != 9 and c not in pool), None)
        if ch is None:
            ch = next((c for c, v in pool.items() if replace(v, active_count=0) == entry), None)
            if ch is None:
                raise ValueError("Microtone overflow port exhausted")
        else:
            if overflow_port > 127:
                raise ValueError("No free MIDI overflow port")
            pool[ch] = entry
            result.program_changes.append(ProgramChange(tick, item.part_id, overflow_port, ch,
                                                        item.bank, item.program))
            for cc, value in values[parent].items():
                result.control_changes.append(ControlChange(tick, item.part_id, overflow_port,
                                                            ch, cc, value))
            result.pitch_bends.append(PitchBend(tick, item.part_id, overflow_port, ch,
                                                item.microtone_cents))
        pool[ch].active_count += 1
        item.port, item.channel = overflow_port, ch
        active[id(item)] = ch


def _collect(score, config, result):
    parts = {s.get("id"): _Part(s, i)
             for i, s in enumerate(score.root.iterfind("part-list/score-part"))}
    controls, channels, chords = defaultdict(list), defaultdict(set), defaultdict(list)
    for pid, state in parts.items():
        channels[pid].update(inst.address for inst in state.instruments.entries.values())
    attacks = []
    # Re-entering a written measure restores the instrument, clef and other
    # instructions that were in force before its first visit.
    visits = score.checkpoints()
    checkpoints = {}
    by_time = defaultdict(list)
    for e in score.events:
        if e.node.tag != "note":
            by_time[e.onset_q].append(e)
    for e in score.notes:
        by_time[e.onset_q].append(e)
    for q in sorted(visits.keys() | by_time.keys()):
        if q in visits:
            i = visits[q]
            if i in checkpoints:
                restored = deepcopy(checkpoints[i])
                for pid, state in parts.items():
                    for cc in state.pedals.keys() | restored[pid].pedals.keys():
                        controls[pid].append((q, cc, restored[pid].pedals.get(cc, 0)))
                    if state.expression != restored[pid].expression:
                        controls[pid].append((q, 11, restored[pid].expression))
                parts = restored
            else:
                checkpoints[i] = deepcopy(parts)
        accented = set()
        for e in by_time[q]:
            pid = e.part_id
            state = parts[pid]
            node = e.node
            if node.tag == "attributes":
                state.pitch.attributes(node)
                for time in node.iterfind("time"):
                    groups = tuple((int(n), int(unit.text)) for beats, unit in
                                   zip(time.findall("beats"), time.findall("beat-type"), strict=True)
                                   for n in beats.text.split("+"))
                    if groups:
                        result.meters.append(MeterChange(q, pid, groups))
            elif node.tag == "harmony":
                chords[pid].append(e)
            elif node.tag in {"direction", "sound"}:
                state.direct(e, controls[pid], config.mode == "expressive")
                channels[pid].update(inst.address for inst in state.instruments.entries.values())
            elif node.tag == "note":
                if node.find("notations/dynamics") is not None:
                    state.direct(e, controls[pid], config.mode == "expressive")
                attack = state.attack(e, config)
                if attack:
                    channels[pid].add(attack.inst.address)
                    attacks.append(attack)
                    accented.add(pid)
        for pid in accented:
            parts[pid].emphasis = 0
    occupied = set().union(*channels.values())
    attacks.extend(_accompaniment(chords, score.duration_q, occupied))
    return attacks, channels, controls, max(port for port, _ in occupied) + 1


class ScoreRealizer:
    def __init__(self, config: CompilerConfig | None = None):
        self.config = config or CompilerConfig()

    def realize(self, score: UnfoldedScore | bytes | str) -> Performance:
        if not isinstance(score, UnfoldedScore):
            score = ScoreUnfolder().unfold(score)
        clock = PerformanceClock(score, self.config)
        result = Performance(clock.ppqn, clock.tempo_map, clock.gaps, score.warnings.copy())
        result.caesura_positions = tuple(clock.positions)
        result.caesura_gap_q = clock.gap_q
        result.duration_q = score.duration_q
        attacks, channels, controls, overflow = _collect(score, self.config, result)
        expressive = self.config.mode == "expressive"
        if expressive:
            _swing(attacks)
        _graces(attacks, set(clock.positions))
        if expressive:
            _arpeggios(attacks)
            attacks = _ornaments(attacks)
        sung = set()
        result.notes = sorted((_render(fragment, clock, sung) for a in attacks
                               for fragment in _split_at_gaps(a, clock.positions)),
                              key=lambda n: n.start_tick)
        for pid, marks in controls.items():
            for q, cc, value in marks:
                for port, channel in sorted(channels[pid]):
                    result.control_changes.append(ControlChange(clock.tick(q), pid, port, channel, cc, value))
        if result.caesura_gaps:
            _release_at_gaps(result)
        programs = {}
        for n in result.notes:
            key = n.port, n.channel
            if programs.get(key) != (n.bank, n.program):
                programs[key] = n.bank, n.program
                result.program_changes.append(ProgramChange(n.start_tick, n.part_id, *key, n.bank, n.program))
        _allocate(result, overflow)
        result.control_changes.sort(key=lambda c: c.tick)
        result.program_changes.sort(key=lambda c: c.tick)
        return result
