"""Conductor events and exact integration of the integer SMF tempo stream."""
from bisect import bisect_left, bisect_right
from collections import defaultdict
from dataclasses import dataclass
from fractions import Fraction as Q
from itertools import pairwise
from math import lcm

from backend.core.schemas import TempoChange
from ._lexicon import DATA, words
from ._rhythm import ZERO

_UNITS = {name: Q(4, 2**i) for i, name in enumerate(
    ("whole", "half", "quarter", "eighth", "16th", "32nd", "64th", "128th"))}
_FERMATAS = {"angled": Q(6, 5), "double-angled": Q(6, 5), "square": Q(11, 5),
             "double-square": Q(11, 5), "normal": Q(3, 2)}


def us_per_qn(bpm: Q) -> int:
    if bpm <= 0:
        raise ValueError("Tempo must be positive")
    return min(16_777_215, max(60_000, round(Q(60_000_000) / bpm)))


def _metric(mark):
    units = []
    for child in mark:
        if child.tag == "beat-unit":
            units.append(_UNITS.get(child.text, Q(1)))
            dot = units[-1]
        elif child.tag == "beat-unit-dot" and units:
            dot /= 2
            units[-1] += dot
        elif child.tag == "metronome-note":
            duration = _UNITS.get(child.findtext("metronome-type"), Q(1))
            units.append(duration * (2 - Q(1, 2**len(child.findall("metronome-dot")))))
    per_minute = mark.findtext("per-minute")
    if per_minute and units:
        try:
            return "bpm", Q(per_minute) * units[0]
        except ValueError:  # e.g. "ca. 72"; defer to sound/@tempo
            return None
    if len(units) == 2:
        return "metric", units[1] / units[0]


def _marks(score):
    commands = defaultdict(dict)
    gaps, holds = set(), {}
    for e in score.events:
        q = e.onset_q
        for node in e.node.iter("words", "sound", "metronome", "caesura", "fermata"):
            if node.tag == "words":
                if (node.text or "").strip() in {"//", "𝄓"}:
                    gaps.add(q)
                for term in words(node.text or ""):
                    if term in DATA["tempo_bpm"]:
                        commands[q][0] = "bpm", Q(DATA["tempo_bpm"][term])
                    elif term in {"resume", "initial", "rit", "accel"}:
                        commands[q][3] = term, None
            elif node.tag == "metronome" and (metric := _metric(node)):
                commands[q][1] = metric
            elif node.tag == "sound" and node.get("tempo"):
                value = Q(node.get("tempo"))
                if value > 0:
                    commands[q][2] = "bpm", value
            elif node.tag == "caesura":
                gaps.add(e.end_q)
            elif node.tag == "fermata":
                start = q if e.duration_q else max(ZERO, q - 1)
                end = e.end_q if e.duration_q else q
                if end > start:
                    k = start, end
                    holds[k] = max(holds.get(k, Q(1)), _FERMATAS.get(node.text, Q(3, 2)))
    return commands, sorted(gaps), holds


def _tempos(score, commands, holds, expressive, default_bpm):
    base = {ZERO: default_bpm}
    bpm = initial = resume = default_bpm
    visits = score.checkpoints()
    snapshots = {}
    seen = set()
    for q, index in visits.items():
        if index in seen:
            commands.setdefault(q, {})
        seen.add(index)
    positions = sorted(commands)
    for q in sorted(commands.keys() | visits.keys()):
        if q in visits:
            index = visits[q]
            if index in snapshots:
                bpm, resume = snapshots[index]
                base[q] = bpm
            else:
                # First entry can lie inside a ramp which began before it.
                prior = max(t for t in base if t <= q)
                snapshots[index] = base[prior], resume
        if q not in commands:
            continue
        group = commands[q]
        explicit = next((group[k] for k in (2, 1, 0) if k in group), None)
        if explicit:
            kind, value = explicit
            bpm = value if kind == "bpm" else bpm * value
            if q == ZERO:
                initial = bpm
            resume = base[q] = bpm
        if 3 not in group:
            continue
        action = group[3][0]
        if action in {"initial", "resume"}:
            bpm = initial if action == "initial" else resume
            base[q] = resume = bpm
        elif expressive:
            resume = bpm
            i = bisect_left(positions, q)
            end = min(q + 4, positions[i + 1] if i + 1 < len(positions) else score.duration_q)
            span = end - q
            if span <= 0:
                continue
            target = bpm * (Q(3, 4) if action == "rit" else Q(5, 4))
            steps = max(2, round(span * 8))
            for j in range(1, steps + 1):
                base[q + span * j / steps] = bpm + (target - bpm) * j / steps
            bpm = target
    boundaries = defaultdict(list)
    if expressive:
        for (a, b), ratio in holds.items():
            boundaries[a].append((b, ratio))
            boundaries[b]
    active = []
    bpm = default_bpm
    for q in sorted(base.keys() | boundaries.keys()):
        bpm = base.get(q, bpm)
        active = [(b, r) for b, r in active if b > q]
        active.extend(boundaries.get(q, ()))
        ratio = max((r for _, r in active), default=Q(1))
        yield q, us_per_qn(bpm / ratio)


@dataclass(frozen=True)
class Gap:
    start_tick: int
    end_tick: int


def select_ppqn(values):
    """Choose the supported tick grid before scheduling any channel events."""
    grid = 1
    for value in values:
        if not isinstance(value, (int, Q)):
            raise TypeError("Exact score times required")
        grid = lcm(grid, value.denominator)
        if 3360 % grid and 960 % grid:
            return 3360
    if grid % 7 == 0:
        return 3360 if grid % 3 == 0 or grid % 5 == 0 or 1680 % grid else 1680
    return 960 if 960 % grid == 0 else 3360


class TempoIntegral:
    """Cumulative integer microseconds times PPQN. Divide only at lookup."""

    def __init__(self, ppqn, tempo_map):
        if not 0 < ppqn < 32768 or not tempo_map or tempo_map[0].tick != 0:
            raise ValueError("Missing initial tempo or invalid PPQN")
        self.ppqn = ppqn
        self.tempo_map = tempo_map
        self._ticks = [t.tick for t in tempo_map]
        self._elapsed = [0]
        for left, right in pairwise(tempo_map):
            if right.tick <= left.tick:
                raise ValueError("Tempo ticks must increase")
            self._elapsed.append(self._elapsed[-1] + left.us_per_qn * (right.tick - left.tick))

    def ms(self, tick):
        if tick < 0:
            raise ValueError("Negative tick")
        i = bisect_right(self._ticks, tick) - 1
        elapsed = self._elapsed[i] + (tick - self._ticks[i]) * self.tempo_map[i].us_per_qn
        return Q(elapsed, self.ppqn * 1000)

    def tick_at_ms(self, ms):
        elapsed = Q(ms) * self.ppqn * 1000
        i = bisect_right(self._elapsed, elapsed) - 1
        return self._ticks[i] + round((elapsed - self._elapsed[i]) / self.tempo_map[i].us_per_qn)


class PerformanceClock(TempoIntegral):
    """Left and right sides of a caesura are distinct tick positions."""

    def __init__(self, score, config):
        self.ppqn = select_ppqn(t for e in score.events for t in (e.onset_q, e.duration_q))
        self.gap_q = config.caesura_gap_q
        commands, self.positions, holds = _marks(score)
        changes = {}
        for q, us in _tempos(score, commands, holds, config.mode == "expressive", config.default_bpm):
            changes[self.tick(q, end=True)] = us
        self.gaps = [Gap(self.tick(q, end=True), self.tick(q)) for q in self.positions]
        self.tempo_map = []
        for tick, us in sorted(changes.items()):
            if not self.tempo_map or us != self.tempo_map[-1].us_per_qn:
                self.tempo_map.append(TempoChange(tick=tick, us_per_qn=us))
        super().__init__(self.ppqn, self.tempo_map)

    def tick(self, q, *, end=False):
        count = (bisect_left if end else bisect_right)(self.positions, q)
        return round((q + count * self.gap_q) * self.ppqn)
