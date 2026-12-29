"""Local, lazy CPU recognizers. No network or model downloads in a worker."""

from __future__ import annotations

import math
import shutil
from dataclasses import dataclass
from functools import lru_cache, partial
from importlib.resources import files
from pathlib import Path
from uuid import uuid4

import cv2
import numpy as np
from bidi import get_display
from PIL import Image

from backend.core import proc_guard
from backend.core.config import ROOT, Settings

MODELS = ROOT / "models/ocr"
LANGUAGES = {
    "latin": "eng",
    "vi": "vie",
    "cjk": "chi_sim",
    "ja": "jpn",
    "ko": "kor",
    "arabic": "ara",
    "hebrew": "heb",
    "thai": "tha",
    "devanagari": "hin",
    "cyrillic": "rus",
}
PADDLE = {
    "latin": "latin",
    "cjk": "ch",
    "ko": "korean",
    "arabic": "arabic",
    "thai": "th",
    "devanagari": "devanagari",
    "cyrillic": "cyrillic",
}


@dataclass(frozen=True)
class Reading:
    text: str
    confidence: float
    engine: str


@lru_cache(maxsize=9)
def _recognizer(path: Path):
    from rapidocr_onnxruntime.ch_ppocr_rec import TextRecognizer

    return TextRecognizer(
        {
            "model_path": str(path),
            "rec_batch_num": 1,
            "rec_img_shape": [3, 48, 320],
            "intra_op_num_threads": 2,
            "inter_op_num_threads": 1,
        }
    )


def paddle(gray: np.ndarray, path: Path) -> Reading:
    # RapidOCR consumes the CTC dictionary embedded in each RapidAI export.
    result, _ = _recognizer(path)(cv2.cvtColor(gray, cv2.COLOR_GRAY2BGR))
    text, score = result[0]
    if path.name.startswith("arabic_"):
        # The CTC sequence follows image columns (visual order).
        text = get_display(text, base_dir="R")
    return Reading(text, float(score), path.stem)


@lru_cache(maxsize=1)
def _viet_models(directory: Path):
    import onnxruntime as ort

    options = ort.SessionOptions()
    options.intra_op_num_threads = 2
    options.log_severity_level = 3
    encoder, decoder = (
        ort.InferenceSession(
            str(directory / f"{name}_fp16.onnx"), options, providers=["CPUExecutionProvider"]
        )
        for name in ("encoder", "decoder")
    )
    vocab = (directory / "vocab.txt").read_text(encoding="utf-8").splitlines()
    return encoder, decoder, vocab


def vietocr(gray: np.ndarray, directory: Path) -> Reading:
    """Greedy autoregressive decoding for the two-graph VietOCR export."""
    encoder, decoder, vocab = _viet_models(directory)
    # Fit *all* ink, including detached tones, into the encoder's 32 rows.
    # Scaling the padding as well often collapses two stacked marks into one.
    _, mask = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV | cv2.THRESH_OTSU)
    x, y, w, h = cv2.boundingRect(mask)
    if not h:
        return Reading("", 0.0, "vietocr")
    dy, dx = max(1, round(0.02 * h)), max(4, round(0.07 * h))
    gray = cv2.copyMakeBorder(
        gray[y : y + h, x : x + w], dy, dy, dx, dx, cv2.BORDER_CONSTANT, value=255
    )
    width = min(1280, 10 * math.ceil(3.2 * gray.shape[1] / gray.shape[0]))
    pixels = cv2.resize(gray, (width, 32), interpolation=cv2.INTER_CUBIC)
    image = np.repeat(pixels[None, None], 3, axis=1).astype(np.float32) / 255
    (memory,) = encoder.run(None, {"image": image})
    ids = [1]  # <sos>
    scores = []
    for _ in range(128):
        (logits,) = decoder.run(
            None, {"tokens": np.array(ids, dtype=np.int64)[:, None], "memory": memory}
        )
        index = int(logits[0].argmax())
        if index == 2:  # <eos>
            return Reading(
                "".join(vocab[i] for i in ids[1:]),
                float(np.mean(scores)) if scores else 0.0,
                "vietocr",
            )
        if index < 4:
            break
        scores.append(1.0 / np.exp(logits[0] - logits[0, index]).sum())
        ids.append(index)
    return Reading("", 0.0, "vietocr")


def tesseract(gray: np.ndarray, script: str, job_id: str | None) -> Reading:
    exe = Settings().tesseract_cli_path or shutil.which("tesseract")
    if not exe:
        raise RuntimeError(f"No local OCR model or Tesseract for {script}")
    work = proc_guard.to_ascii_work_path()
    try:
        source = work / "word.png"
        Image.fromarray(gray).save(source)
        result = proc_guard.run_guarded(
            [exe, source, "stdout", "-l", LANGUAGES[script], "--psm", "7", "tsv"],
            job_id=job_id or uuid4().hex,
            timeout_sec=15,
            cwd=work,
        )
        if result.returncode:
            raise RuntimeError(result.stderr.decode("utf-8", "replace").strip())
        words = [
            line.split("\t", 11)
            for line in result.stdout.decode().splitlines()
            if line.startswith("5\t")
        ]
        return Reading(
            " ".join(row[11] for row in words),
            min((float(row[10]) / 100 for row in words), default=0.0),
            "tesseract",
        )
    finally:
        shutil.rmtree(work)


def local_engines(directory: Path = MODELS):
    engines = {}
    for script, prefix in PADDLE.items():
        path = directory / f"{prefix}_PP-OCRv5_rec_mobile.onnx"
        if path.is_file():
            engines[script] = partial(paddle, path=path)
    if "cjk" not in engines:
        bundled = files("rapidocr_onnxruntime") / "models/ch_PP-OCRv4_rec_infer.onnx"
        engines["cjk"] = partial(paddle, path=Path(str(bundled)))
    engines["ja"] = engines["cjk"]
    vi = directory / "vietocr"
    if all((vi / f).is_file() for f in ("encoder_fp16.onnx", "decoder_fp16.onnx", "vocab.txt")):
        engines["vi"] = partial(vietocr, directory=vi)
    elif "latin" in engines:
        engines["vi"] = engines["latin"]
    return engines


@lru_cache(maxsize=1)
def _detector():
    from rapidocr_onnxruntime import RapidOCR

    return RapidOCR(intra_op_num_threads=2, inter_op_num_threads=1)


def detect_words(gray: np.ndarray):
    """DBNet line boxes, split only at full-height whitespace between words."""
    h, w = gray.shape
    boxes, _ = _detector()(gray, use_det=True, use_cls=False, use_rec=False)
    for quad in boxes or ():
        left, top = np.floor(np.min(quad, axis=0)).astype(int)
        right, bottom = np.ceil(np.max(quad, axis=0)).astype(int)
        if right <= left or bottom <= top:
            continue
        roi = gray[top:bottom, left:right]
        _, ink = cv2.threshold(roi, 0, 255, cv2.THRESH_BINARY_INV | cv2.THRESH_OTSU)
        cols = np.flatnonzero(ink.any(axis=0))
        if not len(cols):
            continue
        gap = max(3, round(0.23 * len(roi)))
        for group in np.split(cols, np.flatnonzero(np.diff(cols) > gap) + 1):
            x0, x1 = max(left, left + group[0] - 2), min(right, left + group[-1] + 3)
            yield (float(x0 / w), float(top / h), float(x1 / w), float(bottom / h))
