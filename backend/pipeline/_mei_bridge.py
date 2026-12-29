"""Join independently indexed MusicXML and Verovio MEI notation, before repeats."""
from collections import Counter, defaultdict
from copy import deepcopy
from dataclasses import dataclass
from fractions import Fraction as Q
from importlib.resources import files
from math import lcm
import re
from threading import local
from typing import NamedTuple

from lxml import etree

from backend.core.security import safe_parse_xml
from ._rhythm import _set_voice
from .ingestion import parse_musicxml
from .sanitizer import _SEMITONES, lyric_id
from .unfolder import _read_part

_ID = "{http://www.w3.org/XML/1998/namespace}id"
_MEI = "{http://www.music-encoding.org/ns/mei}"
_local = local()
_VALUES = {Q(4, 2**i): name for i, name in enumerate(
    ("whole", "half", "quarter", "eighth", "16th", "32nd", "64th", "128th", "256th"))}
_ACCIDENTAL = {
    "s": 1, "f": -1, "ss": 2, "x": 2, "ff": -2, "ts": 3, "tf": -3,
    "1qs": Q(1, 2), "1qf": Q(-1, 2), "3qs": Q(3, 2), "3qf": Q(-3, 2),
    "su": Q(1, 2), "fu": Q(-1, 2), "sd": Q(3, 2), "fd": Q(-3, 2),
}


class StructuralKey(NamedTuple):
    part_idx: int
    measure_seq_idx: int
    staff_num: int
    per_staff_layer_rank: int
    onset_fraction: Q
    is_grace: bool
    grace_seq_idx: int
    is_rest: bool
    pitch_or_unpitched_key: int | None
    chord_pitch_rank: int


@dataclass(frozen=True)
class Bridge:
    mei: bytes
    keys: dict[str, StructuralKey]
    mei_ids: dict[str, str]
    mei_syl_ids: dict[str, str]
    mei_id_to_page: dict[str, int]


def _toolkit():
    if not hasattr(_local, "toolkit"):
        import verovio
        tk = verovio.toolkit(False)
        if not tk.setResourcePath(str(files("verovio") / "data")):
            raise RuntimeError("Verovio resources unavailable")
        _local.toolkit = tk
    return _local.toolkit


def _voice_order(name):
    return (int(name) if name.isdecimal() else 0, name)


def _prepare(root):
    """Use a private rendering copy. Verovio has one ppq per staff, even
    when divisions change within a measure. Preserve every cursor movement."""
    render = deepcopy(root)
    for part in render.iterfind("part"):
        # MusicXML voice is a string. Verovio parses a number and collapses
        # labels such as "alto" and "tenor" onto the same layer.
        voices = {"1", *(v.text for v in part.iter("voice") if v.text)}
        if any(not v.isdecimal() or not int(v) for v in voices):
            numbers = {name: str(i) for i, name in enumerate(sorted(voices, key=_voice_order), 1)}
            for v in part.iter("voice"):
                v.text = numbers[v.text or "1"]
            for note in part.iter("note"):
                if note.find("voice") is None:
                    _set_voice(note, numbers["1"])
        div = Q(1)
        values, units = [], 1
        for bar in part.iterfind("measure"):
            for item in bar:
                if item.tag == "attributes":
                    div = Q(item.findtext("divisions", str(div)))
                for field in item.iter("duration", "offset"):
                    length = Q(field.text) / div
                    values.append((field, length))
                    units = lcm(units, length.denominator)
                if item.tag != "note":
                    continue
                # Never rely on a source xml:id surviving an importer.
                item.attrib.pop("id", None)
                if item.find("type") is None and item.find("rest[@measure='yes']") is None:
                    duration = Q(item.findtext("duration", "0")) / div
                    name = "eighth" if item.find("grace") is not None else _VALUES.get(duration)
                    if name:
                        kind = etree.Element("type")
                        kind.text = name
                        index = next((i for i, child in enumerate(item) if child.tag in {
                            "dot", "accidental", "time-modification", "stem", "notehead", "staff",
                            "beam", "notations", "lyric", "play", "listen"}), len(item))
                        item.insert(index, kind)
        if units > 2**31-1:
            raise ValueError("E402: Verovio PPQ exceeds integer range")
        first = part.find("measure")
        if first.find("attributes/divisions") is None:
            attr = etree.Element("attributes")
            etree.SubElement(attr, "divisions").text = str(units)
            first.insert(0, attr)
        for field in part.iter("divisions"):
            field.text = str(units)
        for field, length in values:
            field.text = str(int(length * units))
    return etree.tostring(render, encoding="unicode")


def _index(rows):
    """Each row is a chord member or standalone symbol. Number layers
    separately on each staff, then rank simultaneous pitches bottom-up."""
    voices, groups = defaultdict(set), defaultdict(list)
    for location, voice, onset, grace, seq, rest, pitch, node in rows:
        voices[location].add(voice)
        groups[location, voice, onset, grace, seq].append((pitch, rest, node))

    ranks = {loc: {v: i for i, v in enumerate(sorted(names, key=_voice_order), 1)}
             for loc, names in voices.items()}
    result = {}
    for (loc, voice, onset, grace, seq), chord in groups.items():
        chord.sort(key=lambda row: row[0] if row[0] is not None else -1)
        for rank, (pitch, rest, node) in enumerate(chord):
            key = StructuralKey(*loc, ranks[loc][voice], onset, grace, seq, rest, pitch, rank)
            if key in result:
                raise ValueError(f"E402: non-unique key {key}")
            result[key] = node
    return result


def _source_pitch(node, drums):
    step = node.findtext("pitch/step")
    if step:
        return (12 * (1 + int(node.findtext("pitch/octave"))) + _SEMITONES[step]
                + int(Q(node.findtext("pitch/alter", "0"))))
    if node.find("unpitched") is not None:
        ref = node.find("instrument")
        if ref is not None and ref.get("id") in drums:
            return drums[ref.get("id")]
        return _display_pitch(node.findtext("unpitched/display-step", "E"),
                              int(node.findtext("unpitched/display-octave", "4")))
    return None


def _display_pitch(step, octave):
    return 12 * (1 + octave) + _SEMITONES[step]


def _source(root):
    drums = {item.get("id"): int(item.findtext("midi-unpitched"))-1
             for item in root.iterfind("part-list/score-part/midi-instrument")
             if item.findtext("midi-unpitched")}
    staffs, rows = [], []
    for pi, part in enumerate(root.iterfind("part")):
        count = max([1, *(int(s.text) for s in part.iter("staves", "staff"))])
        staffs.extend((pi, n+1) for n in range(count))
        for bar in _read_part(part, include_silent=True):
            grace_counts = Counter()
            for e in bar.events:
                if e.node.tag != "note":
                    continue
                loc = (pi, bar.index, int(e.staff))
                group = e.staff, e.voice, e.onset_q
                grace = e.node.find("grace") is not None
                if grace and e.node.find("chord") is None:
                    grace_counts[group] += 1
                rows.append((loc, e.voice, e.onset_q, grace, grace_counts[group] if grace else 0,
                             e.node.find("rest") is not None, _source_pitch(e.node, drums), e.node))
    return _index(rows), staffs


def _mei_pitch(node):
    if node.get("pname"):
        acc = node.find(_MEI + "accid")
        value = node.get("accid.ges") or node.get("accid")
        if acc is not None:
            value = acc.get("accid") or acc.get("accid.ges") or value
        octave = int(node.get("oct.ges", node.get("oct")))
        return _display_pitch(node.get("pname").upper(), octave) + int(_ACCIDENTAL.get(value, 0))
    if node.get("pnum"):
        return int(node.get("pnum"))
    if node.tag == _MEI + "note":
        octave, step = divmod(int(node.get("loc", "0")) + 2, 7)
        return _display_pitch("CDEFGAB"[step], 4 + octave)
    return None


def _tokens(layer):
    for node in layer:
        if node.tag in {_MEI + name for name in ("note", "rest", "mRest", "chord", "space", "mSpace")}:
            yield node
        elif len(node):
            yield from _tokens(node)


def _target(root, staffs, source):
    ppq = {}
    for item in root.iter(_MEI + "staffDef"):
        if item.get("ppq"):
            ppq[int(item.get("n"))] = Q(item.get("ppq"))
    expected_spaces = {(k.part_idx, k.measure_seq_idx, k.staff_num, k.onset_fraction)
                       for k, node in source.items() if k.is_rest and node.get("print-object") == "no"}
    rows = []
    for mi, measure in enumerate(root.iter(_MEI + "measure")):
        for staff in measure.iterfind(_MEI + "staff"):
            number = int(staff.get("n"))
            for layer in staff.iterfind(_MEI + "layer"):
                voice = layer.get("n", "1")
                cursor = Q(0)
                counts = Counter()
                for token in _tokens(layer):
                    grace = "grace" in token.attrib
                    if grace:
                        counts[cursor] += 1
                    members = token.findall(_MEI + "note") if token.tag == _MEI + "chord" else [token]
                    for member in members:
                        actual = int(member.get("staff", token.get("staff", number)))
                        pi, local_staff = staffs[actual-1]
                        loc = (pi, mi, local_staff)
                        if token.tag in (_MEI + "space", _MEI + "mSpace") and (
                                *loc, cursor) not in expected_spaces:
                            continue  # layout spacer created by <forward>
                        rows.append((loc, voice, cursor, grace, counts[cursor] if grace else 0,
                                     member.tag != _MEI + "note", _mei_pitch(member), member))
                    if not grace:
                        if token.get("dur.ppq"):
                            cursor += Q(token.get("dur.ppq")) / ppq.get(number, Q(1))
                        elif token.get("dur", "").isdecimal():
                            dots = int(token.get("dots", 0))
                            cursor += Q(4, int(token.get("dur"))) * (2 - Q(1, 2**dots))
    return _index(rows)


def _normalize_mei(raw):
    root = safe_parse_xml(raw.encode("utf-8"))
    if root.tag != _MEI + "mei":
        raise ValueError("E402: invalid MEI document")
    # Serialize the root alone, without Verovio's development-schema PIs.
    root.set("meiversion", "5.1")
    for app in root.iter(_MEI + "application"):
        app.attrib.pop("isodate", None)
        if app.get("version"):
            app.set("version", app.get("version").split("[")[0])
    return root


def build_bridge(xml: bytes) -> Bridge:
    root = parse_musicxml(xml)
    source, staffs = _source(root)
    toolkit = _toolkit()
    toolkit.resetXmlIdSeed(42)
    if not toolkit.loadData(_prepare(root)):
        raise ValueError("E402: Verovio rejected MusicXML")
    mei = _normalize_mei(toolkit.getMEI())
    target = _target(mei, staffs, source)
    if source.keys() != target.keys():
        missing = next((k for k in source if k not in target), None)
        extra = next((k for k in target if k not in source), None)
        raise ValueError(f"E402: structural mismatch, missing {missing}, unexpected {extra}")
    ids, keys, syllables = {}, {}, {}
    used_verses = set()
    for key, note in source.items():
        rendered = target[key]
        nid = note.get("id")
        ids[nid] = rendered.get(_ID)
        keys[nid] = key
        verses = rendered.findall(_MEI + "verse")
        if rendered.getparent().tag == _MEI + "chord":
            verses.extend(rendered.getparent().findall(_MEI + "verse"))
        verses = [v for v in verses if v not in used_verses]
        for i, line in enumerate(note.iterfind("lyric"), 1):
            number = line.get("number", str(i))
            if not line.findall("text"):
                continue
            text = "".join(s.text or "" for s in line.iterfind("text"))
            candidates = [v for v in verses if text == "".join(
                "".join(s.itertext()) for s in v.iter(_MEI + "syl"))] or verses
            verse = next((v for v in candidates if v.get("n") == number),
                         candidates[0] if candidates else None)
            syl = None if verse is None else verse.find(_MEI + "syl")
            if syl is None or not syl.get(_ID):
                raise ValueError(f"E402: missing syllable for {nid} verse {number}")
            verses.remove(verse)
            used_verses.add(verse)
            lid = lyric_id(nid, number)
            if lid in syllables:
                raise ValueError(f"E402: duplicate {lid}")
            syllables[lid] = syl.get(_ID)
    if (len(ids) != len(source) or None in ids.values() or len(set(ids.values())) != len(source)
            or len(set(syllables.values())) != len(syllables)):
        raise ValueError("E402: IDs are not bijective")
    data = etree.tostring(mei, encoding="UTF-8", xml_declaration=True)
    if not toolkit.loadData(data.decode("utf-8")) or toolkit.getPageCount() < 1:
        raise ValueError("E402: unrenderable MEI")
    svg = safe_parse_xml(toolkit.renderToSVG(1).encode("utf-8"))
    width = re.fullmatch(r"(\d+(?:\.\d+)?)(?:px)?", svg.get("width", ""))
    if not width or Q(width[1]) <= 0:
        raise ValueError("E402: invalid SVG width")
    pages = {}
    for name in (*ids.values(), *syllables.values()):
        page = toolkit.getPageWithElement(name)
        if not 1 <= page <= toolkit.getPageCount():
            raise ValueError(f"E402: cannot locate {name} on a page")
        pages[name] = page
    return Bridge(data, keys, ids, syllables, pages)
