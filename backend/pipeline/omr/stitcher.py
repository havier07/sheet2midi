"""Assemble partwise MusicXML before the rhythm audit pads incomplete bars."""
from collections import Counter
from collections.abc import Iterable
from copy import deepcopy
from fractions import Fraction
from itertools import pairwise, zip_longest
from math import lcm

from lxml import etree

from backend.pipeline._lexicon import DRUMS, PROGRAMS, label
from backend.pipeline._rhythm import _meter, scale_units
from backend.pipeline._structure import decimal_text
from backend.pipeline._tempo import _metric
from backend.pipeline.cv_symbols import restore_symbols
from backend.pipeline.cv_verifier import barlines, restore_slashes, verify_page
from backend.pipeline.ingestion import parse_musicxml
from backend.pipeline.sanitizer import _pitch, _set_ties, repair_omr
from backend.pipeline.text_classifier import header_metadata, metronome_mark
from backend.pipeline.unfolder import _read_part

from . import OMRError
from ._headings import headings, opening_bpm
from ._notation import read_header
from ._systems import fold_systems, system_size


def _assign_instrument(definition, track, name, index):
    key = label(name)
    drum = DRUMS.get(key)
    if drum is None and key not in PROGRAMS:
        return
    definition.find("part-name").text = name
    for node in list(definition):
        if node.tag in {"part-abbreviation", "score-instrument", "midi-instrument", "midi-device"}:
            definition.remove(node)
    iid = definition.get("id") + "-I1"
    inst = etree.SubElement(definition, "score-instrument", id=iid)
    etree.SubElement(inst, "instrument-name").text = name
    midi = etree.SubElement(definition, "midi-instrument", id=iid)
    channel = 10 if drum is not None else index + 1 + (index >= 9)
    etree.SubElement(midi, "midi-channel").text = str(channel)
    etree.SubElement(midi, "midi-program").text = str(PROGRAMS.get(key, 0) + 1)
    if drum is not None:
        etree.SubElement(midi, "midi-unpitched").text = str(drum + 1)
    for ref in track.iter("instrument", "midi-instrument", "instrument-change"):
        ref.set("id", iid)
    if drum is None:
        return
    for note in track.iter("note"):
        if note.find("rest") is not None:
            continue
        pitch = note.find("pitch")
        if pitch is not None:
            pitch.tag = "unpitched"
            pitch.find("step").tag = "display-step"
            pitch.find("octave").tag = "display-octave"
            if pitch.find("alter") is not None:
                pitch.remove(pitch.find("alter"))
        if note.find("instrument") is None:
            pos = next((i for i, n in enumerate(note) if n.tag not in
                        {"grace", "cue", "chord", "unpitched", "duration", "tie"}), len(note))
            note.insert(pos, etree.Element("instrument", id=iid))


def _add_tempos(parts, page, marks, size):
    tracks = [part.findall("measure") for _, part in parts]
    bars = tracks[0]
    breaks = sorted({0, len(bars)} | {
        i for track in tracks for i, bar in enumerate(track) if i < len(bars)
        and bar.xpath("print[@new-system='yes' or @new-page='yes']")
    })
    for mark in marks:
        value = metronome_mark(page, mark)
        if not value or mark.staff_index % size:
            continue
        system = mark.staff_index // size
        if system + 1 >= len(breaks):
            continue
        start, stop = breaks[system:system+2]
        left, _, right, _ = page.staves[mark.staff_index].source_bbox
        widths = [max(1, float(bar.get("width", "1"))) for bar in bars[start:stop]]
        x = (mark.source_bbox[0] - left) / (right-left) * sum(widths)
        target = start
        for width in widths[:-1]:
            if x < width:
                break
            target += 1
            x -= width
        if size == 2 and page.staffspace:
            h, w = page.gray_clean.shape
            top = page.staves[mark.staff_index].source_bbox[1]
            bottom = page.staves[mark.staff_index+1].source_bbox[3]
            lines = barlines(page.gray_clean[round(top*h):round(bottom*h)] < 155, page.staffspace)
            if len(lines) == stop-start+1:
                target = start + sum(edge <= mark.source_bbox[0]*w for edge in lines[1:-1])
        column = [track[target] for track in tracks if target < len(track)]
        unit, dotted, count = value
        direction = etree.Element("direction", placement="above")
        metro = etree.SubElement(etree.SubElement(direction, "direction-type"), "metronome")
        etree.SubElement(metro, "beat-unit").text = unit
        if dotted:
            etree.SubElement(metro, "beat-unit-dot")
        etree.SubElement(metro, "per-minute").text = str(count)
        # Reuse the compiler's exact conversion to quarter notes per minute.
        bpm = _metric(metro)[1]
        existing = [Fraction(s) for bar in column for s in bar.xpath(".//sound/@tempo")]
        printed = [m for bar in column for m in bar.iter("metronome")]
        if printed:
            if not existing and len(printed) == 1 and _metric(printed[0]) == ("bpm", bpm):
                _before_notes(bars[target], etree.Element("sound", tempo=decimal_text(bpm)))
            continue
        if existing and bpm not in existing:
            continue
        if not existing:
            etree.SubElement(direction, "sound", tempo=decimal_text(bpm))
        _before_notes(bars[target], direction)

    inferred = opening_bpm(marks)
    if inferred and not any(t[0].xpath(".//sound[@tempo] | .//metronome") for t in tracks if t):
        _before_notes(bars[0], etree.Element("sound", tempo=inferred))


def _before_notes(bar, item):
    index = next((i for i, node in enumerate(bar)
                  if node.tag in {"note", "backup", "forward"}), len(bar))
    bar.insert(index, item)


def _metadata(root, marks):
    title, byline = header_metadata(marks)
    if not title or root.findtext("work/work-title") or root.findtext("movement-title"):
        return
    work = root.find("work")
    if work is None:
        work = etree.Element("work")
        root.insert(0, work)
    field = work.find("work-title")
    if field is None:
        field = etree.Element("work-title")
        work.insert(int(work.find("work-number") is not None), field)
    field.text = title
    if byline:
        info = root.find("identification")
        if info is None:
            info = etree.Element("identification")
            root.insert(next(i for i, item in enumerate(root) if item.tag in
                             {"defaults", "credit", "part-list"}), info)
        if info.find("creator[@type='composer']") is None:
            creator = etree.Element("creator", type="composer")
            creator.text = byline
            info.insert(0, creator)


def apply_page_context(raw, page, job_id, slash_votes=None, after_repair=None):
    root = parse_musicxml(raw)
    parts = _parts(root)
    size = system_size(page, parts)
    marks = headings(page, job_id, size, not slash_votes)
    if not slash_votes:
        _metadata(root, marks)
    units = _normalize_divisions([p for _, p in parts], {p.find("measure") for _, p in parts})
    owners = fold_systems(root, parts, page, size, units, marks)
    parts = _parts(root)
    for mark in marks:
        if mark.role == "instrument" and mark.staff_index in owners:
            index = owners[mark.staff_index]
            _assign_instrument(*parts[index], mark.text, index)
    if any("Audiveris" in (s.text or "") for s in root.iter("software")):
        _verify_notation(parts, page, size, owners)
    _add_tempos(parts, page, marks, size)
    votes = {} if slash_votes is not None else None
    repair_omr(root, verify_page(root, page, votes=votes))
    if after_repair is not None:
        after_repair(root)
    restore_symbols(root, page, size, job_id)
    if slash_votes is not None:
        # Index after demotions. Keep only scalar scores across pages.
        slash_votes.append({i: votes[g] for i, g in enumerate(root.iter("grace")) if g in votes})
    return etree.tostring(root, encoding="UTF-8", xml_declaration=True)


def _retune(bar, fifths, previous, shifts):
    # MusicXML encodes sounding alterations even when the sign is implicit.
    # Respect explicit accidentals and their scope within the current bar.
    carried = {}
    for note in bar.findall("note"):
        pitch = note.find("pitch")
        if pitch is None:
            continue
        staff = int(note.findtext("staff", "1"))
        shift = shifts.get(staff, 0)
        step, octave = pitch.find("step"), pitch.find("octave")
        if shift:
            octaves, pos = divmod("CDEFGAB".index(step.text) + shift, 7)
            step.text = "CDEFGAB"[pos]
            octave.text = str(int(octave.text) + octaves)
        key = staff, step.text, octave.text
        value = pitch.findtext("alter", "0")
        if note.find("accidental") is not None:
            carried[key] = value
            continue
        if not shift and (fifths is None or fifths == previous):
            continue
        if note.find("tie[@type='stop']") is not None:
            continue
        before = _signature_alter(step.text, previous)
        if not shift and Fraction(value) != before and key not in carried:
            continue
        after = carried.get(key, str(_signature_alter(step.text, previous if fifths is None else fifths)))
        alter = pitch.find("alter")
        if alter is not None:
            pitch.remove(alter)
        if Fraction(after):
            alter = etree.Element("alter")
            alter.text = after
            pitch.insert(1, alter)


def _signature_alter(step, fifths):
    if fifths < 0:
        return -int(step in "BEADGCF"[:-fifths])
    return int(step in "FCGDAEB"[:fifths])


def _verify_notation(parts, page, size, owners):
    """Correct only page-local OMR, never an imported or hand-edited score."""
    if not size or len(page.staves) % size:
        return
    headers = [read_header(page, s) for s in page.staves]
    common_meter = sum(bool(h.common_meter) for h in headers[:size]) >= 2
    for index, (_, part) in enumerate(parts):
        rows = [k for k, owner in owners.items() if owner == index and k < size]
        if (common_meter and rows and all(page.staves[k].lines == 1 for k in rows)
                and part.find("measure[1]/attributes/time") is None):
            meter = etree.Element("time")
            etree.SubElement(meter, "beats").text = "4"
            etree.SubElement(meter, "beat-type").text = "4"
            _insert(_header(part.find("measure")), meter)
        if not rows or any(page.staves[k].lines != 5 for k in rows):
            continue
        if part.find(".//clef[sign='percussion']") is not None:
            continue
        for head in part.findall("measure/note/notehead"):
            note = head.getparent()
            if (head.text in {"x", "circle-x", "diamond", "inverted triangle", "triangle"}
                    and note.find("pitch") is not None and note.find(".//harmonic") is None):
                note.remove(head)
        bars = part.findall("measure")
        starts = [0] + [i for i, b in enumerate(bars) if i and
                        b.xpath("print[@new-system='yes' or @new-page='yes']")]
        if len(starts) * size != len(headers):
            continue  # A missing system must not move all later clefs.
        systems = {i: [headers[n * size + k] for k in rows] for n, i in enumerate(starts)}
        counts = Counter(h.sharps for group in systems.values() for h in group if h.sharps)
        transposed = part.find(".//transpose") is not None
        previous, active, corrected = 0, None, None
        shifts, signs = {}, {}
        for i, bar in enumerate(bars):
            old = bar.findtext("attributes/key/fifths")
            if old is not None:
                previous = int(old)
                corrected = None
            if i in systems:
                group = systems[i]
                attr = _header(bar)
                for staff, evidence in enumerate(group, 1):
                    clef = next((c for c in attr.findall("clef")
                                 if int(c.get("number", "1")) == staff), None)
                    if clef is None:
                        continue
                    sign = clef.findtext("sign")
                    shifts.pop(staff, None)
                    if (sign in {"G", "F"} and evidence.clef and sign != evidence.clef
                            and signs.get(staff, evidence.clef) == evidence.clef):
                        shifts[staff] = 12 if sign == "F" else -12
                        if signs.get(staff) == evidence.clef:
                            attr.remove(clef)
                        else:
                            clef.find("sign").text = evidence.clef
                            if clef.find("line") is not None:
                                clef.find("line").text = "2" if evidence.clef == "G" else "4"
                        sign = evidence.clef
                    signs[staff] = sign
                # Corroborate a complete run on another staff or system.
                matches = {h.sharps for h in group if h.sharps and counts[h.sharps] >= 2}
                if len(matches) == 1 and not transposed:
                    corrected = matches.pop()
                    if old is not None or active != corrected:
                        if not attr.findall("key"):
                            key = etree.Element("key")
                            etree.SubElement(key, "fifths").text = str(corrected)
                            _insert(attr, key)
                        for node in attr.findall("key/fifths"):
                            node.text = str(corrected)
                    active = corrected
                if i == 0 and any(h.common_meter for h in group) and attr.find("time") is None:
                    meter = etree.Element("time")
                    etree.SubElement(meter, "beats").text = "4"
                    etree.SubElement(meter, "beat-type").text = "4"
                    _insert(attr, meter)
            else:
                for clef in bar.findall("attributes/clef"):
                    staff = int(clef.get("number", "1"))
                    signs[staff] = clef.findtext("sign")
                    shifts.pop(staff, None)
            _retune(bar, corrected, previous, shifts)


def _parts(root):
    definitions = root.findall("part-list/score-part")
    parts = root.findall("part")
    by_id = {p.get("id"): p for p in parts}
    ids = {d.get("id") for d in definitions}
    if (not ids or None in ids or ids != by_id.keys()
            or len(ids) != len(parts) or len(ids) != len(definitions)):
        raise OMRError("E301", "Missing or duplicate MusicXML part")
    return [(d, by_id[d.get("id")]) for d in definitions]


def _match(reference, incoming):
    """Reserve name matches before matching engine-local IDs or ordinal slots."""
    remaining = dict(enumerate(reference))
    unmatched = dict(enumerate(incoming))
    pairs = {}

    def name(d):
        return label(d.findtext("part-name", ""))

    for key in (lambda d: (name(d), d.get("id")), name, lambda d: d.get("id")):
        for i, (definition, _) in list(unmatched.items()):
            value = key(definition)
            j = next((j for j, (ref, _) in remaining.items() if value and key(ref) == value), None)
            if j is not None:
                pairs[i] = j
                del remaining[j], unmatched[i]
    pairs.update(zip(unmatched, remaining, strict=False))
    return pairs


def _remap_instruments(source, target, part):
    targets = target.findall("score-instrument")
    mapping = {}
    for i, instrument in enumerate(source.findall("score-instrument")):
        name = label(instrument.findtext("instrument-name", ""))
        match = next((t for t in targets if label(t.findtext("instrument-name", "")) == name), None)
        if match is None and i < len(targets):
            match = targets[i]
        if match is None:
            # A later engine may be the first to identify the instrument.
            # Keep the new declaration and its MIDI assignment together.
            match = deepcopy(instrument)
            iid = f"{target.get('id')}-omr{i + 1}"
            while any(t.get("id") == iid for t in targets):
                iid += "_"
            match.set("id", iid)
            pos = next((j for j, n in enumerate(target) if n.tag in {
                "player", "midi-device", "midi-instrument"}), len(target))
            target.insert(pos, match)
            for node in source.iterchildren("midi-device", "midi-instrument"):
                if node.get("id") == instrument.get("id"):
                    assigned = deepcopy(node)
                    assigned.set("id", iid)
                    target.append(assigned)
            targets.append(match)
        mapping[instrument.get("id")] = match.get("id")
    for node in part.iter("instrument", "midi-instrument", "instrument-change", "midi-device"):
        if node.get("id") in mapping:
            node.set("id", mapping[node.get("id")])


def _localize_drums(parts):
    """Audiveris can reuse the last drum kit's IDs on earlier percussion parts.
    Match by the explicit MIDI key within the owning part, never by display pitch.
    """
    drums = {m.get("id"): m.findtext("midi-unpitched") for definition, _ in parts
             for m in definition.iterfind("midi-instrument") if m.find("midi-unpitched") is not None}
    for definition, part in parts:
        ids = {m.get("id") for m in definition.iterfind("midi-instrument")}
        own = {drums[key]: key for key in sorted(ids) if key in drums}
        for ref in part.iterfind("measure/note/instrument"):
            key = drums.get(ref.get("id"))
            if ref.get("id") not in ids and key in own:
                ref.set("id", own[key])


def _align(roots):
    """Keep the first score's metadata. Backfill silent parts when the roster grows."""
    score = roots[0]
    reference = _parts(score)
    slots = []
    for number, root in enumerate(roots):
        incoming = _parts(root)
        _localize_drums(incoming)
        pairs = _match(reference, incoming)
        page = {}
        for i, (definition, part) in enumerate(incoming):
            if i not in pairs:
                # A new part may reuse another exporter's P1 and P1-I1.
                pid = f"omrP{len(reference) + 1}"
                while score.find(f"part[@id='{pid}']") is not None:
                    pid += "_"
                new = deepcopy(definition)
                new.set("id", pid)
                ids = {n.get("id"): f"{pid}-I{k}" for k, n in
                       enumerate(new.findall("score-instrument"), 1)}
                for n in new.iterdescendants():
                    if n.get("id") in ids:
                        n.set("id", ids[n.get("id")])
                score.find("part-list").append(new)
                pairs[i] = len(reference)
                reference.append((new, etree.SubElement(score, "part", id=pid)))
            index = pairs[i]
            if root is not score:
                _remap_instruments(definition, reference[index][0], part)
                # These optional IDs are page-local. Instrument/@id and the
                # other IDREFs must keep pointing at their declarations.
                for node in part.iter("measure", "note", "direction", "attributes", "barline"):
                    if node.get("id"):
                        node.set("id", f"page{number + 1}_{node.get('id')}")
            page[index] = part.findall("measure")
        if not any(page.values()):
            raise OMRError("E301", "OMR returned an empty page")
        slots.append(page)

    starts = set()
    for i, (_, track) in enumerate(reference):
        for page in slots:
            bars = page.get(i)
            if not bars:
                bars = []
                for template in max(page.values(), key=len):
                    bar = etree.Element("measure", number=template.get("number", "1"))
                    note = etree.SubElement(bar, "note", {"print-object": "no"})
                    etree.SubElement(note, "rest", measure="yes")
                    etree.SubElement(note, "duration").text = "1"
                    bars.append(bar)
            starts.add(bars[0])
            track.extend(bars)
    return [part for _, part in reference], starts


def _header(bar):
    for node in bar:
        if node.tag == "attributes":
            return node
        if node.tag in {"note", "forward", "backup"}:
            break
    attr = etree.Element("attributes")
    bar.insert(0, attr)
    return attr


_ORDER = ("footnote", "level", "divisions", "key", "time", "staves", "part-symbol",
          "instruments", "clef")


def _insert(attr, node):
    allowed = _ORDER[:_ORDER.index(node.tag) + 1]
    index = next((i for i, n in enumerate(attr) if n.tag not in allowed), len(attr))
    attr.insert(index, node)


def _normalize_divisions(parts, starts):
    units = 1
    for part in parts:
        for node in part.iter("divisions"):
            value = Fraction(node.text)
            units = lcm(units, value.numerator)
            if value <= 0 or units > 2**31 - 1:
                raise OMRError("E301", "Invalid or excessive MusicXML divisions")
    for part in parts:
        source = Fraction(1)
        meter = Fraction(4)
        for bar in part.iterfind("measure"):
            if bar in starts:
                header = _header(bar)
                if header.find("divisions") is None:
                    div = etree.Element("divisions")
                    div.text = decimal_text(source)
                    _insert(header, div)
            for item in bar:
                if item.tag == "attributes" and (div := item.find("divisions")) is not None:
                    source = Fraction(div.text)
                    div.text = str(units)
                for time in item.iterfind("time"):
                    if time.get("number", "1") == "1":
                        meter = _meter(time)
                ratio = units / source
                if ratio == 1:
                    continue
                scale_units(item, ratio)
            # Audiveris may size a full rest to another part's overfull bar.
            # The sanitizer resets it to the meter. Move its matching rewind
            # with it, or the following voice would start before beat zero.
            if meter:
                for rest, rewind in pairwise(bar):
                    if (rest.find("rest[@measure='yes']") is not None and rewind.tag == "backup"
                            and rest.findtext("duration") == rewind.findtext("duration")):
                        value = decimal_text(meter * units)
                        rest.find("duration").text = rewind.find("duration").text = value
    return units


def _copy(node):
    clone = deepcopy(node)
    for element in clone.iter():
        element.attrib.pop("id", None)
    return clone


def _vote(headers, previous):
    """Vote only among observed traditional keys, before filling missing keys."""
    keys = [key for attr in headers for key in attr.findall("key")
            if key.find("fifths") is not None]
    if not keys:
        return
    counts = Counter(int(key.findtext("fifths")) for key in keys)
    best, votes = counts.most_common(1)[0]
    if votes * 2 <= len(keys):
        # In a tie retain the established signature if it is among the leaders.
        if previous is None or counts[previous] != votes:
            return
        best = previous
    for key in keys:
        key.find("fifths").text = str(best)
    for header, count in headers.items():
        if header.find("key") is None:
            key = _copy(keys[0])
            key.attrib.pop("number", None)
            _insert(header, key)
        else:
            declared = {key.get("number") for key in header.iterfind("key")}
            if None not in declared:
                for staff in range(1, count + 1):
                    if str(staff) not in declared:
                        key = _copy(keys[0])
                        key.set("number", str(staff))
                        _insert(header, key)
    return best


def _signature(node):
    # Ignore page-local engraving positions and IDs. Keep changed mode,
    # compound meters, clef octave, staff scope and part-symbol spans.
    flags = ("symbol", "separator", "additional", "after-barline", "size",
             "top-staff", "bottom-staff", "octave", "type")
    return (node.tag, (node.text or "").strip(),
            tuple((key, node.get(key)) for key in flags if key in node.attrib),
            tuple(_signature(child) for child in node if isinstance(child.tag, str)))


def _deduplicate(bar, state, *, first):
    for attr in bar.findall("attributes"):
        for node in list(attr):
            tag = node.tag
            if tag not in {"clef", "key", "time", "divisions", "staves", "part-symbol"}:
                continue
            staff = node.get("number", "1" if tag == "clef" else "*")
            old = state.get((tag, staff))
            # A part-wide declaration can also cancel a staff-specific override.
            if staff == "*" and any(k == tag and n != "*" for k, n in state):
                for key in list(state):
                    if key[0] == tag:
                        del state[key]
                old = None
            if not first and old is not None and _signature(old) == _signature(node):
                attr.remove(node)
            else:
                state[tag, staff] = node
        if not len(attr):
            bar.remove(attr)


def _context(parts, starts, *, movements=False):
    active = [{} for _ in parts]
    staves = [1] * len(parts)
    transposed = set()
    percussion = set()
    previous = None
    for index, row in enumerate(zip_longest(*(part.iterfind("measure") for part in parts))):
        headers = {}
        for i, bar in enumerate(row):
            if bar is None:
                continue
            if bar in starts or bar.find("attributes/key") is not None:
                headers[i] = _header(bar)
            if (count := bar.findtext("attributes/staves")) is not None:
                staves[i] = int(count)
            for tr in bar.iterfind("attributes/transpose"):
                if Fraction(tr.findtext("chromatic", "0")):
                    transposed.add(i)
                else:
                    transposed.discard(i)
            for sign in bar.iterfind("attributes/clef/sign"):
                if sign.text == "percussion":
                    percussion.add(i)
                else:
                    percussion.discard(i)
        voted = _vote({a: staves[i] for i, a in headers.items()
                       if i not in transposed and i not in percussion}, previous)
        if voted is not None:
            previous = voted
        for i, bar in enumerate(row):
            if bar is None:
                continue
            state = active[i]
            if movements and bar in starts:
                state.clear()
            missing = []
            if bar in starts and state:
                attr = headers[i]
                # A page with no declaration, or a transition to individually
                # numbered staves, can need explicit context for standalone
                # readers. Inherited fields must never print a courtesy change.
                # Across a repeat jump, a page can omit the signature needed
                # by the returning reader. Ordinary page breaks inherit it.
                unmarked = bar.find("barline/repeat") is not None and not attr.xpath("clef | key | time")
                scoped = attr.xpath("key[@number] | time[@number]")
                for (tag, staff), old in state.items():
                    if tag not in {"key", "time", "clef"} or not (unmarked or scoped):
                        continue
                    declared = {n.get("number", "1" if tag == "clef" else "*")
                                for n in attr.iterfind(tag)}
                    if "*" not in declared and staff not in declared and not (staff == "*" and declared):
                        inherited = _copy(old)
                        inherited.set("print-object", "no")
                        missing.append(inherited)
            _deduplicate(bar, state, first=index == 0)
            if missing:
                attr = _header(bar)
                if attr.find("divisions") is None:
                    _insert(attr, _copy(state["divisions", "*"]))
                for inherited in missing:
                    _insert(attr, inherited)


def _marks(note):
    return {m.get("type") for m in note.iter("tie", "tied")} & {"start", "stop"}


def _tie(note, kind):
    _set_ties(note, _marks(note) | {kind})
    if note.find(f"notations/tied[@type='{kind}']") is not None:
        return
    notation = note.find("notations")
    if notation is None:
        notation = etree.Element("notations")
        index = next((i for i, n in enumerate(note) if n.tag in {"lyric", "play", "listen"}),
                     len(note))
        note.insert(index, notation)
    notation.insert(0 if kind == "stop" else len(notation), etree.Element("tied", type=kind))


def _connect(left, right):
    ends = {}
    for e in left.events:
        if e.duration_q and e.end_q == left.duration and (pitch := _pitch(e.node)):
            ends[e.staff, e.voice, pitch] = e.node
    for e in right.events:
        if e.onset_q or not e.duration_q:
            continue
        start = ends.pop((e.staff, e.voice, _pitch(e.node)), None)
        if start is not None and ("start" in _marks(start) or "stop" in _marks(e.node)):
            _tie(start, "start")
            _tie(e.node, "stop")


def _complementary(left, right):
    if (left.xml.getparent() is None or not left.meter or left.meter != right.meter
            or left.duration + right.duration != left.meter
            or left.xml.get("number") == "0"):
        return False
    for bar, side in ((left.xml, "right"), (right.xml, "left")):
        if bar.find("note/rest[@measure='yes']") is not None:
            return False
        for line in bar.iterfind("barline"):
            if line.get("location", "right") == side and (
                    line.findtext("bar-style") != "none" or len(line) > 1):
                return False
    return True


def _join(left, right, units):
    bar = left.xml
    for line in bar.findall("barline"):
        if line.get("location", "right") == "right":
            bar.remove(line)
    # A backup into a shorter last voice may leave the cursor before the
    # fragment's actual end. The next system starts at the maximum extent.
    cursor = Fraction(0)
    for n in bar:
        if n.tag == "backup":
            cursor -= Fraction(n.findtext("duration"))
        elif n.tag == "forward" or (n.tag == "note" and n.find("chord") is None):
            cursor += Fraction(n.findtext("duration", "0"))
    gap = left.duration * units - cursor
    if gap > 0:
        etree.SubElement(etree.SubElement(bar, "forward"), "duration").text = decimal_text(gap)
    for item in list(right.xml):
        if item.tag == "print" or (item.tag == "barline" and item.get("location") == "left"):
            continue
        if item.tag == "attributes":
            div = item.find("divisions")
            if div is not None:
                item.remove(div)
            if not len(item):
                continue
        bar.append(item)
    bar.attrib.pop("implicit", None)
    right.xml.getparent().remove(right.xml)


def _repeat_context(columns):
    """Protect complementary repeat endings from the sanitizer's rest padding.

    A backward repeat can be on another page or in another part. An unmatched
    backward sign refers to the opening, including its pickup when it fits.
    """
    stack = []
    opening = None
    for row in columns:
        bars = [b for b in row if b is not None]
        if opening is None:
            opening = bars
        signs = {r.get("direction") for b in bars for r in b.xml.iterfind("barline/repeat")}
        if "forward" in signs:
            stack.append(bars)
        if "backward" in signs:
            head = stack.pop() if stack else opening
            if head[0].index == 1 and opening[0].duration < head[0].duration:
                head = opening
            if (head is not bars and len(head) == len(bars)
                    and all(a.meter == b.meter == a.duration + b.duration
                            for a, b in zip(head, bars, strict=True))):
                for bar in head + bars:
                    bar.xml.set("implicit", "yes")
        yield row


def count_systems(raw: bytes) -> int:
    root = parse_musicxml(raw)
    return 1 + len({i for _, part in _parts(root) for i, bar in enumerate(part.findall("measure"))
                    if i and bar.xpath("print[@new-system='yes' or @new-page='yes']")})


def stitch_pages(pages: Iterable[bytes], *, movements: bool = False, systems: bool = False,
                 page_regions=None, score_regions=None, slash_votes=None) -> bytes:
    """Join in caller order. Keep tempo and repeat commands at their original
    offsets in the continuous parts so that the global unfolder sees each once.
    Independent movements must not consume one another's partial bars or ties.
    """
    roots = [parse_musicxml(page) for page in pages]
    if not roots:
        raise OMRError("E301", "No OMR pages")
    if slash_votes:
        restore_slashes({g: votes[i] for root, votes in zip(roots, slash_votes, strict=True)
                         for i, g in enumerate(root.iter("grace")) if i in votes})
    if movements:
        # Audiveris embeds the private TEMP path in both metadata fields.
        for node in roots[0].xpath("identification/source | "
                                    "identification/miscellaneous/miscellaneous-field[@name='source-file']"):
            node.text = "page.png"
    regions = {}
    if page_regions is not None:
        for root, boxes in zip(roots, page_regions, strict=True):
            for part in root.iterfind("part"):
                regions.update(zip(part.findall("measure"), boxes))
    parts, starts = _align(roots)
    if systems or movements:
        # Each independent export starts on its own line. The first measure
        # in a standalone MXL usually has no explicit system break.
        for part in parts:
            for bar in part.findall("measure")[1:]:
                if bar in starts:
                    mark = bar.find("print")
                    if mark is None:
                        mark = etree.Element("print")
                        bar.insert(0, mark)
                    mark.set("new-system", "yes")
    units = _normalize_divisions(parts, starts)
    columns = zip_longest(*(_read_part(p, include_silent=True) for p in parts))
    for before, after in pairwise(_repeat_context(columns)):
        page = any(b is not None and b.xml in starts for b in after)
        system = any(b is not None and any(mark.get("new-system") == "yes" or
                     mark.get("new-page") == "yes" for mark in b.xml.iterfind("print"))
                     for b in after)
        if not (page or system) or (page and movements):
            continue
        pairs = [(a, b) for a, b in zip(before, after, strict=True) if a and b]
        for left, right in pairs:
            _connect(left, right)
        if len(pairs) == len(parts) and all(_complementary(a, b) for a, b in pairs):
            for left, right in pairs:
                _join(left, right, units)
    _context(parts, starts, movements=movements)
    for part in parts:
        first = part.find("measure").get("number", "1")
        start = int(first) if first.isdecimal() else 1
        for index, bar in enumerate(part.iterfind("measure"), start):
            bar.set("number", str(index))
        if score_regions is not None:
            score_regions[part.get("id")] = [regions.get(b) for b in part.iterfind("measure")]
    return etree.tostring(roots[0], encoding="UTF-8", xml_declaration=True)
