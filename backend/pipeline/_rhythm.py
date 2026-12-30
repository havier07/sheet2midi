"""Read MusicXML cursor movements in exact quarter notes and repair timing."""
from collections import defaultdict
from dataclasses import dataclass, field
from decimal import Inexact
from fractions import Fraction
from itertools import count

from lxml import etree

from ._structure import decimal_text, insert_music

ZERO = Fraction(0)
Voice = tuple[str, str]  # staff, voice


def voice_of(note) -> Voice:
    return note.findtext("staff", "1"), note.findtext("voice", "1")


def _set_voice(note, value):
    voice = note.find("voice")
    if voice is None:
        voice = etree.Element("voice")
        index = next((i for i, el in enumerate(note) if el.tag in {
            "type", "dot", "accidental", "time-modification", "stem", "notehead",
            "notehead-text", "staff", "beam", "notations", "lyric", "play", "listen",
        }), len(note))
        note.insert(index, voice)
    voice.text = value


def _meter(time) -> Fraction | None:
    if time.find("senza-misura") is not None:
        return None
    beats = time.findall("beats")
    units = time.findall("beat-type")
    total = sum((Fraction(4 * sum(map(int, b.text.split("+"))), int(u.text))
                 for b, u in zip(beats, units, strict=True)), ZERO)
    if total <= 0:
        raise ValueError("Invalid meter")
    return total


def _rest(length, voice, *, full=False):
    staff, name = voice
    note = etree.Element("note", {"print-object": "no"})
    rest = etree.SubElement(note, "rest")
    if full:
        rest.set("measure", "yes")
    etree.SubElement(note, "duration").text = decimal_text(length)
    etree.SubElement(note, "voice").text = name
    etree.SubElement(note, "staff").text = staff
    return note


@dataclass
class Measure:
    xml: etree._Element
    index: int
    divisions: Fraction
    meters: dict[str, Fraction | None]
    cursor: Fraction = ZERO
    # Sorting by onset restores the shared accidental state across voices.
    events: list[tuple[Fraction, etree._Element]] = field(default_factory=list)
    end_at: dict[etree._Element, Fraction] = field(default_factory=dict)
    ends: dict[Voice, Fraction] = field(default_factory=dict)
    totals: dict[Voice, Fraction] = field(default_factory=lambda: defaultdict(Fraction))
    full_rests: set[Voice] = field(default_factory=set)
    free: bool = False

    def expected(self, staff):
        return self.meters.get(staff, self.meters.get("*"))

    def move_to(self, target):
        difference = target - self.cursor
        if not difference:
            return
        movement = etree.Element("backup" if difference < 0 else "forward")
        self.append_timed(movement, abs(difference))
        self.cursor = target

    def append_timed(self, node, length):
        duration = node.find("duration")
        if duration is None:
            duration = etree.SubElement(node, "duration")
        try:
            duration.text = decimal_text(length * self.divisions)
        except Inexact:
            # Example: one third of a quarter after a divisions change to 4.
            # Switch locally and restore the inherited value for the next bar.
            before, after = etree.Element("attributes"), etree.Element("attributes")
            etree.SubElement(before, "divisions").text = str(length.denominator)
            etree.SubElement(after, "divisions").text = decimal_text(self.divisions)
            duration.text = str(length.numerator)
            for item in (before, node, after):
                insert_music(self.xml, item)
        else:
            insert_music(self.xml, node)


def _tremolo_pairs(bar):
    """Match the two endpoints in their own voices, never adjacent random notes."""
    pending = {}
    for note in bar.iterfind("note"):
        mark = note.find("notations/ornaments/tremolo")
        if mark is None or note.find("duration") is None:
            continue
        key = voice_of(note)
        if mark.get("type") == "start":
            pending[key] = note
        elif mark.get("type") == "stop" and key in pending:
            yield pending.pop(key), note


def _normalize_tremolos(bar, divisions, meters):
    # MusicXML encodes *sounding* halves (normally with a 2:1 modification).
    # Some exporters write the full displayed value on both endpoints instead.
    pairs = list(_tremolo_pairs(bar))
    if not pairs:
        return
    units = {}
    totals = defaultdict(Fraction)
    for item in bar:
        if item.tag == "attributes":
            divisions = Fraction(item.findtext("divisions", str(divisions)))
            for time in item.iterfind("time"):
                meters[time.get("number", "*")] = _meter(time)
        elif item.tag == "note" and item.find("chord") is None:
            units[item] = divisions
            totals[voice_of(item)] += Fraction(item.findtext("duration", "0")) / divisions
    for first, last in pairs:
        if first not in units or last not in units:
            continue
        if any(n.find("time-modification") is not None for n in (first, last)):
            continue
        key = voice_of(first)
        target = meters.get(key[0], meters.get("*"))
        length = Fraction(first.findtext("duration")) / units[first]
        if length != Fraction(last.findtext("duration")) / units[last]:
            continue
        shown = {"whole": 4, "half": 2, "quarter": 1, "eighth": Fraction(1, 2),
                 "16th": Fraction(1, 4), "32nd": Fraction(1, 8)}.get(first.findtext("type"))
        if shown:
            shown *= 2 - Fraction(1, 2 ** len(first.findall("dot")))
        if (shown and length == shown) or (not shown and target and totals[key] > target):
            for note in (first, last):
                note.find("duration").text = decimal_text(length * units[note] / 2)
                mod = etree.Element("time-modification")
                etree.SubElement(mod, "actual-notes").text = "2"
                etree.SubElement(mod, "normal-notes").text = "1"
                pos = next((i for i, el in enumerate(note) if el.tag in {
                    "stem", "notehead", "notehead-text", "staff", "beam",
                    "notations", "lyric", "play", "listen",
                }), len(note))
                note.insert(pos, mod)
            totals[key] -= length


def _join_cross_staff_voices(bar):
    """A single voice can move between staves without restarting the clock."""
    groups = defaultdict(list)
    for key in bar.ends:
        groups[key[1]].append(key)
    for name, keys in groups.items():
        if len(keys) == 1 or len({bar.expected(k[0]) for k in keys}) != 1:
            continue
        intervals = [(onset, bar.end_at[n], voice_of(n)) for onset, n in bar.events
                     if n in bar.end_at and voice_of(n)[1] == name and n.find("chord") is None]
        if not intervals or any(left[1] > right[0] for left, right in zip(intervals, intervals[1:])):
            continue  # Independent simultaneous voices sharing a number.
        last = intervals[-1][2]
        bar.ends[last] = max(bar.ends.pop(k) for k in keys)
        bar.totals[last] = sum((bar.totals.pop(k, ZERO) for k in keys), ZERO)


def _read(bar, index, divisions, meters, next_voice, log):
    _normalize_tremolos(bar, divisions, meters.copy())
    result = Measure(bar, index, divisions, meters.copy())
    result.free = any(any(term in (words.text or "").casefold()
                          for term in ("cadenza", "senza misura"))
                      for words in bar.iterfind("direction/direction-type/words"))
    onsets = {}
    split = []
    last_onset = ZERO
    active_voice = None
    for item in bar:
        if item.tag == "attributes":
            result.divisions = Fraction(item.findtext("divisions", str(result.divisions)))
            if result.divisions <= 0:
                raise ValueError("Invalid divisions")
            for time in item.iterfind("time"):
                if "number" not in time.attrib:
                    result.meters.clear()
                result.meters[time.get("number", "*")] = _meter(time)
            result.events.append((result.cursor, item))
            continue
        if item.tag not in ("note", "backup", "forward"):
            continue
        length = Fraction(item.findtext("duration", "0")) / result.divisions
        if item.tag == "backup":
            result.cursor -= length
            active_voice = None
            continue
        key = voice_of(item)
        if item.tag == "forward":
            result.cursor += length
            if item.find("voice") is None:
                # A forward positioning a different voice is not silence at
                # the end of the previous one (also true for our own repairs).
                following = item.getnext()
                key = active_voice if following is None or following.tag == "barline" else None
            if key is not None:
                result.totals[key] += length
                result.ends[key] = max(result.ends.get(key, ZERO), result.cursor)
            continue
        chord = item.find("chord")
        onset = last_onset if chord is not None else result.cursor
        last_onset = onset
        result.events.append((onset, item))
        if item.find("grace") is not None:
            continue
        if item.find("rest[@measure='yes']") is not None:
            result.full_rests.add(key)
            target = result.expected(key[0])
            if target is not None:
                length = target
                duration = item.find("duration")
                if duration is None:
                    duration = etree.Element("duration")
                    item.find("rest").addnext(duration)
                duration.text = decimal_text(length * result.divisions)
        if length <= 0:
            raise ValueError("Missing or nonpositive note duration")
        previous = onsets.setdefault((key, onset), length)
        if previous != length:
            new_key = key[0], str(next(next_voice))
            _set_voice(item, new_key[1])
            log.append({"action": "split_voice", "measure_seq_idx": index,
                        "staff": key[0], "voice": key[1], "new_voice": new_key[1]})
            key = new_key
            if chord is not None:
                item.remove(chord)
                split.append((item, onset, length))
        if chord is None:
            result.cursor += length
            active_voice = key
        if chord is None or previous != length:
            result.totals[key] += length
        result.end_at[item] = onset + length
        result.ends[key] = max(result.ends.get(key, ZERO), onset + length)

    # A detached chord member now advances its own voice. Move the XML cursor
    # back to its original onset instead of delaying it by the first pitch.
    for note, onset, length in split:
        bar.remove(note)
        result.move_to(onset)
        result.append_timed(note, length)
        result.cursor = onset + length
    # A split changes document order. Break simultaneous ties in the order
    # the next parse will see, so the same pitch receives the accidental.
    position = {item: i for i, item in enumerate(bar)}
    result.events.sort(key=lambda event: (event[0], position[event[1]]))
    _join_cross_staff_voices(result)
    if not result.ends and not result.free and bar.find("note") is None:
        length = result.expected("1")
        if length is not None:
            result.move_to(ZERO)
            insert_music(bar, _rest(length * result.divisions, ("1", "1"), full=True))
            result.full_rests.add(("1", "1"))
            result.ends[("1", "1")] = result.cursor = length
            result.totals[("1", "1")] = length
    return result


def _partials(bars):
    """Identify pickup and complementary split fragments before padding either."""
    partial = set()
    for i, bar in enumerate(bars):
        # Infer a pickup only for a uniformly short first bar. Deciding for
        # one voice in isolation could change the decision after padding a peer.
        pickup = (i == 0 and len(bars) > 1 and len(set(bar.ends.values())) == 1
                  and all(bars[1].ends.get(k) == bar.expected(k[0]) for k in bar.ends))
        for key, end in bar.ends.items():
            expected = bar.expected(key[0])
            if not expected or end >= expected or (i, key) in partial or bar.free:
                continue
            if i + 1 < len(bars):
                following = bars[i + 1]
                other = following.ends.get(key, ZERO)
                if (following.expected(key[0]) == expected and end + other == expected
                        and set(bar.ends.values()) == {end} and set(following.ends.values()) == {other}
                        and not following.free):
                    partial.update(((i, key), (i + 1, key)))
                    continue
            if bar.xml.get("implicit") == "yes" or bar.xml.get("number") == "0" or pickup:
                partial.add((i, key))
                if i == 0 and len(bars) > 1 and bars[-1].ends.get(key, ZERO) + end == expected:
                    partial.add((len(bars) - 1, key))
    return partial


def audit(part, log: list[dict]) -> list[Measure]:
    voices = (v.text for v in part.iter("voice") if v.text and v.text.isdecimal())
    next_voice = count(max(1, max(map(int, voices), default=1)) + 1)
    divisions = Fraction(1)
    meters = {"*": Fraction(4)}
    bars = []
    for i, xml in enumerate(part.iterfind("measure")):
        bar = _read(xml, i, divisions, meters, next_voice, log)
        bars.append(bar)
        divisions, meters = bar.divisions, bar.meters

    partial = _partials(bars)
    for bar in bars:
        if bar.free:
            continue
        corrected = []
        original_size = len(bar.xml)
        for key, end in bar.ends.items():
            # A delayed entrance (e.g. after an unvoiced forward) occupies
            # its position in the bar. An overlapping voice can also contain
            # more total sounding time than its final cursor indicates.
            actual = max(end, bar.totals[key])
            expected = bar.expected(key[0])
            if (expected is None or actual == expected or key in bar.full_rests
                    or (bar.index, key) in partial):
                continue
            log.append({"action": "rhythm_warning", "rhythm_warning": True,
                        "part_id": part.get("id"), "measure_seq_idx": bar.index,
                        "staff": key[0], "voice": key[1], "actual_q": str(actual),
                        "total_q": str(bar.totals[key]),
                        "expected_q": str(expected)})
            if end < expected:
                bar.move_to(end)
                rest = _rest(1, key)
                bar.append_timed(rest, expected - end)
                bar.ends[key] = expected
                bar.cursor = expected
            corrected.append(expected)
        if corrected and bar.cursor > max(corrected):
            # Preserve overfull notes. A positive rest cannot shorten a bar.
            # A backup realigns its cursor without truncating sounding durations.
            bar.move_to(max(corrected))
        if len(bar.xml) > original_size:
            # Audit inserts only at the tail, before any closing barline.
            # HITL removes precisely these repairs before re-auditing a revision.
            log[-1]["repair_count"] = len(bar.xml) - original_size
    return bars
