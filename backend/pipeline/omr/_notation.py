"""Verify Audiveris system headers against the actual five staff lines.

Templates are SMuFL glyphs from the installed Verovio distribution. Scores
without a clear match retain the engine's notation.
"""
from dataclasses import dataclass
from functools import lru_cache
from importlib.resources import files

import cv2
import numpy as np
from PIL import ImageFont


@dataclass(frozen=True)
class Header:
    clef: str = ""
    sharps: int = 0
    common_meter: bool = False


@lru_cache(maxsize=64)
def _glyph(symbol, size):
    font = ImageFont.truetype(str(files("verovio") / "data/fonts/Bravura.woff2"), size)
    mask = font.getmask(symbol)
    return np.asarray(mask, np.uint8).reshape(mask.size[::-1]), font.getbbox(symbol, anchor="ls")[1]


def read_header(page, staff):
    if staff.lines != 5 or not page.staffspace:
        return Header()
    gray = page.gray_clean
    h, w = gray.shape
    _, top, _, bottom = staff.source_bbox
    y = round(top * h)
    profile = 255 - gray[y:round(bottom * h)].mean(axis=1)
    if not len(profile):
        return Header()
    rows = np.flatnonzero(profile > profile.max() * .65)
    bands = np.split(rows, np.flatnonzero(np.diff(rows) > 1) + 1)
    if len(bands) != 5:
        return Header()
    centers = np.array([v.mean() + y for v in bands])
    space = (centers[-1] - centers[0]) / 4
    if not .8 * page.staffspace <= space <= 1.2 * page.staffspace:
        return Header()
    columns = np.flatnonzero(gray[np.rint(centers).astype(int)].mean(axis=0) < 135)
    if not len(columns):
        return Header()
    left, start = int(columns[0]), max(0, round(centers[0] - 3 * space))
    ink = 255 - gray[start:round(centers[0] + 7 * space), left:min(w, left + round(17 * space))]
    # Remove long horizontal runs only on this measurement copy.
    lines = cv2.morphologyEx(ink, cv2.MORPH_OPEN, np.ones((1, round(4 * space)), np.uint8))
    ink = cv2.subtract(ink, lines)

    def peak(symbol, row, lo, hi):
        mask, dy = _glyph(symbol, round(4 * space))
        height, width = mask.shape
        cy = centers[0] - start + row * space + dy
        x = max(0, round(lo * space - width / 2))
        roi = ink[max(0, round(cy - .34 * space)):round(cy + .34 * space) + height,
                  x:round(hi * space + width / 2)]
        if roi.shape[0] < height or roi.shape[1] < width:
            return 0., 0.
        _, best, _, (dx, _) = cv2.minMaxLoc(cv2.matchTemplate(roi, mask, cv2.TM_CCOEFF_NORMED))
        return best, (x + dx + width / 2) / space

    try:
        treble = peak("\ue050", 3, 1, 5)
        bass = peak("\ue062", 1, 1, 5)
    except OSError:
        # Some Pillow builds have no WOFF2 support.
        return Header()
    if max(treble[0], bass[0]) < .57 or abs(treble[0] - bass[0]) < .13:
        return Header()
    sign = "G" if treble > bass else "F"
    end = max(treble, bass)[1]
    strengths = []
    # Sharps run left to right in F C G D A E B order. Require the
    # appropriate vertical position and nearly uniform horizontal spacing.
    for row in (0, 1.5, -.5, 1, 2.5, .5, 2):
        lo, hi = (end + .76, end + 1.45) if strengths else (end + 1.65, end + 3.65)
        strength, x = peak("\ue262", row + (sign == "F"), lo, hi)
        if strength < .45:
            break
        strengths.append(strength)
        end = x
    sharps = len(strengths) if strengths and np.mean(strengths) >= .55 else 0
    upper, lower = (peak("\ue084", row, end + 1.1, end + 4.5) for row in (1, 3))
    meter = min(upper[0], lower[0]) > .6 and abs(upper[1] - lower[1]) < .2
    return Header(sign, sharps, meter)

