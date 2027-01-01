"""Fuse S4A page geometry, OCR and optional OMR note/part anchors.

Staff indices are zero-based on this page. Coordinates remain fractions of
the preview. Distances in staff spaces are converted separately on each axis.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from unicodedata import normalize

import cv2
import numpy as np
import regex
from bidi import get_base_level, get_display

from ._lexicon import DRUMS, DYNAMICS, PROGRAMS, TEMPO, label
from .pdf_triage import BBox
from .preprocess import RestoredPage
from .text_ocr import OCRToken, ScriptAwareOCR, TextRegion, _validate_box


@dataclass(frozen=True)
class PartInfo:
    part_id: str
    sustain: bool = False
    percussion: bool = False
    system: int = 0


@dataclass(frozen=True)
class NoteAnchor:
    note_id: str
    staff_index: int
    source_bbox: BBox  # head, excluding the stem

    def __post_init__(self):
        _validate_box(self.source_bbox)


@dataclass(frozen=True)
class Annotation:
    zone: int
    role: str
    text: str
    source_bbox: BBox
    text_warning: bool = False
    staff_index: int | None = None
    part_id: str | None = None
    note_id: str | None = None
    verse: int | None = None
    syllabic: str | None = None
    extend: bool = False
    ruby: str | None = None

    @property
    def direction(self) -> str:
        return "rtl" if get_base_level(self.text) else "ltr"

    @property
    def display_text(self) -> str:
        # UAX #9 for renderers without BiDi. Store logical NFC for XML/HTML.
        return get_display(self.text)


def _x(item):
    l, _, r, _ = item.source_bbox
    return (l + r) / 2


def _y(item):
    _, t, _, b = item.source_bbox
    return (t + b) / 2


def _height(item):
    return item.source_bbox[3] - item.source_bbox[1]


def lyric_units(text: str) -> list[str]:
    """UAX #29 extended graphemes, joining small kana to the preceding mora."""
    text = normalize("NFC", text)
    if not regex.search(r"[\p{Han}\p{Hiragana}\p{Katakana}\p{Hangul}\p{Thai}]", text):
        return [text]
    units = []
    for grapheme in regex.findall(r"\X", text):
        if grapheme.isspace():
            continue
        if units and grapheme[0] in "ゃゅょャュョぁぃぅぇぉァィゥェォ":
            units[-1] += grapheme
        else:
            units.append(grapheme)
    return units


def align_monotone(positions: Sequence[float], notes: Sequence[NoteAnchor]):
    """Minimum total horizontal error, skipping unused notes in O(words * notes)."""
    targets = sorted(notes, key=_x)
    if not positions or not targets:
        return [None] * len(positions)
    # Prefer distinct onsets. If units outnumber notes, allow an elision.
    strict = int(len(positions) <= len(targets))
    previous = [0.0] * len(targets)
    parents = []
    for i, pos in enumerate(positions):
        costs, row = [], []
        best, index = float("inf"), 0
        for j, note in enumerate(targets):
            k = j - strict if i else j
            if k >= 0 and previous[k] < best:
                best, index = previous[k], k
            costs.append(best + abs(pos - _x(note)))
            row.append(index)
        parents.append(row)
        previous = costs
    j = min(range(len(targets)), key=previous.__getitem__)
    result = []
    for row in reversed(parents):
        result.append(targets[j])
        j = row[j]
    return result[::-1]


_CHORD = regex.compile(
    r"(?:N\.?C\.?|[A-H][#b♯♭]?(?:maj|min|dim|aug|sus|add|m|M|Δ|ø|°|\+|-)?"
    r"\d{0,2}(?:[b♭#♯]\d{1,2}|\([#b♯♭]?\d{1,2}\)|sus[24]|add\d{1,2})*"
    r"(?:/[A-H][#b♯♭]?)?)"
)
_REHEARSAL = regex.compile(r"(?:\[[A-Z0-9]{1,4}\]|[A-Z]\d?|[Ⓐ-Ⓩ])")
_PAGE_NUMBER = regex.compile(r"(?i)(?:page\s*)?[-–—]?\s*\d+\s*[-–—]?")
_STRINGS = "①②③④⑤⑥⑦⑧⑨⑩"
_METRONOME = regex.compile(
    r"(?i)(?:(?P<symbol>[♩♪𝅗𝅥𝅘𝅥𝅘𝅥𝅮])\s*(?P<dot>[.·•]?)\s*=?|\bbpm\s*[:=]?|"
    r"\bm\.?m\.?\s*=?|^(?P<approx>[jd]?)\s*=)\s*(?P<value>\d{2,3})\b|"
    r"\b(?P<suffix>\d{2,3})\s*bpm\b"
)


def _beat_glyph(page, box, staff_index, included=False):
    """Inspect a stem-up metronome mark just left of the equals sign."""
    gray = page.gray_clean
    h, w = gray.shape
    space = page.staffspace or 20
    # DBNet sometimes includes the beat in the word box ("J = 120").
    # A split "=" or a PDF text run usually starts *after* the glyph.
    end = round(box[0]*w + (min(2*space, (box[2]-box[0])*w*.4) if included else 0))
    center = round((box[1]+box[3])*h/2)
    top = max(0, round(center-4*space))
    bottom = min(round(page.staves[staff_index].source_bbox[1]*h), round(center+2*space))
    crop = gray[top:bottom, max(0, end-round(5*space)):end]
    if not crop.size:
        return None
    ink = cv2.threshold(crop, 0, 1, cv2.THRESH_BINARY_INV | cv2.THRESH_OTSU)[1]
    _, labels, stats, _ = cv2.connectedComponentsWithStats(ink)
    # The nearest tall component must have a vertical stem, a wide base
    # to its left and a head close to the baseline of the numerals.
    for i in sorted(range(1, len(stats)), key=lambda k: -stats[k, 0]):
        x, y, width, height, _ = stats[i]
        if not (.5*space <= width <= 3*space and 1.6*space <= height <= 5*space
                and abs(top+y+height-center) <= 2*space):
            continue
        mask = (labels[y:y+height, x:x+width] == i).astype(np.uint8)
        vertical = mask.sum(0)
        stems = np.flatnonzero(vertical >= .7*height)
        if not len(stems) or stems[0] < .35*space:
            continue
        base = mask[round(.55*height):, :stems[0]]
        if base.sum(axis=1).max(initial=0) < .35*space:
            continue
        contours, hierarchy = cv2.findContours(mask, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
        hollow = any(parent >= 0 and cv2.boundingRect(c)[1] > .4*height
                     and cv2.contourArea(c) > .025*space**2
                     for c, parent in zip(contours, hierarchy[0, :, 3], strict=True))
        flags = mask[:round(.7*height), stems[-1]+1:]
        flagged = np.count_nonzero(flags.sum(1) > .14*space) >= .3*space
        unit = "half" if hollow else "eighth" if flagged else "quarter"
        dotted = any(
            x+stems[-1] < dx < x+stems[-1]+1.6*space
            and abs(dy+dh/2 - (y+height-.45*space)) < .55*space
            and .1*space <= min(dw, dh) <= max(dw, dh) <= .55*space
            and area >= .45*dw*dh
            for dx, dy, dw, dh, area in stats[1:]
        )
        return unit, dotted
    return None


def metronome_mark(page, annotation):
    """Return printed beat unit, dot and count, preserving the printed BPM."""
    if annotation.role != "tempo" or annotation.staff_index is None:
        return None
    match = _METRONOME.search(annotation.text)
    if not match:
        return None
    bpm = int(match["value"] or match["suffix"])
    if not 20 <= bpm <= 400:
        return None
    if match["symbol"]:
        unit = {"♪": "eighth", "𝅘𝅥𝅮": "eighth", "𝅗𝅥": "half"}.get(match["symbol"], "quarter")
        return unit, bool(match["dot"]), bpm
    if match["approx"] is None:
        return "quarter", False, bpm
    glyph = _beat_glyph(page, annotation.source_bbox, annotation.staff_index, bool(match["approx"]))
    # Preserve literal '= 88' in native text layers with a separately
    # encoded music font. OCR guesses always require an actual note shape.
    if not glyph and (match["approx"] or not page.text_boxes):
        return None
    unit, dot = glyph or ("quarter", False)
    return unit, dot, bpm


def header_metadata(annotations):
    """Read a centered title block and its smaller byline in page order."""
    rows = sorted((a for a in annotations if a.zone == 1 and a.role in {"title", "composer"}
                   and regex.search(r"\p{L}", a.text) and "�" not in a.text),
                  key=lambda a: a.source_bbox[1])
    centered = [a for a in rows if abs(_x(a)-.5) <= .13 and a.role == "title"]
    if not centered:
        return "", ""
    main = max(centered, key=_height)
    title, byline = [main.text], ""
    bottom = main.source_bbox[3]
    for row in rows:
        if row.source_bbox[1] < bottom - .2*_height(main):
            continue
        if row in centered and _height(row) >= .82*_height(main):
            if row.source_bbox[1]-bottom > _height(main):
                break
            title.append(row.text)
            bottom = row.source_bbox[3]
        elif (row in centered or row.role == "composer") and _height(row) >= .4*_height(main):
            byline = regex.sub(r"(?i)^(?:composed by|music by|by|tác giả)\s*[:\-]?\s+", "", row.text)
            break
    return normalize("NFC", " ".join(title)), normalize("NFC", byline)


def scan_metronomes(page, staff_count, ocr):
    """Find paired equal strokes when DBNet splits or drops the '=' on scans."""
    h, w = page.gray_clean.shape
    space = page.staffspace or 20
    script = "latin" if "latin" in ocr.engines else "cjk"
    for staff in page.staves[::staff_count]:
        bottom = round(staff.source_bbox[1]*h)
        top = max(0, round(bottom-5*space))
        if bottom <= top:
            continue
        band = page.gray_clean[top:bottom]
        stats = cv2.connectedComponentsWithStats((band < 150).astype(np.uint8))[2][1:]
        x, y, width, height, area = stats.T
        bars = stats[(width >= .5*space) & (width <= 2*space) & (height <= .25*space)
                     & (width >= 4*height) & (area >= .5*width*height)]
        for l, t, length, thickness, _ in bars:
            mates = bars[(abs(bars[:, 0]-l) <= .12*space)
                         & (abs(bars[:, 2]-length) <= .15*space)
                         & (bars[:, 1]-t >= max(thickness+1, .2*space))
                         & (bars[:, 1]-t <= .75*space)]
            if len(mates) != 1:
                continue
            mid = (t + mates[0, 1] + mates[0, 3])/2
            digits = stats[(x > l+length) & (x < l+length+4*space)
                           & (height >= .65*space) & (height <= 2.4*space)
                           & (abs(y+height/2-mid) < .35*space)]
            if len(digits) not in (2, 3) or digits[:, 0].min()-l-length > space:
                continue
            right = int((digits[:, 0]+digits[:, 2]).max())
            a, b = int(digits[:, 1].min()), int((digits[:, 1]+digits[:, 3]).max())
            box = (float(l/w), (top+a)/h, right/w, (top+b)/h)
            crop = band[max(0,a-5):b+5, max(0,int(l)-4):right+4]
            token = ocr.recognize(crop, TextRegion(box, script))
            if token.confidence >= .9 and regex.fullmatch(r"=?\s*\d{2,3}", token.text):
                yield replace(token, text="=" + token.text.lstrip("= "))


class SpatialClassifier:
    def __init__(
        self,
        page: RestoredPage,
        parts: Mapping[int, PartInfo] | None = None,
        notes: Sequence[NoteAnchor] = (),
        *,
        tuplet_boxes: Sequence[BBox] = (),
    ):
        self.staves = page.staves
        if not self.staves:
            raise ValueError("Expected page staff geometry")
        h, w = page.gray_clean.shape
        self.dx, self.dy = (page.staffspace or 20) / w, (page.staffspace or 20) / h
        self.parts = dict(parts or {})
        self.tuplets = tuplet_boxes
        self.notes = defaultdict(list)
        for note in notes:
            if not 0 <= note.staff_index < len(self.staves):
                raise ValueError("Note anchor outside page staves")
            self.notes[note.staff_index].append(note)

    def _nearest(self, token, indices):
        return min(indices, key=lambda i: abs(_y(token) - _y(self.staves[i])), default=None)

    def _annotation(self, token, zone, role, staff=None, note=None, *, warning=False):
        part = self.parts.get(staff)
        if note is None and staff is not None and zone in (3, 4):
            note = min(self.notes[staff], key=lambda n: abs(_x(n) - _x(token)), default=None)
        return Annotation(
            zone,
            role,
            token.text,
            token.source_bbox,
            token.text_warning or warning,
            staff,
            part.part_id if part else None,
            note.note_id if note else None,
        )

    def _pedal(self, token, above):
        if not above:
            return self._annotation(token, 4, "pedal", warning=True)
        system = self.parts.get(above[-1])
        for i in reversed(above):
            part = self.parts.get(i)
            if system and part and part.system != system.system:
                break
            if (
                part
                and part.sustain
                and not part.percussion
                and self.staves[i].lines > 1
                and _y(token) - self.staves[i].source_bbox[3] <= 10 * self.dy
            ):
                return self._annotation(token, 4, "pedal", i)
        return self._annotation(token, 4, "pedal", warning=True)

    def _number(self, token):
        text, x, y = token.text, _x(token), _y(token)
        if any(l <= x <= r and t <= y <= b for l, t, r, b in self.tuplets):
            return None  # rhythmic group already owned by OMR
        is_string = (len(text) == 1 and text in _STRINGS) or regex.fullmatch(r"\([1-9]\)", text)
        if (is_string or (len(text) == 1 and text in "012345")) and _height(
            token
        ) <= 1.45 * self.dy:
            nearby = (
                n
                for group in self.notes.values()
                for n in group
                if abs(_x(n) - x) <= 0.9 * self.dx and abs(_y(n) - y) <= 1.8 * self.dy
            )
            note = min(
                nearby,
                key=lambda n: abs(_x(n) - x) / self.dx + abs(_y(n) - y) / self.dy,
                default=None,
            )
            if note:
                return self._annotation(
                    token, 5, "string" if is_string else "fingering", note.staff_index, note
                )
        return None

    def _classify(self, token: OCRToken):
        text, x, y = token.text, _x(token), _y(token)
        if not text:
            return None
        name = label(text)
        staff = self._nearest(token, range(len(self.staves)))
        left, top, _, bottom = self.staves[staff].source_bbox
        above = sorted(
            (
                i
                for i, s in enumerate(self.staves)
                if s.source_bbox[0] - self.dx <= x <= s.source_bbox[2] + self.dx
                and s.source_bbox[3] <= y
            ),
            key=lambda i: _y(self.staves[i]),
        )
        if name in {"ped", "pedal"} or (token.music_glyph and text == "✱"):
            return self._pedal(token, above)
        # A detached metronome mark may sit higher than an ordinary word
        # direction. Resolve it before the generic title/composer rule.
        if _METRONOME.search(text):
            target = self._nearest(token, [
                i for i, s in enumerate(self.staves)
                if 0 <= s.source_bbox[1]-y <= 7*self.dy
                and s.source_bbox[0]-2*self.dx <= x <= s.source_bbox[2]+self.dx
            ])
            if target is not None:
                return self._annotation(token, 3, "tempo", target)
        header = y < min(s.source_bbox[1] for s in self.staves) - 4 * self.dy
        if _PAGE_NUMBER.fullmatch(text) and (header or y < 0.055 or y > 0.945):
            return None
        if header:
            return self._annotation(token, 1, "composer" if x > 0.66 else "title")
        between = any(a.source_bbox[3] <= y <= b.source_bbox[1]
                      and a.lines == b.lines == 5 for a, b in zip(self.staves, self.staves[1:]))
        if (
            token.source_bbox[2] <= max(left, self.staves[0].source_bbox[0]) + self.dx
            and (top - 2 * self.dy <= y <= bottom + 2 * self.dy or between)
            and (name in PROGRAMS or name in DRUMS or text.endswith("."))
        ):
            return self._annotation(token, 2, "instrument", staff)
        if (
            text.isdecimal()
            and abs(x - left) <= 2 * self.dx
            and top - 3 * self.dy <= y <= top + self.dy
        ):
            return self._annotation(token, 2, "measure_number", staff)
        if text.isdecimal() or text in _STRINGS or regex.fullmatch(r"\([1-9]\)", text):
            return self._number(token)

        below = self._nearest(
            token,
            [i for i, s in enumerate(self.staves) if 0 <= s.source_bbox[1] - y <= 4 * self.dy],
        )
        if below is not None:
            if (
                name in TEMPO
                or any(term in TEMPO for term in name.split())
            ):
                return self._annotation(token, 3, "tempo", below)
            if _CHORD.fullmatch(text):
                return self._annotation(token, 3, "harmony", below)
            if _REHEARSAL.fullmatch(text):
                return self._annotation(token, 3, "rehearsal", below)

        owner = above[-1] if above else staff
        if name in DYNAMICS and (
            token.music_glyph or (text not in {"p", "f", "mf"} and abs(y - bottom) <= 2.5 * self.dy)
        ):
            return self._annotation(token, 4, "dynamic", staff)
        if token.music_glyph or regex.search(r"[\p{Co}�\U0001D100-\U0001D1FF♩-♬]", text):
            return self._annotation(token, 4, "unresolved", owner, warning=True)
        if top <= y <= bottom and x >= left:
            return self._annotation(token, 4, "unresolved", staff, warning=True)
        return self._annotation(token, 4, "lyric", owner)

    def classify(self, tokens: Sequence[OCRToken]) -> list[Annotation]:
        result = []
        lyrics = defaultdict(list)
        for token in tokens:
            item = self._classify(token)
            if item is None:
                continue
            if item.role == "lyric":
                lyrics[item.staff_index].append(item)
            else:
                result.append(item)
        for staff, items in lyrics.items():
            result.extend(_verses(items, self.notes[staff]))
        return result


def _attach_ruby(items):
    """Attach small kana above overlapping Han before counting lyric lines."""
    ruby = defaultdict(list)
    for word in items:
        if not regex.fullmatch(r"[\p{Hiragana}\p{Katakana}ー]+", word.text):
            continue
        bases = [
            base
            for base in items
            if regex.search(r"\p{Han}", base.text)
            and _height(word) < 0.7 * _height(base)
            and 0 < _y(base) - _y(word) <= 1.35 * _height(base)
            and base.source_bbox[0] <= _x(word) <= base.source_bbox[2]
        ]
        if bases:
            ruby[min(bases, key=lambda b: _y(b) - _y(word))].append(word)
    attached = {r for group in ruby.values() for r in group}
    for item in items:
        if item not in attached:
            yield replace(
                item,
                ruby="".join(r.text for r in sorted(ruby[item], key=_x)) or None,
                text_warning=item.text_warning or any(r.text_warning for r in ruby[item]),
            )


def _syllables(row, verse):
    pending = False
    result = []
    for word in sorted(row, key=_x):
        if regex.fullmatch(r"[_＿]+", word.text) and result:
            result[-1] = replace(result[-1], extend=True)
            continue
        if word.text in {"-", "‐", "‑"} and result:
            result[-1] = replace(
                result[-1], syllabic="middle" if result[-1].syllabic == "end" else "begin"
            )
            pending = True
            continue
        text = word.text.rstrip("_＿")
        continued = pending or text.startswith(("-", "‐", "‑"))
        pending = text.endswith(("-", "‐", "‑"))
        syllabic = (
            ("middle" if continued else "begin") if pending else ("end" if continued else "single")
        )
        units = lyric_units(text.strip("-‐‑"))
        l, t, r, b = word.source_bbox
        for i, unit in enumerate(units):
            box = (l + (r - l) * i / len(units), t, l + (r - l) * (i + 1) / len(units), b)
            result.append(
                replace(
                    word,
                    text=unit,
                    source_bbox=box,
                    verse=verse,
                    syllabic=syllabic,
                    ruby=word.ruby if i == 0 else None,
                    extend=text != word.text and i == len(units) - 1,
                )
            )
    return result


def _verses(items, notes):
    rows = []
    for word in sorted(_attach_ruby(items), key=_y):
        if not rows or _y(word) - _y(rows[-1][0]) > 0.55 * max(_height(word), _height(rows[-1][0])):
            rows.append([])
        rows[-1].append(word)
    for verse, row in enumerate(rows, 1):
        units = _syllables(row, verse)
        matches = align_monotone([_x(u) for u in units], notes)
        for unit, note in zip(units, matches):
            yield replace(unit, note_id=note.note_id if note else None)


def fuse_page(
    page: RestoredPage,
    parts: Mapping[int, PartInfo] | None = None,
    notes: Sequence[NoteAnchor] = (),
    *,
    regions: Sequence[TextRegion] | None = None,
    ocr: ScriptAwareOCR | None = None,
    script: str = "auto",
    tuplet_boxes: Sequence[BBox] = (),
) -> list[Annotation]:
    """Process one upright page without requiring the OMR engines to be installed."""
    classifier = SpatialClassifier(page, parts, notes, tuplet_boxes=tuplet_boxes)
    tokens = (ocr or ScriptAwareOCR()).read_page(
        page, regions, note_boxes=[n.source_bbox for n in notes], script=script
    )
    return classifier.classify(tokens)
