"""Version-scoped MusicXML edits. No renderer mutation or floating-point beats."""
import json
import unicodedata
from copy import deepcopy
from fractions import Fraction as Q
from typing import Annotated, Literal

from lxml import etree
from pydantic import AliasChoices, BaseModel, ConfigDict, Field

from backend.core.security import safe_parse_xml

from ._rhythm import _meter, _set_voice, voice_of
from ._structure import decimal_text
from .compiler import CompilerConfig, DeterministicMidiCompiler
from .ingestion import parse_musicxml
from .sanitizer import DeterministicSanitizer, _pitch, _SEMITONES, _set_ties, lyric_id

TYPES = {Q(4, 2**i): name for i, name in enumerate(
    ("whole", "half", "quarter", "eighth", "16th", "32nd", "64th"))}


class Edit(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    op: Literal["UPDATE_PITCH", "UPDATE_DURATION", "INSERT_NOTE", "INSERT_REST",
                "DELETE_EVENT", "TOGGLE_TIE", "UPDATE_LYRIC", "SET_ACCIDENTAL",
                "ENHARMONIC", "TOGGLE_DOT", "ADD_CHORD_MEMBER", "TOGGLE_ARTICULATION",
                "SET_DYNAMIC", "TOGGLE_REST", "MOVE_VOICE"] = Field(
                    validation_alias=AliasChoices("op", "type"))
    note_id: str = Field(min_length=1, max_length=512,
                         validation_alias=AliasChoices("note_id", "musicxml_note_id"))
    pitch: int | None = Field(default=None, ge=0, le=127)
    duration_q: int | Annotated[str, Field(pattern=r"^\d{1,4}(/\d{1,4})?$")] | None = None
    text: str | None = Field(default=None, max_length=1024)
    verse: Annotated[int, Field(ge=0, le=999)] | Annotated[str, Field(min_length=1, max_length=64)] = 1
    position: Literal["before", "after"] = "after"
    new_id: str | None = Field(default=None, pattern=r"^draft_[a-zA-Z0-9_]{1,64}$")
    accidental: Literal["sharp", "flat", "natural"] | None = None
    articulation: Literal["staccato", "accent", "tenuto"] | None = None
    dynamic: Literal["pp", "p", "mp", "mf", "f", "ff"] | None = None
    staff: int | None = Field(default=None, ge=1, le=128)
    voice: int | None = Field(default=None, ge=1, le=999)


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


def _spell(note, accidental):
    if not (written := _pitch(note)):
        raise ValueError("Chọn nốt có cao độ.")
    step, octave, alter = written
    if accidental:
        alter = {"sharp": 1, "flat": -1, "natural": 0}[accidental]
    else:
        # Prefer the opposite spelling, then a natural (e.g. B# -> C).
        value = _SEMITONES[step] + alter
        for other in (-1, 0, 1) if alter >= 0 else (1, 0, -1):
            shift, key = divmod(value - other, 12)
            if other != alter and key in _SEMITONES.values():
                step = next(k for k, v in _SEMITONES.items() if v == key)
                octave += int(shift)
                alter = other
                break
        else:
            raise ValueError("Không có cách viết đồng âm bằng dấu đơn.")
    if not 0 <= 12 * (octave + 1) + _SEMITONES[step] + alter <= 127 or not 0 <= octave <= 9:
        raise ValueError("Cao độ ngoài phạm vi MusicXML.")
    pitch = note.find("pitch")
    pitch.clear()
    for tag, value in (("step", step), ("alter", alter), ("octave", octave)):
        etree.SubElement(pitch, tag).text = str(value)
    mark = note.find("accidental")
    if mark is None:
        mark = _insert(note, "accidental", {"time-modification", "stem", "notehead", "notehead-text",
                                           "staff", "beam", "notations", "lyric", "play", "listen"})
    mark.text = {-1: "flat", 0: "natural", 1: "sharp"}[alter]


def _expression(note, change):
    if not _pitch(note):
        raise ValueError("Chọn nốt có cao độ.")
    marks = note.find("notations")
    if marks is None:
        marks = _insert(note, "notations", {"lyric", "play", "listen"})
    if change.op == "SET_DYNAMIC":
        for node in note.findall("notations/dynamics"):
            node.getparent().remove(node)
        if change.dynamic:
            etree.SubElement(etree.SubElement(marks, "dynamics"), change.dynamic)
        return
    if not change.articulation:
        raise ValueError("Thiếu khớp âm.")
    existing = note.find("notations/articulations/" + change.articulation)
    if existing is not None:
        existing.getparent().remove(existing)
    else:
        group = marks.find("articulations")
        if group is None:
            group = etree.SubElement(marks, "articulations")
        etree.SubElement(group, change.articulation)


def _convert(note, pitch):
    if note.find("grace") is not None or note.find("tie") is not None or note.find("unpitched") is not None:
        raise ValueError("Bỏ nối nốt hoặc chọn nốt thường trước khi chuyển.")
    if (rest := note.find("rest")) is not None:
        rest.tag = "pitch"
        _write_pitch(note, pitch)
    else:
        pitched = note.find("pitch")
        pitched.clear()
        pitched.tag = "rest"
        for child in list(note):
            if child.tag in ("accidental", "stem", "beam", "notehead", "notehead-text", "lyric", "play"):
                note.remove(child)
        for mark in note.findall("notations"):
            for child in list(mark):
                if child.tag not in ("fermata", "tuplet"):
                    mark.remove(child)


def _write_duration(note, length, divisions):
    base = length if length in TYPES else length * Q(2, 3)
    if note.find("grace") is not None or base not in TYPES:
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
    kind.text = TYPES[base]
    if base != length:
        kind.addnext(etree.Element("dot"))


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
        self.meters = {}
        self.staves = {}
        repairs = {(w["part_id"], w["measure_seq_idx"]): w["repair_count"]
                   for w in warnings if w.get("repair_count")}
        for part in root.iterfind("part"):
            divisions = Q(1)
            meters = {"*": Q(4)}
            staves = 1
            for i, bar in enumerate(part.iterfind("measure")):
                count = repairs.get((part.get("id"), i), 0)
                end = len(bar) - int(len(bar) > 0 and bar[-1].tag == "barline"
                                     and bar[-1].get("location", "right") == "right")
                if count:
                    del bar[end-count:end]
                for item in bar:
                    if item.tag == "attributes":
                        divisions = Q(item.findtext("divisions", str(divisions)))
                        staves = int(item.findtext("staves", str(staves)))
                        for time in item.iterfind("time"):
                            if "number" not in time.attrib:
                                meters.clear()
                            meters[time.get("number", "*")] = _meter(time)
                    elif item.tag in ("note", "backup", "forward"):
                        self.units[item] = divisions
                        if item.tag == "note":
                            self.notes[item.get("id")] = item
                self.meters[bar] = meters.copy()
                self.staves[bar] = staves

    def _register(self, new, change, units):
        self.units[new] = units
        if change.new_id:
            if change.new_id in self.notes:
                raise ValueError("ID nháp trùng.")
            self.notes[change.new_id] = new
            new.set("id", change.new_id)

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

    def _move(self, group, change):
        head = group[0]
        bar = head.getparent()
        old = voice_of(head)
        staff = str(change.staff or old[0])
        target = staff, str(change.voice)
        if not change.voice or int(staff) > self.staves[bar] or head.find("grace") is not None:
            raise ValueError("Chọn khuông, bè và nốt thường hợp lệ.")
        if old == target:
            return
        # A label alone would start the following layer at zero in Verovio.
        # Leave a voiced gap and write the moved group as an independent run.
        cursor = start = Q(0)
        end = Q(0)
        units = self.units[head]
        for item in bar:
            if item not in self.units:
                continue
            if self.units[item] != units:
                raise ValueError("Không thể chuyển bè khi divisions thay đổi giữa ô.")
            if item is head:
                start = cursor
            if item.find("chord") is not None:
                continue
            duration = Q(item.findtext("duration", "0"))
            cursor += -duration if item.tag == "backup" else duration
            if item.tag == "note" and voice_of(item) == target:
                end = max(end, cursor)
        if end > start:
            raise ValueError("Bè đích đã có nốt. Chọn bè trống để giữ đúng phách.")

        def move(tag, duration, lane=None):
            node = etree.Element(tag)
            etree.SubElement(node, "duration").text = decimal_text(duration)
            if lane:
                etree.SubElement(node, "voice").text = lane[1]
                etree.SubElement(node, "staff").text = lane[0]
            self.units[node] = units
            return node

        head.addprevious(move("forward", Q(head.findtext("duration")), old))
        tail = []
        if cursor != end:
            tail.append(move("backup" if cursor > end else "forward", abs(cursor-end)))
        if start > end:
            tail.append(move("forward", start-end, target))
        for member in group:
            bar.remove(member)
            _set_voice(member, target[1])
            node = member.find("staff")
            if node is None:
                node = _insert(member, "staff", {"beam", "notations", "lyric", "play", "listen"})
            node.text = staff
        pos = len(bar) - int(bar[-1].tag == "barline" and bar[-1].get("location", "right") == "right")
        bar[pos:pos] = tail + group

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
        elif change.op in ("SET_ACCIDENTAL", "ENHARMONIC"):
            if change.op == "SET_ACCIDENTAL" and not change.accidental:
                raise ValueError("Thiếu dấu hóa.")
            _spell(note, change.accidental if change.op == "SET_ACCIDENTAL" else None)
        elif change.op in ("TOGGLE_ARTICULATION", "SET_DYNAMIC"):
            _expression(note, change)
        elif change.op == "TOGGLE_REST":
            if len(group) != 1:
                raise ValueError("Xóa từng thành viên trước khi chuyển hợp âm thành lặng.")
            _convert(note, change.pitch)
        elif change.op == "MOVE_VOICE":
            self._move(group, change)
        elif change.op == "ADD_CHORD_MEMBER":
            if not _pitch(head) or change.pitch is None or any(_written_pitch(m) == change.pitch for m in group):
                raise ValueError("Chọn cao độ mới cho hợp âm.")
            new = etree.Element("note")
            for child in head:
                if child.tag in ("grace", "cue", "pitch", "duration", "voice", "type", "dot",
                                 "time-modification", "staff"):
                    new.append(deepcopy(child))
            new.find("pitch").addprevious(etree.Element("chord"))
            _write_pitch(new, change.pitch)
            self._register(new, change, self.units[head])
            group[-1].addnext(new)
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
        elif change.op in ("UPDATE_DURATION", "TOGGLE_DOT"):
            if change.op == "TOGGLE_DOT":
                if head.find("time-modification") is not None or len(head.findall("dot")) > 1:
                    raise ValueError("Chọn trường độ cơ bản trước khi chấm dôi.")
                length = previous * (Q(2, 3) if head.find("dot") is not None else Q(3, 2))
            else:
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
            self._register(new, change, units)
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
        meters = timeline.meters[bar]
        meter = meters.get(staff, meters.get("*"))
        events.append(dict(note_id=nid, mei_xml_id=sync.musicxml_to_mei.get(nid),
                           part_id=pid, staves=timeline.staves[bar], meter_q=str(meter) if meter else None,
                           chord_head=_chord(note)[0].get("id"),
                           step=note.findtext("pitch/step"), alter=note.findtext("pitch/alter", "0"),
                           articulations=[a.tag for a in note.iterfind("notations/articulations/*")],
                           dynamic=next((d.tag for d in note.iterfind("notations/dynamics/*")), None),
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


def recompile(xml, source, destination, version, changes, *, session_ids=None):
    state = json.loads((source / "edit.json").read_bytes())
    sanitizer = DeterministicSanitizer()
    if changes is None:
        # Preserve the exact import, including audit repairs and OMR provenance.
        sanitizer.sanitization_log.extend(state.pop("warnings"))
        return compile_editor(xml, destination, sanitizer, version=version, **state)
    timeline = VoiceTimeline(parse_musicxml(xml), state.pop("warnings"))
    for change in changes:
        timeline.apply(change)
    # A voice move changes document order. Keep session IDs out of the saved
    # artifacts, but return the permutation to the client doing the edit.
    if session_ids is not None:
        session_ids.extend(note.get("id") for note in timeline.root.iterfind("part/measure/note"))
    clean = sanitizer.sanitize(etree.tostring(timeline.root, encoding="UTF-8"))
    return compile_editor(clean, destination, sanitizer, version=version, **state)
