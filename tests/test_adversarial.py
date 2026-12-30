"""Malformed or inapplicable HITL operations must not be silently accepted."""
from pathlib import Path

import pytest

from backend.pipeline.hitl import Edit, VoiceTimeline
from backend.pipeline.ingestion import parse_musicxml
from backend.pipeline.sanitizer import DeterministicSanitizer


@pytest.mark.parametrize("change", [
    dict(op="UPDATE_PITCH", pitch=128),
    dict(op="UPDATE_PITCH", pitch=True),
    dict(op="UPDATE_PITCH", pitch=60, xpath="//note"),
    dict(op="UPDATE_DURATION", duration_q=0.25),
    dict(op="UPDATE_DURATION", duration_q="-2"),
    dict(op="INSERT_REST", duration_q="0"),
    dict(op="INSERT_NOTE"),
    dict(op="DELETE_EVENT", note_id="../../note"),
    dict(op="UPDATE_LYRIC", text="bad\x00xml"),
    dict(op="TOGGLE_TIE"),
])
def test_invalid_edit(change):
    clean = DeterministicSanitizer().sanitize(
        (Path(__file__).parent / "omr/steps.ref.musicxml").read_bytes())
    timeline = VoiceTimeline(parse_musicxml(clean))
    with pytest.raises(ValueError):
        timeline.apply(Edit(**{"note_id": next(iter(timeline.notes)), **change}))
