"""Fuse S4A page geometry, OCR and optional OMR note/part anchors.

Staff indices are zero-based on this page. Coordinates remain fractions of
the preview. Distances in staff spaces are converted separately on each axis.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from unicodedata import normalize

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
                or regex.search(r"(?:[♩♪𝅘𝅥𝅘𝅥𝅮]|(?i:bpm)|[Mm]\.?[Mm]\.?|^[Jj]?\s*=)\s*=?\s*\d+", text)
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
