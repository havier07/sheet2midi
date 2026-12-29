"""S1B gate. Small synthetic MusicXML fragments, no external files or MIDI driver."""
from fractions import Fraction as Q
from unicodedata import normalize

from hypothesis import given, strategies as st
import pytest

from backend.pipeline._lexicon import DATA, DRUMS, PROGRAMS, label, words
from backend.pipeline.realizer import CompilerConfig, ScoreRealizer, us_per_qn
from backend.pipeline.sanitizer import DeterministicSanitizer
from backend.pipeline.unfolder import ScoreUnfolder


def score(*parts, names=(), definitions=()):
    header = body = ""
    for i, bars in enumerate(parts):
        name = names[i] if names else "Piano"
        spec = definitions[i] if definitions else ""
        header += (f'<score-part id="P{i}"><part-name>{name}</part-name>'
                   f'{spec}</score-part>')
        body += f'<part id="P{i}">{bars}</part>'
    return f'<score-partwise><part-list>{header}</part-list>{body}</score-partwise>'


def bar(body, number=1, extra=""):
    return f'<measure number="{number}" {extra}>{body}</measure>'


def attrs(beats=4, unit=4, div=1, extra=""):
    return (f"<attributes><divisions>{div}</divisions><time><beats>{beats}</beats>"
            f"<beat-type>{unit}</beat-type></time>{extra}</attributes>")


def note(step="C", d=1, *, alter=0, octave=4, staff=1, voice=1, chord=False, grace=False,
         cue=False, instrument="", ties="", head="", after="", unpitched=False, note_id=""):
    ident = f' id="{note_id}"' if note_id else ""
    start = "<grace/>" if grace else "<cue/>" if cue else ""
    if chord:
        start += "<chord/>"
    if step is None:
        pitch = "<rest/>"
    elif unpitched:
        pitch = (f"<unpitched><display-step>{step}</display-step>"
                 f"<display-octave>{octave}</display-octave></unpitched>")
    else:
        pitch = f"<pitch><step>{step}</step><alter>{alter}</alter><octave>{octave}</octave></pitch>"
    length = "" if grace else f"<duration>{d}</duration>"
    tie = "".join(f'<tie type="{v}"/>' for v in ties.split())
    inst = f'<instrument id="{instrument}"/>' if instrument else ""
    shape = f"<notehead>{head}</notehead>" if head else ""
    return (f"<note{ident}>{start}{pitch}{length}{tie}{inst}<voice>{voice}</voice>"
            f"{shape}<staff>{staff}</staff>{after}</note>")


def direction(mark, staff=1, sound=""):
    return f"<direction><direction-type>{mark}</direction-type><staff>{staff}</staff>{sound}</direction>"


def text(value, staff=1):
    return direction(f"<words>{value}</words>", staff)


def notation(value):
    return f"<notations>{value}</notations>"


def realize(xml, **config):
    return ScoreRealizer(CompilerConfig(**config)).realize(xml)


def instrument(key, name, sound=""):
    sound = f"<instrument-sound>{sound}</instrument-sound>" if sound else ""
    return (f'<score-instrument id="{key}"><instrument-name>{name}</instrument-name>'
            f'{sound}</score-instrument>')


def midi(key, channel, program, drum=None, bank=None):
    drum = f"<midi-unpitched>{drum}</midi-unpitched>" if drum else ""
    bank = f"<midi-bank>{bank}</midi-bank>" if bank else ""
    return (f'<midi-instrument id="{key}"><midi-channel>{channel}</midi-channel>'
            f'{bank}<midi-program>{program}</midi-program>{drum}</midi-instrument>')


FORWARD = '<barline location="left"><repeat direction="forward"/></barline>'
BACK = '<barline location="right"><repeat direction="backward"/></barline>'
BACKUP = "<backup><duration>1</duration></backup>"


def ending(n, kind="start", repeat=False):
    location = "left" if kind == "start" else "right"
    backward = '<repeat direction="backward"/>' if repeat else ""
    return (f'<barline location="{location}"><ending number="{n}" type="{kind}"/>'
            f'{backward}</barline>')


def route(xml):
    return [(m.number, m.repeat_pass) for m in ScoreUnfolder().unfold(xml).measures]


def test_full_lexicon():
    assert set(PROGRAMS.values()) == set(range(128))
    assert set(DRUMS.values()) == set(range(35, 82))
    assert len(DATA["languages"]) == 12
    for lang in DATA["languages"].values():
        assert {0, 12, 40, 47} <= set(lang["instruments"].values())
        assert {35, 38, 39} <= set(lang["percussion"].values())
        assert {"rit", "accel", "resume", "initial"} <= set(lang["tempo"].values())
    assert list(words("rit. rall. accel. a tempo Tempo I")) == [
        "rit", "rit", "accel", "resume", "initial"]
    assert list(words("pizz. arco con sord. Swing Straight")) == [
        "pizz", "arco", "mute", "swing", "straight"]
    assert list(words("ppp pp p mp mf f ff fff sfz fp subito p")) == (
        "ppp pp p mp mf f ff fff sfz fp".split() + ["subito p"])
    assert [DATA["german_pitch_classes"][n] for n in ("H", "B", "Fis", "Des")] == [11, 10, 6, 1]


@pytest.mark.parametrize("name,program", [
    ("Mộc cầm Marimba", 12), ("Mrm.", 12), ("Geige", 40), ("Pauken", 47),
    ("钢琴", 0), ("ピアノ", 0), ("피아노", 0), ("Фортепиано", 0), ("Gunshot", 127)])
def test_nfc_program_lookup(name, program):
    assert PROGRAMS[label(normalize("NFD", name))] == program
    assert realize(score(bar(note()), names=[normalize("NFD", name)])).notes[0].program == program


@pytest.mark.parametrize("name,expected", [("Tiếng vỗ tay", 39), ("Hd. Clp.", 39),
                                           ("Concert Bass Drum", 35), ("Con. BD", 35)])
def test_percussion_alias(name, expected):
    n = realize(score(bar(note("G", unpitched=True)), names=[name])).notes[0]
    assert (n.channel, n.pitch) == (9, expected)


def test_drum_set_voices_and_precedence():
    spec = (instrument("A", "Hd. Clp.", "drum.snare-drum") +
            instrument("B", "Hd. Clp.", "drum.bass-drum") +
            instrument("C", "Hd. Clp.") + instrument("D", "Con. BD") +
            midi("A", 10, 128, 41) + midi("B", 10, 1) + midi("C", 10, 1) + midi("D", 10, 1))
    bars = bar(attrs(1) + BACKUP.join(
        note("G", octave=5 if i < 3 else 4, head="x", instrument=key, unpitched=True, voice=i + 1)
        for i, key in enumerate("ABCD")))
    clean = DeterministicSanitizer().sanitize(score(bars, definitions=[spec]))
    notes = realize(clean).notes
    assert [(n.start_tick, n.channel) for n in notes] == [(0, 9)] * 4
    assert [n.pitch for n in notes] == [40, 36, 42, 35]
    assert [n.program for n in notes] == [127, 0, 0, 0]


@pytest.mark.parametrize("last,head", [(3, "0"), (4, "1")])
def test_anacrusis(last, head):
    bars = bar(attrs() + note(), 0) + bar(note(d=4), 1) + bar(note(d=last) + BACK, 2)
    xml = DeterministicSanitizer().sanitize(score(bars))
    assert [n for n, _ in route(xml)] == ["0", "1", "2"] + (["0"] if head == "0" else []) + ["1", "2"]


def test_global_volta_ties_verse_and_chorus():
    lines = ('<lyric number="1"><text>một</text></lyric>'
             '<lyric number="2"><text>二</text></lyric>'
             '<lyric number="2a" name="romanization"><text>èr</text></lyric>'
             '<lyric number="2b" name="translation"><text>hai</text></lyric>')
    chorus = '<lyric number="1"><text>la</text></lyric>'
    melody = (bar(attrs(2) + note("E", after=lines) + note(ties="start"), 1) +
              bar(note(ties="stop") + note("F", after=chorus), 2) +
              bar(note(ties="stop") + note("G", after=chorus), 3))
    r = note(None, 2)
    conductor = (bar(FORWARD + attrs(2) + '<sound tempo="60"/>' + r, 1)
                 + bar(ending("1, 2") + r + ending("1, 2", "stop", True), 2)
                 + bar(ending("3") + r + ending("3", "discontinue"), 3))
    xml = DeterministicSanitizer().sanitize(score(melody, conductor))
    ids = {"n_P0_m0_s1_v1_0001": "a", "n_P0_m1_s1_v1_0000": "b", "n_P0_m2_s1_v1_0000": "c"}
    unfolded = ScoreUnfolder().unfold(xml, mei_ids=ids, mei_syl_ids={"lyr_n_P0_m0_s1_v1_0000_v2": "sy"})
    assert [m.number for m in unfolded.measures] == list("121213")
    out = realize(unfolded)
    assert not out.warnings
    assert [n.pitch for n in out.notes] == [64, 60, 65, 64, 60, 65, 64, 60, 67]
    for i, (first, tied, last) in enumerate(zip(out.notes[::3], out.notes[1::3], out.notes[2::3])):
        assert first.lyrics[0].text == ("một" if i == 0 else "二")
        if i:
            assert [s.line_role for s in first.lyrics] == ["primary", "romanization", "translation"]
            assert first.lyrics[0].mei_syl_id == "sy"
        assert last.lyrics[0].text == "la"
        assert tied.duration_q == 2
        segments = tied.tied_visual_segments
        assert [s.mei_xml_id for s in segments] == ["a", "c" if i == 2 else "b"]
        assert [(s.start_ms, s.end_ms) for s in segments] == [
            (4000*i+1000, 4000*i+2000), (4000*i+2000, 4000*i+3000)]


def test_tie_across_two_endings_and_system_break():
    raw = score(bar(FORWARD + attrs(1) + note(ties="start"), 1)
                + bar(ending("1") + note(ties="stop") + ending("1", "stop", True), 2)
                + bar(ending("2") + note(ties="stop start") + ending("2", "discontinue"), 3)
                + bar('<print new-system="yes"/>' + note(ties="stop"), 4))
    notes = realize(DeterministicSanitizer().sanitize(raw)).notes
    assert [n.duration_q for n in notes] == [2, 3]
    assert [[s.measure_seq_idx for s in n.tied_visual_segments] for n in notes] == [[0, 1], [0, 2, 3]]


@pytest.mark.parametrize("sanitize", [False, True])
def test_open_tie_is_not_reconnected(sanitize):
    xml = score(bar(attrs() + note(ties="start") + note("D") + note(d=2, ties="stop")))
    if sanitize:
        xml = DeterministicSanitizer().sanitize(xml)
        assert xml == DeterministicSanitizer().sanitize(xml)
    out = realize(xml)
    assert out.warnings == ["OPEN_TIE_UNMATCHED"]
    assert len(out.notes) == 3
    assert out.notes[0].let_ring and out.notes[0].end_ms == 750


def test_nested_repeat_pass_vector():
    xml = score(bar(FORWARD + attrs(1) + note()) + bar(FORWARD + note(), 2)
                + bar(note() + BACK, 3) + bar(note() + BACK, 4))
    assert route(xml) == [(str(m), p) for m, p in
                          [(1, 1), (2, 1), (3, 1), (2, 2), (3, 2), (4, 1),
                           (1, 2), (2, 1), (3, 1), (2, 2), (3, 2), (4, 2)]]


@pytest.mark.parametrize("jump,expected", [
    ("D.C.", "1232341234"), ("D.S.", "123234234"), ("D.S.S.", "12323434"),
    ("D.S. with repeats", "12323423234")])
def test_jump_policy(jump, expected):
    xml = score(bar(attrs(1) + note(), 1)
                + bar(FORWARD + '<sound segno="s1"/>' + note(), 2)
                + bar('<sound segno="s2"/>' + note() + BACK, 3)
                + bar(note() + text(jump), 4))
    assert "".join(m for m, _ in route(xml)) == expected


def test_dc_al_fine_ds_al_coda_and_runaway_guard():
    fine = score(bar(attrs(1) + note() + '<sound fine="yes"/>')
                 + bar(note() + '<sound dacapo="yes"/>', 2))
    assert [m for m, _ in route(fine)] == list("121")
    coda = score(bar(attrs(1) + '<sound segno="S"/>' + note() + '<sound tocoda="C"/>')
                 + bar(note() + '<sound dalsegno="S"/>', 2)
                 + bar('<sound coda="C"/>' + note(), 3))
    assert [m for m, _ in route(coda)] == list("1213")
    with pytest.raises(ValueError, match="limit"):
        route(score(bar(note() + '<barline><repeat direction="backward" times="999999"/></barline>')))


def test_aligned_and_non_aligned_polymeter():
    p = bar(attrs(2) + note(d=2)) + bar(note(d=2), 2)
    q = bar(attrs(6, 8) + note(d=3)) + bar(note(d=3), 2)
    u = ScoreUnfolder().unfold(score(p, q))
    assert u.measure_duration_q["P1", 0] == 3 and u.local_scale["P1", 1] == Q(2, 3)
    assert not u.warnings
    assert [e.onset_q for e in u.notes] == [0, 0, 2, 2]
    assert [e.duration_q for e in u.notes] == [2] * 4
    for other in (p + bar(note(d=2), 3), p.replace('number="2"', 'number="2" non-controlling="yes"')):
        u = ScoreUnfolder().unfold(score(other, q))
        assert "E405_NON_ALIGNED_POLYMETER" in u.warnings
        assert [e.global_onset_q for e in u.notes if e.part_id == "P1"] == [0, 3]
        assert [e.start_tick for e in realize(u).notes if e.part_id == "P1"] == [0, 2880]


def test_dynamic_divisions_transpose_additive_and_mid_piece_doubling():
    spec = instrument("A", "Geige") + instrument("B", "Flute") + midi("A", 1, 41) + midi("B", 16, 74)
    trans = "<transpose><chromatic>-2</chromatic><octave-change>-1</octave-change></transpose>"
    xml = score(bar(attrs("3+2+2", 8, 2, trans) + note(d=3, instrument="A")
                    + "<attributes><divisions>7</divisions></attributes>"
                    + note(d=7, instrument="B") + '<sound>' + midi("B", 16, 128)
                    + "</sound>" + note(d=7)), definitions=[spec])
    out = realize(DeterministicSanitizer().sanitize(xml))
    assert out.meters[0].groups == ((3, 8), (2, 8), (2, 8))
    assert [(n.channel, n.program, n.pitch, n.onset_q) for n in out.notes] == [
        (0, 40, 46, 0), (15, 73, 46, Q(3, 2)), (15, 127, 46, Q(5, 2))]
    assert [(p.tick, p.program) for p in out.program_changes] == [(0, 40), (1440, 73), (2400, 127)]


def test_clef_courtesy_cues_ossia_rap_and_repeat_state():
    def clef(sign, octave, extra=""):
        return (f'<attributes><clef {extra}><sign>{sign}</sign>'
                f'<clef-octave-change>{octave}</clef-octave-change></clef></attributes>')
    xml = score(bar(FORWARD + attrs(6) + note() + clef("C", 0) + note() +
                    clef("F", -1) + note() + clef("G", 1, 'additional="yes"') + note() +
                    note(cue=True) + note(head="x") + BACK))
    assert [n.pitch for n in realize(xml).notes] == [60, 60, 48, 48] * 2
    xml = score(bar('<attributes><staff-details number="2"><staff-type>ossia</staff-type>'
                    '</staff-details></attributes>' + note(staff=2)))
    assert not realize(xml).notes


@pytest.mark.parametrize("kind,size,delta", [("down", 8, 12), ("up", 8, -12),
                                               ("down", 15, 24), ("up", 15, -24)])
def test_staff_octave_and_loco(kind, size, delta):
    xml = score(bar(direction(f'<octave-shift type="{kind}" size="{size}"/>', 2)
                    + note(staff=2) + note(staff=1, chord=True)
                    + direction('<octave-shift type="stop"/>', 2)
                    + note(staff=2) + text("8vb", 2) + note(staff=2) + text("loco", 2)
                    + note(staff=2)))
    assert [n.pitch for n in realize(xml).notes] == [60 + delta, 60, 60, 48, 60]
    assert [n.pitch for n in realize(xml, written_octaves=False).notes] == [60] * 5


@pytest.mark.parametrize("leading,expected", [("", 0), (note(), 960), (note(None), 840)])
def test_grace_chord_steal(leading, expected):
    xml = score(bar(leading + note("F", grace=True) + note("A", grace=True, chord=True) + note()))
    out = realize(xml)
    graces = [n for n in out.notes if n.is_grace]
    assert [(g.start_tick, g.end_tick) for g in graces] == [(expected, expected + 120)] * 2
    assert out.notes[-1].start_tick == expected + 120
    assert all(0 <= n.start_tick < n.end_tick for n in out.notes)


def test_four_microtones_overflow_copy_and_cleanup():
    spec = (instrument("A", "Geige") + '<midi-device id="A" port="3"/>'
            + midi("A", 16, 41, bank=129))
    notes = "".join(note(s, alter=v, chord=i > 0) for i, (s, v) in
                    enumerate(zip("CDEF", (".25", "-.25", ".5", "-.5"))))
    xml = score(bar('<sound damper-pedal="yes"/>' + text("fp") + note() + notes
                    + '<sound damper-pedal="no"/>' + note()), definitions=[spec])
    out = realize(xml)
    micro = out.notes[1:-1]
    assert len({n.channel for n in micro}) == 4
    assert [n.microtone_cents for n in micro] == [25, -25, 50, -50]
    assert [n.pitch for n in micro] == [60, 62, 64, 65]
    for n in micro:
        assert (n.port, n.channel != 9, n.bank, n.program) == (3, True, 128, 40)
        assert [(p.tick, p.bend_cents) for p in out.pitch_bends if p.channel == n.channel] == [
            (960, n.microtone_cents), (1920, 0)]
        assert {(c.controller, c.value) for c in out.control_changes if c.port == 3
                and c.channel == n.channel and c.tick == 960} >= {(11, 48), (64, 127)}
    assert [(n.port, n.channel) for n in (out.notes[0], out.notes[-1])] == [(2, 15)] * 2


def test_mpe_full_pool_active_count_and_exhaustion():
    xml = score(bar("".join(note("CDEFGAB"[i % 7], 2 if i == 15 else 1, octave=i // 7 + 3,
                                alter=".5", chord=bool(i)) for i in range(16))))
    out = realize(xml)
    assert len({n.channel for n in out.notes}) == 15
    assert [(p.tick, p.value) for p in out.pitch_bends if p.channel == 0] == [(0, 2048), (1920, 0)]
    with pytest.raises(ValueError, match="exhausted"):
        realize(score(bar("".join(note(alter=f".{i:02}", chord=i > 1) for i in range(1, 17)))))


def test_pedal_retake_broadcast_multi_staff_and_isolation():
    spec = instrument("L", "Piano") + instrument("R", "Piano") + midi("L", 1, 1) + midi("R", 4, 1)
    xml = score(bar('<sound damper-pedal="yes" soft-pedal="yes" sostenuto-pedal="yes"/>'
                    + note(instrument="L") + BACKUP + note(instrument="R", staff=2)
                    + direction('<pedal type="change"/>') + note() +
                    '<sound damper-pedal="no" soft-pedal="no" sostenuto-pedal="no"/>'),
                bar(note(d=2)), definitions=[spec, ""])
    cc = realize(xml).control_changes
    assert {c.channel for c in cc} == {0, 3}
    assert {c.part_id for c in cc} == {"P0"}
    for channel in (0, 3):
        for controller in (64, 66, 67):
            assert [(c.tick, c.value) for c in cc if c.channel == channel and c.controller == controller] == (
                [(0, 127)] + ([(960, 0), (960, 127)] if controller == 64 else []) + [(1920, 0)])


def test_largo_rit_fermata_caesura_on_other_part_and_24bit_limit():
    slow = (text("Largo") + '<sound tempo="8"/>' + text("rit.") +
            note(None, after=notation("<fermata>square</fermata>"
                                       "<articulations><caesura/></articulations>")) + note(None))
    out = realize(score(bar(note() + note()), bar(slow)), caesura_gap_q=Q(3, 4))
    assert out.tempo_map[0].us_per_qn == 16_500_000
    assert max(t.us_per_qn for t in out.tempo_map) == 16_777_215
    assert out.notes[1].start_tick - out.notes[0].end_tick == 720
    assert (out.caesura_gaps[0].start_tick, out.caesura_gaps[0].end_tick) == (960, 1680)
    assert out.notes[1].start_ms > out.notes[0].end_ms
    assert us_per_qn(Q(10000)) == 60_000


@pytest.mark.parametrize("form,us", [("angled", 600000), ("normal", 750000), ("square", 1100000)])
def test_fermata_dedup_and_restore(form, us):
    body = bar(note(after=notation(f"<fermata>{form}</fermata>")) + note())
    out = realize(score(body, body))
    assert [(t.tick, t.us_per_qn) for t in out.tempo_map] == [(0, us), (960, 500000)]
    assert out.notes[-1].end_ms == Q(us, 1000) + 500


def test_initial_resume_ramps_and_metric_modulation():
    metric = direction("<metronome><beat-unit>quarter</beat-unit><beat-unit>quarter</beat-unit>"
                       "<beat-unit-dot/></metronome>")
    xml = score(bar('<sound tempo="100"/>' + note() + '<sound tempo="80"/>' + note()
                    + text("rall.") + note() + text("a tempo") + note() + text("accel.")
                    + note() + text("Tempo I") + note() + metric + note()))
    tempi = {t.tick: t.us_per_qn for t in realize(xml).tempo_map}
    assert [tempi[t*960] for t in (0, 1, 3, 5, 6)] == [600000, 750000, 750000, 600000, 400000]
    assert tempi[1920 + 120] > 750000 and tempi[3840 + 120] < 750000
    assert len(realize(xml, mode="strict_quantized").tempo_map) == 4


def test_voice_leading_slash_bass_and_nc():
    def harmony(root, kind="major", bass=""):
        bass = f"<bass><bass-step>{bass}</bass-step></bass>" if bass else ""
        return (f"<harmony><root><root-step>{root}</root-step></root>"
                f"<kind>{kind}</kind>{bass}</harmony>")
    xml = score(bar(harmony("C") + note() + harmony("G", bass="B") + note()
                    + harmony("C", "none") + note()))
    out = realize(xml)
    chords = [n for n in out.notes if n.is_harmony]
    assert len(chords) == 8
    assert [n.pitch for n in chords[::4]] == [36, 47]
    assert all(n.channel != 0 and n.end_tick <= 1920 for n in chords)
    a, b = [[n.pitch for n in chords[i+1:i+4]] for i in (0, 4)]
    assert all(48 <= p <= 67 for p in a + b)
    assert sum(abs(x-y) for x, y in zip(a, b)) <= 4


@pytest.mark.parametrize("mark,expected", [
    ("trill-mark", [60, 62]*4), ("mordent", [60, 59, 60]), ("turn", [62, 60, 59, 60]),
    ("delayed-turn", [60, 62, 60, 59, 60])])
def test_ornaments_and_strict_quantization(mark, expected):
    xml = score(bar(note(after=notation(f"<ornaments><{mark}/></ornaments>"))))
    out = realize(xml)
    assert [n.pitch for n in out.notes] == expected
    assert out.notes[-1].end_tick == 960
    assert all(x.end_tick == y.start_tick for x, y in zip(out.notes, out.notes[1:]))
    assert [n.pitch for n in realize(xml, mode="strict_quantized").notes] == [60]


def test_tremolos_and_glissando():
    def trem(kind):
        return notation(f'<ornaments><tremolo type="{kind}">2</tremolo></ornaments>')
    xml = score(bar(note(after=trem("single")) + note(after=trem("start"))
                    + note("G", after=trem("stop"))))
    assert [n.pitch for n in realize(xml).notes] == [60]*4 + [60, 67]*4
    xml = score(bar(note(after=notation('<glissando type="start"/>')) +
                    note("E", after=notation('<glissando type="stop"/>'))))
    assert [n.pitch for n in realize(xml).notes] == [60, 61, 62, 63, 64]


def test_arpeggio_across_staves_breath_and_swing_straight():
    arp = notation("<arpeggiate/>")
    xml = score(bar(note("G", after=arp) + BACKUP + note("C", staff=2, after=arp)))
    out = realize(xml)
    assert [(n.pitch, n.start_tick) for n in out.notes] == [(60, 0), (67, 40)]
    xml = score(bar(attrs(2, div=2) + text("Swing") + note() + note() + text("Straight")
                    + note() + note(after=notation("<articulations><breath-mark/></articulations>"))))
    out = realize(xml)
    assert [n.start_tick for n in out.notes] == [0, 640, 960, 1440]
    assert out.notes[-1].end_tick == 1860
    assert [n.start_tick for n in realize(xml, mode="strict_quantized").notes] == [0, 480, 960, 1440]


def test_dynamics_hairpin_techniques_and_articulations():
    xml = score(bar(text("pizz.") + text("ppp") + note() + text("arco") + text("sfz") + note()
                    + note() + text("fp") + note() + text("fff") + note()
                    + direction('<wedge type="diminuendo"/>') + note()
                    + direction('<wedge type="stop"/>') + text("subito p")
                    + note(after=notation("<articulations><staccato/><accent/></articulations>"))),
                names=["Geige"])
    out = realize(xml)
    assert [n.program for n in out.notes] == [45] + [40]*6
    assert [n.velocity for n in out.notes] == [24, 120, 24, 96, 120, 120, 62]
    assert out.notes[-1].duration_q == Q(1, 2)
    cc = [c for c in out.control_changes if c.controller == 11]
    assert [(c.tick, c.value) for c in cc[:2]] == [(3000, 48), (3840, 127)]
    assert cc[-2].value < cc[-3].value and cc[-1].value == 127
    xml = score(bar(text("con sord.") + note() + text("senza sord.") + note()), names=["Trumpet"])
    assert [n.program for n in realize(xml).notes] == [59, 56]


@given(st.integers(1, 10000), st.integers(1, 200), st.integers(1, 3_000))
def test_rational_durations_and_tempo_bounds(divisions, length, speed):
    xml = score(bar(attrs(div=divisions) + note(d=length) + note(d=length)))
    n = realize(xml, default_bpm=Q(speed, 7)).notes[1]
    assert isinstance(n.onset_q, Q) and isinstance(n.duration_q, Q)
    assert n.onset_q == n.duration_q == Q(length, divisions)
    assert n.start_tick >= 0 and n.end_tick > n.start_tick
    assert 60_000 <= us_per_qn(Q(speed, 7)) <= 16_777_215


def test_ppqn_and_invalid_config():
    assert realize(score(bar(attrs(div=7) + note()))).ppqn == 1680
    assert realize(score(bar(attrs(div=224) + note()))).ppqn == 3360
    with pytest.raises(ValueError):
        CompilerConfig(caesura_gap_q=0.5)
    with pytest.raises(ValueError):
        CompilerConfig(mode="typo")


def test_three_independent_volta_branches_have_one_counter():
    xml = score(bar(FORWARD + attrs(1) + note()) +
                "".join(bar(ending(str(i)) + note() +
                            ending(str(i), "stop" if i < 3 else "discontinue", i < 3), i + 1)
                        for i in range(1, 4)))
    assert route(xml) == [("1", 1), ("2", 1), ("1", 2), ("3", 2), ("1", 3), ("4", 3)]


def test_restore_tempo_and_instrument_before_repeat_target():
    spec = instrument("A", "Geige") + midi("A", 1, 41)
    xml = score(bar(attrs(1) + '<sound tempo="60"/>' + note()) +
                bar(FORWARD + note(), 2) +
                bar('<sound tempo="120">' + midi("A", 1, 128) + "</sound>" + note() + BACK, 3),
                definitions=[spec])
    out = realize(xml)
    assert [n.program for n in out.notes] == [40, 40, 127, 40, 127]
    assert [n.end_ms for n in out.notes] == [1000, 2000, 2500, 3500, 4000]


def test_global_pause_silences_sustained_note_and_pedal():
    xml = score(bar('<sound damper-pedal="yes"/>' + note(d=2, after='<lyric><text>a</text></lyric>')),
                bar(note(None) + text("//") + note(None)))
    out = realize(xml)
    assert [(n.start_tick, n.end_tick) for n in out.notes] == [(0, 960), (1440, 2400)]
    assert [len(n.lyrics) for n in out.notes] == [1, 0]
    assert [(cc.tick, cc.value) for cc in out.control_changes] == [(0, 127), (960, 0), (1440, 127)]


def test_structured_sostenuto_and_fp_interruption():
    xml = score(bar(attrs(1, div=16) + direction('<pedal type="sostenuto" number="2"/>')
                    + text("fp") + note() + text("ff") + note(d=15)
                    + direction('<pedal type="stop" number="2"/>')))
    cc = realize(xml).control_changes
    assert [(c.tick, c.controller, c.value) for c in cc] == [(0, 66, 127), (60, 11, 127), (960, 66, 0)]


def test_separate_tracks_may_use_the_same_shift_number():
    def shift(kind, staff):
        return direction(f'<octave-shift type="{kind}"/>', staff)
    xml = score(bar(attrs(1, extra="<staves>2</staves>") + shift("down", 1) + shift("up", 2)
                    + note() + BACKUP + note(staff=2) + shift("stop", 1) + shift("stop", 2)))
    out = realize(DeterministicSanitizer().sanitize(xml))
    assert [n.pitch for n in out.notes] == [72, 48]


def test_sanitizer_to_realizer_trill_lyrics_once_and_exact_ticks():
    xml = score(bar(attrs(1) + note(after=notation("<ornaments><trill-mark/></ornaments>")
                                  + '<lyric number="1"><text>la</text></lyric>')))
    out = realize(DeterministicSanitizer().sanitize(xml))
    assert len(out.notes) == 8
    assert [len(n.lyrics) for n in out.notes] == [1] + [0]*7
    assert [n.end_ms for n in out.notes] == [Q(i*125, 2) for i in range(1, 9)]


def test_global_instrument_change_replaces_staff_selection():
    spec = instrument("A", "Geige") + instrument("B", "Flute") + midi("A", 1, 41) + midi("B", 2, 74)
    xml = score(bar(attrs(2) + note(instrument="A") + '<sound>' + midi("B", 2, 74)
                    + "</sound>" + note()), definitions=[spec])
    notes = realize(DeterministicSanitizer().sanitize(xml)).notes
    assert [(n.channel, n.program) for n in notes] == [(0, 40), (1, 73)]


@pytest.mark.parametrize("spelling,step,bass", [
    ("H", "B", 47), ("B", "B", 46), ("Fis", "F", 42), ("Des", "D", 37)])
def test_german_harmony_spelling(spelling, step, bass):
    harmony = (f'<harmony><root><root-step text="{spelling}">{step}</root-step></root>'
               '<kind>major</kind></harmony>')
    xml = score(bar(attrs(1) + harmony + note(None)))
    assert realize(DeterministicSanitizer().sanitize(xml)).notes[0].pitch == bass


def test_tempo_integral_over_mixed_tuplets():
    # Independent measure-level reference. 1/7 and 1/3 both divide 3360.
    bars = []
    expected_us = 0
    for i in range(32):
        bpm = 73 + i
        expected_us += 2 * round(Q(60_000_000, bpm))
        bars.append(bar(attrs(2, div=7) + f'<sound tempo="{bpm}"/>' + note()*7
                        + "<attributes><divisions>3</divisions></attributes>" + note()*3, i+1))
    out = realize(score("".join(bars)))
    assert out.ppqn == 3360
    assert out.notes[-1].end_tick == 64 * 3360
    assert out.notes[-1].end_ms == Q(expected_us, 1000)
    assert all(a.end_tick == b.start_tick for a, b in zip(out.notes, out.notes[1:]))


def test_unfolded_score_reusable_across_modes():
    xml = score(bar(attrs(2) + text("Swing") + note(grace=True) +
                    note(after=notation("<articulations><staccato/></articulations>")) + note()))
    u = ScoreUnfolder().unfold(xml)
    a = realize(u)
    strict = realize(u, mode="strict_quantized")
    assert strict.notes[1].end_tick == 960
    assert a.notes[1].end_tick == 540
    assert a == realize(u)
    assert u.notes[1].duration_q == 1
