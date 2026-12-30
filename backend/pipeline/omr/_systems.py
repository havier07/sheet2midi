"""Fold Audiveris' alternating visible staff groups into continuous parts."""
from copy import deepcopy
from fractions import Fraction
from itertools import pairwise

from lxml import etree

from .._rhythm import _meter, _set_voice
from .._structure import decimal_text, insert_music


def system_size(page, parts=()):
    lines = tuple(s.lines for s in page.staves)
    if parts:
        count = 1 + len({i for _, part in parts for i, bar in enumerate(part.findall("measure"))
                         if i and bar.xpath("print[@new-system='yes' or @new-page='yes']")})
        width, remainder = divmod(len(lines), count)
        if count > 1 and not remainder and width and lines == lines[:width] * count:
            return width
    if 1 in lines and 5 in lines:
        for width in range(2, len(lines) + 1):
            if lines == lines[:width] * (len(lines) // width):
                return width
    return min(len(lines), sum(int(p.findtext("measure/attributes/staves", "1"))
                               for _, p in parts) or 2)


def _staff(bar, number):
    for item in bar.iterchildren("note", "forward", "direction"):
        if number == 2 and (item.tag == "note" or item.find("voice") is not None):
            voice = item.findtext("voice", "1")
            _set_voice(item, str(4 + int(voice)) if voice.isdecimal() else "lower-" + voice)
        staff = item.find("staff")
        if staff is None:
            staff = etree.Element("staff")
            pos = next((i for i, n in enumerate(item) if n.tag in {
                "beam", "notations", "lyric", "play", "listen", "sound", "listening"}), len(item))
            item.insert(pos, staff)
        staff.text = str(number)


def _grand_staff(upper, lower, units, meter, first):
    """The rewind is based on the *last cursor*, including nested backups."""
    _staff(upper, 1)
    _staff(lower, 2)
    header = upper.find("attributes")
    if header is None:
        header = etree.Element("attributes")
        upper.insert(0, header)
    for clef in header.findall("clef"):
        clef.set("number", "1")
    for tag in ("key", "time"):
        node = lower.find(f"attributes/{tag}")
        if node is not None and header.find(tag) is None:
            before = {"footnote", "level", "divisions", "key"}
            header.insert(next((i for i, n in enumerate(header) if n.tag not in before), len(header)),
                          deepcopy(node))
    if (declared := header.find("staves")) is not None:
        declared.text = "2"
    elif first:
        pos = next((i for i, n in enumerate(header) if n.tag not in
                    {"footnote", "level", "divisions", "key", "time"}), len(header))
        header.insert(pos, etree.Element("staves"))
        header[pos].text = "2"
    for clef in lower.findall("attributes/clef"):
        clef.set("number", "2")
        pos = next((i for i, n in enumerate(header) if n.tag in
                    {"staff-details", "transpose", "measure-style"}), len(header))
        header.insert(pos, clef)
    cursor = Fraction(0)
    for item in upper:
        if item.tag == "backup":
            cursor -= Fraction(item.findtext("duration"))
        elif item.tag == "forward" or (item.tag == "note" and item.find("chord") is None):
            if meter and item.find("rest[@measure='yes']") is not None:
                item.find("duration").text = decimal_text(meter * units)
            cursor += Fraction(item.findtext("duration", "0"))
    if cursor and lower.find("note") is not None:
        rewind = etree.Element("backup")
        etree.SubElement(rewind, "duration").text = decimal_text(cursor)
        insert_music(upper, rewind)
    for item in list(lower):
        if item.tag not in {"print", "attributes", "barline"}:
            insert_music(upper, item)
    if not len(header):
        upper.remove(header)
    return upper


def _system_slots(page, channels, start, offset, size):
    """Resolve visible rows in vertical order. A missing percussion line
    leaves a larger measured gap (MusicXML staff-distance is in tenths).
    """
    visible = [i for i, bars in enumerate(channels) if
               bars[start].find("attributes/staff-details[@print-object='no']") is None]
    result = []
    physical = 0
    for i in visible:
        bar = channels[i][start]
        count = int(bar.findtext("attributes/staves",
                                  channels[i][0].findtext("attributes/staves", "1")))
        gap = bar.findtext("print/staff-layout/staff-distance")
        if (0 < physical < size - 1 and count == 1 and gap and i == visible[-1]
                and page.staffspace and offset + size <= len(page.staves)
                and all(s.lines == 1 for s in page.staves[offset+physical:offset+size])):
            base = page.staves[offset+physical-1].source_bbox[3]
            physical = min(range(physical, size), key=lambda k: abs(float(gap) -
                (page.staves[offset+k].source_bbox[1] - base) *
                page.gray_clean.shape[0] * 10 / page.staffspace))
        result.extend((physical + k, i) for k in range(count))
        physical += count
    return dict(result)


def fold_systems(root, parts, page, size, units, marks=()):
    """Use layout declarations as evidence. Never discard a sounding hidden row."""
    owners = {}
    for index, (_, part) in enumerate(parts):
        width = int(part.findtext("measure/attributes/staves", "1"))
        for _ in range(width):
            owners[len(owners)] = index
    lines = tuple(s.lines for s in page.staves[:size])
    if not size or len(owners) < size:
        return owners
    channels = [part.findall("measure") for _, part in parts]
    if not channels[0] or len({len(c) for c in channels}) > 1:
        return owners
    breaks = [0] + [i for i in range(1, len(channels[0])) if any(
        bars[i].xpath("print[@new-system='yes' or @new-page='yes']") for bars in channels)]
    breaks.append(len(channels[0]))
    systems = []
    for system, (start, end) in enumerate(pairwise(breaks)):
        slots = _system_slots(page, channels, start, system * size, size)
        if (not slots or max(slots) >= size
                or any(b.xpath("note[pitch or unpitched]") for i, bars in enumerate(channels)
                       if i not in slots.values() for b in bars[start:end])):
            return owners
        systems.append((start, end, slots))
    if not all(any(k in slots for _, _, slots in systems) for k in range(size)):
        return owners
    # Keep existing multi-staff groups. A single label spanning a braced
    # pair above percussion also identifies a split keyboard instrument.
    labels = {m.staff_index for m in marks if m.role == "instrument"}
    paired = (lines[:2] == (5, 5) and 1 in lines and len(labels & {0, 1}) == 1)
    groups = []
    for row in range(size):
        same_track = row > 0 and all(row in slots and row-1 in slots and slots[row] == slots[row-1]
                                     for _, _, slots in systems)
        if same_track or (row == 1 and paired):
            groups[-1].append(row)
        else:
            groups.append([row])
    logical = {row: i for i, group in enumerate(groups) for row in group}
    if owners == logical:
        return owners
    for _, _, slots in systems:
        for group in groups:
            visible = {slots[k] for k in group if k in slots}
            if (len(group) > 1 and not all(k in slots for k in group)
                    or len(visible) > 1 and len(group) != 2):
                return owners
        if len(set(slots.values())) < len({logical[k] for k in slots}):
            return owners
    # Build the logical parts once. Never copy the silent placeholder bands.
    new = etree.Element("part-list")
    tracks = []
    for group in groups:
        k = group[0]
        idx = next(slots[k] for _, _, slots in systems if k in slots)
        definition = deepcopy(parts[idx][0])
        pid = f"P{len(tracks)+1}"
        definition.set("id", pid)
        new.append(definition)
        tracks.append(etree.Element("part", id=pid))
    meter = Fraction(4)
    for start, end, slots in systems:
        for j in range(start, end):
            upper = channels[next(iter(slots.values()))][j]
            if (time := upper.find("attributes/time")) is not None:
                meter = _meter(time)
            for index, group in enumerate(groups):
                k = group[0]
                if k in slots:
                    bar = channels[slots[k]][j]
                    if len(group) == 2 and slots[k] != slots[k+1]:
                        bar = _grand_staff(bar, channels[slots[k+1]][j], units, meter, j == 0)
                    # References belong to a system-local part definition.
                    # Rebind by ordinal for a repeated identical instrument set.
                    dest = new[index].findall("score-instrument")
                    for row in group:
                        src = parts[slots[row]][0].findall("score-instrument")
                        refs = {a.get("id"): b.get("id") for a, b in zip(src, dest, strict=False)}
                        for ref in bar.iter("instrument", "instrument-change", "midi-instrument"):
                            if ref.get("id") in refs:
                                ref.set("id", refs[ref.get("id")])
                else:
                    bar = etree.Element("measure", number=upper.get("number"))
                    n = etree.SubElement(bar, "note")
                    etree.SubElement(n, "rest", measure="yes")
                    etree.SubElement(n, "duration").text = decimal_text((meter or 4) * units)
                tracks[index].append(bar)
    for index, track in enumerate(tracks):
        for detail in track.findall("measure/attributes/staff-details"):
            detail.attrib.pop("print-object", None)
        header = track.find("measure/attributes")
        if header is None:
            header = etree.Element("attributes")
            track[0].insert(0, header)
        if header.find("divisions") is None:
            header.insert(0, etree.Element("divisions"))
            header[0].text = str(units)
        if lines[groups[index][0]] == 1:
            if header.find("clef") is None:
                clef = etree.Element("clef")
                etree.SubElement(clef, "sign").text = "percussion"
                header.insert(next((i for i, el in enumerate(header) if el.tag == "staff-details"),
                                   len(header)), clef)
            if header.find("staff-details/staff-lines") is None:
                etree.SubElement(etree.SubElement(header, "staff-details"), "staff-lines").text = "1"
    root.replace(root.find("part-list"), new)
    for _, old in parts:
        root.remove(old)
    root.extend(tracks)
    return logical
