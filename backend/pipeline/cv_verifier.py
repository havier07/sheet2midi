"""Local pixel evidence for OMR. All positions are in gray_clean pixels."""
import re
from collections import defaultdict
from dataclasses import dataclass
from functools import lru_cache

import cv2
import numpy as np

from ._rhythm import RhythmEvidence, voice_of
from .omr._notation import _glyph
from .pdf_triage import is_watermark

_POSITION = re.compile(r"\s*imgpos:\s*(\d{1,7}),\s*(\d{1,7})\s*")


def image_position(note):
    for child in note:
        if not isinstance(child.tag, str) and (m := _POSITION.fullmatch(child.text or "")):
            return int(m[1]), int(m[2])
    return None


def barlines(ink, space):
    """Full-height separators in a staff/system crop. Group double bars."""
    if not ink.size:
        return []
    cols = np.flatnonzero(ink.mean(axis=0) >= .9)
    return [round(group.mean()) for group in np.split(cols, np.flatnonzero(np.diff(cols) > space)+1)
            if len(group)]


def rebase_strip(raw, top):
    """HOMR reports positions relative to its cropped recovery strip."""
    if not top or b"imgpos:" not in raw:
        return raw
    from lxml import etree

    from .ingestion import parse_musicxml

    root = parse_musicxml(raw)
    for comment in root.xpath("//note/comment()"):
        if m := _POSITION.fullmatch(comment.text or ""):
            comment.text = f" imgpos: {m[1]}, {int(m[2])+top} "
    return etree.tostring(root, encoding="UTF-8", xml_declaration=True)


@dataclass(frozen=True)
class Head:
    x: int
    y: int
    width: int


def _heads(ink, s):
    # Opening separates filled heads from staff lines, stems and ledger lines.
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (round(.5*s), round(.45*s)))
    mask = cv2.morphologyEx(ink, cv2.MORPH_OPEN, kernel)
    cells = defaultdict(list)
    widths = []
    for x, y, w, h, area in cv2.connectedComponentsWithStats(mask)[2][1:].tolist():
        if (.48*s <= w <= 1.7*s and .4*s <= h <= 1.35*s
                and .85 <= w/h <= 1.85 and area > .48*w*h):
            head = Head(x+w//2, y+h//2, w)
            cells[head.x//s, head.y//s].append(head)
            if w >= s:
                widths.append(w)
    return cells, np.median(widths) if widths else 0


def _nearest(cells, x, y, s):
    candidates = (head for i in range(x//s-2, x//s+3) for j in range(y//s-2, y//s+3)
                  for head in cells.get((i, j), ())
                  if abs(head.x-x) <= s and abs(head.y-y) <= 1.45*s)
    return min(candidates, key=lambda h: (h.x-x)**2 + (h.y-y)**2, default=None)


def _blank(ink, x, y, s):
    # An attention coordinate can point to the stem. Require low density even
    # after allowing for a displaced head. Avoid decisions at clipped edges.
    r = 2*s
    if x < r or y < r or y+r >= len(ink) or x+r >= ink.shape[1]:
        return False
    roi = ink[y-r:y+r, x-r:x+r]
    density = cv2.boxFilter(roi, cv2.CV_32F, (s, s), borderType=cv2.BORDER_CONSTANT)
    return density.max() < .18


@lru_cache(maxsize=64)
def _rays(s):
    # Sample both sides of the stem. The flag by itself slopes the other way.
    x = np.linspace(-.39, .67, 24)
    offsets = np.arange(-round(1.95*s), -round(.83*s))[:, None]
    return (np.rint(s*x).astype(int),
            [offsets - np.rint(x*s*np.tan(np.deg2rad(a))).astype(int)
             for a in range(30, 61, 3)])


def _slash(ink, head, s, stem):
    x, y = head.x, head.y
    if x < 2*s or x+2*s >= ink.shape[1] or y < 4*s or y+4*s >= len(ink):
        return 0.
    dx, rays = _rays(s)
    score = 0.
    for side in ((1,) if stem == "up" else (-1,) if stem == "down" else (1, -1)):
        # Rotate a downward stem by 180 degrees to use the same projection.
        cols = x + side * np.arange(round(.18*s), round(.7*s))
        rows = y - side * np.arange(round(.35*s), round(1.9*s))
        support = ink[np.ix_(rows, cols)].mean(0)
        if support.max() < .78:
            continue
        center = round(np.median(cols[support >= .78]))
        for dy in rays:
            hit = ink[y + side*dy, center + side*dx]
            score = max(score, float(np.minimum(hit[:, :8].mean(1), hit[:, 11:].mean(1)).max()))
    return score


def _digit(crop):
    scores = []
    try:
        for n in (3, 5, 6, 7):
            template, _ = _glyph(chr(0xE880+n), 80)
            fitted = cv2.resize(template, crop.shape[::-1], interpolation=cv2.INTER_AREA)
            scores.append((cv2.matchTemplate(crop, fitted, cv2.TM_CCOEFF_NORMED)[0, 0], n))
    except OSError:  # Pillow without WOFF2
        return None
    scores.sort(reverse=True)
    if scores[0][0] >= .65 and scores[0][0] - scores[1][0] > .08:
        return scores[0][1]
    return None


def _brackets(page, ink, s):
    h, w = ink.shape
    digits = []
    for box in page.text_boxes:
        if box.text.strip() in {"3", "5", "6", "7"}:
            l, t, r, b = box.source_bbox
            if (b-t)*h <= 2*s:
                digits.append(((l+r)*w/2, (t+b)*h/2, int(box.text)))
    # Look for a centered digit between two short horizontal rules with
    # inward-facing hooks. Reject continuous staff/ledger lines and beams.
    boxes = cv2.connectedComponentsWithStats(ink)[2][1:]
    x, y, width, height, _ = boxes.T
    arms = boxes[(width >= 1.45*s) & (width <= 18*s) &
                 (height >= .28*s) & (height <= 1.3*s)].tolist()
    lefts, rights = {}, {}
    for x, y, width, height, _ in arms:
        arm = ink[y:y+height, x:x+width]
        row = int(arm.sum(1).argmax())
        if arm[row].mean() < .85 or arm.mean() > .55:
            continue
        hook = arm.sum(0)
        if hook.max() < .7*height:
            continue
        edge = int(hook.argmax())
        if edge < .2*width:
            lefts[x+width, y+row] = x
        elif edge > .8*width:
            rights[x, y+row] = x+width
    for (l, cy), start in lefts.items():
        for (r, ry), end in rights.items():
            if not (.65*s < r-l < 2.6*s and abs(ry-cy) <= .25*s
                    and abs((l-start)-(end-r)) <= s):
                continue
            digit = next((n for x, y, n in digits if l < x < r and abs(y-cy) < s), None)
            if digit is None:
                top = max(0, cy-s)
                roi = ink[top:cy+s, l:r]
                ys, xs = np.nonzero(roi)
                if not len(xs) or np.ptp(ys) < .65*s or np.ptp(xs) < .36*s:
                    continue
                digit = _digit(255-page.gray_clean[top+ys.min():top+ys.max()+1,
                                                    l+xs.min():l+xs.max()+1])
            if digit:
                yield start, end, cy, digit


def restore_slashes(votes):
    # Weak strokes need local support AND agreement from at least two peers.
    strong = sum(v >= .84 for v in votes.values())
    consistent = strong >= 2 and strong >= .7*len(votes)
    for grace, score in votes.items():
        if "slash" not in grace.attrib and (score >= .84 or (consistent and score >= .62)):
            grace.set("slash", "yes")


def verify_page(root, page, *, votes=None) -> RhythmEvidence:
    """Return ephemeral evidence keyed by XML nodes, never private XSD attributes."""
    evidence = RhythmEvidence()
    if not page.staffspace or page.staffspace < 6:
        return evidence
    s = round(page.staffspace)
    h, w = page.gray_clean.shape
    positions = {n: pos for n in root.iter("note") if n.find("pitch") is not None
                 and (pos := image_position(n)) and pos[0] < w and pos[1] < h}
    if not positions:
        return evidence
    ink = (page.gray_clean < 155).astype(np.uint8)
    cells, median = _heads(ink, s)
    labels = [*page.watermark_boxes, *(b.source_bbox for b in page.text_boxes
                                      if is_watermark(b.text))]
    slashes = {}
    voices = defaultdict(list)
    for note, (x, y) in positions.items():
        head = _nearest(cells, x, y, s)
        grace = note.find("grace")
        if grace is not None:
            if head and "slash" not in grace.attrib:
                slashes[grace] = _slash(ink, head, s, note.findtext("stem"))
            continue
        if note.find("chord") is None:
            voices[note.getparent(), voice_of(note)].append((note, x, y))
        if head and head.width < .72*median:
            evidence.small.add(note)
        elif (head is None and note.findtext("type") not in {"half", "whole", "breve"}
              and _blank(ink, x, y, s)):
            evidence.blank.add(note)
            if any(l*w-s <= x <= r*w+s and t*h-s <= y <= b*h+s for l, t, r, b in labels):
                evidence.watermark.add(note)
    if votes is None:
        restore_slashes(slashes)
    else:
        votes.update(slashes)
    for start, end, cy, digit in _brackets(page, ink, s):
        for notes in voices.values():
            group = [n for n, x, y in notes if start-s <= x <= end+s and abs(cy-y) < 9*s]
            if len(group) == digit:
                evidence.tuplet_hints[group[0]] = digit
    return evidence
