"""NFC, case-insensitive score labels. No transliteration across scripts."""
import json
from pathlib import Path
import re
from unicodedata import normalize


def label(text: str) -> str:
    return " ".join(normalize("NFC", text).casefold().replace(".", "").split())


DATA = json.loads((Path(__file__).parents[1] / "data/multilingual_lexicon.json")
                  .read_text(encoding="utf-8"))
PROGRAMS = {label(name): int(k) for k, name in DATA["gm_programs"].items()}
DRUMS = {label(name): int(k) for k, name in DATA["gm_percussion"].items()}
TEMPO = {k: k for k in DATA["tempo_bpm"]}
TEMPO.update({label(k): v for k, v in DATA["tempo"].items()})
DYNAMICS = {k: k for k in DATA["dynamics"]}
TECHNIQUE = {label(k): v for k, v in DATA["articulation"].items()}
for lang in DATA["languages"].values():
    for table, name in ((PROGRAMS, "instruments"), (DRUMS, "percussion"),
                        (TEMPO, "tempo"), (TECHNIQUE, "articulation"),
                        (DYNAMICS, "dynamics")):
        table.update({label(k): v for k, v in lang[name].items()})
    TECHNIQUE[label(lang["mute"])] = "mute"
    TECHNIQUE[label(lang["pizz"])] = "pizz"

_terms = TEMPO | DYNAMICS | TECHNIQUE
_pattern = re.compile(r"(?<!\w)(?:" + "|".join(map(re.escape, sorted(_terms, key=len, reverse=True)))
                      + r")(?!\w)")


def words(text: str):
    for match in _pattern.finditer(label(text)):
        yield _terms[match[0]]
