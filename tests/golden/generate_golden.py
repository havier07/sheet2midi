"""Ten small, synthetic notation fixtures. Run directly to refresh the CLI inputs."""
from pathlib import Path
from xml.sax.saxutils import escape
from xml.etree import ElementTree as ET

BACK = '<barline location="right"><repeat direction="backward"/></barline>'
FWD = '<barline location="left"><repeat direction="forward"/></barline>'
PIANO = ('<staves>2</staves><clef number="1"><sign>G</sign><line>2</line></clef>'
         '<clef number="2"><sign>F</sign><line>4</line></clef>')


def attributes(beats=4, unit=4, div=1, more=""):
    return (f"<attributes><divisions>{div}</divisions><time><beats>{beats}</beats>"
            f"<beat-type>{unit}</beat-type></time>{more}</attributes>")


def note(pitch="C4", duration=1, kind="quarter", *, voice=1, staff=1, chord=False,
         grace=False, alter=0, drum=False, instrument="", ties="", marks="", lyrics=(), mod=""):
    if drum:
        body = (f"<unpitched><display-step>{pitch[0]}</display-step>"
                f"<display-octave>{pitch[1]}</display-octave></unpitched>")
    elif pitch:
        body = (f"<pitch><step>{pitch[0]}</step><alter>{alter}</alter>"
                f"<octave>{pitch[1]}</octave></pitch>")
    else:
        body = "<rest/>"
    start = ("<grace/>" if grace else "") + ("<chord/>" if chord else "")
    length = "" if grace else f"<duration>{duration}</duration>"
    tie = "".join(f'<tie type="{t}"/>' for t in ties.split())
    inst = f'<instrument id="{instrument}"/>' if instrument else ""
    words = "".join(f'<lyric number="{v}"><text>{escape(s)}</text></lyric>'
                    for v, s in enumerate(lyrics, 1))
    symbols = f"<notations>{marks}</notations>" if marks else ""
    return (f"<note>{start}{body}{length}{tie}{inst}<voice>{voice}</voice>"
            f"<type>{kind}</type>{mod}<staff>{staff}</staff>{symbols}{words}</note>")


def bar(n, data):
    return f'<measure number="{n}">{data}</measure>'


def score(*parts):
    header = body = ""
    for i, (name, bars, spec) in enumerate(parts, 1):
        header += f'<score-part id="P{i}"><part-name>{escape(name)}</part-name>{spec}</score-part>'
        body += f'<part id="P{i}">{bars}</part>'
    root = ET.fromstring(f'<score-partwise version="4.0"><part-list>{header}</part-list>{body}</score-partwise>')
    ET.indent(root)
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def instruments(*rows):
    definitions = midi = ""
    for key, name, channel, program, drum in rows:
        definitions += (f'<score-instrument id="{key}"><instrument-name>{name}</instrument-name>'
                        '</score-instrument>')
        unpitched = f"<midi-unpitched>{drum}</midi-unpitched>" if drum else ""
        midi += (f'<midi-instrument id="{key}"><midi-channel>{channel}</midi-channel>'
                 f'<midi-program>{program}</midi-program>{unpitched}</midi-instrument>')
    return definitions + midi


def words(value):
    return f"<direction><direction-type><words>{value}</words></direction-type></direction>"


def cases():
    backup = "<backup><duration>2</duration></backup>"
    yield "g01", score(("Piano", bar(1, attributes(2, more=PIANO) +
                        note("F4", kind="eighth", grace=True) +
                        note("A4", kind="eighth", grace=True, chord=True) +
                        note("G4") + note("E4", chord=True) + note(None) + backup +
                        note("D3", 2, "half", staff=2, voice=5)), ""))
    yield "g02", score(("Viola", bar(0, attributes() + note("A3")) +
                        bar(1, note("F4", 4, "whole")) +
                        bar(2, note("D4", 2, "half") + note("A3") + BACK), ""))
    yield "g03", score(("Geige", bar(1, FWD + attributes(1) + note(ties="start", lyrics=("Một", "Hai"))) +
                        bar(2, '<barline location="left"><ending number="1" type="start"/></barline>' +
                            note(ties="stop") + '<barline><ending number="1" type="stop"/>'
                            '<repeat direction="backward"/></barline>') +
                        bar(3, '<barline location="left"><ending number="2" type="start"/></barline>' +
                            note(ties="stop") + '<barline><ending number="2" type="discontinue"/></barline>'), ""))
    yield "g04", score(("Flûte", bar(1, attributes(6, 8, 2) + words("Largo") + '<sound tempo="8"/>' +
                        words("rit.") + note("G4", 2, marks='<fermata>square</fermata>'
                                             '<articulations><caesura/></articulations>') +
                        note("E4", 2) + note("F4", 2)), ""))
    yield "g05", score(*[(f"Part {i+1}", bar(1, attributes(1) + note("CDEFGAB"[i % 7] + "4")), "")
                         for i in range(18)])
    yield "g06", score(("Dây", bar(1, attributes(2) + "".join(
        note(step + "4", chord=i > 0, alter=alt) for i, (step, alt) in
        enumerate(zip("CDFG", ("0.5", "-0.5", "1.5", "-1.5")))) + note("B4")), ""),
        ("Drums", bar(1, attributes(2, more="<clef><sign>percussion</sign></clef>") +
                      note("F4", drum=True, instrument="BD") + note("C5", drum=True, instrument="CL")),
         instruments(("BD", "Con. BD", 10, 1, 36), ("CL", "Hd. Clp.", 10, 1, 40))))
    yield "g07", score(("Tiếng hát 歌 שלום", bar(1, attributes() + "".join(
        note(lyrics=(s,)) for s in ("Tie\u0302\u0301ng Vie\u0323\u0302t", "你好 ピアノ 한글", "سلام שלום", "星"*48))), ""))
    yield "g08", score(("Piano", bar(1, attributes(2, more=PIANO) +
        '<sound damper-pedal="yes" sostenuto-pedal="yes" soft-pedal="yes"/>' +
        note("C5", 2, "half", instrument="RH") + backup +
        note("C3", 2, "half", staff=2, voice=5, instrument="LH")), instruments(
            ("RH", "Piano", 1, 1, None), ("LH", "Piano", 4, 1, None))))
    yield "g09", score(("Doubling", bar(1, attributes(3, 4) +
        note("E4", instrument="A") + note("E4", instrument="A") +
        note("E4", instrument="B")), instruments(("A", "Geige", 2, 41, None),
                                                  ("B", "Flute", 2, 74, None))))
    def tuplet(n, div, kind):
        mod = (f"<time-modification><actual-notes>{n}</actual-notes><normal-notes>4</normal-notes>"
               "</time-modification>")
        return "".join(note("CDEFGAB"[i]+"4", div//n, kind, mod=mod,
                            marks='<tuplet type="start"/>' if i == 0 else
                            '<tuplet type="stop"/>' if i == n-1 else "") for i in range(n))

    yield "g10", score(("Oboe", bar(1, attributes(3, 4, 560) + '<sound tempo="113"/>' +
                        tuplet(7, 560, "16th") + tuplet(5, 560, "16th") +
                        "".join(note(s + "4", 35, "64th") for s in "CDEF"*4)), ""))


def generate(directory=Path(__file__).parent):
    directory.mkdir(exist_ok=True, parents=True)
    for key, xml in cases():
        (directory / f"{key}.musicxml").write_bytes(xml)


if __name__ == "__main__":
    generate()
