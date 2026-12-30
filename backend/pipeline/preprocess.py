"""S4A. Restore one image (or a two-page spread) in the local OMR worker.

All numpy color arrays use RGB order. Each output has its own upright preview,
which is the coordinate frame shared by recognition, OCR and the editor.
"""
from __future__ import annotations

import json
from collections.abc import Iterator
from dataclasses import asdict, dataclass
from functools import lru_cache
from io import BytesIO
from pathlib import Path
from typing import Literal

import cv2
import numpy as np
from PIL import Image, ImageCms, ImageOps, ImageStat, UnidentifiedImageError

from backend.core.config import ROOT
from backend.pipeline.pdf_triage import BBox, OcrCrop, TextBox, triage_pdf

UVDOC = ROOT / "models" / "UVDoc.onnx"
MAX_PIXELS = 50_000_000


class PreprocessError(ValueError):
    """S4A diagnostics. E104 and E105 here describe image quality only."""

    def __init__(self, code: str, message: str):
        self.code = code
        super().__init__(f"{code} {message}")


@dataclass(frozen=True)
class Staff:
    lines: int
    source_bbox: BBox


@dataclass(frozen=True)
class RestoredPage:
    gray_clean: np.ndarray
    binary_wolf: np.ndarray
    staves: tuple[Staff, ...]
    staffspace: float | None
    source_kind: str
    laplacian_variance: float
    inverted: bool
    perspective_corrected: bool
    curvature_px: float
    dewarp_method: Literal["none", "uvdoc", "profile"]
    deskew_degrees: float
    text_boxes: tuple[TextBox, ...] = ()
    ocr_crops: tuple[OcrCrop, ...] = ()
    effective_dpi: float | None = None

    @property
    def uvdoc_used(self) -> bool:
        """Whether inference ran. dewarp_method identifies the retained image."""
        return self.dewarp_method != "none"

    @property
    def requires_audiveris(self) -> bool:
        return len(self.staves) > 2 or any(s.lines == 1 for s in self.staves)

    def save(self, directory: Path | str) -> None:
        root = Path(directory)
        root.mkdir(parents=True, exist_ok=True)
        Image.fromarray(self.gray_clean).save(root / "preview.png")
        Image.fromarray(self.binary_wolf).save(root / "binary_wolf.png")
        metadata = {"staffspace": self.staffspace, "staves": [asdict(s) for s in self.staves],
                    "binarization": "sauvola",
                    "source_kind": self.source_kind, "inverted": self.inverted,
                    "perspective_corrected": self.perspective_corrected,
                    "curvature_px": self.curvature_px, "uvdoc_used": self.uvdoc_used,
                    "dewarp_method": self.dewarp_method, "deskew_degrees": self.deskew_degrees,
                    "requires_audiveris": self.requires_audiveris,
                    "text_boxes": [asdict(b) for b in self.text_boxes], "ocr_crops": []}
        for i, roi in enumerate(self.ocr_crops):
            name = f"ocr_{i:04}.png"
            Image.fromarray(roi.gray).save(root / name, dpi=(roi.dpi, roi.dpi))
            metadata["ocr_crops"].append({"image": name, "source_bbox": roi.source_bbox})
        (root / "layout.json").write_text(json.dumps(metadata, ensure_ascii=False, indent=2),
                                         encoding="utf-8")


def _check_size(w, h):
    if min(w, h) < 1 or w * h > MAX_PIXELS or max(w, h) >= 32767:
        raise PreprocessError("E201", "Kích thước ảnh không hợp lệ.")


def normalize_image(source) -> np.ndarray:
    """Apply EXIF once. Web corners are in this displayed orientation."""
    try:
        if isinstance(source, np.ndarray):
            source = Image.fromarray(source)
        if not isinstance(source, Image.Image):
            from pillow_heif import register_heif_opener
            register_heif_opener()
            with Image.open(BytesIO(source) if isinstance(source, bytes) else source) as im:
                return normalize_image(im)
        _check_size(*source.size)
        im = ImageOps.exif_transpose(source)
        if im.mode == "CMYK" and im.info.get("icc_profile"):
            profile = ImageCms.ImageCmsProfile(BytesIO(im.info["icc_profile"]))
            im = ImageCms.profileToProfile(im, profile, ImageCms.createProfile("sRGB"),
                                          outputMode="RGB")
        if im.has_transparency_data:
            rgba = im.convert("RGBA")
            alpha = rgba.getchannel("A")
            if not alpha.getbbox():
                raise PreprocessError("E203", "Ảnh trong suốt hoàn toàn.")
            rgb = rgba.convert("RGB")
            # White ink on transparency would disappear against white paper.
            if alpha.getextrema()[0] == 0 and ImageStat.Stat(rgb.convert("L"), alpha).extrema[0][0] > 127:
                rgb = ImageOps.invert(rgb)
            im = Image.composite(rgb, Image.new("RGB", im.size, "white"), alpha)
        return np.asarray(im.convert("RGB"))
    except (OSError, UnidentifiedImageError, Image.DecompressionBombError,
            ImageCms.PyCMSError, TypeError) as exc:
        raise PreprocessError("E201", "Không giải mã được ảnh.") from exc


def _gray(rgb):
    return cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)


def _classify(rgb):
    gray = _gray(rgb)
    if int(gray.max()) - int(gray.min()) < 4:
        raise PreprocessError("E203", "Ảnh không có nội dung.")
    sharpness = float(cv2.Laplacian(gray, cv2.CV_32F).var())
    if sharpness < 12:
        raise PreprocessError("E104", "Ảnh quá mờ.")
    edge_rate = cv2.countNonZero(cv2.Canny(gray, 60, 150)) / gray.size
    saturation = cv2.mean(cv2.cvtColor(rgb, cv2.COLOR_RGB2HSV))[1]
    flat = np.bincount(gray.ravel(), minlength=256).max() / gray.size
    screenshot = flat > .45 or (flat > .16 and saturation < 45 and edge_rate > .025)
    return ("screenshot" if screenshot else "camera"), sharpness


def _runs(mask):
    """Half-open runs of true values in a 1-D profile."""
    indices = np.flatnonzero(np.diff(np.r_[False, mask, False]))
    return list(zip(indices[::2].tolist(), indices[1::2].tolist()))


def _trim_chrome(rgb):
    gray = _gray(rgb)
    h, w = gray.shape
    bg = np.median(gray[h // 4:3 * h // 4, w // 4:3 * w // 4])

    def margins(values):
        # A UI strip differs from paper along most of its length. Never
        # classify a thin staff line, surrounded by margins, as an outer bar.
        stripe = (np.abs(values.astype(np.int16) - bg) > 22).mean(axis=1) > .65
        start, end = 0, len(stripe)
        for a, b in _runs(stripe):
            if a <= 2 and b < end * .2:
                start = b
            if b >= end - 2 and a > end * .8:
                end = a
        return start, end

    y0, y1 = margins(gray)
    x0, x1 = margins(gray[y0:y1].T)
    return rgb[y0:y1, x0:x1]


def _split_spread(rgb):
    gray = _gray(rgb)
    h, w = gray.shape
    if w > 1.05 * h:
        # Both halves must have horizontal content and the binding must be
        # uninterrupted down the page (uniform blank paper or a dark seam).
        detail = cv2.absdiff(gray, cv2.blur(gray, (1, 13))) > 22
        empty = detail.mean(axis=0) < .008
        for a, b in _runs(empty):
            if (a < w * .54 and b > w * .46 and .008 * w <= b - a < .18 * w
                    and min(detail[:, :a].mean(), detail[:, b:].mean()) > .02):
                mid = (a + b) // 2
                return [_trim_chrome(rgb[:, :mid]), _trim_chrome(rgb[:, mid:])]
    return [rgb]


def remove_highlights(rgb: np.ndarray) -> np.ndarray:
    """Separate bright paper tints from ink, including anti-aliased edges."""
    gray = _gray(rgb)
    hue, saturation, hi = cv2.split(cv2.cvtColor(rgb, cv2.COLOR_RGB2HSV))
    lo = rgb.min(axis=2)
    chroma = hi - lo
    # A translucent fill over white paper has high V. Its chroma stays
    # constant over black ink but its saturation can reach 255 there.
    tint = (hue <= 40) | (hue >= 145)
    bright = tint & (hi >= 205) & (saturation >= 8) & (saturation <= 175)
    paper = np.median(gray[chroma < 8]) if (chroma < 8).any() else np.median(gray)
    if paper >= 245 and bright.any():
        # Only invert colours actually observed on nearby tinted paper.
        # This keeps neutral dark strokes byte-identical even inside a box.
        nearby = cv2.dilate(bright.astype(np.uint8), np.ones((17, 17), np.uint8))
        overlay = tint & (chroma >= 8) & (chroma <= 175) & (nearby != 0)
        neutral = cv2.divide(lo, np.maximum(255 - chroma, 1), scale=255)
        gray[overlay] = neutral[overlay]
        gray[bright & (hi >= 252)] = 255
        return gray
    # On coloured paper or in dark mode infer the underlying paper level.
    mask = tint & (chroma >= 30)
    if not mask.any():
        return gray
    # For saturated overlays, C = (1-alpha)*I + alpha*H and max(H)-min(H)=255.
    # Recover I at *every* pixel, including black or white strokes in the tint.
    neutral = cv2.divide(lo, np.maximum(255 - chroma, 1), scale=255)
    dark = paper < 128
    # Interpolate paper from uncoloured neighbours across each highlight.
    # This also handles non-primary tints and fully saturated (opaque) fills.
    kernel = np.ones((31, 9), np.uint8)
    estimate = cv2.morphologyEx(gray, cv2.MORPH_OPEN if dark else cv2.MORPH_CLOSE, kernel)
    small = (max(1, gray.shape[1] // 8), max(1, gray.shape[0] // 8))
    background = cv2.resize(estimate, small, interpolation=cv2.INTER_AREA)
    holes = cv2.resize(mask.astype(np.uint8) * 255, small, interpolation=cv2.INTER_AREA)
    if (holes > 0).all():
        background.fill(round(float(paper)))
    else:
        background = cv2.inpaint(background, holes, 3, cv2.INPAINT_NS)
    background = cv2.resize(background, gray.shape[::-1], interpolation=cv2.INTER_CUBIC)
    # Restore the residual contrast relative to the local tinted background.
    anchor = cv2.morphologyEx(neutral, cv2.MORPH_OPEN if dark else cv2.MORPH_CLOSE, kernel)
    ink = cv2.subtract(neutral, anchor) if dark else cv2.subtract(anchor, neutral)
    restored = cv2.add(background, ink) if dark else cv2.subtract(background, ink)
    # A stroke can be wider than the local estimator. At the endpoints
    # of the recovered range its value is known exactly. Fully opaque
    # colour, on the other hand, contains no recoverable grey signal.
    stroke = (hi == 255) if dark else (lo == 0)
    restored[stroke] = neutral[stroke]
    opaque = chroma == 255
    restored[opaque] = background[opaque]
    gray[mask] = restored[mask]
    return gray


def _corners(corners, w, h):
    """TL, TR, BR, BL. Accept pairs or Web {x, y} points, normalized or pixels."""
    try:
        if isinstance(corners, dict):
            corners = [corners[k] for k in ("tl", "tr", "br", "bl")]
        points = np.asarray([(p["x"], p["y"]) if isinstance(p, dict) else p
                             for p in corners], dtype=np.float32)
        if points.shape != (4, 2) or not np.isfinite(points).all():
            raise ValueError
        if points.max() <= 1:
            points *= (w - 1, h - 1)
        if (points.min() < 0 or (points > (w - 1, h - 1)).any()
                or not cv2.isContourConvex(points) or cv2.contourArea(points, oriented=True) < 16):
            raise ValueError
        return points
    except (TypeError, KeyError, ValueError) as exc:
        raise PreprocessError("E201", "Bốn góc trang không hợp lệ.") from exc


def _page_quad(gray):
    """Find a sheet against a desk or screen, including strongly shaded paper."""
    scale = min(1., 1100 / max(gray.shape))
    small = cv2.resize(gray, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    blurred = cv2.GaussianBlur(small, (7, 7), 2)
    for cutoff in (85, 130, 175, 55, 210):
        mask = cv2.threshold(blurred, cutoff, 255, cv2.THRESH_BINARY)[1]
        mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((13, 13), np.uint8))
        contours = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)[0]
        if not contours:
            continue
        hull = cv2.convexHull(max(contours, key=cv2.contourArea))
        poly = cv2.approxPolyDP(hull, .022 * cv2.arcLength(hull, True), True)
        if len(poly) == 4 and .22 < cv2.contourArea(poly) / small.size < .985:
            pts = poly.reshape(4, 2)
            if ((pts <= 1) | (pts >= np.array(small.shape[::-1]) - 2)).any(axis=1).sum() > 2:
                continue  # a broad lighting gradient intersecting the frame
            pts = pts.astype(np.float32) / scale
            return np.roll(pts, -pts.sum(axis=1).argmin(), axis=0)
    return None


def _warp(gray, points):
    lengths = np.linalg.norm(points - np.roll(points, -1, axis=0), axis=1)
    w = round(float(max(lengths[0::2]))) + 1
    h = round(float(max(lengths[1::2]))) + 1
    _check_size(w, h)
    dst = np.float32([[0, 0], [w - 1, 0], [w - 1, h - 1], [0, h - 1]])
    return cv2.warpPerspective(gray, cv2.getPerspectiveTransform(points, dst), (w, h),
                               flags=cv2.INTER_CUBIC, borderValue=255)


def _line_slopes(gray):
    """Return line centres and end-to-end vertical drift in pixels."""
    w = gray.shape[1]
    edges = cv2.Canny(cv2.GaussianBlur(gray, (3, 3), 0), 30, 90)
    lines = cv2.HoughLinesP(edges, 1, np.pi / 720, max(30, w // 14),
                            minLineLength=w * .23, maxLineGap=max(5, w // 70))
    if lines is None:
        return np.array([]), np.array([])
    x, y, u, v = lines.reshape(-1, 4).T
    keep = (u - x > .2 * w) & (abs(v - y) < .5 * (u - x))
    slope = (v[keep] - y[keep]) / (u[keep] - x[keep])
    return y[keep] + slope * (w / 2 - x[keep]), slope * w


def _correct_convergence(gray):
    """Refine perspective from the vanishing point of several staff lines."""
    h, w = gray.shape
    y, drift = _line_slopes(gray)
    if len(y) < 8 or np.ptp(y) < h * .25:
        return gray
    for _ in range(2):
        a, b = np.polyfit(y, drift, 1)
        residual = abs(drift - (a * y + b))
        keep = residual <= max(2., 2.5 * np.median(residual))
        y, drift = y[keep], drift[keep]
    if (not 3 < abs(a * h) < .45 * w or abs(b) > .35 * w
            or np.median(residual) > abs(a * h) * .35):
        return gray
    d0, d1 = b / 2, (a * h + b) / 2
    # Extend rather than clip at the converging edges.
    quad = np.float32([[0, -abs(d0) - d0], [w - 1, -abs(d0) + d0],
                       [w - 1, h - 1 + abs(d1) + d1], [0, h - 1 + abs(d1) - d1]])
    return _warp(gray, quad)


def _ink(gray):
    return cv2.subtract(cv2.blur(gray, (1, 17)), gray)


def _curvature(gray):
    """Register neighbouring vertical profiles and subtract linear skew."""
    h, w = gray.shape
    n = min(32, w // 16)
    if n < 6 or h < 28:
        return 0., np.zeros(w)
    profiles = cv2.resize(_ink(gray), (n, h), interpolation=cv2.INTER_AREA).astype(np.float32)
    # Reject incidental desk edges. An empty margin should not contribute
    # a displacement, especially at the first and last strip of the photo.
    active = np.array([bool(_groups(_runs(col > 25))) for col in profiles.T])
    if active.sum() < n * .25:
        return 0., np.zeros(w)
    profiles -= profiles.mean(axis=0)
    profiles /= np.maximum(np.linalg.norm(profiles, axis=0), .001)
    radius = max(3, min(12, w // (n * 6)))
    shifts, confidence = [], []
    for i in range(n - 1):
        scores = np.correlate(profiles[:, i + 1], profiles[radius:-radius, i], mode="valid")
        j = int(scores.argmax())
        offset = 0.
        if 0 < j < len(scores) - 1:
            l, m, r = scores[j - 1:j + 2]
            offset = .5 * (r - l) / max(2 * m - l - r, 1e-6)
        shifts.append(j - radius + offset)
        confidence.append(scores[j])
    reliable = np.flatnonzero((np.array(confidence) > .42) & active[:-1] & active[1:])
    if len(reliable) < n * .2:
        return 0., np.zeros(w)
    offsets = np.r_[0., np.cumsum(np.interp(np.arange(n - 1), reliable, np.array(shifts)[reliable]))]
    x = (np.arange(n) + .5) * w / n
    curve = offsets[active] - np.polyval(np.polyfit(x[active], offsets[active], 1), x[active])
    bend = float(np.percentile(curve, 95) - np.percentile(curve, 5))
    return bend, np.interp(np.arange(w), x[active], curve)


@lru_cache(maxsize=1)
def _session(model: Path):
    import onnxruntime as ort
    if not model.is_file():
        raise PreprocessError("E303", "Thiếu mô hình UVDoc.onnx.")
    return ort.InferenceSession(str(model), providers=["CPUExecutionProvider"])


def _uvdoc(gray, model):
    session = _session(model)
    tensor = np.repeat(gray[None, None], 3, axis=1).astype(np.float32) / 255
    output = session.run(None, {session.get_inputs()[0].name: tensor})[0][0]
    if output.shape != tensor.shape[1:] or not np.isfinite(output).all():
        raise PreprocessError("E301", "Đầu ra UVDoc không hợp lệ.")
    return np.clip(np.rint(output.mean(axis=0) * 255), 0, 255).astype(np.uint8)


def _dewarp(gray, model):
    bend, curve = _curvature(gray)
    if bend <= 2.5:
        return gray, bend, "none"
    corrected = _uvdoc(gray, model)
    # UVDoc is trained on paper. Reject a worse warp on screen photos and
    # resample from the original using the measured line displacement.
    y, x = np.indices(gray.shape, dtype=np.float32)
    measured = cv2.remap(gray, x, y + curve.astype(np.float32), cv2.INTER_CUBIC,
                         borderValue=255)
    if (len(_groups(_line_runs(corrected))) < len(_groups(_line_runs(measured)))
            or _curvature(corrected)[0] >= bend):
        return measured, bend, "profile"
    return corrected, bend, "uvdoc"


def _moments(gray, window):
    src = gray.astype(np.float32)
    mean = cv2.blur(src, (window, window))
    variance = cv2.sqrBoxFilter(src, cv2.CV_32F, (window, window)) - mean * mean
    return mean, np.sqrt(np.maximum(variance, 0))


def flatten_background(gray):
    """Ntirogiannis background estimation, with a dilated Niblack ink mask."""
    mean, std = _moments(gray, 60)
    ink = cv2.dilate((gray < mean - .2 * std).astype(np.uint8), np.ones((3, 3), np.uint8))
    paper = (1 - ink).astype(np.float32)
    # Normalized convolution interpolates B(x,y) using only known paper.
    weights = cv2.blur(paper, (61, 61))
    background = cv2.blur(gray * paper, (61, 61)) / np.maximum(weights, 1.e-6)
    holes = (weights < .01).astype(np.uint8)
    if holes.any():
        background = cv2.inpaint(background, holes, 5, cv2.INPAINT_NS)
    return cv2.divide(gray, np.maximum(background, 1.), scale=255, dtype=cv2.CV_8U)


def _camera_contrast(source, flattened, staffspace):
    """Recover faint ink using the illumination in the aligned camera image."""
    # Estimate paper across several staff lines. A light prefilter keeps the
    # closing from spreading isolated bright pixels and screen texture.
    side = min(121, max(15, round(4 * staffspace))) | 1
    smooth = cv2.GaussianBlur(source, (3, 3), .65)
    paper = cv2.morphologyEx(smooth, cv2.MORPH_CLOSE, np.ones((side, side), np.uint8))
    paper = cv2.GaussianBlur(paper, (side, side), 0)
    divided = cv2.divide(smooth, np.maximum(paper, 1), scale=255)
    # Keep fine edges from the Niblack-masked estimate as well.
    base = cv2.addWeighted(divided, .85, flattened, .15, 0)
    tile = 6 * staffspace
    grid = tuple(max(1, round(n / tile)) for n in source.shape[::-1])
    equalized = cv2.createCLAHE(clipLimit=2.0, tileGridSize=grid).apply(base)

    # Fade the gain on well-lit paper and in textured areas. Otherwise CLAHE
    # promotes the photographed screen's moiré to foreground in the binary.
    detail = cv2.absdiff(smooth, cv2.GaussianBlur(smooth, (7, 7), 1.2))
    texture = cv2.blur(detail.astype(np.float32), (side, side))
    shadow = np.clip((170 - paper.astype(np.float32)) / 50, 0, 1)
    gain = shadow * np.clip((6 - texture) / 4, 0, 1)
    enhanced = base + gain * (equalized.astype(np.float32) - base)
    enhanced += gain * (enhanced - cv2.GaussianBlur(enhanced, (9, 9), 1.8))
    return np.clip(enhanced, 0, 255).astype(np.uint8)


def _rotate(gray, angle):
    if abs(angle) < .025:
        return gray
    h, w = gray.shape
    matrix = cv2.getRotationMatrix2D((w / 2, h / 2), angle, 1)
    c, s = np.abs(matrix[0, :2])
    size = (int(np.ceil(w * c + h * s)), int(np.ceil(h * c + w * s)))
    matrix[:, 2] += (np.array(size) - (w, h)) / 2
    return cv2.warpAffine(gray, matrix, size, flags=cv2.INTER_CUBIC, borderValue=255)


def _deskew(gray):
    """Maximize horizontal projection energy around a robust coarse angle."""
    h, w = gray.shape
    scale = min(1., 1400 / max(h, w))
    sample = cv2.resize(gray, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    _, drift = _line_slopes(sample)
    coarse = float(np.degrees(np.arctan(np.median(drift) / sample.shape[1]))) if len(drift) else 0.
    ink = _ink(sample)
    y, x = np.nonzero(ink > 25)
    step = max(1, len(x) // 60000)
    y, x = y[::step], x[::step]
    weights = ink[y, x]

    def energy(degrees):
        rows = np.rint(y - x * np.tan(np.radians(degrees))).astype(np.int32)
        profile = np.bincount(rows - rows.min(initial=0), weights=weights)
        return np.dot(profile, profile)

    if not len(drift):
        coarse = max(range(-12, 13), key=energy)
    angle = max([0., *(coarse + np.arange(-20, 21) * .05)], key=energy)
    return _rotate(gray, angle), float(angle)


def _line_runs(gray):
    ink = _ink(gray)
    support = (ink > 24).mean(axis=1)
    # A dense beam may touch a staff line in the projection. Require more
    # width only when that separates additional periodic five-line groups.
    candidates = [[(a, b) for a, b in _runs(support > threshold)
                   if b - a <= max(5, len(gray) // 90)]
                  for threshold in (.29, .4, .55)]
    return max(candidates, key=lambda runs: len(_groups(runs)))


def _groups(runs):
    centers = np.array([(a + b - 1) / 2 for a, b in runs])
    groups = []
    i = 0
    while i + 4 < len(runs):
        gaps = np.diff(centers[i:i + 5])
        if min(gaps) >= 2 and np.ptp(gaps) <= max(1.5, .22 * np.mean(gaps)):
            groups.append(i)
            i += 5
        else:
            i += 1
    return groups


def _complete_staff_rows(gray) -> slice:
    runs = _line_runs(gray)
    groups = _groups(runs)
    if not groups:
        return slice(None)
    spacing = np.median([(runs[i + 4][0] - runs[i][0]) / 4 for i in groups])
    top, bottom = 0, len(gray)
    for end, candidates in ((False, runs[:groups[0]]), (True, runs[groups[-1] + 5:])):
        if end:
            candidates = [(len(gray) - b, len(gray) - a) for a, b in reversed(candidates)]
        if not candidates or candidates[0][0] > spacing * 1.5:
            continue
        last = candidates[0][1]
        for a, b in candidates[1:4]:
            if a - last > 1.5 * spacing:
                break
            last = b
        if end:
            bottom = len(gray) - int(last + spacing * .5)
        else:
            top = int(last + spacing * .5)
    return slice(top, bottom)


def _vertical_rle(gray, runs, groups):
    """Vote for the integer line-plus-gap period in vertical ink runs."""
    ink = _ink(gray)
    periods = []
    for i in groups:
        a, b = runs[i][0], runs[i + 4][1]
        strip = ink[a:b, ::max(1, gray.shape[1] // 256)] > 24
        for col in strip.T:
            spans = _runs(col)
            if len(spans) == 5:
                periods.extend(np.diff([start for start, _ in spans]))
    precise = float(np.median([(runs[i + 4][0] - runs[i][0]) / 4 for i in groups]))
    period = int(np.bincount(periods).argmax()) if periods else round(precise)
    if period < 6:
        raise PreprocessError("E202", "Khoảng dòng khuông dưới 6 px.")
    return precise


def _layout(gray):
    h, w = gray.shape
    runs = _line_runs(gray)
    groups = _groups(runs)
    ink = _ink(gray)
    occupied = {i + j for i in groups for j in range(5)}
    staves = []
    spacing = _vertical_rle(gray, runs, groups) if groups else None
    for i, (start, end) in enumerate(runs):
        if i in groups:
            end = runs[i + 4][1]
            lines = 5
        elif i in occupied:
            continue
        else:
            # Isolated percussion lines need sustained horizontal support.
            row = (ink[start:end] > 24).any(axis=0)
            if (start < 5 or end > h - 5 or row.mean() < .55
                    or (i and start - runs[i - 1][1] < (spacing or 6) * 1.5)
                    or (i + 1 < len(runs) and runs[i + 1][0] - end < (spacing or 6) * 1.5)):
                continue
            lines = 1
        columns = np.flatnonzero((ink[start:end] > 24).any(axis=0))
        x0, x1 = int(columns[0]), int(columns[-1]) + 1
        staves.append(Staff(lines, (x0 / w, start / h, x1 / w, end / h)))
    if not staves:
        raise PreprocessError("E105", "Không tìm thấy khuông nhạc.")
    # For a one-line-only score there is no interline distance to measure.
    return tuple(staves), spacing


def sauvola_threshold(gray, staffspace: float | None = None):
    """Local Gray8 threshold. One-line scores use the target spacing of 20 px."""
    window = max(3, round(2.5 * (staffspace or 20))) | 1
    mean, std = _moments(gray, window)
    limit = mean * (1 + .18 * (std / 128 - 1))
    return np.where(gray < limit, np.uint8(0), np.uint8(255))


def _dark_screen(gray):
    """Keep title/credits. Trim only edge bands separated from the score."""
    paper = int(np.median(gray))
    ink = int(np.percentile(gray, .5))
    if paper - ink >= 32:
        lut = np.clip((np.arange(256) - ink) * 255 / (paper - ink), 0, 255)
        gray = cv2.LUT(gray, lut.astype(np.uint8))
    runs = _line_runs(gray)
    groups = _groups(runs)
    if not groups:
        return gray
    height = len(gray)
    space = np.median([(runs[g+4][0] - runs[g][0]) / 4 for g in groups])

    def trim(edge, margin):
        limit = min(round(height * .09), int(margin - space * 3))
        if limit <= 0:
            return 0
        marked = (edge[:limit] < 230).mean(axis=1)
        for start, end in _runs(marked < .002):
            if end - start >= space and start and start <= height * .045:
                # Connected status bar or isolated navigation icons, with
                # no broad title text. Preserve whitespace around the score.
                if marked[:start].max() > .65 or marked[:start].max() < .22:
                    return start
        return 0

    top = trim(gray, runs[groups[0]][0])
    bottom = trim(gray[::-1], height - runs[groups[-1]+4][1])
    return gray[top:height-bottom]


def _restore(rgb, kind, sharpness, points, model):
    gray = remove_highlights(rgb)
    # On a photo, use the paper interior for polarity, excluding the desk.
    region = gray
    if points is not None:
        mask = cv2.fillConvexPoly(np.zeros_like(gray), points.astype(np.int32), 1)
        region = gray[mask != 0]
    inverted = bool(np.median(region) < 128)
    if inverted:
        gray = 255 - gray
        if kind == "screenshot" and points is None:
            gray = _dark_screen(gray)
    if points is None:
        gray = gray[_complete_staff_rows(gray)]
    else:
        gray = _warp(gray, points)
    perspective = points is not None
    bend, method = 0., "none"
    if kind == "camera":
        corrected = _correct_convergence(gray)
        perspective |= corrected is not gray
        gray, bend, method = _dewarp(corrected, model)
    flat, angle = _deskew(flatten_background(gray))
    # Skew and perspective can hide clipped lines in the first projection.
    rows = _complete_staff_rows(flat)
    camera = _rotate(gray, angle)[rows] if kind == "camera" else None
    return _finish(flat[rows], kind, sharpness, inverted, perspective, bend, method, angle,
                   camera_source=camera)


def _finish(gray, kind, sharpness, inverted, perspective, bend, method, angle,
            text_boxes=(), ocr_crops=(), *, camera_source=None, dpi=None):
    staves, space = _layout(gray)
    if camera_source is not None:
        gray = _camera_contrast(camera_source, gray, space or 20)
    if space is not None:
        # Work from the original pixels once, before binarization. Avoid
        # enlarging screenshot aliasing into thick strokes on dense sheets.
        dense = len(staves) > 2 or any(s.lines == 1 for s in staves)
        target = 18 if kind == "screenshot" and dense and space < 14 else 20
        scale = target / space
        if dpi:
            dpi *= scale
        h, w = gray.shape
        _check_size(round(w * scale), round(h * scale))
        # Bicubic avoids a second dark ring on already inverted thin strokes.
        kernel = cv2.INTER_CUBIC if inverted else cv2.INTER_LANCZOS4
        gray = cv2.resize(gray, None, fx=scale, fy=scale, interpolation=kernel)
        space = target
    # Retain the binary_wolf field and filename for existing consumers.
    return RestoredPage(gray, sauvola_threshold(gray, space), staves, space, kind, sharpness,
                        inverted, perspective, bend, method, angle, text_boxes, ocr_crops, dpi)


def preprocess_image(source, *, manual_corners=None, uvdoc_path=UVDOC) -> list[RestoredPage]:
    """Restore bytes, Path, PIL image or L/RGB array. Return pages left to right."""
    rgb = normalize_image(source)
    kind, sharpness = _classify(rgb)
    if manual_corners is not None:
        points = _corners(manual_corners, rgb.shape[1], rgb.shape[0])
        return [_restore(rgb, kind, sharpness, points, Path(uvdoc_path))]
    if kind == "screenshot":
        rgb = _trim_chrome(rgb)
    pages = []
    for part in _split_spread(rgb):
        points = _page_quad(_gray(part)) if kind == "camera" else None
        pages.append(_restore(part, kind, sharpness, points, Path(uvdoc_path)))
    return pages


def preprocess_pdf(source: bytes | str | Path, *, max_pages: int = 30) -> Iterator[RestoredPage]:
    """Use native scans for CV. Keep vector text and preview in one coordinate frame."""
    for page in triage_pdf(source, max_pages=max_pages):
        if page.kind == "scan":
            restored_pages = preprocess_image(page.image)
            del page
            yield from restored_pages
            del restored_pages
            continue
        gray = page.image
        dpi = page.dpi
        # No cropping, rotation or dewarping of born-digital pages. Limit the
        # working set of the RLE pass on posters, keeping the full field of view.
        if max(gray.shape) > 4000:
            scale = 4000 / max(gray.shape)
            dpi *= scale
            gray = cv2.resize(gray, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
        sharpness = float(cv2.Laplacian(gray, cv2.CV_32F).var())
        restored = _finish(gray, "vector", sharpness, False, False, 0., "none", 0.,
                           page.text_boxes, page.ocr_crops, dpi=dpi)
        # Release the full 300 DPI poster buffer before starting the JVM.
        del page, gray
        yield restored
        del restored
