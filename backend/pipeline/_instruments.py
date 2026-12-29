"""Resolve MusicXML score-instrument IDs and staff-scoped pitch instructions."""
from dataclasses import dataclass, replace
from fractions import Fraction as Q

from ._lexicon import DRUMS, PROGRAMS, label
from .sanitizer import _SEMITONES, _signature


@dataclass(frozen=True)
class Instrument:
    port: int
    channel: int
    program: int = 0
    bank: int = 0
    drum: int | None = None
    sound: str = ""
    named_drum: int | None = None

    @property
    def address(self):
        return self.port, self.channel


def _zero(node, name, fallback):
    text = node.findtext(name)
    return int(text) - 1 if text else fallback


def _sound(table, sound):
    parts = sound.casefold().replace("-", " ").split(".")
    for start in range(len(parts)):
        key = " ".join(parts[start:])
        for name in (key, key.replace("hi hat", "hi-hat")):
            if name in table:
                return table[name]
    return None


# General MIDI drum sounds whose MusicXML identifiers are not their GM names.
_SOUNDS = {
    "drum.bass-drum": 36, "drum.bass-drum.acoustic": 35,
    "drum.bass-drum.concert": 35, "drum.snare-drum": 38, "drum.snare-drum.electric": 40,
    "drum.snare-drum.side-stick": 37, "drum.hand-clap": 39, "effect.hands.clap": 39,
    "percussion.hand-clap": 39, "metal.hi-hat": 42, "metal.hi-hat.closed": 42,
    "metal.hi-hat.open": 46, "metal.hi-hat.pedal": 44, "metal.cymbal.crash": 49,
    "metal.cymbal.ride": 51, "metal.triangle.open": 81, "metal.triangle.mute": 80,
}
_DISPLAY = {
    ("F", 4, "normal"): 36, ("E", 4, "normal"): 35, ("C", 5, "normal"): 38,
    ("C", 5, "x"): 37, ("G", 5, "x"): 42, ("G", 5, "circle-x"): 46,
    ("D", 4, "x"): 44, ("A", 5, "x"): 49, ("F", 5, "x"): 51,
    ("A", 4, "normal"): 41, ("B", 4, "normal"): 45, ("D", 5, "normal"): 47,
    ("E", 5, "normal"): 48, ("F", 5, "normal"): 50,
}


def _sound_drum(sound):
    if sound in _SOUNDS:
        return _SOUNDS[sound]
    return _sound(DRUMS, sound)


def drum_pitch(inst, note):
    if inst.drum is not None:
        return inst.drum
    sound = _sound_drum(inst.sound)
    if sound is not None:
        return sound
    display = (note.findtext("unpitched/display-step"),
               int(note.findtext("unpitched/display-octave", "-1")),
               note.findtext("notehead", "normal"))
    return _DISPLAY.get(display, inst.named_drum if inst.named_drum is not None else 38)


def _patch(old, node):
    return replace(old, channel=_zero(node, "midi-channel", old.channel),
                   program=_zero(node, "midi-program", old.program),
                   bank=_zero(node, "midi-bank", old.bank),
                   drum=_zero(node, "midi-unpitched", old.drum))


class PartInstruments:
    def __init__(self, definition, index):
        port, channel = divmod(index, 15)
        self.default = Instrument(port, channel + int(channel >= 9))
        self.entries = {}
        self.selected = {}
        self.ports = {}
        self.names = [definition.findtext(tag, "") for tag in ("part-name", "part-abbreviation")]
        self._devices(definition)
        for item in definition.iterfind("score-instrument"):
            self._describe(item)
        if not self.entries:
            self.default = self._named(self.default, "", self.names)
        for item in definition.iterfind("midi-instrument"):
            self._midi(item)
        if not self.entries:
            self.entries[""] = replace(self.default, port=self.ports.get("", port))
        self.first = next(iter(self.entries))

    def _devices(self, definition):
        for device in definition.iterfind("midi-device"):
            if device.get("port"):
                key = device.get("id", "")
                self.ports[key] = int(device.get("port")) - 1
                for i, inst in self.entries.items():
                    if not key or key == i:
                        self.entries[i] = replace(inst, port=self.ports[key])

    def _named(self, old, sound, names):
        names = list(map(label, names))
        program = next((PROGRAMS[n] for n in names if n in PROGRAMS), None)
        drum = next((DRUMS[n] for n in names if n in DRUMS), None)
        from_sound = _sound(PROGRAMS, sound)
        if from_sound is not None:
            program = from_sound
        return replace(old, sound=sound, named_drum=drum,
                       channel=9 if drum is not None or _sound_drum(sound) is not None else old.channel,
                       program=program if program is not None else old.program)

    def _describe(self, item):
        key = item.get("id")
        old = self.entries.get(key, self.default)
        names = [item.findtext(tag, "") for tag in ("instrument-name", "instrument-abbreviation")]
        inst = self._named(old, item.findtext("instrument-sound", ""), names + self.names)
        self.entries[key] = replace(inst, port=self.ports.get(key, self.ports.get("", old.port)))

    def _midi(self, item):
        key = item.get("id", "")
        old = self.entries.get(key, self.default)
        inst = _patch(old, item)
        self.entries[key] = replace(inst, port=self.ports.get(key, self.ports.get("", old.port)))

    def change(self, sound, staff):
        self._devices(sound)
        for child in sound:
            if child.tag == "instrument-change":
                self._describe(child)
            elif child.tag == "midi-instrument":
                self._midi(child)
            else:
                continue
            if staff == "*":
                self.selected.clear()
            self.selected[staff] = child.get("id", self.first)

    def resolve(self, e):
        ref = e.node.find("instrument")
        if ref is not None:
            self.selected[e.staff] = ref.get("id")
        key = self.selected.get(e.staff, self.selected.get("*", self.first))
        inst = self.entries.get(key, self.entries[self.first])
        if inst.drum is not None or e.node.find("unpitched") is not None:
            inst = replace(inst, channel=9)
        return inst


@dataclass(frozen=True)
class Clef:
    sign: str = "G"
    line: int = 2
    octave: int = 0


class PitchState:
    def __init__(self):
        self.clefs = {}
        self.shifts = {}
        self.transpose = {}
        self.keys = {}

    def attributes(self, node):
        for item in node:
            staff = item.get("number", "*")
            if item.tag == "clef" and item.get("additional") != "yes" and item.get("size") != "cue":
                sign = item.findtext("sign")
                default = {"G": 2, "F": 4, "C": 3}.get(sign, 0)
                self.clefs[item.get("number", "1")] = Clef(
                    sign, int(item.findtext("line", str(default))),
                    int(item.findtext("clef-octave-change", "0")))
            elif item.tag == "transpose":
                if staff == "*":
                    self.transpose.clear()
                self.transpose[staff] = (Q(item.findtext("chromatic", "0"))
                                         + 12 * int(item.findtext("octave-change", "0")))
            elif item.tag == "key":
                if staff == "*":
                    self.keys.clear()
                self.keys[staff] = _signature(item)

    def shift(self, item, staff):
        key = staff, item.get("number", "1")
        kind = item.get("type")
        if kind == "stop":
            self.shifts.pop(key, None)
        elif kind in {"up", "down"}:
            self.shifts[key] = (1 if kind == "down" else -1) * ((int(item.get("size", 8)) - 1) // 7)

    def written_offset(self, staff):
        return 12 * (self.clefs.get(staff, Clef()).octave
                     + sum(v for (s, _), v in self.shifts.items() if s == staff))

    def pitches(self, e, written_octaves):
        """Pitch and diatonic neighbors. A clef never re-maps an explicit step."""
        p = e.node.find("pitch")
        step, octave = p.findtext("step"), int(p.findtext("octave"))
        offset = self.transpose.get(e.staff, self.transpose.get("*", Q(0)))
        if written_octaves:
            offset += self.written_offset(e.staff)
        signature = self.keys.get(e.staff, self.keys.get("*", {}))

        def neighbor(distance):
            delta, index = divmod("CDEFGAB".index(step) + distance, 7)
            name = "CDEFGAB"[index]
            alter = Q(p.findtext("alter", "0")) if not distance else signature.get(name, 0)
            return 12 * (1 + octave + delta) + _SEMITONES[name] + alter + offset
        return neighbor(0), neighbor(1), neighbor(-1)
