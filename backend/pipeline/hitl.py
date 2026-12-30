"""Version-scoped MusicXML edits. No renderer mutation or floating-point beats."""
import json
import unicodedata
from fractions import Fraction as Q
from typing import Annotated, Literal

from lxml import etree
from pydantic import AliasChoices, BaseModel, ConfigDict, Field

from backend.core.security import safe_parse_xml

from ._rhythm import voice_of
from ._structure import decimal_text
from .compiler import CompilerConfig, DeterministicMidiCompiler
from .ingestion import parse_musicxml
from .sanitizer import DeterministicSanitizer, _pitch, _SEMITONES, _set_ties, lyric_id

TYPES = {Q(4, 2**i): name for i, name in enumerate(
    ("whole", "half", "quarter", "eighth", "16th", "32nd", "64th"))}


class Edit(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    op: Literal["UPDATE_PITCH", "UPDATE_DURATION", "INSERT_NOTE", "INSERT_REST",
                "DELETE_EVENT", "TOGGLE_TIE", "UPDATE_LYRIC"] = Field(
                    validation_alias=AliasChoices("op", "type"))
    note_id: str = Field(min_length=1, max_length=512,
                         validation_alias=AliasChoices("note_id", "musicxml_note_id"))
    pitch: int | None = Field(default=None, ge=0, le=127)
    duration_q: int | Annotated[str, Field(pattern=r"^\d{1,4}(/\d{1,4})?$")] | None = None
    text: str | None = Field(default=None, max_length=1024)
    verse: Annotated[int, Field(ge=0, le=999)] | Annotated[str, Field(min_length=1, max_length=64)] = 1
    position: Literal["before", "after"] = "after"


def _insert(node, tag, before):
    el = etree.Element(tag)
    node.insert(next((i for i, child in enumerate(node) if child.tag in before), len(node)), el)
    return el


def _write_pitch(note, value):
    pitch = note.find("pitch")
    if pitch is None or value is None:
        raise ValueError("Cần chọn nốt có cao độ và nhập cao độ MIDI.")
    pitch.clear()
    octave, key = divmod(value, 12)
    etree.SubElement(pitch, "step").text = "CCDDEFFGGAAB"[key]
    if key in (1, 3, 6, 8, 10):
        etree.SubElement(pitch, "alter").text = "1"
    etree.SubElement(pitch, "octave").text = str(octave - 1)
    for accidental in note.findall("accidental"):
        note.remove(accidental)


def _write_duration(note, length, divisions):
    if note.find("grace") is not None or length not in TYPES:
        raise ValueError("Chọn trường độ từ tròn đến móc bốn cho nốt thường.")
    for child in list(note):
        if child.tag in ("dot", "time-modification", "beam"):
            note.remove(child)
    if (rest := note.find("rest")) is not None:
        rest.attrib.pop("measure", None)
    note.find("duration").text = decimal_text(length * divisions)
    kind = note.find("type")
    if kind is None:
        kind = _insert(note, "type", {"accidental", "stem", "notehead", "notehead-text",
                                      "staff", "notations", "lyric", "play", "listen"})
    kind.text = TYPES[length]


def _write_lyric(note, verse, text):
    if note.find("rest") is not None or text is None:
        raise ValueError("Chọn nốt để sửa lời.")
    line = next((item for i, item in enumerate(note.iterfind("lyric"), 1)
                 if item.get("number", str(i)) == str(verse)), None)
    if not text.strip():
        if line is not None:
            note.remove(line)
        return
    if line is None:
        line = _insert(note, "lyric", {"play", "listen"})
        line.set("number", str(verse))
    for child in list(line):
        if child.tag in ("text", "elision", "humming", "laughing") or (
                child.tag == "syllabic" and line.index(child) != 0):
            line.remove(child)
    token = _insert(line, "text", {"extend", "end-line", "end-paragraph", "footnote", "level"})
    token.text = unicodedata.normalize("NFC", text.strip())


def _chord(note):
    head = note
    while head.find("chord") is not None:
        head = head.getprevious()
    group = [head]
    for n in head.itersiblings():
        if n.tag != "note" or n.find("chord") is None:
            break
        group.append(n)
    return group


def _toggle(note):
    if not _pitch(note) or note.find("duration") is None:
        raise ValueError("Chọn nốt có cao độ để nối.")
    part = note.getparent().getparent()
    found = False
    target = None
    for n in part.iter("note"):
        if n is note:
            found = True
        if (not found or n is note or n.find("chord") is not None
                or voice_of(n) != voice_of(note) or n.find("grace") is not None):
            continue
        target = next((m for m in _chord(n) if _pitch(m) == _pitch(note)), None)
        break
    if target is None:
        raise ValueError("Nốt kế tiếp trong cùng bè phải có cùng cao độ.")
    enable = note.find("tie[@type='start']") is None
    for n, kind in ((note, "start"), (target, "stop")):
        kinds = {t.get("type") for t in n.findall("tie")}
        _set_ties(n, kinds | {kind} if enable else kinds - {kind})
        for mark in n.findall(f"notations/tied[@type='{kind}']"):
            mark.getparent().remove(mark)
        if enable:
            notation = n.find("notations")
            if notation is None:
                notation = _insert(n, "notations", {"lyric", "play", "listen"})
            etree.SubElement(notation, "tied", type=kind)


class VoiceTimeline:
    """Ripple edits through a voice run, preserving the next cursor reset and
    other voices' absolute onsets. ID lookup stays on the submitted revision.
    """
    def __init__(self, root, warnings=()):
        self.root = root
        self.notes = {}
        self.units = {}
        repairs = {(w["part_id"], w["measure_seq_idx"]): w["repair_count"]
                   for w in warnings if w.get("repair_count")}
        for part in root.iterfind("part"):
            divisions = Q(1)
            for i, bar in enumerate(part.iterfind("measure")):
                count = repairs.get((part.get("id"), i), 0)
                end = len(bar) - int(len(bar) > 0 and bar[-1].tag == "barline"
                                     and bar[-1].get("location", "right") == "right")
                if count:
                    del bar[end-count:end]
                for item in bar:
                    if item.tag == "attributes":
                        divisions = Q(item.findtext("divisions", str(divisions)))
                    elif item.tag in ("note", "backup", "forward"):
                        self.units[item] = divisions
                        if item.tag == "note":
                            self.notes[item.get("id")] = item

    def _shift(self, group, delta):
        if not delta:
            return
        for item in group[-1].itersiblings():
            if item.tag != "backup":
                continue
            # Preserve the exact cursor target even when divisions change.
            duration = item.find("duration")
            value = Q(duration.text) + delta * self.units[item]
            if not value:
                item.getparent().remove(item)
            else:
                item.tag = "backup" if value > 0 else "forward"
                duration.text = decimal_text(abs(value))
            break

    def apply(self, change: Edit):
        note = self.notes.get(change.note_id)
        if note is None or note.getparent() is None:
            raise ValueError("Không tìm thấy nốt trong phiên bản này.")
        units = self.units[note]
        group = _chord(note)
        head = group[0]
        previous = Q(head.findtext("duration", "0")) / self.units[head]
        if change.op == "UPDATE_PITCH":
            _write_pitch(note, change.pitch)
        elif change.op == "UPDATE_LYRIC":
            _write_lyric(note, change.verse, change.text)
        elif change.op == "TOGGLE_TIE":
            _toggle(note)
        elif change.op == "DELETE_EVENT":
            if len(group) == 1:
                self._shift(group, -previous)
            elif head is note:
                group[1].remove(group[1].find("chord"))
            note.getparent().remove(note)
        elif change.op == "UPDATE_DURATION":
            length = Q(change.duration_q or 0)
            for member in group:
                _write_duration(member, length, self.units[member])
            self._shift(group, length - previous)
        else:
            length = Q(1 if change.duration_q is None else change.duration_q)
            staff, voice = voice_of(note)
            new = etree.Element("note")
            if change.op == "INSERT_REST":
                etree.SubElement(new, "rest")
            else:
                etree.SubElement(new, "pitch")
                _write_pitch(new, change.pitch)
            for tag, value in (("duration", "1"), ("voice", voice), ("staff", staff)):
                etree.SubElement(new, tag).text = value
            _write_duration(new, length, units)
            self._shift(group, length)
            if change.position == "before":
                head.addprevious(new)
            else:
                group[-1].addnext(new)


def _written_pitch(note):
    if (pitch := _pitch(note)) is None:
        return None
    step, octave, alter = pitch
    return round(12 * (octave + 1) + _SEMITONES[step] + alter)


def compile_editor(clean, out, sanitizer, *, options, omr, regions, version=1):
    """Keep audit repairs and compiler options private. Send only display
    metadata to the player, including rests and tied continuations.
    """
    warnings = [w for w in sanitizer.sanitization_log if w.get("rhythm_warning")]
    state = dict(options=options, omr=omr, regions=regions, warnings=warnings)
    compiler = DeterministicMidiCompiler(CompilerConfig(**options))
    result = compiler.compile_clean(clean, out, score_version=version, player=True, omr=omr,
                                    private_stage=version > 1,
                                    editor=lambda bridge, sync: _events(clean, bridge, sync, warnings, regions))
    (out / "edit.json").write_text(json.dumps(state), encoding="utf8")
    return result


def _events(clean, bridge, sync, warnings, regions):
    issues = {(w["part_id"], w["measure_seq_idx"], w["staff"], w["voice"]) for w in warnings}
    mei = safe_parse_xml(bridge.mei)
    measures = [m.get("{http://www.w3.org/XML/1998/namespace}id") for m in mei.iter("{*}measure")]
    events = []
    timeline = VoiceTimeline(parse_musicxml(clean), warnings)
    used_words = set()
    for nid, note in timeline.notes.items():
        bar = note.getparent()
        pid = bar.getparent().get("id")
        key = bridge.keys.get(nid)
        if key is None:
            continue
        index = key.measure_seq_idx
        staff, voice = voice_of(note)
        location = regions.get(pid, [])
        region = location[index] if index < len(location) else None
        source = {k: v for k, v in region.items() if k != "words"} if region else None
        lines = []
        for i, line in enumerate(note.iterfind("lyric"), 1):
            verse = line.get("number", str(i))
            text = "".join(t.text or "" for t in line.iterfind("text"))
            syl = sync.lyric_id_to_mei_syl_id.get(lyric_id(nid, verse))
            suspect = not text.strip() or "�" in text or any(unicodedata.category(c) == "Co" for c in text)
            word = next((w for w in (region or {}).get("words", ())
                         if w["text"] == text and (region["preview"], tuple(w["source_bbox"])) not in used_words), None)
            token_region = None
            if word:
                used_words.add((region["preview"], tuple(word["source_bbox"])))
                suspect |= word["text_warning"]
                token_region = dict(preview=region["preview"], source_bbox=word["source_bbox"])
            lines.append(dict(verse=verse, text=text, mei_syl_id=syl, text_warning=suspect,
                              source=token_region))
        events.append(dict(note_id=nid, mei_xml_id=sync.musicxml_to_mei.get(nid),
                           measure=bar.get("number"), measure_id=measures[index],
                           staff=staff, voice=voice, pitch=_written_pitch(note),
                           rest=key.is_rest, grace=key.is_grace, lyrics=lines,
                           duration_q=str(Q(note.findtext("duration", "0")) / timeline.units[note]),
                           rhythm_warning=(pid, index, staff, voice) in issues,
                           source=source))
    sync.warnings.extend(sorted({f"rhythm_warning:{e['measure_id']}" for e in events if e["rhythm_warning"]}))
    sync.warnings.extend(f"text_warning:{line['mei_syl_id']}" for e in events for line in e["lyrics"]
                         if line["text_warning"] and line["mei_syl_id"])
    return events


def recompile(xml, source, destination, version, changes):
    state = json.loads((source / "edit.json").read_bytes())
    timeline = VoiceTimeline(parse_musicxml(xml), state.pop("warnings"))
    for change in changes:
        timeline.apply(change)
    sanitizer = DeterministicSanitizer()
    clean = sanitizer.sanitize(etree.tostring(timeline.root, encoding="UTF-8"))
    return compile_editor(clean, destination, sanitizer, version=version, **state)
