"""Page-wise PDF ingestion. All coordinates refer to the upright, visible page."""
from __future__ import annotations

import ctypes
import math
import re
import unicodedata
from collections.abc import Iterator
from contextlib import closing
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
from threading import Lock
from typing import Literal

import numpy as np
import pypdfium2 as pdf
from pypdf import PdfReader
from pypdf.errors import PdfReadError
from pypdfium2 import raw

from backend.core.schemas import ErrorCode
from backend.core.security import SecurityError

BBox = tuple[float, float, float, float]  # left, top, right, bottom, in [0, 1]
OMR_DPI = 300
OCR_DPI = 400
_pdfium_lock = Lock()


@dataclass(frozen=True)
class TextBox:
    text: str
    source_bbox: BBox


@dataclass(frozen=True)
class OcrCrop:
    gray: np.ndarray
    source_bbox: BBox
    dpi: int = OCR_DPI


@dataclass(frozen=True)
class PdfPage:
    index: int
    kind: Literal["vector", "scan"]
    rotation: int
    image: np.ndarray  # Gray8 render, or native-resolution L/RGB for an extracted scan
    dpi: float | None
    text_boxes: tuple[TextBox, ...] = ()
    ocr_crops: tuple[OcrCrop, ...] = ()
    raw_stream: bytes | None = None
    has_raster: bool = False


def _render(page, dpi, bbox=(0., 0., 1., 1.)):
    width, height = page.get_size()
    l, t, r, b = bbox
    crop = (l * width, (1 - b) * height, (1 - r) * width, t * height)
    scale = dpi / 72
    pixels = math.ceil(width * (r - l) * scale) * math.ceil(height * (b - t) * scale)
    if pixels > 240_000_000:
        raise SecurityError(ErrorCode.E102_UPLOAD_TOO_LARGE, "PDF raster too large")
    # new_native allocates the buffer in Python. The ndarray retains the buffer
    # even after PDFium releases the bitmap handle, including for large posters.
    with closing(page.render(scale=scale, grayscale=True, draw_annots=False,
                             crop=crop, bitmap_maker=pdf.PdfBitmap.new_native)) as bitmap:
        return bitmap.to_numpy()


def _display_box(page, bounds) -> BBox:
    left, bottom, right, top = page.get_bbox()
    x0, y0, x1, y1 = bounds
    x0, x1 = ((x - left) / (right - left) for x in (x0, x1))
    y0, y1 = ((y - bottom) / (top - bottom) for y in (y0, y1))
    box = {
        0: (x0, 1 - y1, x1, 1 - y0),
        90: (y0, x0, y1, x1),
        180: (1 - x1, y0, 1 - x0, y1),
        270: (1 - y1, 1 - x1, 1 - y0, 1 - x0),
    }[page.get_rotation()]
    return tuple(max(0., min(1., v)) for v in box)


def _valid_text(text: str) -> bool:
    # Optional font-private glyphs above the core SMuFL block cannot be
    # interpreted reliably without that font's optionalGlyphs metadata.
    return bool(text) and not any(
        c == "\ufffd" or unicodedata.category(c) in {"Cs", "Cn"}
        or (unicodedata.category(c) == "Cc" and c not in "\n\r\t")
        or (unicodedata.category(c) == "Co" and not 0xE000 <= ord(c) <= 0xF3FF)
        for c in text
    )


def is_watermark(text: str) -> bool:
    return re.sub(r"\s+", "", text).casefold() in {"音乐", "音樂", "watermark"}


def _text_layer(page, *, for_omr=False):
    valid, crops = [], []
    with closing(page.get_textpage()) as layer:
        # A missing glyph can vanish from extracted strings. Check PDFium's
        # per-character CMap status as well as the complete source text object.
        broken = set()
        for i in range(layer.count_chars()):
            if raw.FPDFText_IsGenerated(layer, i) == 1:
                continue
            if (raw.FPDFText_HasUnicodeMapError(layer, i) != 0
                    or not raw.FPDFText_GetFontInfo(layer, i, None, 0, None)):
                obj = raw.FPDFText_GetTextObject(layer, i)
                broken.add(ctypes.cast(obj, ctypes.c_void_p).value)
        for obj in page.get_objects(filter=[raw.FPDF_PAGEOBJ_TEXT], textpage=layer):
            bounds, parent = obj.get_bounds(), obj.container
            while parent is not None:
                bounds = parent.get_matrix().on_rect(*bounds)
                parent = parent.container
            box = _display_box(page, bounds)
            l, t, r, b = box
            if l >= r or t >= b:
                continue  # outside the visible CropBox
            try:
                text = unicodedata.normalize("NFC", obj.extract())
            except (pdf.PdfiumError, UnicodeError):
                text = ""
            if (ctypes.cast(obj.raw, ctypes.c_void_p).value not in broken
                    and raw.FPDFTextObj_GetFont(obj) and _valid_text(text)):
                # Suppress only the text object in this in-memory render. Even
                # a notehead directly beneath it survives, unlike a white box.
                if for_omr and is_watermark(text) and raw.FPDFPageObj_SetIsActive(obj, False):
                    continue
                valid.append(TextBox(text, box))
            else:
                # Padding in canvas units also prevents rounding away thin marks.
                dx, dy = 1 / page.get_width(), 1 / page.get_height()
                roi = (max(0., l - dx), max(0., t - dy), min(1., r + dx), min(1., b + dy))
                crops.append(OcrCrop(_render(page, OCR_DPI, roi), roi))
    return tuple(valid), tuple(crops)


def _single_xobject(reader, index):
    # PDFium reports inline BI images and Image XObjects with the same type.
    # Check resources and the actual Do operator before accessing the stream.
    page = reader.pages[index]
    objects = page["/Resources"]["/XObject"]
    if len(objects) != 1:
        return False
    name = next(iter(objects))
    image = objects[name]
    if image.get("/Subtype") != "/Image" or any(
            k in image for k in ("/SMask", "/Mask", "/ImageMask")):
        return False
    ops = page.get_contents().operations
    return (sum(op == b"Do" and args[0] == name for args, op in ops) == 1
            and not any(op in (b"INLINE IMAGE", b"W", b"W*") for _, op in ops))


def _native_scan(page, obj, *, keep_stream=True):
    left, bottom, right, top = page.get_bbox()
    x0, y0, x1, y1 = obj.get_bounds()
    coverage = (max(0, min(x1, right) - max(x0, left))
                * max(0, min(y1, top) - max(y0, bottom)))
    if coverage < .9 * (right - left) * (top - bottom):
        return None
    matrix = obj.get_matrix()
    # A shear or arbitrary rotation requires the page renderer. Quarter turns
    # and reflections use exact pixel permutations, without interpolation.
    if abs(matrix.b) < .001 and abs(matrix.c) < .001:
        transpose, sx, sy = False, matrix.a, matrix.d
    elif abs(matrix.a) < .001 and abs(matrix.d) < .001:
        transpose, sx, sy = True, -matrix.c, -matrix.b
    else:
        return None
    if math.prod(obj.get_px_size()) > 50_000_000:
        raise SecurityError(ErrorCode.E102_UPLOAD_TOO_LARGE, "PDF image too large")
    stream = bytes(obj.get_data(decode_simple=False)) if keep_stream else None
    # Foreign bitmaps own their memory. Keep the owner alive through the copy
    # and allow PDFium to release it with the helper, never a dangling view.
    bitmap = obj.get_bitmap()
    im = bitmap.to_pil()
    if im.mode not in ("L", "RGB"):
        im = im.convert("RGB")
    pixels = np.array(im, copy=True)
    if transpose:
        pixels = pixels.swapaxes(0, 1)
    if sx < 0:
        pixels = np.fliplr(pixels)
    if sy < 0:
        pixels = np.flipud(pixels)
    h, w = pixels.shape[:2]
    col = w / (x1 - x0)
    row = h / (y1 - y0)
    pixels = pixels[max(0, round((y1 - top) * row)):round((y1 - bottom) * row),
                    max(0, round((left - x0) * col)):round((right - x0) * col)]
    return np.ascontiguousarray(np.rot90(pixels, -page.get_rotation() // 90)), stream


def triage_pdf(source: bytes | str | Path, *, max_pages: int = 30,
               for_omr: bool = False) -> Iterator[PdfPage]:
    """Serialize PDFium calls, releasing the lock before CV or OMR consumes a page."""
    data = source if isinstance(source, bytes) else Path(source).read_bytes()
    pages = _pages(data, max_pages, for_omr)
    try:
        while True:
            with _pdfium_lock:
                page = next(pages, None)
            if page is None:
                break
            yield page
            del page
    finally:
        with _pdfium_lock:
            pages.close()


def _pages(data, max_pages, for_omr):
    reader = None
    with closing(pdf.PdfDocument(data)) as document:
        if len(document) > max_pages:
            raise SecurityError(ErrorCode.E105_TOO_MANY_PAGES, "Too many PDF pages")
        for index in range(len(document)):
            with closing(document[index]) as page:
                objects = list(page.get_objects(max_depth=1))
                rotation = page.get_rotation()
                scan = bool(objects) and all(isinstance(o, pdf.PdfImage) for o in objects)
                native = None
                if scan and len(objects) == 1:
                    try:
                        if reader is None:
                            reader = PdfReader(BytesIO(data))
                        if _single_xobject(reader, index):
                            native = _native_scan(page, objects[0], keep_stream=not for_omr)
                    except (PdfReadError, pdf.PdfiumError, KeyError, IndexError, TypeError):
                        pass  # unverified resources must take the rendering path
                if native is not None:
                    yield PdfPage(index, "scan", rotation, native[0], None,
                                  raw_stream=native[1], has_raster=True)
                else:
                    boxes, crops = ((), ()) if scan else _text_layer(page, for_omr=for_omr)
                    has_raster = any(isinstance(o, pdf.PdfImage) for o in objects)
                    if not has_raster and any(o.type == raw.FPDF_PAGEOBJ_FORM for o in objects):
                        has_raster = next(page.get_objects(filter=[raw.FPDF_PAGEOBJ_IMAGE]), None) is not None
                    dpi = OMR_DPI
                    if for_omr and not scan:
                        # Render posters directly at working scale. Keep the
                        # existing density for mixed pages and standard paper.
                        side = max(page.get_size())
                        if side * dpi / 72 > 4000:
                            dpi = 72 * (4000 if has_raster else 3200) / side
                    yield PdfPage(index, "scan" if scan else "vector", rotation,
                                  _render(page, dpi), dpi, boxes, crops, has_raster=has_raster)
