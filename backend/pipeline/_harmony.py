"""Close-position accompaniment, with independent slash bass."""
from fractions import Fraction as Q
from itertools import product

from ._lexicon import DATA, label
from .sanitizer import _SEMITONES

_CHORDS = {
    "major": (0, 4, 7), "minor": (0, 3, 7), "augmented": (0, 4, 8),
    "diminished": (0, 3, 6), "dominant": (0, 4, 7, 10), "major-seventh": (0, 4, 7, 11),
    "minor-seventh": (0, 3, 7, 10), "diminished-seventh": (0, 3, 6, 9),
    "half-diminished": (0, 3, 6, 10), "major-minor": (0, 3, 7, 11),
    "major-sixth": (0, 4, 7, 9), "minor-sixth": (0, 3, 7, 9),
    "suspended-second": (0, 2, 7), "suspended-fourth": (0, 5, 7),
    "power": (0, 7), "dominant-ninth": (0, 4, 10, 14),
    "major-ninth": (0, 4, 11, 14), "minor-ninth": (0, 3, 10, 14),
}


def _pc(node, kind):
    step = node.find(f"{kind}/{kind}-step")
    spelling = step.get("text", "")
    if spelling in DATA["german_pitch_classes"]:
        return DATA["german_pitch_classes"][spelling]
    return (_SEMITONES[step.text] + int(Q(node.findtext(f"{kind}/{kind}-alter", "0")))) % 12


def voicing(node, previous):
    kind = node.find("kind")
    if kind is None or kind.text == "none" or label(kind.get("text", "")) == "nc":
        return ()
    if node.find("root/root-step") is None:
        return ()
    root = _pc(node, "root")
    bass = _pc(node, "bass") if node.find("bass/bass-step") is not None else root
    intervals = _CHORDS.get(kind.text, _CHORDS["major"])
    choices = [[p for p in range(48, 68) if (p - root) % 12 == interval % 12]
               for interval in intervals]

    def cost(chord):
        if previous:
            motion = sum(abs(a - b) for a, b in zip(chord, previous))
        else:
            motion = sum(abs(p - 58) for p in chord)
        return motion, chord[-1] - chord[0], chord

    upper = min((tuple(sorted(c)) for c in product(*choices)), key=cost)
    return (36 + bass, *upper)
