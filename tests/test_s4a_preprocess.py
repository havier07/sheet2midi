"""S4A acceptance tests. The five local inputs in tmp_samples are read-only."""
from io import BytesIO
import json
import math
from pathlib import Path

import cv2
import numpy as np
from PIL import Image
from pillow_heif import register_heif_opener
import pytest
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject as Name, NumberObject

from backend.core.security import SecurityError
from backend.pipeline import preprocess as cv
from backend.pipeline import pdf_triage as pdf

SAMPLES = Path(__file__).resolve().parents[1] / "tmp_samples"
PINK = SAMPLES / "PDFhavePinkHighlight.png"
DARK = SAMPLES / "FurElise_darkmode.png"
PHOTO = SAMPLES / "PDFhavePinkHighLight_chupNghieng_tuManHinhLaptop.jpg"
UNRELATED = SAMPLES / "AnhNgauNhien.jpg"
VECTOR = SAMPLES / "Für_Elise_–_Beethoven_pdfVector.pdf"


def staff_image(spacing=10):
    gray = np.full((320, 480), 255, np.uint8)
    for y in (70, 180):
        for i in range(5):
            gray[y + i * spacing, 30:-30] = 0
    return gray


def test_alpha_from_real_png():
    # The original RGBA file has opaque alpha throughout. Add transparent and
    # partially transparent samples to its margin, leaving all music untouched.
    with Image.open(PINK) as im:
        assert im.mode == "RGBA"
        rgba = np.array(im)
    rgba[0, :3] = [(0, 0, 0, 0), (0, 0, 0, 128), (0, 0, 0, 255)]
    encoded = BytesIO()
    Image.fromarray(rgba).save(encoded, format="PNG")
    rgb = cv.normalize_image(encoded.getvalue())
    assert rgb[0, :3].tolist() == [[255] * 3, [127] * 3, [0] * 3]
    np.testing.assert_array_equal(rgb[1:], rgba[1:, :, :3])
    rgba[:, :, 3] = 0
    with pytest.raises(cv.PreprocessError, match="E203"):
        cv.normalize_image(rgba)
    rgba[1, 1] = (255, 255, 255, 255)
    assert cv.normalize_image(rgba)[1, 1].max() == 0


def test_highlight_preserves_paper_and_ink():
    rgb = cv.normalize_image(PINK)
    gray = cv.remove_highlights(rgb)
    paper = gray[(rgb == [255, 204, 204]).all(axis=2)]
    ink = gray[(rgb == [51, 0, 0]).all(axis=2)]
    assert paper.size > 10000 and np.median(paper) == 255
    assert ink.size > 1000 and np.median(ink) == 0


@pytest.mark.parametrize("paper,ink", [(28, 255), (193, 0)])
def test_overlay_on_nonwhite_paper(paper, ink):
    rgb = np.full((112, 160, 3), paper, dtype=np.uint8)
    rgb[42:62, :] = ink
    roi = rgb[24:88, 32:128]
    roi[:] = np.rint(.6 * roi + .4 * np.array([255, 0, 0]))
    gray = cv.remove_highlights(rgb)
    assert abs(int(gray[40, 80]) - paper) <= 2
    assert abs(int(gray[50, 80]) - ink) <= 2
    roi[:] = [255, 255, 0]
    recovered = cv.remove_highlights(rgb)[24:88, 32:128]
    assert np.max(abs(recovered.astype(int) - paper)) <= 2


def test_dark_mode_real():
    page, = cv.preprocess_image(DARK)
    assert page.inverted and not page.uvdoc_used
    assert np.median(page.gray_clean) >= 250 and np.percentile(page.gray_clean, 1) < 15
    assert [s.lines for s in page.staves] == [5] * 12
    assert 18 <= page.staffspace <= 22


def test_screenshot_preview_no_uvdoc(monkeypatch, tmp_path):
    monkeypatch.setattr(cv, "_session", lambda *_: pytest.fail("model loaded on screenshot"))
    page, = cv.preprocess_image(PINK.read_bytes())
    assert page.source_kind == "screenshot" and not page.uvdoc_used
    assert not page.inverted and not page.perspective_corrected and page.deskew_degrees == 0
    assert [s.lines for s in page.staves].count(5) == 8
    assert [s.lines for s in page.staves].count(1) == 8 and page.requires_audiveris
    assert page.gray_clean.dtype == np.uint8 and page.gray_clean.min() == 0
    assert page.gray_clean.shape == page.binary_wolf.shape
    assert np.unique(page.binary_wolf).tolist() == [0, 255]
    page.save(tmp_path)
    with Image.open(tmp_path / "preview.png") as im:
        preview = np.asarray(im)
        np.testing.assert_array_equal(preview, page.gray_clean)
    data = json.loads((tmp_path / "layout.json").read_text(encoding="utf-8"))
    for staff in data["staves"]:
        left, top, right, bottom = staff["source_bbox"]
        assert 0 <= left < right <= 1 and 0 <= top < bottom <= 1
        h, w = preview.shape
        strip = preview[round(h * top):round(h * bottom), round(w * left):round(w * right)]
        assert strip.mean(axis=1).min() < 100
        if staff["lines"] == 5:
            # Locate all five ink ridges again in the saved pixels.
            profile = strip.mean(axis=1)
            centers = [chunk.argmin() + start for start, chunk in
                       ((i, profile[i:i + 12]) for i in range(0, 81, 20))]
            assert 18 <= np.mean(np.diff(centers)) <= 22


def _inclination(gray):
    h, w = gray.shape
    small = cv2.resize(gray, (1000, round(h * 1000 / w)), interpolation=cv2.INTER_AREA)
    lines = cv2.HoughLinesP(cv2.Canny(small, 30, 80), 1, np.pi / 720, 50,
                            minLineLength=225, maxLineGap=18)
    x, y, u, v = lines.reshape(-1, 4).T
    keep = u - x > 220
    assert keep.sum() >= 10
    return np.percentile(abs(np.degrees(np.arctan2(v[keep] - y[keep], u[keep] - x[keep]))), 85)


def test_camera_perspective_real():
    original = cv2.cvtColor(cv.normalize_image(PHOTO), cv2.COLOR_RGB2GRAY)
    page, = cv.preprocess_image(PHOTO)
    assert page.source_kind == "camera" and page.perspective_corrected
    assert _inclination(original) > 3 and _inclination(page.gray_clean) < .8
    assert 18 <= page.staffspace <= 22 and page.requires_audiveris
    assert [s.lines for s in page.staves].count(5) == 8
    assert page.uvdoc_used == (page.curvature_px > 2.5)
    # Normalized preview regions of the laptop photo. Check that light text
    # survives, without accepting a filled-in highlight or a noisy background.
    ink = page.binary_wolf == 0
    h, w = ink.shape

    def coverage(left, top, right, bottom):
        return ink[round(h * top):round(h * bottom), round(w * left):round(w * right)].mean()

    assert .15 < coverage(.425, 0, .573, .031) < .45         # title
    assert .08 < coverage(.064, .144, .222, .166) < .4      # instrument name
    assert .06 < coverage(.061, .214, .222, .239) < .4
    assert .06 < coverage(.059, .255, .222, .285) < .4
    assert .15 < coverage(.227, .104, .32, .202) < .48     # clefs and key signature
    assert .12 < coverage(.236, .105, .438, .282) < .35    # pink overlay
    assert .12 < coverage(.511, .112, .932, .285) < .26    # bright side
    assert coverage(.42, .526, .91, .543) < .003           # blank paper with moiré


def test_sauvola_is_independent_of_distant_contrast():
    gray = np.full((160, 480), 210, np.uint8)
    gray[55:58, 15:170] = 155
    before = cv.sauvola_threshold(gray, 20)
    assert (before[55:58, 15:170] == 0).all()
    assert (before[:40] == 255).all()
    gray[:, 260:] = 255
    gray[::2, 260:] = 0
    after = cv.sauvola_threshold(gray, 20)
    np.testing.assert_array_equal(before[:, :200], after[:, :200])


def test_curved_variant_runs_real_cpu_model(monkeypatch, tmp_path):
    # Known cylindrical distortion and a lighting gradient on the real sample.
    gray = 255 - cv2.cvtColor(cv.normalize_image(DARK), cv2.COLOR_RGB2GRAY)
    h, w = gray.shape
    y, x = np.indices((h, w), dtype=np.float32)
    warped = cv2.remap(gray, x, y - 16 * (2 * x / w - 1) ** 2,
                       cv2.INTER_CUBIC, borderValue=255)
    photo = (warped * (.7 + .29 * x / w)).astype(np.uint8)
    calls = []
    run = cv._uvdoc

    def observe(image, path):
        calls.append(path)
        return run(image, path)

    monkeypatch.setattr(cv, "_uvdoc", observe)
    page, = cv.preprocess_image(photo)
    assert page.curvature_px > 2.5 and page.uvdoc_used and calls == [cv.UVDOC]
    assert cv._curvature(page.gray_clean)[0] < 2.5
    assert len(page.staves) == 12
    page.save(tmp_path)
    data = json.loads((tmp_path / "layout.json").read_text(encoding="utf-8"))
    assert data["uvdoc_used"] and data["dewarp_method"] in {"profile", "uvdoc"}


def test_reject_blur_and_unrelated_photo():
    blurred = cv2.GaussianBlur(cv.normalize_image(DARK), (21, 21), 4)
    for source, code in [(blurred, "E104"), (UNRELATED, "E105")]:
        with pytest.raises(cv.PreprocessError) as caught:
            cv.preprocess_image(source)
        assert caught.value.code == code


def test_resolution_guard_and_partial_staves():
    with pytest.raises(cv.PreprocessError, match="E202"):
        cv.preprocess_image(staff_image(5))
    gray = staff_image()
    gray[[2, 12, 22, -3, -13], 30:-30] = 0
    page, = cv.preprocess_image(gray)
    assert not page.requires_audiveris and len(page.staves) == 2
    assert page.gray_clean.shape[0] < 600
    assert (page.gray_clean[:10] == 255).all() and (page.gray_clean[-10:] == 255).all()


def test_ui_crop_and_gutter():
    gray = staff_image()
    spread = np.pad(np.hstack([gray, gray]), ((13, 11), (7, 6)))
    spread[-7:] = 85
    first, second = cv.preprocess_image(spread)
    for page in (first, second):
        assert page.gray_clean.shape == (640, 960)
        assert page.staffspace == 20 and len(page.staves) == 2
        assert page.gray_clean[0].min() == 255


def test_manual_web_corners_and_projection():
    gray = staff_image()
    padded = np.pad(gray, ((30, 30), (30, 30)))
    points = [{"x": x / 539, "y": y / 379} for x, y in
              [(30, 30), (509, 30), (509, 349), (30, 349)]]
    page, = cv.preprocess_image(padded, manual_corners=points)
    assert page.perspective_corrected and page.gray_clean.shape == (640, 960)
    with pytest.raises(cv.PreprocessError, match="E201"):
        cv.preprocess_image(gray, manual_corners=[(0, 0)] * 4)
    rotated = cv2.warpAffine(gray, cv2.getRotationMatrix2D((240, 160), 6, 1),
                             (480, 320), borderValue=255)
    page, = cv.preprocess_image(rotated)
    assert abs(page.deskew_degrees + 6) < .25 and len(page.staves) == 2


def test_cmyk_heif_and_exif():
    register_heif_opener()
    source = Image.fromarray(staff_image())
    for mode, fmt in [("CMYK", "JPEG"), ("RGB", "HEIF")]:
        buf = BytesIO()
        source.convert(mode).save(buf, format=fmt, quality=95)
        rgb = cv.normalize_image(buf.getvalue())
        assert rgb.shape == (320, 480, 3) and rgb[70, 60].max() < 25
    source.getexif()[274] = 6
    np.testing.assert_array_equal(cv.normalize_image(source)[:, :, 0], np.rot90(staff_image(), -1))


def test_real_vector_pdf_gray8_and_page_limit():
    with pytest.raises(SecurityError, match="E105"):
        next(pdf.triage_pdf(VECTOR, max_pages=2))
    seen = []
    for page in pdf.triage_pdf(VECTOR):
        seen.append(page.index)
        assert page.kind == "vector" and page.raw_stream is None
        assert page.dpi == 300 and page.image.dtype == np.uint8
        assert page.image.shape == (math.ceil(4208 * 300 / 72), math.ceil(2977 * 300 / 72))
        assert page.image.min() == 0 and page.image.max() == 255
        del page
    assert seen == [0, 1, 2]


def test_vector_layout_dense_staff_lines():
    counts = []
    for page in cv.preprocess_pdf(VECTOR):
        counts.append(sum(s.lines == 5 for s in page.staves))
        assert page.source_kind == "vector" and not page.uvdoc_used
        assert 18 <= page.staffspace <= 22
    assert counts == [12, 14, 10]


def _stream(content):
    stream = DecodedStreamObject()
    stream.set_data(content)
    return stream


def _bytes(writer):
    buf = BytesIO()
    writer.write(buf)
    return buf.getvalue()


def _vector(rotation):
    writer = PdfWriter()
    page = writer.add_blank_page(300, 180)
    cmap = _stream(b"""begincmap
1 begincodespacerange
<00> <FF>
endcodespacerange
5 beginbfchar
<41> <0041>
<42> <FFFD>
<43> <F700>
<44> <E050>
<45> <00650301>
endbfchar
endcmap""")
    font = DictionaryObject({Name("/Type"): Name("/Font"), Name("/Subtype"): Name("/Type1"),
                             Name("/BaseFont"): Name("/Helvetica"),
                             Name("/ToUnicode"): writer._add_object(cmap)})
    page[Name("/Resources")] = DictionaryObject({
        Name("/Font"): DictionaryObject({Name("/F1"): writer._add_object(font)})})
    text = " ".join(f"BT /F1 14 Tf {30 + 40 * i} 120 Td ({c}) Tj ET" for i, c in enumerate("ABCDE"))
    lines = " ".join(f"10 {y} m 290 {y} l S" for y in range(20, 61, 10))
    page[Name("/Contents")] = writer._add_object(_stream((lines + " " + text).encode()))
    page.rotate(rotation)
    return _bytes(writer)


@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
def test_cmap_gate_and_rendered_coordinates(rotation):
    page, = pdf.triage_pdf(_vector(rotation))
    assert [b.text.strip() for b in page.text_boxes] == ["A", "\ue050", "é"]
    assert len(page.ocr_crops) == 2
    for box in (*page.text_boxes, *page.ocr_crops):
        l, t, r, b = box.source_bbox
        h, w = page.image.shape
        assert page.image[round(t * h):round(b * h), round(l * w):round(r * w)].min() < 50
    for crop in page.ocr_crops:
        assert crop.dpi == 400 and crop.gray.min() == 0
        l, t, r, b = crop.source_bbox
        assert abs(crop.gray.shape[1] - (r - l) * w * 4 / 3) < 2
        assert abs(crop.gray.shape[0] - (b - t) * h * 4 / 3) < 2


def test_pdf_preview_metadata_and_font_error(tmp_path, monkeypatch):
    original = pdf.raw.FPDFText_HasUnicodeMapError
    monkeypatch.setattr(pdf.raw, "FPDFText_HasUnicodeMapError",
                        lambda layer, i: 1 if i == 0 else original(layer, i))
    page, = cv.preprocess_pdf(_vector(0))
    assert page.source_kind == "vector" and not page.uvdoc_used
    page.save(tmp_path)
    metadata = json.loads((tmp_path / "layout.json").read_text(encoding="utf-8"))
    assert len(metadata["text_boxes"]) == 2 and len(metadata["ocr_crops"]) == 3
    assert len(list(tmp_path.glob("ocr_*.png"))) == 3


def _scan(width=100, extra=False, overlay=False, rotation=0, offset=0):
    writer = PdfWriter()
    page = writer.add_blank_page(100, 80)
    pixels = np.full((40, 50), 255, np.uint8)
    pixels[:12, :8] = 0
    image = _stream(pixels.tobytes())
    image.update({Name("/Type"): Name("/XObject"), Name("/Subtype"): Name("/Image"),
                  Name("/Width"): NumberObject(50), Name("/Height"): NumberObject(40),
                  Name("/BitsPerComponent"): NumberObject(8), Name("/ColorSpace"): Name("/DeviceGray")})
    images = DictionaryObject({Name("/Scan"): writer._add_object(image)})
    if extra:
        images[Name("/Extra")] = images.raw_get(Name("/Scan"))
    page[Name("/Resources")] = DictionaryObject({Name("/XObject"): images})
    content = f"q {width} 0 0 80 {offset} 0 cm /Scan Do Q".encode()
    if overlay:
        content += b" 0 10 m 20 15 l S"
    page[Name("/Contents")] = writer._add_object(_stream(content))
    page.rotate(rotation)
    return _bytes(writer), pixels


def test_compressed_scan_is_not_reencoded():
    buf = BytesIO()
    Image.fromarray(staff_image()).save(buf, format="PDF")
    data = buf.getvalue()
    scan, = pdf.triage_pdf(data)
    assert scan.raw_stream.startswith(b"\xff\xd8\xff") and scan.raw_stream in data
    restored, = cv.preprocess_pdf(data)
    assert len(restored.staves) == 2 and restored.staffspace == 20


@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
def test_exact_native_stream_and_rotation(rotation):
    data, pixels = _scan(width=90, rotation=rotation)
    page, = pdf.triage_pdf(data)
    assert page.kind == "scan" and page.dpi is None
    assert page.raw_stream == pixels.tobytes()
    np.testing.assert_array_equal(page.image, np.rot90(pixels, -rotation // 90))


@pytest.mark.parametrize("options", [{"width": 89}, {"extra": True}, {"offset": 12}, {"overlay": True}])
def test_unsafe_native_extraction_falls_back_to_render(options):
    page, = pdf.triage_pdf(_scan(**options)[0])
    assert page.kind == ("vector" if options.get("overlay") else "scan")
    assert page.raw_stream is None and page.dpi == 300
