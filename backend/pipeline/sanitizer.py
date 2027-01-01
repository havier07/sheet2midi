"""Deterministic, offline MusicXML 4.0 normalization. One sanitizer per job."""
import logging
import re
from collections import Counter, defaultdict
from fractions import Fraction
from pathlib import Path
from threading import Lock
from unicodedata import category

from lxml import etree

from ._rhythm import Measure, RhythmEvidence, audit, notation, repair_rhythm, voice_of
from ._structure import expand_measures
from .ingestion import parse_musicxml

_SCHEMA_DIR = Path(__file__).resolve().parents[1] / "schemas" / "musicxml40"
_schema: etree.XMLSchema | None = None
_schema_lock = Lock()


class LocalXsdResolver(etree.Resolver):
    """Allow only the two imports used by the bundled W3C schema."""

    def resolve(self, url, public_id, context):
        name = url.rsplit("/", 1)[-1]
        if name not in ("xml.xsd", "xlink.xsd"):
            raise OSError(f"Unexpected XSD import: {url}")
        return self.resolve_filename(str(_SCHEMA_DIR / name), context)


def get_musicxml40_schema() -> etree.XMLSchema:
    """Compile once per process, even on concurrent cold starts."""
    global _schema
    with _schema_lock:
        if _schema is None:
            parser = etree.XMLParser(resolve_entities=False, load_dtd=False, no_network=True)
            parser.resolvers.add(LocalXsdResolver())
            root = etree.fromstring((_SCHEMA_DIR / "musicxml.xsd").read_bytes(), parser)
            _schema = etree.XMLSchema(root)
        return _schema


def lyric_id(note_id: str, verse: str | int) -> str:
    return f"lyr_{note_id}_v{verse}"


_SEMITONES = dict(zip("CDEFGAB", (0, 2, 4, 5, 7, 9, 11)))
_ACCIDENTALS = {
    -3: "triple-flat", -2: "flat-flat", -1: "flat", 0: "natural", 1: "sharp",
    2: "double-sharp", 3: "triple-sharp", Fraction(-1, 2): "quarter-flat",
    Fraction(1, 2): "quarter-sharp", Fraction(-3, 2): "three-quarters-flat",
    Fraction(3, 2): "three-quarters-sharp",
}


def _pitch(note):
    pitch = note.find("pitch")
    if pitch is None:
        return None
    return (pitch.findtext("step"), int(pitch.findtext("octave")),
            Fraction(pitch.findtext("alter", "0")))


def _noise(text: str) -> bool:
    text = text.strip()
    if not text or "\ufffd" in text:
        return True
    # Keep multilingual letters, dynamics, musical symbols, breaths and caesuras.
    if any(c.isalnum() or category(c) == "So" for c in text):
        return False
    return len(text) >= 3 and text not in {"...", "///", "---"}


def _remove(node):
    parent = node.getparent()
    parent.remove(node)
    while not len(parent) and parent.tag in ("notations", "ornaments", "direction-type"):
        node, parent = parent, parent.getparent()
        parent.remove(node)


def repair_omr(root, evidence: RhythmEvidence):
    """Use page-local hints before stitching changes IDs, measures and divisions."""
    homr = any((n.text or "").lower().startswith("homr") for n in root.iter("software"))
    log = []
    for part in root.iterfind("part"):
        repair_rhythm(part, evidence, log, homr=homr)
    for item in log:
        logging.getLogger(__name__).info("%s measure=%s", item["action"], item["measure"])
    return log


def _chord_tuplets(bar):
    # Verovio opens tuplets on the chord leader. Deduplicate *before*
    # spanner pairing, otherwise the last duplicate start replaces the first.
    head = None
    seen = set()
    for note in bar.iterchildren("note", "backup", "forward"):
        if note.tag != "note":
            head = None
            continue
        if note.find("chord") is None or head is None or voice_of(note) != voice_of(head):
            head = note
            seen.clear()
        for mark in note.findall("notations/tuplet"):
            key = mark.get("type"), mark.get("number", "1")
            if key in seen:
                _remove(mark)
                continue
            seen.add(key)
            if note is not head:
                _remove(mark)
                notation(head).append(mark)
            if head.findtext("type") in {"quarter", "half", "whole"} and head.find("beam") is None:
                mark.set("number", key[1])
                mark.set("bracket", mark.get("bracket", "yes"))


class MusicalSanityFilter:
    def __init__(self):
        self.sanitization_log: list[dict] = []

    def record(self, node, action, **details):
        bar = next(node.iterancestors("measure"), None)
        self.sanitization_log.append({
            "action": action, "tag": node.tag,
            "measure": bar.get("number") if bar is not None else None, **details,
        })

    def _drop_pitch(self, note, midi):
        self.record(note, "pitch_out_of_range", midi=str(midi))
        following = note.getnext()
        if note.find("chord") is not None or note.find("grace") is not None:
            _remove(note)
        elif following is not None and following.find("chord") is not None:
            following.remove(following.find("chord"))
            _remove(note)
        else:
            # Keep the cursor movement, even for an isolated invalid pitch.
            replacement = etree.Element("note", {"print-object": "no"})
            etree.SubElement(replacement, "rest")
            for tag in ("duration", "voice", "staff"):
                child = note.find(tag)
                if child is not None:
                    replacement.append(child)
            note.getparent().replace(note, replacement)

    def _clean_note(self, note):
        if note.find("grace") is not None:
            for tie in note.findall("tie") + note.findall("notations/tied"):
                self.record(tie, "grace_tie_removed")
                _remove(tie)
        pitch = _pitch(note)
        if pitch:
            step, octave, alter = pitch
            midi = 12 * (octave + 1) + _SEMITONES[step] + alter
            if not 0 <= midi <= 127:
                self._drop_pitch(note, midi)
                return
        if note.get("size") == "cue":
            del note.attrib["size"]
            if note.find("cue") is None:
                note.insert(int(note.find("grace") is not None), etree.Element("cue"))
        for mod in note.findall("time-modification"):
            try:
                actual = int(mod.findtext("actual-notes", "0"))
                normal = int(mod.findtext("normal-notes", "0"))
            except ValueError:
                actual = normal = 0
            if min(actual, normal) <= 0 or actual == normal == 1:
                self.record(mod, "invalid_time_modification")
                note.remove(mod)
        if note.find("rest") is not None or note.find("cue") is not None:
            for tie in note.findall("tie"):
                self.record(tie, "orphan_symbol")
                note.remove(tie)

    def _directions(self, bar):
        for direction in bar.findall("direction"):
            for words in direction.findall("direction-type/words"):
                if _noise(words.text or ""):
                    self.record(words, "ocr_noise", text=words.text)
                    _remove(words)
            if direction.find("direction-type") is None:
                sound = direction.find("sound")
                if sound is not None:
                    direction.addprevious(sound)
                bar.remove(direction)

    def _spanners(self, part):
        active = {}
        tags = {"slur", "tuplet", "tremolo", "glissando", "slide", "wavy-line",
                "wedge", "octave-shift", "bracket", "dashes", "beam"}
        for mark in list(part.iter(*tags)):
            kind = mark.text if mark.tag == "beam" else mark.get("type")
            scope = ()
            if mark.tag == "octave-shift":
                direction = next(mark.iterancestors("direction"), None)
                if direction is not None:
                    scope = (direction.findtext("staff", "1"),)
            if mark.tag in {"beam", "tuplet", "tremolo"}:
                note = next(mark.iterancestors("note"), None)
                if note is not None:
                    scope = voice_of(note)
            key = mark.tag, mark.get("number", "1"), scope
            if kind in ("start", "begin", "crescendo", "diminuendo", "up", "down"):
                if key in active:
                    self.record(active[key], "orphan_symbol")
                    _remove(active[key])
                active[key] = mark
            elif kind in ("stop", "end", "continue"):
                if key not in active:
                    self.record(mark, "orphan_symbol")
                    _remove(mark)
                elif kind != "continue":
                    del active[key]
        for mark in active.values():
            self.record(mark, "orphan_symbol")
            _remove(mark)

    def apply(self, part):
        for bar in part.iterfind("measure"):
            previous = None
            for item in list(bar):
                if item.tag in ("backup", "forward"):
                    previous = None
                elif item.tag == "note":
                    if previous is None and (chord := item.find("chord")) is not None:
                        self.record(chord, "orphan_symbol")
                        item.remove(chord)
                    self._clean_note(item)
                    previous = item
                elif item.tag in ("tie", "tied", "slur", "beam", "accidental",
                                  "notations", "lyric", "articulations", "ornaments"):
                    self.record(item, "orphan_symbol")
                    bar.remove(item)
            _chord_tuplets(bar)
        self._spanners(part)
        for bar in part.iterfind("measure"):
            self._directions(bar)


def _sync_tied(note, kinds):
    """Close the incoming arc before opening the outgoing one in Verovio."""
    ordered = [kind for kind in ("stop", "start") if kind in kinds]
    marks = [m for m in note.findall("notations/tied") if m.get("type") in ("start", "stop")]
    if [m.get("type") for m in marks] == ordered:
        return
    if len(marks) == 2 and [m.get("type") for m in reversed(marks)] == ordered:
        marks[0].addprevious(marks[1])
        return
    existing = {m.get("type"): m for m in marks}
    for mark in marks:
        _remove(mark)
    for kind in ordered:
        mark = existing.get(kind)
        if mark is None:
            mark = etree.Element("tied", type=kind)
        notation(note).append(mark)


def _set_ties(note, kinds):
    """Keep sound and notation in the same order, respecting their XSD slots."""
    existing = {el.get("type"): el for el in note.findall("tie")}
    for tie in note.findall("tie"):
        note.remove(tie)
    if note.find("grace") is not None:
        return
    anchor = note.find("duration")
    if anchor is None:
        anchor = note.find("pitch")
    for kind in ("stop", "start"):
        if kind in kinds:
            tie = existing.get(kind)
            if tie is None:
                tie = etree.Element("tie", type=kind)
            anchor.addnext(tie)
            anchor = tie
    _sync_tied(note, kinds)


def _clean_tie_pair(start, stop, sanity):
    # Only adjacent, matched pitches reach here. Preserve legitimate outer
    # slurs, and let the engraver choose a side when the endpoints disagree.
    a = start.find("notations/tied[@type='start']")
    b = stop.find("notations/tied[@type='stop']")
    sides = {side for m in (a, b) for side in
             (m.get("placement"), {"over": "above", "under": "below"}.get(m.get("orientation")))
             if side}
    if len(sides) > 1:
        for m in (a, b):
            m.attrib.pop("placement", None)
            m.attrib.pop("orientation", None)
    ends = {m.get("number", "1"): m for m in stop.findall("notations/slur[@type='stop']")}
    for mark in start.findall("notations/slur[@type='start']"):
        end = ends.get(mark.get("number", "1"))
        if end is not None:
            sanity.record(mark, "duplicate_tie_slur_removed")
            _remove(mark)
            _remove(end)


def _tie_events(bar, sanity):
    leaders = {}
    for onset, note in bar.events:
        if note.tag != "note" or note.find("cue") is not None or note.find("grace") is not None:
            continue
        pitch = _pitch(note)
        if pitch is None:
            continue
        key = (*voice_of(note), pitch)
        leader, kinds = leaders.setdefault((onset, key), (note, set()))
        for mark in note.findall("tie") + note.findall("notations/tied"):
            tag = mark.tag, mark.get("type")
            if tag in kinds:
                sanity.record(mark, "duplicate_tie_removed")
                _remove(mark)
            elif note is not leader:
                # Retain a unique endpoint even if only the duplicate pitch
                # carried it. The leader can be both a stop and a new start.
                _remove(mark)
                if mark.tag == "tie":
                    leader.find("duration").addnext(mark)
                else:
                    notation(leader).append(mark)
            kinds.add(tag)
    for (onset, key), (leader, _) in leaders.items():
        yield onset, leader, key


def _ties(bars: list[Measure], sanity: MusicalSanityFilter, *, linear=True):
    # Match each pitch independently. A close on one chord member must not
    # consume the pending starts on the other pitches or on another staff.
    previous = {}
    pending = {}
    confirmed = defaultdict(set)
    pairs = []
    for bar in bars:
        for onset, note, key in _tie_events(bar, sanity):
            marks = note.findall("tie") + note.findall("notations/tied")
            kinds = {mark.get("type") for mark in marks} & {"start", "stop"}
            if not linear:
                if kinds:
                    _set_ties(note, kinds)
                continue
            prior = None
            if key in previous:
                old_bar, old_note = previous[key]
                end = old_bar.end_at.get(old_note)
                same_bar = old_bar is bar and end == onset
                across = (old_bar.index + 1 == bar.index and onset == 0
                          and end == old_bar.ends.get(voice_of(note)))
                if same_bar or across:
                    prior = old_note
            if prior is not None and (prior in pending or "stop" in kinds):
                pending.pop(prior, None)
                confirmed[prior].add("start")
                confirmed[note].add("stop")
                pairs.append((prior, note))
            elif "stop" in kinds:
                for mark in marks:
                    if mark.get("type") == "stop":
                        sanity.record(mark, "orphan_symbol")
                        _remove(mark)
            if "start" in kinds:
                pending[note] = None
            previous[key] = bar, note
    for note in pending:
        for mark in note.findall("tie[@type='start']") + note.findall("notations/tied[@type='start']"):
            sanity.record(mark, "orphan_symbol")
            _remove(mark)
        # Keep the audible open end for S1B in the standard MusicXML slot.
        marks = notation(note)
        if marks.find("tied[@type='let-ring']") is None:
            etree.SubElement(marks, "tied", type="let-ring")
    # Do not synthesize a second orphan when only one source mark existed.
    for note, kinds in confirmed.items():
        _set_ties(note, kinds)
    for start, stop in pairs:
        _clean_tie_pair(start, stop, sanity)


def _signature(key):
    fifths = int(key.findtext("fifths", "0"))
    values = defaultdict(Fraction)
    order = "FCGDAEB" if fifths >= 0 else "BEADGCF"
    cycles, extra = divmod(abs(fifths), 7)
    for i, step in enumerate(order):
        values[step] = (1 if fifths >= 0 else -1) * (cycles + int(i < extra))
    for step, alter in zip(key.findall("key-step"), key.findall("key-alter"), strict=True):
        values[step.text] = Fraction(alter.text)
    return dict(values)


def _accidentals(bars):
    signatures = {}
    for bar in bars:
        state = {}
        for _, item in bar.events:
            if item.tag == "attributes":
                for key in item.iterfind("key"):
                    staff = key.get("number", "*")
                    if staff == "*":
                        signatures.clear()
                        state.clear()
                    else:
                        state.pop(staff, None)
                    signatures[staff] = _signature(key)
                continue
            pitch = _pitch(item)
            if pitch is None:
                continue
            step, octave, alter = pitch
            staff = voice_of(item)[0]
            signature = signatures.get(staff, signatures.get("*", {}))
            local = state.setdefault(staff, {})
            old = local.get((step, octave), signature.get(step, 0))
            # A tie across a barline carries the pitch only for its continuation.
            if item.find("tie[@type='stop']") is not None:
                continue
            if alter != old and item.find("accidental") is None:
                mark = etree.Element("accidental")
                mark.text = _ACCIDENTALS.get(alter, "other")
                index = next((i for i, child in enumerate(item) if child.tag in {
                    "time-modification", "stem", "notehead", "notehead-text",
                    "staff", "beam", "notations", "lyric", "play", "listen",
                }), len(item))
                item.insert(index, mark)
            local[step, octave] = alter


class DeterministicSanitizer:
    """Return validated XML bytes. Keep playback flags and audit data off the XML."""

    def __init__(self):
        self.sanitization_log: list[dict] = []
        self.cue_note_ids: set[str] = set()
        self.ossia_note_ids: set[str] = set()
        self.ossia_staves: set[tuple[str, str]] = set()
        self.lyric_ids: set[str] = set()

    @property
    def rhythm_warning(self):
        return any(entry.get("rhythm_warning") for entry in self.sanitization_log)

    def _identify(self, part):
        part_id = part.get("id")
        staff_types = {}
        for index, bar in enumerate(part.iterfind("measure")):
            counts = Counter()
            for item in bar:
                if item.tag == "attributes":
                    for info in item.iterfind("staff-details"):
                        kind = info.findtext("staff-type")
                        if kind:
                            staff = info.get("number", "1")
                            staff_types[staff] = kind
                            if kind == "ossia":
                                self.ossia_staves.add((part_id, staff))
                if item.tag != "note":
                    continue
                staff, voice = voice_of(item)
                label = re.sub(r"[^\w.-]", lambda m: f"_{ord(m[0]):x}_", voice)
                idx = counts[staff, label]
                counts[staff, label] += 1
                note_id = f"n_{part_id}_m{index}_s{staff}_v{label}_{idx:04d}"
                item.set("id", note_id)
                if item.find("cue") is not None or staff_types.get(staff) == "cue":
                    self.cue_note_ids.add(note_id)
                if staff_types.get(staff) == "ossia":
                    self.ossia_note_ids.add(note_id)
                for i, lyric in enumerate(item.iterfind("lyric"), 1):
                    self.lyric_ids.add(lyric_id(note_id, lyric.get("number", str(i))))

    def sanitize(self, xml: bytes | str, *, omr=False) -> bytes:
        root = parse_musicxml(xml.encode("utf-8") if isinstance(xml, str) else xml)
        sanity = MusicalSanityFilter()
        self.sanitization_log = sanity.sanitization_log
        if omr:
            # Detached OMR exports without a raster can still use exact repair.
            self.sanitization_log.extend(repair_omr(root, RhythmEvidence()))
        self.cue_note_ids.clear()
        self.ossia_note_ids.clear()
        self.ossia_staves.clear()
        self.lyric_ids.clear()
        # A linear pass cannot infer predecessors at alternate endings, even
        # when the ending is marked only in another part. Match after routing.
        has_voltas = root.find(".//barline/ending") is not None
        for part in root.iterfind("part"):
            expand_measures(part)
            sanity.apply(part)
            bars = audit(part, self.sanitization_log)
            _ties(bars, sanity, linear=not has_voltas)
            _accidentals(bars)
            self._identify(part)
        get_musicxml40_schema().assertValid(root)
        return etree.tostring(root, encoding="UTF-8", xml_declaration=True)
