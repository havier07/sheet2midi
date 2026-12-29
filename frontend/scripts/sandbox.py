"""Build a local sandbox from the unmodified S1C compiler and synthetic scores."""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "frontend/public/sandbox"
sys.path[:0] = [str(ROOT), str(ROOT / "tests/golden")]
from generate_golden import PIANO, attributes, bar, note, score
from backend.pipeline.compiler import DeterministicMidiCompiler
from backend.pipeline.midi_writer import read_smf, _tick
from backend.pipeline.realizer import ScoreRealizer
from backend.pipeline.sanitizer import DeterministicSanitizer
from backend.pipeline.unfolder import ScoreUnfolder


def study(cycles=2):
    # Original two-staff exercise. Each pair gives pitches and lengths in eighths.
    phrases = [
        ("EGAC5B", "21212"), ("AGFE", "3122"), ("DFAGE", "22112"), ("DCE", "224"),
        ("GAC5D5C5", "11222"), ("BAGE", "2222"), ("FAGFD", "21122"), ("EG", "44"),
        ("C5BAEG", "21122"), ("AFDE", "2222"), ("GAC5BAG", "111122"), ("FE", "44"),
        ("DFEGA", "21212"), ("C5BAG", "3122"), ("AFDE", "2222"), ("DC", "26"),
    ]
    bass = ["C3G3E4G3", "A2E3C4E3", "F2C3A3C3", "G2D3B3D3",
            "A2E3C4E3", "E2B2G3B2", "D3A3F4A3", "C3G3E4G3"]
    import re
    bars = ""
    for i, (pitches, lengths) in enumerate(phrases * cycles):
        data = ""
        if i == 0:
            data = attributes(div=2, more=PIANO) + '<sound tempo="88"/>'
        if i % 4 == 0:
            label = ("Intro", "A", "Chorus", "B")[i // 4 % 4]
            data += (f'<direction placement="above"><direction-type><rehearsal>{label}</rehearsal>'
                     '</direction-type><staff>1</staff></direction>')
            dynamic = ("p", "mp", "mf", "p")[i // 4 % 4]
            data += (f'<direction placement="below"><direction-type><dynamics><{dynamic}/>'
                     '</dynamics></direction-type><staff>1</staff></direction>')
        for pitch, size in zip(re.findall(r"[A-G]5?", pitches), lengths, strict=True):
            typ = {"1": "eighth", "2": "quarter", "3": "quarter", "4": "half", "6": "half"}[size]
            data += note(pitch if len(pitch) == 2 else pitch + "4", int(size), typ,
                         mod="<dot/>" if size in "36" else "")
        data += "<backup><duration>8</duration></backup>"
        pattern = "C3G3E4G3" if i % 16 == 15 else bass[i % 8]
        for j, tone in enumerate(re.findall(r"..", pattern * 2)):
            beam = ("begin", "continue", "continue", "end")[j % 4]
            data += note(tone, 1, "eighth", staff=2, voice=5).replace(
                "</staff>", f'</staff><beam number="1">{beam}</beam>')
        bars += bar(i + 1, data)
    return score(("Piano", bars, ""))


def build(key, xml):
    dest = OUT / key
    DeterministicMidiCompiler().compile(xml, dest)
    clean = DeterministicSanitizer().sanitize(xml)
    timeline = ScoreUnfolder().unfold(clean)
    perf = ScoreRealizer().realize(timeline)
    smf = read_smf(dest / "output.mid")
    labels = {}
    for part in timeline.root.findall("part"):
        for i, measure in enumerate(part.findall("measure")):
            for mark in measure.findall("direction/direction-type/rehearsal"):
                if (label := (mark.text or "").strip()):
                    labels.setdefault(i, {})[label] = None
    meta = {
        "bars": [{"tick": _tick(perf, m.onset_q), "number": m.number,
                  "pass": m.repeat_pass, "marks": list(labels.get(m.measure_seq_idx, ()))}
                 for m in timeline.measures],
        "end": _tick(perf, timeline.duration_q),
        "gaps": [[g.start_tick, g.end_tick] for g in perf.caesura_gaps],
        "time_signatures": [{"tick": e.tick, "beats": e.data[0], "unit": 2 ** e.data[1]}
                            for e in smf.tracks[0] if e.meta == 0x58],
        "stems": [next((e.string for e in track if e.meta == 3), f"Track {i}")
                  for i, track in enumerate(smf.tracks[1:], 1)],
    }
    (dest / "timeline.json").write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    build("study", study())
    build("long", study(10))
    for path in sorted((ROOT / "tests/golden").glob("g??.musicxml")):
        build(path.stem, path.read_bytes())
    print("S1C sandbox ready")
