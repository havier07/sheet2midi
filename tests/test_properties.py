"""Bounded algebraic and wire-level properties, independent of the rendering engine."""
from fractions import Fraction as Q
from itertools import pairwise
from unicodedata import normalize

from hypothesis import given, settings, strategies as st
import pytest

from backend.core.schemas import TempoChange
from backend.pipeline.midi_writer import (
    Event, Span, TempoIntegral, decode_vlq, encode_smf, encode_vlq, read_smf,
    resolve_overlaps, select_ppqn, verify_smf,
)
from backend.pipeline.sanitizer import DeterministicSanitizer
from tests.golden.generate_golden import attributes, bar, note, score


@given(st.integers(0, 0x0FFFFFFF))
def test_vlq_round_trip(n):
    blob = encode_vlq(n)
    assert 1 <= len(blob) <= 4
    assert len(blob) == max(1, (n.bit_length()+6)//7)
    assert all(v >= 128 for v in blob[:-1]) and blob[-1] < 128
    assert decode_vlq(b"abc"+blob+b"\0", 3) == (n, len(blob)+3)


@pytest.mark.parametrize("bad", [-1, 1 << 28, 1.5])
def test_vlq_overflow(bad):
    with pytest.raises(ValueError):
        encode_vlq(bad)


@pytest.mark.parametrize("bad", [b"", b"\x81", b"\x81\x80\x80\x80\x00"])
def test_vlq_truncation(bad):
    with pytest.raises(ValueError):
        decode_vlq(bad)


@given(st.text(alphabet=st.characters(exclude_categories=("Cs",)), max_size=300),
       st.integers(0, 0x0FFFFFFF))
def test_text_wire_round_trip(value, tick):
    nfc = normalize("NFC", value)
    data = encode_smf(960, [[Event.text(tick, 5, value)]])
    expected = nfc.encode()
    assert b"\xff\x05" + encode_vlq(len(expected)) + expected in data
    assert read_smf(data).tracks[0][0].string == nfc


@given(st.lists(st.tuples(st.integers(1, 100000), st.integers(60000, 16777215)),
                min_size=1, max_size=20),
       st.sampled_from([960, 1680, 3360]), st.integers(0, 2000000))
def test_integer_tempo_integral(changes, ppqn, tick):
    cursor = numerator = 0
    points = []
    for width, tempo in changes:
        points.append(TempoChange(tick=cursor, us_per_qn=tempo))
        numerator += min(width, max(0, tick-cursor)) * tempo
        cursor += width
    numerator += max(0, tick-cursor)*changes[-1][1]
    expected = Q(numerator, ppqn*1000)
    integral = TempoIntegral(ppqn, points)
    assert integral.ms(tick) == expected
    assert integral.tick_at_ms(expected) == tick
    smf = encode_smf(ppqn, [[Event(p.tick, 255, p.us_per_qn.to_bytes(3, "big"), 0x51)
                            for p in points]])
    assert read_smf(smf).integral().ms(tick) == expected


@given(st.lists(st.sampled_from([2, 3, 4, 5, 7, 8, 16, 32]), min_size=1, max_size=40))
def test_lcm_grid_is_exact(divisors):
    values = [Q(1, d) for d in divisors]
    ppqn = select_ppqn(values)
    assert ppqn in {960, 1680, 3360}
    assert all((q*ppqn).denominator == 1 for q in values)
    if 7 not in divisors:
        assert ppqn == 960
    if {5, 7, 16}.issubset(divisors):
        assert ppqn == 3360


@given(st.lists(st.tuples(st.integers(0, 1), st.integers(0, 2), st.integers(60, 62),
                          st.integers(0, 50), st.integers(1, 100)), max_size=80),
       st.integers(1, 2))
def test_pitch_overlap_is_idempotent_and_local(rows, gap):
    spans = [Span(p, c, key, t, t+width, (i,)) for i, (p, c, key, t, width) in enumerate(rows)]
    fixed = resolve_overlaps(spans, gap)
    assert resolve_overlaps(fixed, gap) == fixed
    assert sorted(i for s in fixed for i in s.sources) == list(range(len(rows)))
    assert all(s.end_tick > s.start_tick >= 0 for s in fixed)
    for key in {s.key for s in spans}:
        part = [s for s in fixed if s.key == key]
        assert all(b.start_tick-a.end_tick >= gap for a, b in pairwise(part))
        assert part == resolve_overlaps([s for s in spans if s.key == key], gap)


@settings(max_examples=50, deadline=None)
@given(st.sampled_from([1, 2, 3, 5, 7, 16]), st.integers(1, 4),
       st.lists(st.sampled_from(["C4", "D4", "G3", None]), min_size=1, max_size=4))
def test_sanitizer_fixed_point_on_small_bars(div, beats, pitches):
    data = score(("Piano", bar(1, attributes(beats, div=div) +
                  "".join(note(p, div) for p in pitches)), ""))
    clean = DeterministicSanitizer().sanitize(data)
    assert clean == DeterministicSanitizer().sanitize(clean)


def test_explicit_status_sort_and_invalid_chunks():
    events = [Event(0, 0x90, b"\x40\x45"), Event(0, 0x80, b"\x40\x00"),
              Event(0, 0xE0, b"\x00\x40"), Event(0, 0xC0, b"\x01"),
              Event(0, 0xB0, b"\x0b\x7f"), Event.text(0, 3, "Piano"),
              Event(1, 0x90, b"\x41\x45")]
    data = encode_smf(960, [[], events])
    assert [e.status for e in read_smf(data).tracks[1]] == [
        255, 0xC0, 0xB0, 0xE0, 0x80, 0x90, 0x90, 255]
    assert b"\x90\x40\x45\x01\x90\x41\x45" in data
    for broken in (data[:-1], data+b"extra", data[:12]+b"\x81\x00"+data[14:],
                   data.replace(b"Piano", b"\xffiano"), data.replace(b"MTrk", b"FAKE"),
                   data.replace(b"\x90\x41", b"\x01\x41")):
        with pytest.raises(ValueError):
            read_smf(broken)


@pytest.mark.parametrize("unit,count,click", [(8,6,36), (8,9,36), (8,12,36), (4,3,24), (4,4,24)])
def test_time_signature_bytes(unit, count, click):
    from backend.pipeline.midi_writer import _meter_event
    assert _meter_event(0, ((count,unit),)).data == bytes((count, unit.bit_length()-1, click, 8))


def test_reject_unbalanced_notes_and_leaking_controllers():
    tempo = [Event(0, 255, b"\x07\xa1\x20", 0x51)]
    on, off = Event(0, 0x90, b"\x3c\x40"), Event(10, 0x80, b"\x3c\0")
    resets = [Event(11, 0xB0, bytes((i, 127 if i == 11 else 0))) for i in (11,64,66,67,123)]
    assert verify_smf(encode_smf(960, [tempo, [on, off, *resets]])) == 0
    for bad in ([on], [off], [on, on, off], [on, off, Event(12, 0xB0, b"\x40\x7f")],
                [on, off, Event(12, 0xE0, b"\x01\x40")]):
        with pytest.raises(ValueError, match="E403"):
            verify_smf(encode_smf(960, [tempo, [*bad, *resets]]))
