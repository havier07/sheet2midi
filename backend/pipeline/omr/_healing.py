"""Conservative second pass for unvoiced HOMR cursor gaps on a printed system."""
from copy import deepcopy
from fractions import Fraction
from itertools import pairwise

import numpy as np

from .._rhythm import _lanes, audit, voice_of
from .._structure import decimal_text
from ..cv_verifier import _heads, _nearest, image_position
from ..ingestion import parse_musicxml

MAX_MEASURES = 6


def _gap(bar, units, target):
    """Require a single internal skip to explain the *entire* discrepancy."""
    if (not target or bar.get("implicit") == "yes" or bar.get("number") == "0"
            or len(bar.findall("forward")) != 1
            or bar.xpath("direction|harmony|note/grace|note/cue|note/tie|note/unpitched"
                         "|note[@print-object='no']|attributes[preceding-sibling::note]")):
        return None
    lanes = _lanes(bar, units)
    if not lanes or any(sum(lengths) != target for _, _, lengths, *_ in lanes):
        return None  # Printed overrun or a delayed entrance. Preserve both.
    for key, _, _, gaps, end, rewind in lanes:
        if not gaps:
            continue
        gap, = gaps
        if (end <= target or gap.attrib or len(gap) != 1
                or any(n is None or n.tag != "note" or n.find("pitch") is None
                       or voice_of(n) != key or n.find("chord") is not None
                       for n in (gap.getprevious(), gap.getnext()))):
            return None
        return gap, rewind


def _system(page, start, count, size):
    """Crop vertically only. The full clef, key and all barlines stay in view."""
    h, w = page.gray_clean.shape
    rows = page.staves[start:start+size]
    s = round(page.staffspace)
    first = round(rows[0].source_bbox[1]*h)
    last = round(rows[-1].source_bbox[3]*h)
    top = max(0, first-8*s)
    bottom = min(h, last+8*s)
    if start:
        top = max(top, round((page.staves[start-1].source_bbox[3]*h+first)/2))
    if start+size < len(page.staves):
        bottom = min(bottom, round((last+page.staves[start+size].source_bbox[1]*h)/2))
    if not 0 <= top <= first < last <= bottom <= h or (bottom-top)*w > 20_000_000:
        return None
    gray = page.gray_clean[top:bottom]
    ink = (gray < 155).astype(np.uint8)
    # A stem alone is not evidence of a boundary. Demand the exact number
    # of full-height separators and keep double barlines in one cluster.
    cols = np.flatnonzero(ink[first-top:last-top].mean(0) >= .9)
    lines = [round(group.mean()) for group in np.split(cols, np.flatnonzero(np.diff(cols) > s)+1)
             if len(group)]
    if len(lines) != count+1:
        return None
    cells, _ = _heads(ink, s)
    return gray, top, lines, cells


def _match_heads(bar, geometry, index, space):
    _, top, lines, cells = geometry
    left, right = lines[index:index+2]
    heads = {head for group in cells.values() for head in group if left < head.x < right}
    notes = bar.xpath("note[pitch]")
    if not heads or len(heads) != len(notes):
        return False
    for note in notes:
        point = image_position(note)
        if not point or not left < point[0] < right:
            return False
        match = _nearest(cells, point[0], point[1]-top, space)
        if match not in heads:
            return False
        heads.remove(match)
    return not heads


def _signature(bar, units):
    return [(voice_of(n), n.find("chord") is not None, n.find("rest") is not None,
             n.findtext("pitch/step"), n.findtext("pitch/alter", "0"), n.findtext("pitch/octave"),
             Fraction(n.findtext("duration", "0")) / units, n.findtext("type"), len(n.findall("dot")),
             n.findtext("time-modification/actual-notes"), n.findtext("time-modification/normal-notes"))
            for n in bar.iterfind("note")]


def _candidates(raw, count):
    root = parse_musicxml(raw)
    bars = root.findall("part/measure")
    if (len(root.findall("part")) != 1 or len(bars) != count
            or root.xpath("//attributes[preceding-sibling::note]")):
        return []
    units = Fraction(1)
    result = []
    for bar in bars:
        for div in bar.iterfind("attributes/divisions"):
            units = Fraction(div.text)
        if units <= 0:
            return []
        result.append((bar, units))
    return result


def heal_measures(root, page, reread):
    """Re-read each eligible system at most once. Only transplant cursor changes."""
    parts = root.findall("part")
    if (len(parts) != 1 or not page.staffspace or page.staffspace < 6
            or not any((x.text or "").lower().startswith("homr") for x in root.iter("software"))
            or root.find(".//forward") is None or root.find(".//time") is None):
        return
    part = parts[0]
    bars = part.findall("measure")
    if not bars or bars[0].find("attributes/time") is None:
        return  # Never infer the inherited meter from a cropped later page.
    # audit pads short bars and realigns the cursor. Those edits must never
    # reach the score or change the neighboring systems used for matching.
    log = []
    measures = audit(deepcopy(part), log)
    warnings = sorted({x["measure_seq_idx"] for x in log if x.get("rhythm_warning")})[:MAX_MEASURES]
    breaks = sorted({0, len(bars)} | {i for i, b in enumerate(bars)
                     if b.xpath("print[@new-system='yes' or @new-page='yes']")})
    size, extra = divmod(len(page.staves), len(breaks)-1)
    if extra or size not in (1, 2):
        return
    for system, (start, end) in enumerate(pairwise(breaks)):
        geometry = candidates = None
        for i in warnings:
            if not start <= i < end:
                continue
            measure = measures[i]
            if set(measure.meters) != {"*"} or measure.free:
                continue
            units, target = measure.divisions, measure.expected("1")
            change = _gap(bars[i], units, target)
            if not change:
                continue
            if geometry is None:
                geometry = _system(page, system*size, end-start, size)
                if geometry is None:
                    break
            if not _match_heads(bars[i], geometry, i-start, round(page.staffspace)):
                continue
            if candidates is None:
                raw = reread(geometry[0])
                if not raw:
                    return
                try:
                    candidates = _candidates(raw, end-start)
                except (ValueError, ArithmeticError, SyntaxError):
                    return
                if not candidates:
                    break
            other, scale = candidates[i-start]
            try:
                lanes = _lanes(other, scale)
                if (not lanes or any(gaps or length != target for _, _, _, gaps, length, _ in lanes)
                        or _signature(other, scale) != _signature(bars[i], units)):
                    continue
            except (TypeError, ValueError, ArithmeticError):
                # A partially exported candidate cannot invalidate the primary.
                continue
            # Retain original notes, ids, staff positions, annotations and headers.
            gap, rewind = change
            bars[i].remove(gap)
            if rewind is not None:
                rewind.find("duration").text = decimal_text(target*units)
