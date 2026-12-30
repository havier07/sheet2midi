"""Run pytest -s tests/qa_benchmark.py. Frozen golden wire references are
[pitch, start_ms, end_ms] from the pre-S5A sandbox. OMR predictions are actual
isolated HOMR exports of the adjacent exercise PNGs, paired with their sources.
"""
import json
from pathlib import Path

import numpy as np
import pytest
from mir_eval.transcription import precision_recall_f1_overlap
from music21 import converter
from musicdiff import AnnScore, Comparison, DetailLevel, Visualization

from backend.pipeline.compiler import DeterministicMidiCompiler
from backend.pipeline.midi_writer import read_smf
from backend.pipeline.sanitizer import DeterministicSanitizer

ROOT = Path(__file__).parent
GOLDEN = json.loads((ROOT / "golden/playback.json").read_bytes())
OMR = sorted(p.name.split(".")[0] for p in (ROOT / "omr").glob("*.ref.musicxml"))


def ned(reference, prediction):
    def annotate(path):
        score = converter.parse(path, forceSource=True)
        assert score.parts and score.recurse().notes
        return AnnScore(score, DetailLevel.Default)

    ref, pred = annotate(reference), annotate(prediction)
    _, cost = Comparison.annotated_scores_diff(pred, ref)
    return Visualization.get_omr_ned(cost, pred.notation_size(), ref.notation_size())


def wire(path):
    smf = read_smf(path)
    clock = smf.integral()
    notes = []
    for track in smf.tracks[1:]:
        active = {}
        for e in track:
            if e.status >> 4 not in (8, 9):
                continue
            key = (e.status & 15, e.data[0])
            ms = float(clock.ms(e.tick))
            if e.status >> 4 == 9 and e.data[1]:
                assert key not in active
                active[key] = ms
            else:
                notes.append([key[1], active.pop(key), ms])
        assert not active
    return notes


def f1(reference, prediction, tolerance_ms):
    def data(notes):
        pitch, start, end = np.array(notes, dtype=float).T
        return np.column_stack([start, end]) / 1000, 440 * 2 ** ((pitch - 69) / 12)

    assert reference and prediction
    return precision_recall_f1_overlap(
        *data(reference), *data(prediction), onset_tolerance=tolerance_ms / 1000,
        offset_ratio=None,
    )[2]


@pytest.mark.parametrize("name", [f"g{i:02}" for i in range(1, 11)] + OMR)
def test_dual_evaluation(name, tmp_path, record_property):
    compiler = DeterministicMidiCompiler()
    if name in OMR:
        ref = ROOT / "omr" / f"{name}.ref.musicxml"
        source = ROOT / "omr" / f"{name}.pred.musicxml"
        compiler.compile(ref, tmp_path / "ref")
        reference = wire(tmp_path / "ref/output.mid")
    else:
        ref = source = ROOT / "golden" / f"{name}.musicxml"
        reference = GOLDEN[name]

    audit = DeterministicSanitizer()
    clean = audit.sanitize(source.read_bytes())
    result = compiler.compile_clean(clean, tmp_path, omr=name in OMR)
    prediction = wire(tmp_path / "output.mid")
    distance = ned(ref, tmp_path / "clean.mxl")
    tight, loose = (f1(reference, prediction, t) for t in (10, 50))
    warnings = [w for w in audit.sanitization_log if w.get("rhythm_warning")]
    metrics = dict(omr_ned=distance, f1_10ms=tight, f1_50ms=loose, rhythm_warnings=len(warnings))
    for key, value in metrics.items():
        record_property(key, value)
    print(name, json.dumps(metrics), warnings)
    assert result.max_error_ms < .5
    assert 0 <= distance <= 1 and 0 <= tight <= loose <= 1
    if name in OMR:
        assert distance < .25 and tight >= .75
    else:
        # The sanitizer supplies microtonal accidentals and NFC lyrics.
        assert distance <= {"g06": .096, "g07": .032}.get(name, 0.)
        assert tight == loose == 1
        assert not warnings


def test_sensitivity():
    assert {"steps", "skips"} <= set(OMR)
    ref = [[60, 0, 500]]
    delayed = [[60, 25, 525]]
    assert f1(ref, delayed, 10) == 0 and f1(ref, delayed, 50) == 1
    assert f1(ref, [[61, 0, 500]], 50) == 0
    assert ned(ROOT / "omr/steps.ref.musicxml", ROOT / "omr/skips.ref.musicxml") > 0


def test_rhythm_warning_before_padding():
    from lxml import etree

    raw = etree.parse(ROOT / "omr/steps.ref.musicxml")
    bar = raw.find("part/measure[2]")
    bar.remove(bar.findall("note")[-1])
    audit = DeterministicSanitizer()
    audit.sanitize(etree.tostring(raw))
    warnings = [w for w in audit.sanitization_log if w.get("rhythm_warning")]
    assert len(warnings) == 1
    assert (warnings[0]["measure_seq_idx"], warnings[0]["actual_q"], warnings[0]["expected_q"]) == (1, "3", "4")
