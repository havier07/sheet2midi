"""Frozen M0 training vocabulary. No import from the production inference path."""
import hashlib
import json
import re
from collections import Counter
from pathlib import Path

LABELS_PATH = Path(__file__).resolve().parents[3] / "shared/data/symnet_labels.json"
LABELS_SHA256 = "bd702caeb8352c006a117e2ab3cb7071dd414b2fccc747a7a4b5d9544ecd5d87"
GROUPS = {"negative": 5, "pedal": 5, "ornament_articulation": 16, "dynamic": 12,
          "clef_accidental_rest_dot": 17, "tuplet_navigation": 9}
FONTS = {"Bravura", "Leland", "Petaluma", "Maestro", "Gonville"}


def labels_sha256(data=None):
    """Canonical UTF-8 JSON of the whole vocabulary, independent of CRLF and key order."""
    if data is None:
        data = json.loads(LABELS_PATH.read_bytes())
    raw = json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(raw.encode("utf8")).hexdigest()


def load_labels(path=LABELS_PATH):
    data = json.loads(Path(path).read_bytes())
    labels = data["labels"]
    if data["version"] != 1 or set(data["fonts"]) != FONTS:
        raise ValueError("Unsupported SymNet vocabulary")
    if Counter(row["category"] for row in labels) != GROUPS:
        raise ValueError("Invalid group sizes")
    codes, glyphs = set(), set()
    for i, row in enumerate(labels):
        code = row["code"]
        if row["id"] != i or code in codes or not re.fullmatch("[a-z][a-z0-9_]*", code):
            raise ValueError(f"Invalid class at {i}")
        codes.add(code)
        symbols = row["smufl_glyphs"]
        negative = row["category"] == "negative"
        if (bool(symbols) == negative or bool(row["musicxml_mapping"]) == negative
                or row["cv_priority"] not in ({"reject"} if negative else {"cv_first", "candidate"})):
            raise ValueError(f"Invalid mapping for {code}")
        for name, value in symbols.items():
            if name in glyphs or not re.fullmatch(r"U\+E[0-9A-F]{3}", value):
                raise ValueError(f"Invalid SMuFL glyph for {code}")
            glyphs.add(name)
    if labels_sha256(data) != LABELS_SHA256:
        raise ValueError("Frozen SymNet label digest mismatch")
    return tuple(labels)

