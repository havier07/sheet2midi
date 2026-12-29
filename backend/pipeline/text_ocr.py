"""Script-aware OCR of word regions in the S4A upright preview frame."""

from __future__ import annotations

import math
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from unicodedata import normalize

import cv2
import numpy as np
import regex

from ._ocr_engines import LANGUAGES, Reading, detect_words, local_engines, tesseract
from .pdf_triage import BBox, OcrCrop
from .preprocess import RestoredPage, Staff

RETRY_BELOW = 0.92
Recognizer = Callable[[np.ndarray], Reading]
_SCRIPTS = {
    "vi": r"[ăâđêôơưĂÂĐÊÔƠƯ\u1ea0-\u1ef9]",
    "ja": r"[\p{Hiragana}\p{Katakana}]",
    "ko": r"\p{Hangul}",
    "cjk": r"\p{Han}",
    "thai": r"\p{Thai}",
    "devanagari": r"\p{Devanagari}",
    "arabic": r"\p{Arabic}",
    "hebrew": r"\p{Hebrew}",
    "cyrillic": r"\p{Cyrillic}",
    "latin": r"\p{Latin}",
}
_MUSIC = str.maketrans(
    {
        0xE520: "p",
        0xE521: "m",
        0xE522: "f",
        0xE529: "pppp",
        0xE52A: "ppp",
        0xE52B: "pp",
        0xE52C: "mp",
        0xE52D: "mf",
        0xE52F: "ff",
        0xE530: "fff",
        0xE531: "ffff",
        0xE534: "fp",
        0xE539: "sfz",
        0xE650: "Ped.",
        0xE655: "✱",
        0x1D18F: "p",
        0x1D190: "m",
        0x1D191: "f",
        0x1D1AE: "Ped.",
        0x1D1AF: "✱",
    }
)


def classify_script(text: str) -> str:
    text = normalize("NFC", text)
    return next(
        (name for name, pattern in _SCRIPTS.items() if regex.search(pattern, text)), "common"
    )


def _mixed(word: str) -> bool:
    return bool(regex.search(r"\p{Latin}", word) and regex.search(r"\p{Cyrillic}", word))


def _validate_box(box: BBox) -> None:
    l, t, r, b = box
    if not (0 <= l < r <= 1 and 0 <= t < b <= 1):
        raise ValueError("Expected normalized preview coordinates")


@dataclass(frozen=True)
class TextRegion:
    source_bbox: BBox
    script: str = "auto"
    music_glyph: bool = False

    def __post_init__(self):
        _validate_box(self.source_bbox)
        if self.script != "auto" and self.script not in LANGUAGES:
            raise ValueError(f"Unknown OCR script: {self.script}")


@dataclass(frozen=True)
class OCRToken:
    text: str
    source_bbox: BBox
    confidence: float = 1.0
    engine: str = "pdf"
    passes: int = 0
    music_glyph: bool = False
    text_warning: bool = False

    def __post_init__(self):
        _validate_box(self.source_bbox)
        if not 0 <= self.confidence <= 1:
            raise ValueError("Expected confidence in [0, 1]")
        text = normalize("NFC", self.text.strip())
        # Never silently substitute a lookalike. Quarantine only the affected word.
        text = regex.sub(r"[\p{L}\p{M}\p{N}]+", lambda m: "�" if _mixed(m[0]) else m[0], text)
        translated = text.translate(_MUSIC)
        if translated != text:
            object.__setattr__(self, "music_glyph", True)
        object.__setattr__(self, "text", translated)
        suspicious = (
            not translated
            or self.confidence < RETRY_BELOW
            or regex.search(r"[�\p{Co}]|^\p{M}", translated)
            or (translated in {"p", "f", "mf"} and not self.music_glyph)
        )
        if suspicious:
            object.__setattr__(self, "text_warning", True)

    @property
    def script(self) -> str:
        return classify_script(self.text)


def _pixels(shape, box: BBox):
    _validate_box(box)
    h, w = shape
    l, t, r, b = box
    return (math.floor(l * w), math.floor(t * h), math.ceil(r * w), math.ceil(b * h))


def padded_crop(
    gray: np.ndarray, box: BBox, high_res: OcrCrop | None = None, original: np.ndarray | None = None
) -> np.ndarray:
    """Read extra ink, without changing the word's reported coordinates."""
    l, t, r, b = _pixels(gray.shape, box)
    top = max(0, t - math.ceil(0.30 * (b - t)))
    bottom = min(len(gray), b + math.ceil(0.25 * (b - t)))
    crop = gray[top:bottom, l:r].copy()
    if high_res is None:
        return crop
    # Preserve the PDFium 400 dpi interior and use the cleaned preview for
    # missing margins. Do not reintroduce staff ink removed at preview scale.
    h, w = high_res.gray.shape
    scale = h / (b - t)
    above, below = round((t - top) * scale), round((bottom - b) * scale)
    result = cv2.resize(crop, (w, above + h + below), interpolation=cv2.INTER_CUBIC)
    result[above : above + h] = high_res.gray
    if original is not None:
        erased = (gray[t:b, l:r] != original[t:b, l:r]).astype(np.uint8)
        mask = cv2.resize(erased, (w, h), interpolation=cv2.INTER_NEAREST)
        result[above : above + h][mask != 0] = 255
    return result


def remove_music(
    gray: np.ndarray,
    staves: Sequence[Staff],
    staffspace: float,
    note_boxes: Iterable[BBox] = (),
    protected: Iterable[BBox] = (),
) -> np.ndarray:
    """Remove supported staff rows and stemmed components, never arbitrary headlines."""
    result = gray.copy()
    s = max(2, round(staffspace))
    for staff in staves:
        l, t, r, b = _pixels(gray.shape, staff.source_bbox)
        start, stop = max(0, t - 3 * s), min(len(gray), b + 3 * s)
        roi = result[start:stop, l:r]
        ink = (roi < 180).astype(np.uint8)
        # Only expected rows running across most of this staff are eligible.
        # Keep intersecting vertical strokes. Short Shirorekha remain intact.
        rows = np.arange(len(roi))
        centers = np.linspace(t, b - 1, staff.lines) if staff.lines > 1 else [(t + b - 1) / 2]
        for center in centers:
            supported = (abs(rows + start - center) <= max(1, 0.22 * s)) & (ink.mean(1) > 0.55)
            if not supported.any():
                continue
            a, z = np.flatnonzero(supported)[[0, -1]]
            crossing = ink[max(0, a - 1)] & ink[min(len(roi) - 1, z + 1)]
            roi[supported[:, None] & (crossing == 0)] = 255

        # A note with a stem is taller than text and has a compact head.
        # Beamed chords and isolated heads can be supplied by OMR below.
        _, labels, stats, _ = cv2.connectedComponentsWithStats((roi < 150).astype(np.uint8))
        x, y, w, h, area = stats.T
        candidates = (
            (h >= 2.4 * s)
            & (h <= 6 * s)
            & (w >= 0.65 * s)
            & (w <= 2 * s)
            & (area > 0.4 * s * s)
            & (y + h + start >= t - s)
            & (y + start <= b + s)
        )
        candidates[0] = False
        for i in np.flatnonzero(candidates):
            part = labels[y[i] : y[i] + h[i], x[i] : x[i] + w[i]] == i
            if part.sum(0).max() > 0.75 * h[i]:
                roi[y[i] : y[i] + h[i], x[i] : x[i] + w[i]][part] = 255

    for box in protected:
        l, t, r, b = _pixels(gray.shape, box)
        result[t:b, l:r] = gray[t:b, l:r]
    for box in note_boxes:
        l, t, r, b = _pixels(gray.shape, box)
        result[t:b, l:r] = 255
    return result


def _marks(text: str):
    decomposed = normalize("NFD", text)
    return regex.sub(r"\p{M}", "", decomposed), len(regex.findall(r"\p{M}", decomposed))


def _detached_mark(gray: np.ndarray) -> bool:
    _, mask = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV | cv2.THRESH_OTSU)
    _, _, stats, _ = cv2.connectedComponentsWithStats(mask)
    if len(stats) < 3:
        return False
    x, y, w, h, area = stats[1:].T
    large = h >= h.max() * 0.55
    for i in np.flatnonzero((h < h.max() * 0.4) & (area >= 2)):
        aligned = (x <= x[i] + w[i] / 2) & (x + w >= x[i] + w[i] / 2)
        if np.any(large & aligned & ((y > y[i]) | (y + h <= y[i]))):
            return True
    return False


def _choose(first: Reading, second: Reading) -> Reading:
    """Guard each word against losing marks to a higher-confidence retry."""
    a, b = _marks(first.text), _marks(second.text)
    if a[0] == b[0] and a[1] != b[1]:
        return first if a[1] > b[1] else second
    return max(
        (first, second), key=lambda v: (bool(v.text.strip()) and not _mixed(v.text), v.confidence)
    )


def _staff_fragment(box: BBox, page: RestoredPage) -> bool:
    """DBNet can return an entire beamed group as one very large word."""
    l, t, r, b = box
    h, w = page.gray_clean.shape
    space = page.staffspace or 20
    if (b - t) * h < 2.5 * space or (r - l) * w < 4 * space:
        return False
    x, y = (l + r) / 2, (t + b) / 2
    return any(
        left <= x <= right and top <= y <= bottom
        for left, top, right, bottom in (s.source_bbox for s in page.staves)
    )


class ScriptAwareOCR:
    """Inject a word recognizer per script or use local ONNX and Tesseract 5."""

    def __init__(
        self,
        engines: Mapping[str, Recognizer] | None = None,
        *,
        classifier: Callable[[np.ndarray], str] | None = None,
        job_id: str | None = None,
    ):
        self.engines = local_engines() if engines is None else engines
        self.classifier = classifier
        self.job_id = job_id

    def _read(self, crop: np.ndarray, script: str) -> Reading:
        engine = self.engines.get(script)
        if engine:
            # An empty retry is evidence to retain the first pass. It does
            # not imply that the local model is unavailable.
            return engine(crop)
        return tesseract(crop, script, self.job_id)

    def _route(self, crop: np.ndarray) -> tuple[str, Reading]:
        # Unknown script: rank local models by agreement of their decoded
        # Unicode script and confidence. Latin and CJK also accept ASCII.
        candidates = []
        marked = _detached_mark(crop)
        for key, engine in self.engines.items():
            if (key == "ja" and engine is self.engines.get("cjk")) or (
                key == "vi" and engine is self.engines.get("latin")
            ):
                continue
            reading = engine(crop)
            if not reading.text.strip():
                continue
            detected = classify_script(reading.text)
            if (
                reading.confidence >= 0.98
                and detected == key
                and not (key == "latin" and marked)
                and not _mixed(reading.text)
            ):
                return key, reading
            if (
                detected == key
                or detected == "common"
                or (key, detected) in {("latin", "vi"), ("cjk", "ja"), ("cjk", "latin")}
            ):
                candidates.append((key, reading))
        if not candidates:
            return "latin", self._read(crop, "latin")
        best = max(candidates, key=lambda pair: pair[1].confidence)
        if best[0] in ("latin", "cjk") and classify_script(best[1].text) == "latin":
            # The Latin model can be overconfident when it drops an entire
            # accented vowel. Require both image and script evidence.
            for key, result in candidates:
                if (
                    key == "vi"
                    and result.confidence >= 0.70
                    and classify_script(result.text) == "vi"
                    and marked
                ):
                    return key, result
        return best

    def recognize(self, crop: np.ndarray, region: TextRegion) -> OCRToken:
        script = region.script
        if script == "auto" and self.classifier:
            script = self.classifier(crop)
        if script == "auto":
            script, reading = self._route(crop)
        else:
            reading = self._read(crop, script)
        passes = 1
        if reading.confidence < RETRY_BELOW:
            enhanced = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(4, 4)).apply(crop)
            reading = _choose(reading, self._read(enhanced, script))
            passes = 2
        return OCRToken(
            reading.text,
            region.source_bbox,
            reading.confidence,
            reading.engine,
            passes,
            region.music_glyph,
        )

    def read_page(
        self,
        page: RestoredPage,
        regions: Sequence[TextRegion] | None = None,
        *,
        note_boxes: Sequence[BBox] = (),
        script: str = "auto",
    ) -> list[OCRToken]:
        """Explicit word regions override automatic PDF/DBNet discovery."""
        tokens = []
        if regions is None:
            tokens = [OCRToken(b.text, b.source_bbox) for b in page.text_boxes]
            if tokens and not page.ocr_crops:
                return tokens
        protected = [r.source_bbox for r in regions or () if r.script == "devanagari"]
        clean = remove_music(
            page.gray_clean, page.staves, page.staffspace or 20, note_boxes, protected
        )
        if regions is None:
            for roi in page.ocr_crops:
                region = TextRegion(roi.source_bbox, script)
                crop = padded_crop(clean, roi.source_bbox, roi, page.gray_clean)
                tokens.append(self.recognize(crop, region))
            regions = (
                []
                if tokens
                else [
                    TextRegion(b, script)
                    for b in detect_words(clean)
                    if not _staff_fragment(b, page)
                ]
            )
        for region in regions:
            crop = padded_crop(clean, region.source_bbox)
            tokens.append(self.recognize(crop, region))
        return tokens
