"""Expression marks on the same upright raster and exact timeline as OMR."""
import re
from bisect import bisect_right
from collections import defaultdict
from dataclasses import dataclass
from fractions import Fraction
from itertools import pairwise

import cv2
import numpy as np
from lxml import etree

from ._lexicon import PROGRAMS, label
from ._structure import decimal_text
from .cv_verifier import barlines, image_position
from .omr._notation import _glyph
from .text_ocr import ScriptAwareOCR, TextRegion
from .unfolder import _read_part


def _correlation(a, b):
    fitted = cv2.resize(b, a.shape[::-1], interpolation=cv2.INTER_AREA)
    return cv2.matchTemplate(a, fitted, cv2.TM_CCOEFF_NORMED)[0, 0]


def _star(crop):
    """Rotational symmetry plus ink at the tips of multiple radial spokes."""
    ink = cv2.resize(255-crop, (36, 36))
    if min(_correlation(ink, np.rot90(ink, k)) for k in (1, 2)) < .51:
        return False
    radius = np.arange(12, 18)[:, None]
    angle = np.arange(64)*np.pi/32
    ring = ink[np.rint(17.5+radius*np.sin(angle)).astype(int),
               np.rint(17.5+radius*np.cos(angle)).astype(int)].max(0) > 110
    return np.count_nonzero(ring & ~np.roll(ring, 1)) >= 5


def _read(page, box, ocr):
    h, w = page.gray_clean.shape
    l, t, r, b = box
    l, t, r, b = max(0, l), max(0, t), min(w, r), min(h, b)
    if l >= r or t >= b:
        return ""
    region = TextRegion((l/w, t/h, r/w, b/h), "latin" if "latin" in ocr.engines else "cjk")
    token = ocr.recognize(page.gray_clean[t:b, l:r], region)
    return token.text.strip() if token.confidence >= .55 else ""


def _pedals(page, stats, s, ocr, patterns):
    """A release belongs only to the closest preceding mark on its baseline."""
    g = page.gray_clean
    stars, starts = [], []
    for x, y, w, h, area in stats:
        if not (1.1*s <= h <= 3*s and .17 <= area/(w*h) <= .58):
            continue
        if .84 <= w/h <= 1.16 and _star(g[y:y+h, x:x+w]):
            stars.append((x+w//2, y+h))
        elif 1.35 <= w/h <= 3.65 and w >= 2*s:
            # A scan may bridge the period and the star into one component.
            # Only split if the trailing square passes the same radial test.
            if w > 2.2*h:
                for side in range(round(.76*h), h+1, 2):
                    right, base = x+w, y+h
                    if _star(g[base-side:base, right-side:right]):
                        stars.append((right-side//2, base))
                        w -= side
                        break
            if 1.35 <= w/h <= 2.55:
                starts.append((x, y, w, h))
    pending = []
    for x, y, w, h in sorted(starts):
        release = min((u for u, bottom in stars if u > x+w and abs(y+h-bottom) <= .55*s),
                      default=None)
        if release is None:
            continue
        crop = 255-g[y:y+h, x:x+w]
        if not any(_correlation(crop, m) >= .72 for m in patterns):
            pad = round(.2*s)
            text = _read(page, (x-pad, y-pad, x+w+pad, y+h+pad), ocr)
            if not re.fullmatch(r"(?i)[pltf]ed\.?\s*[*✱]?", text):
                continue
            if len(patterns) < 5:
                patterns.append(crop)
        # When OCR sees "Ped.*", a genuine radial release and
        # a positive duration are still required. Never infer a missing stop.
        if pending and pending[-1][1] == release:
            pending.pop()
        pending.append((x+s, release))
    return pending


def _wedge(ink, s):
    """Fit both outside edges. A slur has only one thin trace per column."""
    h, w = ink.shape
    if not (w >= 4*s and .65*s <= h <= 3*s and w >= 4*h):
        return None
    cols = ink[:, np.linspace(1, w-2, 40).astype(int)]
    if not cols.any(0).all() or np.quantile(cols.sum(0), .9) > .46*s:
        return None
    upper, lower = cols.argmax(0), h-1-cols[::-1].argmax(0)
    gap = lower-upper
    if min(gap[0], gap[-1]) > .28*s or max(gap[0], gap[-1]) < .8*h:
        return None
    if abs(upper[0]+lower[0]-upper[-1]-lower[-1]) > .35*s:
        return None
    for edge in (upper, lower):
        if np.max(np.abs(edge-np.linspace(edge[0], edge[-1], len(edge)))) > .14*s:
            return None
    if np.count_nonzero(gap-cols.sum(0) > .22*s) < 16:
        return None
    return "crescendo" if gap[0] < gap[-1] else "diminuendo"


def _dashes(page, stats, s, ocr):
    strokes = sorted((y, x, w) for x, y, w, h, area in stats
                     if .45*s <= w <= 1.8*s and h <= .25*s and area >= .7*w*h)
    while strokes:
        y, x, w = strokes.pop(0)
        row = sorted((u, length) for v, u, length in strokes
                     if abs(v-y) < .18*s and abs(length-w) < .2*s)
        strokes = [a for a in strokes if abs(a[0]-y) >= .18*s]
        group = [(x, w)]
        for u, length in [*row, (page.gray_clean.shape[1]+5*s, 0)]:
            if u-group[-1][0] > 3.5*s or u-group[-1][0] < .9*s:
                if len(group) >= 3 and np.ptp(np.diff([a for a, _ in group])) < .4*s:
                    left = group[0][0]
                    right = sum(group[-1])
                    # The label can repeat in parentheses on the next line.
                    for span in (8.0, 6.4):
                        start = left-round(span*s)
                        text = _read(page, (start, y-round(1.35*s), left-4, y+s+1), ocr)
                        if (text.startswith("(") == text.endswith(")")
                                and re.fullmatch(r"(?i)\(?(?:cresc|dim)\.?\)?", text)):
                            letters = [u for u, v, width, height, _ in stats
                                       if start <= u < left and y-2*s < v < y+s
                                       and s*.35 <= height <= 2*s]
                            yield min(letters, default=start), right, text
                            break
                    else:
                        # Never open a spanner on an unlabelled row.
                        yield left, right, ""
                group = []
            group.append((u, length))


def _arrow(gray, x, top, bottom, s):
    """Look for a tapered arrowhead followed by a narrow oscillating shaft."""
    left = max(0, x-4*s)
    y0 = max(0, top-3*s)
    patch = (gray[y0:bottom+3*s, left:x-round(.55*s)] < 155).astype(np.uint8)
    if x <= s or not patch.size:
        return None
    # Staff rules can cut the triangle into two pieces or connect it to
    # the chord. Ignore their rows and interpolate only the width profile.
    patch[patch.mean(1) > .86] = 0
    for direction, mask in (("up", patch), ("down", patch[::-1])):
        wide = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((1, round(.85*s)), np.uint8))
        for l, y, w, h, _ in cv2.connectedComponentsWithStats(wide)[2][1:].tolist():
            if not (.8*s <= w <= 1.65*s and 1 <= h <= .6*s):
                continue
            cx, base = l+w//2, y+h-1
            if base < s or base+2*s >= len(mask) or base > 4.3*s:
                continue
            radius = round(.69*s)
            if cx < radius or cx+radius > mask.shape[1]:
                continue
            stripe = mask[:, cx-radius:cx+radius+1]
            widths = stripe.sum(axis=1)
            valid_rows = np.flatnonzero(mask.any(1))
            widths = np.interp(np.arange(len(widths)), valid_rows, widths[valid_rows])
            if not (widths[base-round(.72*s)] < .48*s and
                    .3*s <= widths[base-round(.35*s)] <= .86*s and widths[base] >= .86*s):
                continue
            # Both sides should flare steadily, unlike the crossbar of
            # an accidental. Require support along the whole taper.
            taper = widths[base-round(.7*s):base+1]
            if np.max(abs(taper-np.linspace(taper[0], taper[-1], len(taper)))) > .19*s:
                continue
            shaft = stripe[base+round(.2*s):base+round(1.95*s)]
            mass = shaft.sum(1)
            valid = (mass >= .12*s) & (mass <= .72*s)
            if valid.mean() < .69:
                continue
            centers = (shaft[valid] @ np.arange(stripe.shape[1])) / mass[valid]
            if abs(np.median(centers)-radius) > .22*s or np.ptp(centers) < .19*s:
                continue
            # Require excursions to both sides more than once. A straight
            # stem, accidental or diagonal line is not an arpeggio.
            delta = centers - np.median(centers)
            sides = np.sign(delta[abs(delta) > .055*s])
            if np.count_nonzero(np.diff(sides)) >= 2:
                return direction
    return None


def _arpeggios(events, gray, s):
    groups = defaultdict(list)
    for e in events:
        if e.node.find("pitch") is not None and e.duration_q:
            groups[e.staff, e.onset_q].append(e.node)
    for group in groups.values():
        if len(group) < 2 or any(n.xpath("notations/non-arpeggiate|notations/arpeggiate[@direction]")
                                 for n in group):
            continue
        points = [p for n in group if (p := image_position(n))
                  and p[0] < gray.shape[1] and p[1] < len(gray)]
        if not points:
            continue
        xs, ys = zip(*points)
        direction = _arrow(gray, round(np.median(xs)), min(ys), max(ys), s)
        if not direction:
            continue
        for note in group:
            notation = note.find("notations")
            if notation is None:
                notation = etree.Element("notations")
                idx = next((i for i, node in enumerate(note) if node.tag in
                            {"lyric", "play", "listen"}), len(note))
                note.insert(idx, notation)
            mark = notation.find("arpeggiate")
            if mark is None:
                mark = etree.SubElement(notation, "arpeggiate")
            mark.set("direction", direction)


@dataclass
class _System:
    bars: list
    edges: list

    def locate(self, x, stop=False):
        idx = min(len(self.bars)-1, max(0, bisect_right(self.edges, x)-1))
        bar = self.bars[idx]
        attacks = defaultdict(list)
        for e in bar.events:
            if e.duration_q and (p := image_position(e.node)):
                attacks[e.onset_q].append(p[0])
        # HOMR attention can jump back to an earlier stem. Such a point
        # must not move a release past the next attack in reading order.
        anchors = []
        for q, xs in sorted(attacks.items()):
            u = round(np.median(xs))
            if not anchors or u > anchors[-1][0]:
                anchors.append((u, q))
        if stop:
            anchors.append((self.edges[idx+1], bar.duration))
        if not anchors:
            return bar, Fraction(0)
        return bar, min(anchors, key=lambda a: (abs(x-a[0]), a[1]))[1]


def _put(bar, q, tag, kind, staff, text=None, placement="below"):
    direction = etree.Element("direction", placement=placement)
    if text:
        etree.SubElement(etree.SubElement(direction, "direction-type"), "words").text = text
    target = etree.SubElement(etree.SubElement(direction, "direction-type"), tag, type=kind)
    if tag == "pedal":
        target.set("line", "no")
        target.set("sign", "yes")
    first = next(e for e in bar.events if e.node.tag == "note")
    if q:
        etree.SubElement(direction, "offset", sound="yes").text = decimal_text(q * first.divisions)
    etree.SubElement(direction, "staff").text = str(staff)
    first.node.addprevious(direction)


def _span(start, end, tag, kind, staff, text=None, placement="below"):
    a, q = start
    b, t = end
    if (a.index, q) >= (b.index, t):
        return
    _put(a, q, tag, kind, staff, text, placement)
    _put(b, t, tag, "stop", staff, placement=placement)


def _components(g, top, bottom):
    mask = (g[top:bottom] < 155).astype(np.uint8)
    if not mask.size:
        return []
    return [(x, y+top, w, h, a) for x, y, w, h, a in
            cv2.connectedComponentsWithStats(mask)[2][1:].tolist() if y and y+h < bottom-top]


def restore_symbols(root, page, size, job_id=None):
    """Only project marks onto verified systems. Never patch an ambiguous bar."""
    if not page.staffspace or page.staffspace < 6 or not page.staves:
        return
    parts = root.findall("part")
    if len(parts) != 1 or size not in (1, 2) or any(st.lines != 5 for st in page.staves):
        return
    part, = parts
    if not any(image_position(n) for n in part.iter("note")):
        return
    g, s = page.gray_clean, round(page.staffspace)
    bars = list(_read_part(part))
    breaks = [0] + [b.index for b in bars if b.index and
                    b.xml.xpath("print[@new-system='yes' or @new-page='yes']")] + [len(bars)]
    if (len(breaks)-1)*size != len(page.staves):
        return
    definition = root.find("part-list/score-part")
    name = label(definition.findtext("part-name", ""))
    program = definition.findtext("midi-instrument/midi-program")
    piano = (int(program)-1 if program and program.isdecimal() else PROGRAMS.get(name, -1)) in range(8)
    percussion = (definition.findtext("midi-instrument/midi-channel") == "10"
                  or part.find(".//unpitched") is not None)
    pedal = piano and not percussion and size == 2 and not part.xpath(".//pedal|.//sound[@damper-pedal]")
    wedge = part.find(".//wedge") is None
    dashed = part.find(".//dashes") is None
    ocr = ScriptAwareOCR(job_id=job_id)
    patterns, spans = [], []
    if pedal:
        try:
            patterns.append(_glyph("\ue650", 4*s)[0])
        except OSError:
            pass
    rows = [(round(row.source_bbox[1]*len(g)), round(row.source_bbox[3]*len(g)))
            for row in page.staves]
    for i, (start, end) in enumerate(pairwise(breaks)):
        for bar in bars[start:end]:
            _arpeggios(bar.events, g, s)
        first, last = i*size, i*size+size-1
        top, bottom = rows[first][0], rows[last][1]
        edges = barlines(g[top:bottom] < 155, s)
        if len(edges) > end-start+1:
            edges = [x for j, x in enumerate(edges) if not j or x-edges[j-1] > 3*s]
        if len(edges) != end-start+1 or any(not any(e.node.tag == "note" for e in b.events)
                                            for b in bars[start:end]):
            continue
        system = _System(bars[start:end], edges)
        above = max(0, top-6*s, rows[first-1][1] if first else 0)
        below = min(len(g), bottom+11*s, rows[last+1][0] if last+1 < len(rows) else len(g))
        bands = [(above, top, 1, "above"), (bottom, below, size, "below")]
        if size == 2:
            bands.append((rows[first][1], rows[last][0], 1, "below"))
        for a, b, staff, placement in bands:
            stats = _components(g, a, b)
            if pedal and staff == 2:
                pairs = _pedals(page, stats, s, ocr, patterns)
                for k, (x, u) in enumerate(pairs):
                    release = system.locate(u, True)
                    if k+1 < len(pairs):
                        following = system.locate(pairs[k+1][0])
                        release = min(release, following, key=lambda p: (p[0].index, p[1]))
                    _span(system.locate(x), release, "pedal", "start", 2)
            # Adjacent systems share whitespace. A hairpin or dashed row
            # belongs to the nearer staff, a pedal always to the one above.
            if placement == "above" and first:
                middle = (top+rows[first-1][1])/2
                stats = [box for box in stats if box[1]+box[3]/2 >= middle]
            elif staff == size and placement == "below" and last+1 < len(rows):
                middle = (bottom+rows[last+1][0])/2
                stats = [box for box in stats if box[1]+box[3]/2 < middle]
            if wedge:
                for x, y, w, h, _ in stats:
                    if w < 4*s or x < edges[0]-s or x+w > edges[-1]+s:
                        continue
                    kind = _wedge(g[y:y+h, x:x+w] < 155, s)
                    if kind:
                        _span(system.locate(x), system.locate(x+w, True), "wedge", kind,
                              staff, placement=placement)
            if dashed:
                for x, u, text in _dashes(page, stats, s, ocr):
                    spans.append((i, system, x, u, text, staff, placement))
    while spans:
        i, system, x, u, text, staff, placement = spans.pop(0)
        if not text:
            continue
        start = system.locate(x)
        end = system.locate(u, True)
        if spans and u >= system.edges[-1]-2*s:
            j, other, l, r, repeat, voice, side = spans[0]
            continuation = not repeat or (repeat.startswith("(") and
                                          repeat.strip("().").lower() == text.strip("().").lower())
            if (j == i+1 and (voice, side) == (staff, placement)
                    and other.edges[0]-s <= l < other.edges[0]+13*s and continuation):
                spans.pop(0)
                _put(*start, "dashes", "start", staff, text, placement)
                _put(*other.locate(l), "dashes", "continue", staff, repeat, placement)
                _put(*other.locate(r, True), "dashes", "stop", staff, placement=placement)
                continue
        _span(start, end, "dashes", "start", staff, text, placement)
