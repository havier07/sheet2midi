"""S4B gate. Provision local weights once with scripts/prepare_ocr_models.py."""

import subprocess
from dataclasses import replace
from pathlib import Path
from unicodedata import normalize

import cv2
import numpy as np
import pytest
from PIL import Image, ImageDraw, ImageFont

from backend.pipeline import _ocr_engines, text_ocr
from backend.pipeline.pdf_triage import OcrCrop, TextBox
from backend.pipeline.preprocess import RestoredPage, Staff
from backend.pipeline.text_classifier import (
    NoteAnchor,
    PartInfo,
    SpatialClassifier,
    align_monotone,
    fuse_page,
    lyric_units,
)
from backend.pipeline.text_ocr import (
    OCRToken,
    Reading,
    ScriptAwareOCR,
    TextRegion,
    classify_script,
    padded_crop,
    remove_music,
)

STAVES = (
    Staff(5, (0.15, 0.25, 0.93, 0.33)),
    Staff(1, (0.15, 0.50, 0.93, 0.502)),
    Staff(5, (0.15, 0.72, 0.93, 0.80)),
)
PARTS = {
    0: PartInfo("piano", sustain=True),
    1: PartInfo("drums", percussion=True),
    2: PartInfo("strings", system=1),
}
NOTES = [
    NoteAnchor(f"n{i}", 0, (x - 0.01, 0.28, x + 0.01, 0.30))
    for i, x in enumerate((0.3, 0.45, 0.60, 0.75))
]
BOX = (0.1, 0.30, 0.6, 0.50)


def page(gray=None, **kwargs):
    if gray is None:
        gray = np.full((1000, 1000), 255, np.uint8)
    return RestoredPage(
        gray, gray, STAVES, 20.0, "screen", 200.0, False, False, 0.0, "none", 0.0, **kwargs
    )


def word(text, x, y, w=0.06, h=0.02, **kwargs):
    return OCRToken(text, (x - w / 2, y - h / 2, x + w / 2, y + h / 2), **kwargs)


def render(text, font="arial.ttf"):
    # Presentation forms below give a connected Arabic image even on Windows
    # Pillow builds without libraqm. Only pixels are passed to the recognizer.
    face = ImageFont.truetype(
        str(Path("C:/Windows/Fonts") / font), 60, layout_engine=ImageFont.Layout.BASIC
    )
    l, t, r, b = face.getbbox(text)
    image = Image.new("L", (r - l + 12, b - t + 100), 255)
    ImageDraw.Draw(image).text((6 - l, 50 - t), text, font=face, fill=0)
    return np.asarray(image), (0.0, 50 / image.height, 1.0, (50 + b - t) / image.height)


@pytest.mark.parametrize(
    ("printed", "font", "expected", "engine"),
    [
        ("Nguyễn", "arial.ttf", "Nguyễn", "vietocr"),
        ("Thực", "arial.ttf", "Thực", "vietocr"),
        ("diễm", "arial.ttf", "diễm", "vietocr"),
        ("tự", "arial.ttf", "tự", "vietocr"),
        ("春天", "msyh.ttc", "春天", "ch_PP-OCRv5"),
        ("ﺎﺒﺣﺮﻣ", "arial.ttf", "مرحبا", "arabic_PP-OCRv5"),
    ],
)
def test_local_onnx_from_pixels_without_language_hint(printed, font, expected, engine):
    gray, box = render(printed, font)
    token = ScriptAwareOCR().recognize(padded_crop(gray, box), TextRegion(box))
    assert token.text == expected
    assert token.engine.startswith(engine)
    assert token.source_bbox == box


def test_dbnet_discovers_text_on_page_and_anchors_lyric():
    gray, _ = render("Allegro")
    pixels = np.full((1000, 1000), 255, np.uint8)
    pixels[330 : 330 + len(gray), 210 : 210 + gray.shape[1]] = gray
    result = fuse_page(page(pixels), PARTS, NOTES, script="latin")
    (lyric,) = [a for a in result if a.text == "Allegro"]
    assert lyric.zone == 4 and lyric.verse == 1 and lyric.note_id == "n0"
    assert 0.34 < lyric.source_bbox[1] < 0.41


def test_dbnet_staff_fragment_filter_keeps_small_fingerings(monkeypatch):
    beam = (0.18, 0.25, 0.85, 0.33)
    small = (0.29, 0.25, 0.31, 0.27)
    monkeypatch.setattr(text_ocr, "detect_words", lambda gray: [beam, small])
    ocr = ScriptAwareOCR({"latin": lambda gray: Reading("3", 0.99, "latin")})
    (result,) = fuse_page(page(), PARTS, NOTES, ocr=ocr, script="latin")
    assert (result.zone, result.role, result.note_id) == (5, "fingering", "n0")
    # Supplied text boxes take precedence over inferred geometry.
    (explicit,) = ocr.read_page(page(), [TextRegion(beam, "latin")])
    assert explicit.source_bbox == beam


def test_clean_staff_head_stem_and_keep_devanagari_and_dots():
    gray = np.full((200, 400), 255, np.uint8)
    gray[60:101:10, 20:380] = 0
    gray[44:81, 80:82] = 0
    cv2.ellipse(gray, (75, 80), (6, 4), -20, 0, 360, 0, -1)
    gray[113:120, 202:210] = 0
    gray[128:130, 50:170] = 0  # Shirorekha
    gray[129:142, 55:170:10] = 0
    gray[121:124, 76:79] = 0
    gray[53:68, 180:183] = 0  # character stroke crossing a staff line
    original = gray.copy()
    cleaned = remove_music(
        gray, (Staff(5, (0.05, 0.30, 0.95, 0.505)),), 10, [(0.50, 0.56, 0.53, 0.61)]
    )
    assert cleaned[60:101:10, 40:70].min() == 255
    assert cleaned[44:85, 70:83].min() == 255
    assert cleaned[113:120, 202:210].min() == 255
    assert cleaned[53:68, 181].max() == 0
    np.testing.assert_array_equal(cleaned[121:], original[121:])
    np.testing.assert_array_equal(gray, original)


def test_vertical_padding_and_clipping_do_not_move_source():
    gray = np.full((100, 100), 255, np.uint8)
    gray[24, 11] = gray[54, 11] = 0
    gray[23, 11] = gray[55, 11] = 75
    roi = padded_crop(gray, BOX)
    assert roi.shape == (31, 50)
    assert roi[0, 1] == roi[-1, 1] == 0 and 75 not in roi
    assert padded_crop(gray, (0.0, 0.0, 1.0, 1.0)).shape == gray.shape
    for box in [(-0.1, 0.0, 0.9, 1.0), (0.5, 0.0, 0.4, 1.0), (0.0, 0.0, 1.0, 1.1)]:
        with pytest.raises(ValueError):
            TextRegion(box)


def test_pdf_text_and_broken_cmap_use_separate_paths():
    region = (0.2, 0.35, 0.3, 0.38)
    roi = OcrCrop(np.full((60, 200), 127, np.uint8), region)
    source = page(
        text_boxes=(TextBox("Nguye\u0302\u0303n", (0.2, 0.08, 0.4, 0.1)),), ocr_crops=(roi,)
    )
    seen = []

    def read(gray):
        seen.append(gray)
        return Reading("thực", 0.97, "vi")

    ocr = ScriptAwareOCR({"vi": read}, classifier=lambda gray: "vi")
    title, lyric = ocr.read_page(source)
    assert title.text == "Nguyễn" and title.passes == 0
    assert lyric.text == "thực" and lyric.source_bbox == region and lyric.passes == 1
    assert len(seen) == 1 and seen[0].shape[0] > 60 and seen[0].shape[1] == 200
    assert (seen[0] == 127).sum() == roi.gray.size


@pytest.mark.parametrize(
    ("first", "second", "expected", "script"),
    [
        ("diêm", "die\u0302\u0303m", "diễm", "vi"),
        ("tu\u031b\u0323", "tu", "tự", "vi"),
        ("กิ้", "กิ", "กิ้", "thai"),
        ("か\u3099", "か", "が", "ja"),
        ("未", "来", "来", "cjk"),
    ],
)
def test_per_word_retry_contrast_and_diacritic_gate(first, second, expected, script):
    images = []

    def model(gray):
        images.append(gray.copy())
        return Reading(first, 0.91, "model") if len(images) == 1 else Reading(second, 0.97, "model")

    crop = np.tile(np.arange(140, 180, dtype=np.uint8), (32, 1))
    result = ScriptAwareOCR({script: model}).recognize(crop, TextRegion(BOX, script))
    assert len(images) == result.passes == 2 and not np.array_equal(*images)
    assert result.text == expected and normalize("NFC", result.text) == result.text
    assert result.text_warning == (result.confidence < 0.92)


@pytest.mark.parametrize(
    ("text", "script"),
    [
        ("מתח", "hebrew"),
        ("موسيقى", "arabic"),
        ("हिन्दी", "devanagari"),
        ("한글", "ko"),
        ("Thực", "vi"),
        ("Привет", "cyrillic"),
    ],
)
def test_script_routing_at_exact_threshold(text, script):
    calls = []

    def read(gray):
        calls.append(gray)
        return Reading(text, 0.92, script)

    assert classify_script(text) == script
    ocr = ScriptAwareOCR({script: read}, classifier=lambda gray: script)
    token = ocr.recognize(np.zeros((24, 30), np.uint8), TextRegion(BOX))
    assert len(calls) == token.passes == 1 and not token.text_warning


def test_tesseract_uses_guarded_cli_and_cleans_workdir(monkeypatch, tmp_path):
    cli = tmp_path / "tesseract.exe"
    calls = []

    def run(args, *, cwd, job_id, timeout_sec):
        calls.append(cwd)
        assert job_id == "ocr-job" and cwd.is_dir() and str(cwd).isascii()
        assert args[1].is_file() and args[3:5] == ["-l", "heb"]
        output = "5\t1\t1\t1\t1\t1\t2\t2\t12\t10\t96.5\tשלום\n"
        return subprocess.CompletedProcess(args, 0, output.encode(), b"")

    monkeypatch.setattr(
        _ocr_engines, "Settings", lambda: type("Config", (), {"tesseract_cli_path": cli})
    )
    monkeypatch.setattr(_ocr_engines.proc_guard, "run_guarded", run)
    result = ScriptAwareOCR({}, job_id="ocr-job").recognize(
        np.full((16, 30), 210, np.uint8), TextRegion(BOX, "hebrew")
    )
    assert result.engine == "tesseract" and result.text == "שלום" and result.confidence == 0.965
    assert len(calls) == 1 and not calls[0].exists()


def test_empty_retry_retains_uncertain_first_pass_without_external_process(monkeypatch):
    results = iter([Reading("가", 0.85, "ko"), Reading("", 0.0, "ko")])
    monkeypatch.setattr(
        _ocr_engines.proc_guard,
        "run_guarded",
        lambda *a, **kw: pytest.fail("An empty retry must not launch Tesseract"),
    )
    ocr = ScriptAwareOCR({"ko": lambda gray: next(results)})
    token = ocr.recognize(np.zeros((24, 30), np.uint8), TextRegion(BOX))
    assert token.text == "가" and token.passes == 2 and token.text_warning


def test_homoglyph_quarantine_is_word_local():
    token = word("Latin Строка Pаypal", 0.5, 0.4)  # Cyrillic а in the last word
    assert token.text_warning and token.text == "Latin Строка �"
    assert not word("Hello мир", 0.5, 0.4).text_warning
    assert SpatialClassifier(page()).classify([token])[0].role == "unresolved"


@pytest.mark.parametrize(("plain", "glyph"), [("p", "\ue520"), ("mf", "\ue52d"), ("f", "\ue522")])
def test_dynamic_requires_music_evidence(plain, glyph):
    tokens = [
        word(plain, 0.30, 0.36),
        word(glyph, 0.45, 0.36),
        word(plain, 0.60, 0.36, music_glyph=True),
    ]
    result = SpatialClassifier(page(), PARTS, NOTES).classify(tokens)
    assert [(a.text, a.note_id) for a in result if a.role == "dynamic"] == [
        (plain, "n1"),
        (plain, "n2"),
    ]
    (ordinary,) = [a for a in result if a.role == "lyric"]
    assert ordinary.text == plain and ordinary.text_warning


def test_pdf_music_symbols_and_unresolved_notes_do_not_pollute_lyrics():
    tokens = [word("𝆐𝆑", 0.3, 0.36), word("♫", 0.45, 0.38), word("𝆮", 0.6, 0.39)]
    result = SpatialClassifier(page(), PARTS, NOTES).classify(tokens)
    assert [(a.role, a.text_warning) for a in result] == [
        ("dynamic", False),
        ("unresolved", True),
        ("pedal", False),
    ]
    assert result[-1].part_id == "piano"


def test_five_zones_filter_page_numbers_and_tuplets():
    tokens = [
        word("Trang nhạc", 0.48, 0.07),
        word("Tác giả", 0.8, 0.13),
        word("2", 0.5, 0.98),
        word("Pno.", 0.09, 0.29),
        word("17", 0.15, 0.22),
        word("[A]", 0.25, 0.195),
        word("Allegro", 0.45, 0.21),
        word("C♯m7/G♯", 0.60, 0.22),
        word("ff", 0.45, 0.35),
        word("Ped.", 0.6, 0.47),
        word("lời", 0.3, 0.40),
        word("3", 0.3, 0.26),
        word("②", 0.45, 0.31),
        word("3", 0.6, 0.26),
        word("5", 0.725, 0.21),
    ]
    classifier = SpatialClassifier(page(), PARTS, NOTES, tuplet_boxes=[(0.58, 0.24, 0.62, 0.28)])
    result = classifier.classify(tokens)
    assert {(a.text, a.zone, a.role) for a in result} == {
        ("Trang nhạc", 1, "title"),
        ("Tác giả", 1, "composer"),
        ("Pno.", 2, "instrument"),
        ("17", 2, "measure_number"),
        ("[A]", 3, "rehearsal"),
        ("Allegro", 3, "tempo"),
        ("C♯m7/G♯", 3, "harmony"),
        ("ff", 4, "dynamic"),
        ("Ped.", 4, "pedal"),
        ("lời", 4, "lyric"),
        ("3", 5, "fingering"),
        ("②", 5, "string"),
    }
    assert [a.note_id for a in result if a.zone == 5] == ["n0", "n1"]


def test_pedal_only_sustain_above_even_when_drums_are_closer():
    pedal = word("Ped.", 0.46, 0.48)
    (result,) = SpatialClassifier(page(), PARTS, NOTES).classify([pedal])
    assert (result.part_id, result.staff_index, result.note_id) == ("piano", 0, "n1")
    parts = {
        0: PartInfo("flute"),
        1: PartInfo("drum", sustain=True, percussion=True),
        2: PartInfo("piano", sustain=True),
    }
    for y in [0.48, 0.535, 0.69]:
        (item,) = SpatialClassifier(page(), parts, NOTES).classify([word("Ped.", 0.5, y)])
        assert item.role == "pedal" and item.text_warning
        assert item.part_id is None and item.staff_index is None and item.note_id is None
    other = PARTS.copy()
    other[1] = replace(PARTS[1], system=1)
    (item,) = SpatialClassifier(page(), other, NOTES).classify([word("Ped.", 0.3, 0.515)])
    assert item.part_id is None


def test_multiverse_hyphens_and_melisma():
    tokens = [
        word("nhạc", 0.6, 0.42),
        word("di-", 0.3, 0.37),
        word("a-", 0.45, 0.37),
        word("log__", 0.60, 0.37),
        word("Bản", 0.3, 0.42),
    ]
    lyrics = SpatialClassifier(page(), PARTS, NOTES).classify(tokens)
    assert [(a.verse, a.text, a.syllabic, a.extend, a.note_id) for a in lyrics] == [
        (1, "di", "begin", False, "n0"),
        (1, "a", "middle", False, "n1"),
        (1, "log", "end", True, "n2"),
        (2, "Bản", "single", False, "n0"),
        (2, "nhạc", "single", False, "n2"),
    ]


def test_graphemes_yoon_ruby_and_global_alignment():
    assert lyric_units("きゃく") == ["きゃ", "く"]
    assert lyric_units("กิ้ขา") == ["กิ้", "ข", "า"]
    assert lyric_units("か\u3099っこう") == ["が", "っ", "こ", "う"]
    # Greedy would use n1 first and push the next syllable onto n2.
    assert [n.note_id for n in align_monotone([0.38, 0.45], NOTES)] == ["n0", "n1"]
    tokens = [
        word("春", 0.30, 0.40, h=0.03),
        word("はる", 0.30, 0.375, h=0.012),
        word("天気", 0.525, 0.40, w=0.30, h=0.03),
    ]
    result = SpatialClassifier(page(), PARTS, NOTES).classify(tokens)
    assert [(a.verse, a.text, a.ruby, a.note_id) for a in result] == [
        (1, "春", "はる", "n0"),
        (1, "天", None, "n1"),
        (1, "気", None, "n2"),
    ]


def test_bidi_logical_text_preserves_embedded_numbers_and_latin():
    token = word("سلام ABC 123", 0.45, 0.39)
    (item,) = SpatialClassifier(page(), PARTS, NOTES).classify([token])
    assert item.direction == "rtl" and item.text == token.text
    assert item.display_text == "ABC 123 مالس" and item.note_id == "n1"
