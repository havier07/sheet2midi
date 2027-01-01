"""Run Noir through real CPU HOMR, CV, validation, MEI and both SMF outputs.

    .venv/Scripts/python.exe scripts/profile_noir.py
    .venv/Scripts/python.exe scripts/profile_noir.py --mode after
"""
import argparse
import hashlib
import json
import subprocess
import sys
from contextlib import ExitStack
from fractions import Fraction
from pathlib import Path
from time import perf_counter
from unittest.mock import patch

from lxml import etree

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backend.core.config import Settings
from backend.pipeline import preprocess
from backend.pipeline._mei_bridge import _toolkit
from backend.pipeline._rhythm import _lanes
from backend.pipeline.compiler import DeterministicMidiCompiler, verify_sync
from backend.pipeline.ingestion import ingest, parse_musicxml
from backend.pipeline.omr import router, stitcher
from backend.pipeline.omr.homr_engine import HomrEngine
from backend.pipeline.sanitizer import DeterministicSanitizer, get_musicxml40_schema

PDF = ROOT / "tests/fixtures/Noir.pdf"
OUT = ROOT / "tmp_out/opt3/profile"
STAGES = ("pdf_triage", "preprocess", "omr", "cv_verifier", "fusion", "stitch",
          "sanitizer", "compiler", "total")
MODEL = ("imports", "weights", "segnet", "predict_symbols", "detect_staff",
         "staff", "encoder", "decoder", "numbers", "other")


def digest(data):
    return hashlib.sha256(data).hexdigest()


def validate(compiled, sanitizer):
    out = compiled.output_dir
    xml = ingest(out / "clean.mxl")
    score = parse_musicxml(xml)
    get_musicxml40_schema().assertValid(score)
    sync = compiled.sync_map
    ids = score.xpath("//note/@id")
    mei = etree.fromstring(compiled.bridge.mei)
    measures = mei.findall(".//{*}measure")
    tuplets = mei.findall(".//{*}tuplet[@num='3']")
    m4 = measures[3].findall(".//{*}tuplet[@num='3']")
    fourth = score.find("part/measure[4]")
    units = Fraction(fourth.xpath("(preceding::divisions | attributes/divisions)[last()]/text()")[0])
    m4_beats = [str(end) for _, _, _, _, end, _ in _lanes(fourth, units)]
    m31 = measures[30]
    chords = [len(t.findall("{*}chord")) for t in m31.findall(".//{*}tuplet")]
    toolkit = _toolkit()
    toolkit.loadData(compiled.bridge.mei.decode())
    mid = m31.get("{http://www.w3.org/XML/1998/namespace}id")
    svg = etree.fromstring(toolkit.renderToSVG(toolkit.getPageWithElement(mid)).encode())
    bracket_counts = [len(svg.xpath("//*[@id=$id]//*[@class=$name]", id=mid, name=name))
                      for name in ("tupletNum", "tupletBracket")]
    warnings = [x for x in sanitizer.sanitization_log if x.get("rhythm_warning")]
    (out / "audit.json").write_text(json.dumps(sanitizer.sanitization_log, indent=2), encoding="utf8")
    bars = sorted({x["measure_seq_idx"]+1 for x in warnings})
    tempo = score.xpath("//sound/@tempo")
    grace = len(score.xpath("//grace"))
    slashed = len(score.xpath('//grace[@slash="yes"]'))
    extra = [len(score.xpath(f'//measure[@number="{n}"]/attributes')) for n in (18, 36)]
    midi = (out / "output.mid").read_bytes()
    drift = max(compiled.max_error_ms, verify_sync(midi, sync))
    if not (len(ids) == len(score.xpath("//note")) == len(set(ids)) == 859
            and set(ids) == set(sync.musicxml_to_mei)
            and all(v in sync.mei_id_to_page for v in sync.musicxml_to_mei.values())
            and len(sync.events) == 807 and sync.ppqn == 960
            and tempo == ["88"] and slashed == grace == 23 and extra == [0, 0]
            and bars == [8, 10, 22, 32, 34, 38] and len(warnings) == 12
            and len(m4) == 4 and m4_beats == ["4", "4"] and len(tuplets) == 62
            and not score.xpath('//measure[@number="4"]//beam[@number="2"]')
            and chords == [3, 3] and bracket_counts == [2, 2] and float(drift) < .5):
        raise RuntimeError(f"Noir parity failed: {tempo=} {slashed=} {grace=} {extra=} "
                           f"M4={len(m4)} {chords=} {bracket_counts=} IDs={len(ids)} "
                           f"events={len(sync.events)}")
    return {
        "warnings": len(warnings), "measures": bars, "tempo": tempo, "grace": grace,
        "slash": slashed, "triplets": len(tuplets), "M4": len(m4), "M4_beats": m4_beats,
        "M31": chords, "brackets": bracket_counts, "extra_attributes": extra, "xsd": True,
        "ids": len(ids), "events": len(sync.events), "ppqn": sync.ppqn, "drift_ms": float(drift),
        "clean_sha256": digest(xml), "midi_sha256": digest(midi),
        "strict_sha256": digest((out/"output_strict.mid").read_bytes()),
    }


def profile(mode, python):
    before = mode == "before"
    settings = Settings(app_mode="local", homr_python_path=python)
    engine = HomrEngine(settings, persistent=not before, profile=True)
    omr = router.OMRRouter(settings, homr=engine)
    out = OUT / mode
    out.mkdir(parents=True, exist_ok=True)
    rows = [{} for _ in range(3)]
    timings = {}
    votes, scores = [], []
    triage = preprocess.triage_pdf
    prepare = preprocess._prepare_pdf_page
    recognize = omr._recognize
    verify = stitcher.verify_page

    def timed(row, name, fn, *args, **kwargs):
        start = perf_counter()
        result = fn(*args, **kwargs)
        row[name] = perf_counter()-start
        return result

    def render(*args, **kwargs):
        pages = triage(*args, **kwargs)
        try:
            while True:
                t = perf_counter()
                page = next(pages, None)
                if page is None:
                    return
                rows[page.index]["pdf_triage"] = perf_counter()-t
                yield page
                del page
        finally:
            pages.close()

    def cv(page):
        return timed(rows[page.index], "preprocess", prepare, page)

    def read(*args, **kwargs):
        raw = timed(row, "omr", recognize, *args, **kwargs)
        model = engine.last_profile.copy()
        if model.get("cache_hit"):
            raise RuntimeError("First pass must not use a cached page")
        model["other"] = row["omr"] - sum(model.values())
        row["model"] = model
        row["raw_sha256"] = digest(raw)
        return raw

    def verifier(*args, **kwargs):
        return timed(row, "cv_verifier", verify, *args, **kwargs)

    with ExitStack() as stack:
        stack.enter_context(patch.object(preprocess, "triage_pdf", render))
        stack.enter_context(patch.object(preprocess, "_prepare_pdf_page", cv))
        stack.enter_context(patch.object(omr, "_recognize", read))
        stack.enter_context(patch.object(stitcher, "verify_page", verifier))
        if before:
            stack.enter_context(patch.object(router, "heal_measures", lambda *_: None))
        start = perf_counter()
        for index, page in enumerate(preprocess.preprocess_pdf(PDF, prefetch=not before)):
            row = rows[index]
            t = perf_counter()
            scores.append(omr.recognize_page("profile", page, page_count=3, slash_votes=votes))
            row["fusion"] = perf_counter() - t - row["omr"] - row["cv_verifier"]
            print(f"{mode} p{index+1}  HOMR {row['omr']:.3f}s  {row['raw_sha256'][:12]}", flush=True)
            if index == 2 and not before:
                last = page
            del page
        raw = timed(timings, "stitch", stitcher.stitch_pages, scores, slash_votes=votes)
        sanitizer = DeterministicSanitizer()
        clean = timed(timings, "sanitizer", sanitizer.sanitize, raw)
        compiled = timed(timings, "compiler", DeterministicMidiCompiler().compile_clean,
                         clean, out, player=True, omr=True)
        timings["total"] = perf_counter()-start
        if not before:
            repeat = timed(rows[-1], "repeat", recognize, "repeat", last, "homr", 180, None)
            if digest(repeat) != rows[-1]["raw_sha256"] or not engine.last_profile.get("cache_hit"):
                raise RuntimeError("Repeated image did not reuse the identical export")
            speedup = rows[-1]["omr"]/rows[-1]["repeat"]
            print(f"p3 exact image replay outside total: {rows[-1]['repeat']:.4f}s ({speedup:.1f}x)")
            if speedup < 3:
                raise RuntimeError("Identical-page reuse did not meet 3x")
    for key in STAGES[:5]:
        timings[key] = sum(row[key] for row in rows)
    checks = validate(compiled, sanitizer)
    print("page", *MODEL)
    for i, row in enumerate(rows, 1):
        print(i, *(f"{row['model'].get(key, 0):.3f}" for key in MODEL))
    print(json.dumps(checks))
    data = {"pages": rows, "stages": timings, "checks": checks}
    (out/"report.json").write_text(json.dumps(data, indent=2), encoding="utf8")
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("before", "after", "compare"), default="compare")
    parser.add_argument("--python", type=Path, default=Settings().homr_python_path)
    args = parser.parse_args()
    if not args.python or not args.python.is_file():
        parser.error("Set HOMR_PYTHON_PATH or pass --python pointing to the HOMR venv")
    if args.mode == "compare":
        # Equal cold starts for OCR, Verovio, XSD and the HOMR interpreter.
        for mode in ("before", "after"):
            subprocess.run([sys.executable, __file__, "--mode", mode, "--python", args.python.absolute()],
                           cwd=ROOT, check=True)
        before, after = (json.loads((OUT/mode/"report.json").read_bytes())
                         for mode in ("before", "after"))
        if (before["checks"] != after["checks"] or
                [r["raw_sha256"] for r in before["pages"]] != [r["raw_sha256"] for r in after["pages"]]):
            raise RuntimeError("Noir outputs changed; compare the two reports")
        print("seconds             before     after   speedup")
        for stage in STAGES:
            a, b = before["stages"][stage], after["stages"][stage]
            print(f"{stage:<17} {a:8.3f}  {b:8.3f}  {a/b:.2f}x")
        print("Stage work overlaps; total is measured wall time. XML and MIDI parity passed.")
    else:
        result = profile(args.mode, args.python)
        for key in STAGES:
            print(f"{key:<17} {result['stages'][key]:8.3f}s")


if __name__ == "__main__":
    main()
