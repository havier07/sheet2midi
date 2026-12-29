"""Expand compact MusicXML measure styles before calculating note identities."""
from copy import deepcopy
from decimal import Decimal, Inexact, localcontext
from fractions import Fraction

from lxml import etree


def decimal_text(value: Fraction) -> str:
    """Exact xs:decimal representation of a finite decimal fraction."""
    with localcontext() as ctx:
        ctx.prec = value.numerator.bit_length() + value.denominator.bit_length()
        ctx.traps[Inexact] = True
        return format(Decimal(value.numerator) / value.denominator, "f")


def insert_music(bar: etree._Element, node: etree._Element) -> None:
    """Leave the closing barline at the right boundary."""
    last = bar[-1] if len(bar) else None
    if last is not None and last.tag == "barline" and last.get("location", "right") == "right":
        last.addprevious(node)
    else:
        bar.append(node)


def _barlines(bar):
    for line in bar.findall("barline"):
        style = line.find("bar-style")
        if style is not None:
            line.insert(0, style)
        repeat = line.find("repeat")
        if repeat is None:
            continue
        line.append(repeat)
        if repeat.get("direction") == "forward" and line.get("location", "right") == "right":
            line.set("location", "left")
            if style is None:
                style = etree.Element("bar-style")
                style.text = "heavy-light"
                line.insert(0, style)
            bar.insert(0, line)


def _silent(bar):
    return all(note.find("rest") is not None for note in bar.iterfind("note"))


def _remove_style(mark):
    style = mark.getparent()
    style.remove(mark)
    if not len(style):
        style.getparent().remove(style)


def _extend(bars, start, count):
    """Insert only missing measures. Keep already expanded MusicXML intact."""
    first = bars[start]
    number = first.get("number", "")
    new = []
    for i in range(count):
        label = str(int(number) + i + 1) if number.isdecimal() else f"{number}.{i + 1}"
        new.append(etree.Element("measure", number=label))
    if not new:
        return
    # Compact exporters sometimes number the following bar consecutively.
    if number.isdecimal() and start + 1 < len(bars):
        following = bars[start + 1].get("number", "")
        shift = (int(number) + count + 1 - int(following)) if following.isdecimal() else 0
        for bar in bars[start + 1:]:
            old = bar.get("number", "")
            if shift <= 0 or not old.isdecimal():
                break
            bar.set("number", str(int(old) + shift))
    if len(first) and first[-1].tag == "barline" and first[-1].get("location", "right") == "right":
        new[-1].append(first[-1])
    bars[start + 1:start + 1] = new


def _expand_rests(bars):
    index = 0
    while index < len(bars):
        bar = bars[index]
        marks = bar.findall("attributes/measure-style/multiple-rest")
        if marks:
            count = max(int(mark.text) for mark in marks)
            if not 1 <= count <= 10000 or len(bars) + count > 100000:
                raise ValueError("Invalid multiple-rest expansion")
            for mark in marks:
                _remove_style(mark)
            if _silent(bar) and len(bar.findall("note")) == 1:
                # Some compact files put the duration of the entire run in
                # one rest. The audit will set it to the current meter.
                bar.find("note/rest").set("measure", "yes")
            covered = 1
            while covered < count and index + covered < len(bars):
                following = bars[index + covered]
                start, number = bar.get("number", ""), following.get("number", "")
                if start.isdecimal() and number.isdecimal() and int(number) >= int(start) + count:
                    break
                if (not _silent(following) or following.find("attributes/measure-style") is not None
                        or following.find("attributes/time") is not None):
                    break
                covered += 1
            _extend(bars, index + covered - 1, count - covered)
        index += 1


def _copy_pattern(source, target, source_div, target_div):
    """Copy the timed content, without duplicating IDs or resetting meter/key."""
    for item in list(target):
        if item.tag in ("note", "forward", "backup"):
            target.remove(item)
    current = source_div
    for item in source:
        if item.tag == "attributes":
            current = Fraction(item.findtext("divisions", str(current)))
            continue
        if item.tag not in ("note", "forward", "backup"):
            continue
        clone = deepcopy(item)
        for child in clone.iter():
            if child.tag != "instrument":  # instrument/@id is an IDREF.
                child.attrib.pop("id", None)
        duration = clone.find("duration")
        if duration is not None and current != target_div:
            units = Fraction(duration.text) * target_div / current
            if units.denominator != 1:
                # Represent non-integral conversions exactly, even for tuplets.
                attr = etree.Element("attributes")
                etree.SubElement(attr, "divisions").text = decimal_text(current)
                insert_music(target, attr)
                insert_music(target, clone)
                attr = etree.Element("attributes")
                etree.SubElement(attr, "divisions").text = decimal_text(target_div)
                insert_music(target, attr)
                continue
            duration.text = str(units)
        insert_music(target, clone)


def expand_measures(part: etree._Element) -> None:
    bars = part.findall("measure")
    for bar in bars:
        _barlines(bar)
    _expand_rests(bars)
    divisions = Fraction(1)
    initial_divisions = []
    span = 0
    for i, bar in enumerate(bars):
        initial_divisions.append(divisions)
        for value in bar.iterfind("attributes/divisions"):
            divisions = Fraction(value.text)
        for mark in bar.findall("attributes/measure-style/measure-repeat"):
            if mark.get("type") == "stop":
                span = 0  # The stop belongs to the first non-repeated measure.
            else:
                span = int(mark.text or "1")
                if span not in (1, 2) or span > i:
                    raise ValueError("Missing source for measure-repeat")
                if span == 2 and (i + 1 == len(bars) or bars[i + 1].find(
                        "attributes/measure-style/measure-repeat[@type='stop']") is not None):
                    _extend(bars, i, 1)
            _remove_style(mark)
        if span and _silent(bar):
            _copy_pattern(bars[i - span], bar, initial_divisions[i - span], divisions)
    if len(bars) != len(part.findall("measure")):
        for i, bar in enumerate(bars):
            if bar.getparent() is None:
                bars[i - 1].addnext(bar)
