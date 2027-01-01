"""Read opening notation and left-margin part labels in S4A preview coordinates."""
from difflib import get_close_matches
from unicodedata import normalize

from .._lexicon import DATA, DRUMS, PROGRAMS, label, words
from .._ocr_engines import detect_words
from ..text_classifier import SpatialClassifier, scan_metronomes
from ..text_ocr import OCRToken, ScriptAwareOCR, TextRegion, classify_script


def _plain(text):
    return "".join(c for c in normalize("NFD", text.casefold()) if c.isalnum())


_NAMES = {_plain(name): name for name in PROGRAMS | DRUMS}
_DISPLAY = {"marimba": "Mộc cầm Marimba", "mộc cầm marimba": "Mộc cầm Marimba",
            "tiếng vỗ tay": "Tiếng vỗ tay", "concert bass drum": "Concert Bass Drum"}


def _instrument(text):
    name = label(text)
    if name in PROGRAMS or name in DRUMS:
        return _DISPLAY.get(name, text)
    # Diacritics, short prefixes and the final instrument word are often
    # recognized separately. Only correct long labels near a known name.
    for value in (text, text.split()[-1] if text.split() else ""):
        key = _plain(value)
        if len(key) < 6:
            continue
        candidates = get_close_matches(key, _NAMES, n=1, cutoff=.77)
        if candidates:
            match = _NAMES[candidates[0]]
            return _DISPLAY.get(match, match.title())


def _rows(tokens, dx, dy):
    rows = []
    for token in sorted(tokens, key=lambda t: t.source_bbox[0]):
        l, t, _, b = token.source_bbox
        for row in rows:
            _, y, edge, bottom = row[-1].source_bbox
            if abs((t+b-y-bottom)/2) <= dy and l-edge <= 2*dx:
                row.append(token)
                break
        else:
            rows.append([token])
    for row in rows:
        left, top, right, bottom = zip(*(t.source_bbox for t in row), strict=True)
        yield " ".join(t.text for t in row), (min(left), min(top), max(right), max(bottom))


def _header_lines(page, boxes, ocr, dx, dy):
    """Read lines with context. Recheck lost Vietnamese tones at word scale."""
    h, w = page.gray_clean.shape
    for _, box in _rows([OCRToken("", b) for b in boxes], dx, dy):
        l, t, r, b = box
        if b-t < 1.2*dy or r-l < 3*dx or (abs((l+r)/2-.5) > .13 and (l+r)/2 <= .66):
            continue
        crop = page.gray_clean[round(t*h):round(b*h), max(0, round(l*w)-4):round(r*w)+4]
        latin = ocr.recognize(crop, TextRegion(box, "latin" if "latin" in ocr.engines else "cjk"))
        if latin.confidence < .75:
            continue
        text = latin.text
        if ("vi" in ocr.engines and classify_script(text) == "vi"
                and ocr.engines["vi"] is not ocr.engines.get("latin")):
            vi = ocr.recognize(crop, TextRegion(box, "vi"))
            if vi.confidence >= .8 and _plain(vi.text) != _plain(text):
                text = vi.text
                pieces = text.split()
                areas = sorted(bb for bb in boxes if l <= bb[0] and bb[2] <= r and t <= bb[1] < b)
                if len(areas) == len(pieces):
                    for i, (a, y, z, v) in enumerate(areas):
                        word = page.gray_clean[max(0, round(y*h)-6):round(v*h)+6,
                                               max(0, round(a*w)-3):round(z*w)+3]
                        alt = ocr.recognize(word, TextRegion(areas[i], "vi"))
                        if (alt.confidence > .9 and _plain(alt.text) == _plain(pieces[i])
                                and len(normalize("NFD", alt.text)) > len(normalize("NFD", pieces[i]))):
                            pieces[i] = alt.text
                    text = " ".join(pieces)
        yield OCRToken(text, box)


def headings(page, job_id, staff_count, first_page=True):
    """Run DBNet only on the opening system. Prefer native PDF text when available."""
    h, w = page.gray_clean.shape
    space = page.staffspace or 20
    dx, dy = space/w, space/h
    left, top = page.staves[0].source_bbox[:2]
    end = min(h, round((page.staves[staff_count-1].source_bbox[3] + 2*dy)*h))
    ocr = ScriptAwareOCR(job_id=job_id)
    lines = []
    if page.text_boxes:
        tokens = ocr.read_page(page)
    else:
        tokens, header = [], []
        for l, t, r, b in detect_words(page.gray_clean[:end]):
            t, b = t*end/h, b*end/h
            y = (t+b)/2
            if y < top - 7*dy:
                header.append((l, t, r, b))
                continue
            margin = r <= left + dx and y >= top
            if not margin and not top - 7*dy <= y <= top:
                continue
            crop = page.gray_clean[max(0, int(t*h)-3):int(b*h)+3,
                                   max(0, int(l*w)-3):int(r*w)+3]
            region = TextRegion((l, t, r, b), "latin" if "latin" in ocr.engines else "auto")
            token = ocr.recognize(crop, region)
            if margin and "vi" in ocr.engines and not _instrument(token.text):
                alt = ocr.recognize(crop, TextRegion(region.source_bbox, "vi"))
                if _instrument(alt.text) or alt.confidence > token.confidence:
                    token = alt
            tokens.append(token)
        if first_page:
            lines.extend(_header_lines(page, header, ocr, dx, dy))
    for text, box in _rows(tokens, dx, dy):
        if box[2] <= left + dx and box[1] >= top - dy:
            text = _instrument(text) or text
        lines.append(OCRToken(text, box))
    if not page.text_boxes:
        lines.extend(scan_metronomes(page, staff_count, ocr))
    return SpatialClassifier(page).classify(lines)


def opening_bpm(annotations):
    inferred = None
    for item in annotations:
        if item.role != "tempo" or item.staff_index != 0:
            continue
        for term in words(item.text):
            if term in DATA["tempo_bpm"]:
                inferred = str(DATA["tempo_bpm"][term])
    return inferred
