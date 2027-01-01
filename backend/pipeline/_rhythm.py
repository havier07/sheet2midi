"""Read MusicXML cursor movements in exact quarter notes and repair timing."""
from collections import defaultdict
from dataclasses import dataclass, field
from decimal import Inexact
from fractions import Fraction
from itertools import count as counter
from itertools import pairwise
from math import lcm

from lxml import etree

from ._structure import decimal_text, insert_music

ZERO = Fraction(0)
Voice = tuple[str, str]  # staff, voice


@dataclass
class RhythmEvidence:
    small: set = field(default_factory=set)
    blank: set = field(default_factory=set)
    watermark: set = field(default_factory=set)
    tuplet_hints: dict = field(default_factory=dict)
    single_beams: set = field(default_factory=set)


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


# Inferred groups are deliberately limited to simple, non-nested tuplets.
_NORMAL = {3: 2, 5: 4, 6: 4, 7: 4}
_VALUE = {"quarter": Fraction(1), "eighth": Fraction(1, 2), "16th": Fraction(1, 4)}
_AFTER_MOD = {"stem", "notehead", "notehead-text", "staff", "beam", "notations",
              "lyric", "play", "listen"}


def _insert_before(note, tag, before):
    child = etree.Element(tag)
    note.insert(next((i for i, n in enumerate(note) if n.tag in before), len(note)), child)
    return child


def notation(note):
    node = note.find("notations")
    if node is None:
        node = _insert_before(note, "notations", {"lyric", "play", "listen"})
    return node


def scale_units(node, ratio):
    """Scale MusicXML division-based values together, including grace timing."""
    for value in node.iter("duration", "offset"):
        value.text = decimal_text(Fraction(value.text) * ratio)
    for item in node.iter("note", "grace"):
        for name in ("attack", "release", "make-time"):
            if name in item.attrib:
                item.set(name, decimal_text(Fraction(item.get(name)) * ratio))


def _options(groups, lengths, hints):
    """Yield (start, count, written type, change in quarters, visual support)."""
    heads = [g[0] for g in groups]
    for i, head in enumerate(heads):
        for count, normal in _NORMAL.items():
            run = heads[i:i+count]
            if len(run) < count:
                break
            if any(n.find("pitch") is None or n.find("dot") is not None
                   or n.findtext("type") not in _VALUE for n in run):
                break
            if any(n.findtext("type") != g[0].findtext("type") or n.find("dot") is not None
                   for g in groups[i:i+count] for n in g[1:]):
                continue
            hint = hints.get(head)
            if (hint and hint != count) or any(n in hints for n in run[1:]):
                continue  # Never consume a conflicting bracket as part of a longer group.
            mods = [n.find("time-modification") for n in run]
            types = {n.findtext("type") for n in run}
            old = sum(lengths[i:i+count], ZERO)
            if any(m is not None for m in mods):
                # A truncated triplet may end on the middle note. Require a
                # whole beam, not an arbitrary slice of a longer beamed run.
                if (count != 3 or not types <= {"16th", "eighth"}
                        or sum(m is not None for m in mods) < 2
                        or any(m is not None and (m.findtext("actual-notes"),
                               m.findtext("normal-notes")) != ("3", "2") for m in mods)
                        or [n.findtext("beam") for n in run] != ["begin", "continue", "end"]):
                    continue
                if any(d != _VALUE[n.findtext("type")] * (Fraction(2, 3) if mod is not None else 1)
                       for n, mod, d in zip(run, mods, lengths[i:i+count], strict=True)):
                    continue
                if old != 1:
                    yield i, count, "eighth", 1-old, 1
                continue
            kind = head.findtext("type")
            if (len(types) != 1 or any(n.find("notations/tuplet") is not None for n in run)
                    or any(d != _VALUE[kind] for d in lengths[i:i+count])):
                continue
            # Prefer two triplets to a sextuplet without an explicit 6.
            # With mixed values or partial coverage require independent evidence.
            if hint != count:
                if count == 6 or any(n.find("beam") is not None for n in run):
                    continue
                # An isolated run or complete repeated triplets. Do not
                # choose an arbitrary subset of a longer, unmarked run.
                left = i
                right = i + count
                while left and lengths[left-1] == _VALUE[kind]:
                    left -= 1
                while right < len(heads) and lengths[right] == _VALUE[kind]:
                    right += 1
                if (kind != "quarter" or (right-left) % count or (i-left) % count
                        or (count != 3 and right-left != count)):
                    continue
            yield i, count, kind, normal * _VALUE[kind] - old, int(hint == count)


def _solve(groups, lengths, target, hints, *, multi_staff=False):
    """Exact, bounded DAG over (next onset index, accumulated duration delta)."""
    needed = target - sum(lengths, ZERO)
    if not needed or len(groups) > 128:
        return ()
    options = defaultdict(list)
    for i, count, kind, delta, supported in _options(groups, lengths, hints):
        if multi_staff and kind == "quarter" and (count == 3 or not supported):
            # Never reinterpret five quarters as an unmarked quintuplet
            # after rejecting a pair of triplets.
            continue
        options[i].append((count, kind, delta, supported))
    if not options:
        return ()
    states = [{} for _ in range(len(groups)+1)]
    states[0][ZERO] = ((0, 0), ())
    for i in range(len(groups)):
        for change, (rank, path) in states[i].items():
            for count, kind, delta, supported in [(1, None, ZERO, 0), *options[i]]:
                dest = states[i+count]
                score = (rank[0]+supported, rank[1]-int(kind is not None))
                prior = dest.get(change+delta)
                if prior is not None and prior[0] > score:
                    continue
                plan = path if not kind or path is None else (*path, (i, count, kind))
                if prior and prior[0] == score and prior[1] != plan:
                    plan = None  # Ambiguity survives unless a better path wins.
                dest[change+delta] = score, plan
    result = states[-1].get(needed)
    return result[1] if result and result[1] else ()


def _restore_brackets(groups, lengths, hints):
    """Restore only the drawing when the written and sounding durations agree."""
    for i, group in enumerate(groups):
        head = group[0]
        count = hints.get(head)
        if not count or i+count > len(groups):
            continue
        run = groups[i:i+count]
        if (any(n.findtext("type") != "quarter" or n.find("beam") is not None
                or n.find("notations/tuplet") is not None
                or n.findtext("time-modification/actual-notes") != str(count)
                or n.findtext("time-modification/normal-notes") != str(_NORMAL[count])
                for chord in run for n in chord)
                or any(d != Fraction(_NORMAL[count], count) for d in lengths[i:i+count])):
            continue
        for note, kind in ((head, "start"), (run[-1][0], "stop")):
            etree.SubElement(notation(note), "tuplet", type=kind, number="1", bracket="yes")


def _write_group(groups, kind, divisions, durations):
    count = len(groups)
    normal = _NORMAL[count]
    for i, group in enumerate(groups):
        for note in group:
            durations[note.find("duration")] = _VALUE[kind] * divisions * normal / count
            note.find("type").text = kind
            for mark in note.findall("notations/tuplet"):
                parent = mark.getparent()
                parent.remove(mark)
                if not len(parent):
                    note.remove(parent)
            for mark in note.findall("beam") + note.findall("time-modification"):
                note.remove(mark)
            mod = _insert_before(note, "time-modification", _AFTER_MOD)
            etree.SubElement(mod, "actual-notes").text = str(count)
            etree.SubElement(mod, "normal-notes").text = str(normal)
        head = group[0]
        if kind != "quarter":
            for level in range(1, 3 if kind == "16th" else 2):
                beam = _insert_before(head, "beam", {"notations", "lyric", "play", "listen"})
                beam.set("number", str(level))
                beam.text = "begin" if not i else "end" if i == count-1 else "continue"
        if i in (0, count-1):
            etree.SubElement(notation(head), "tuplet", type="start" if not i else "stop",
                             number="1", bracket="yes" if kind == "quarter" else "no")


def _lanes(bar, divisions):
    """Only edit independent voices with a full rewind. Leave interleaved
    voices, cross-staff chords and partial backups to the normal audit."""
    groups, gaps, keys = [], [], set()
    lanes = []
    for item in [*bar, None]:
        if item is None or item.tag == "backup":
            if not groups:
                return []
            key = voice_of(groups[0][0])
            if key in keys or any(voice_of(n) != key for g in groups for n in g):
                return []
            keys.add(key)
            lengths = [Fraction(g[0].findtext("duration", "0"))/divisions for g in groups]
            end = sum(lengths, ZERO) + sum((Fraction(g.findtext("duration"))/divisions
                                           for g in gaps), ZERO)
            if item is not None and Fraction(item.findtext("duration")) != end*divisions:
                return []
            lanes.append((key, groups, lengths, gaps, end, item))
            groups, gaps = [], []
        elif item.tag == "forward":
            if item.find("voice") is not None or item.find("staff") is not None:
                return []
            gaps.append(item)
        elif item.tag == "note" and item.find("grace") is None:
            if item.find("cue") is not None or item.find("rest[@measure='yes']") is not None:
                return []
            if item.find("chord") is None:
                groups.append([item])
            elif groups and groups[-1][0].findtext("duration") == item.findtext("duration"):
                groups[-1].append(item)
            else:
                return []
    return lanes


def _check_heads(groups, lengths, target, evidence, log):
    total = sum(lengths, ZERO)
    candidates = []
    for i, group in enumerate(groups):
        for n in group:
            if n not in evidence.small and n not in evidence.blank:
                continue
            if n.find("time-modification") is not None or n.find("beam") is not None:
                continue
            if len(group) > 1:
                if n in evidence.blank and (total > target or n in evidence.watermark):
                    candidates.append((i, n))
            elif ((n in evidence.watermark and total == target and n.find("tie") is None)
                  or (total-lengths[i] == target and (n in evidence.blank or i+1 < len(groups)))):
                candidates.append((i, n))
    if len(candidates) != 1:
        return total
    i, note = candidates[0]
    bar = note.getparent()
    if note in evidence.blank:
        action = "PHANTOM_NOTE_REMOVED"
        if total == target and len(groups[i]) == 1:
            # An erased label may have been transcribed in place of silence.
            # Preserve every other onset when its removal would leave a hole.
            bar.replace(note, _rest(Fraction(note.findtext("duration")), voice_of(note)))
            log.append({"action": action, "measure": bar.get("number")})
            return total
        bar.remove(note)
        if len(groups[i]) > 1:
            groups[i].remove(note)
            head = groups[i][0]
            if head.find("chord") is not None:
                head.remove(head.find("chord"))
            log.append({"action": action, "measure": bar.get("number")})
            return total
    else:
        action = "MICRO_NOTE_DEMOTED"
        note.remove(note.find("duration"))
        note.insert(0, etree.Element("grace", slash="yes"))
    log.append({"action": action, "measure": bar.get("number")})
    groups.pop(i)
    return total - lengths.pop(i)


def _quarter_run(run, *, encoded):
    for chord, endpoint in zip(run, ("start", None, "stop"), strict=True):
        for note in chord:
            if (note.find("pitch") is None or note.findtext("type") != "quarter"
                    or note.find("beam") is not None or note.find("dot") is not None):
                return False
            mod = note.find("time-modification")
            if encoded:
                if mod is None or (mod.findtext("actual-notes"), mod.findtext("normal-notes")) != ("3", "2"):
                    return False
            elif mod is not None:
                return False
            for mark in note.findall("notations/tuplet"):
                if mark.get("type") != endpoint or mark.get("number", "1") != "1":
                    return False
    return True


def _paired_triplets(lanes, hints):
    """A unique common onset, one bracket per staff and exactly four beats.

    One staff may already have its 3:2 ratio. Never rewrite that staff or
    use a five-beat sum alone to guess which three quarters were grouped.
    """
    if len(lanes) != 2 or not hints or not any(lane[4] == 5 for lane in lanes):
        return {}
    candidates = []
    for _, groups, lengths, gaps, total, _ in lanes:
        if gaps or total not in (4, 5):
            return {}
        starts = {}
        expected = Fraction(2, 3) if total == 4 else Fraction(1)
        onset = ZERO
        for i, length in enumerate(lengths):
            run = groups[i:i+3]
            if (len(run) == 3 and hints.get(run[0][0]) == 3
                    and lengths[i:i+3] == [expected]*3
                    and _quarter_run(run, encoded=total == 4)):
                starts[onset] = i
            onset += length
        candidates.append(starts)
    common = candidates[0].keys() & candidates[1].keys()
    if len(common) != 1:
        return {}
    onset = common.pop()
    return {lane[0]: ((starts[onset], 3, "quarter"),)
            for lane, starts in zip(lanes, candidates, strict=True) if lane[4] == 5}


def _correct_beam(groups, lengths, evidence, divisions, durations):
    """Only an isolated pair of sixteenths can supply the missing half beat."""
    pairs = []
    for i in range(len(groups)-1):
        pair = groups[i:i+2]
        if ((pair[0][0], pair[1][0]) in evidence.single_beams
                and lengths[i:i+2] == [Fraction(1, 4)]*2
                and all(n.findtext("type") == "16th" and n.find("pitch") is not None
                        and n.find("dot") is None and n.find("time-modification") is None
                        and n.find("notations/tuplet") is None
                        and (n.find("chord") is not None and n.find("beam") is None
                             or [(b.get("number", "1"), b.text) for b in n.iterfind("beam")]
                             == [("1", kind), ("2", kind)])
                        for chord, kind in zip(pair, ("begin", "end"), strict=True) for n in chord)):
            pairs.append(i)
    if len(pairs) != 1:
        return False
    i = pairs[0]
    for group in groups[i:i+2]:
        for n in group:
            n.find("type").text = "eighth"
            durations[n.find("duration")] = divisions/2
            if (beam := n.find("beam[@number='2']")) is not None:
                n.remove(beam)
    lengths[i:i+2] = [Fraction(1, 2)]*2
    return True


def repair_rhythm(part, evidence, log, *, homr=False):
    """Repair prior to audit padding. Keep XSD divisions integral even for 7:4."""
    divisions, meters = Fraction(1), {"*": Fraction(4)}
    four_four = False
    durations = {}
    for bar in part.iterfind("measure"):
        dynamic = False
        for attr in bar.iterfind("attributes"):
            if attr.find("divisions") is not None or attr.find("time") is not None:
                dynamic |= any(n.tag == "note" for n in attr.itersiblings(preceding=True))
            divisions = Fraction(attr.findtext("divisions", str(divisions)))
            for time in attr.iterfind("time"):
                four_four = ("number" not in time.attrib and len(time.findall("beats")) == 1
                             and time.findtext("beats") == time.findtext("beat-type") == "4")
                if "number" not in time.attrib:
                    meters.clear()
                meters[time.get("number", "*")] = _meter(time)
        if (dynamic or divisions <= 0 or bar.get("implicit") == "yes" or bar.get("number") == "0"
                or any("cadenza" in (n.text or "").casefold() for n in bar.iter("words"))):
            continue
        lanes = _lanes(bar, divisions)
        multi_staff = len({lane[0][0] for lane in lanes}) > 1
        paired = _paired_triplets(lanes, evidence.tuplet_hints) if multi_staff and four_four else {}
        # HOMR aligns systems by inserting unvoiced gaps into otherwise full
        # staves. Only remove mirrored overflow, never legitimate delayed entries.
        mirrored = (homr and len(lanes) > 1 and len({lane[4] for lane in lanes}) == 1
                    and len({meters.get(k[0], meters.get("*")) for k, *_ in lanes}) == 1
                    and all((target := meters.get(k[0], meters.get("*")))
                            and end > target and sum(lengths, ZERO) >= target
                            for k, _, lengths, _, end, _ in lanes)
                    and any(sum(lengths, ZERO) == meters.get(k[0], meters.get("*"))
                            for k, _, lengths, _, _, _ in lanes))
        revised = []
        for key, groups, lengths, gaps, end, rewind in lanes:
            target = meters.get(key[0], meters.get("*"))
            if not target or (gaps and not mirrored):
                continue
            total = end if paired else _check_heads(groups, lengths, target, evidence, log)
            if (four_four and not gaps and target-total == Fraction(1, 2)
                    and evidence.single_beams
                    and _correct_beam(groups, lengths, evidence, divisions, durations)):
                total = target
                log.append({"action": "BEAM_LEVEL_CORRECTED", "measure": bar.get("number"),
                            "voice": key[1]})
            if total == target and evidence.tuplet_hints:
                _restore_brackets(groups, lengths, evidence.tuplet_hints)
            # A forward can shift the other hand relative to the printed
            # bracket. Keep the beam/ratio repair but do not infer a group
            # from image coordinates on a padded timeline.
            hints = {} if mirrored else evidence.tuplet_hints
            plan = paired.get(key) or _solve(groups, lengths, target, hints, multi_staff=multi_staff)
            for i, count, kind in plan:
                _write_group(groups[i:i+count], kind, divisions, durations)
                log.append({"action": "TUPLET_RESTORED", "measure": bar.get("number"),
                            "voice": key[1], "count": count})
            revised.append((target if plan else total, gaps, end, rewind))

        # When a voice is still too long, preserve the relative timing of
        # simultaneous attacks on the other staff. Removing *all* padding
        # would turn real unisons into two separate MIDI attacks.
        extent = max((total for total, *_ in revised), default=ZERO)
        for total, gaps, end, rewind in revised:
            remaining = extent-total if mirrored else ZERO
            for gap in gaps:
                keep = min(remaining, Fraction(gap.findtext("duration")) / divisions)
                if keep:
                    durations[gap.find("duration")] = keep*divisions
                    remaining -= keep
                    total += keep
                else:
                    bar.remove(gap)
            if rewind is not None and total != end:
                durations[rewind.find("duration")] = total*divisions

    factor = lcm(*(v.denominator for v in durations.values()))
    if factor > 1:
        first = part.find("measure")
        if first.find("attributes/divisions") is None:
            attr = etree.Element("attributes")
            etree.SubElement(attr, "divisions").text = "1"
            first.insert(0, attr)
        for node in part.iter("divisions"):
            node.text = decimal_text(Fraction(node.text)*factor)
        scale_units(part, factor)
    for node, value in durations.items():
        node.text = decimal_text(value*factor)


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
        if not intervals or any(left[1] > right[0] for left, right in pairwise(intervals)):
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
    next_voice = counter(max(1, max(map(int, voices), default=1)) + 1)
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
