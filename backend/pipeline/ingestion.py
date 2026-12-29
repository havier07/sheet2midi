"""Convert native score data to uncompressed, NFC, partwise MusicXML."""
from io import BytesIO
from importlib.resources import files
from pathlib import Path
import re
import shutil
import subprocess
import threading
from unicodedata import normalize
from uuid import uuid4
from xml.etree import ElementTree
from zipfile import BadZipFile, ZipFile

from lxml import etree

from backend.core import proc_guard
from backend.core.config import Settings
from backend.core.schemas import ErrorCode, StructuredError
from backend.core.security import SecurityError, detect_format, safe_parse_xml

_local = threading.local()
_converter_lock = threading.Lock()  # converter21's ABC parser has module-level state.


def _normalize(root: etree._Element) -> None:
    for node in root.iter():
        if node.text:
            node.text = normalize("NFC", node.text)
        if node.tail:
            node.tail = normalize("NFC", node.tail)
        for key, value in node.items():
            node.set(key, normalize("NFC", value))


def _to_partwise(root: etree._Element) -> None:
    parts = {}
    root.tag = "score-partwise"
    for definition in root.iterfind("part-list/score-part"):
        part_id = definition.get("id")
        if not part_id or part_id in parts:
            raise ValueError("Missing or duplicate score-part ID")
        parts[part_id] = etree.SubElement(root, "part", id=part_id)
    for measure in root.findall("measure"):
        content = {part.get("id"): part for part in measure.iterfind("part")}
        if (not parts or not content.keys() <= parts.keys()
                or len(content) != len(measure.findall("part"))):
            raise ValueError("Unknown or duplicate timewise part")
        for index, (part_id, part) in enumerate(parts.items()):
            bar = etree.SubElement(part, "measure", dict(measure.attrib))
            if index:
                bar.attrib.pop("id", None)  # xs:ID is unique across the document.
            if part_id in content:
                bar.extend(content[part_id])
        root.remove(measure)


def parse_musicxml(raw: bytes) -> etree._Element:
    """Shared boundary for imports and direct calls to the sanitizer."""
    root = safe_parse_xml(raw)
    _normalize(root)
    if root.tag == "score-timewise":
        _to_partwise(root)
    if root.tag != "score-partwise":
        raise ValueError("Expected a MusicXML score")
    root.set("version", "4.0")
    return root


def _from_mxl(raw: bytes) -> bytes:
    # detect_format already validated the central directory. Never extract paths.
    with ZipFile(BytesIO(raw)) as archive:
        index = {item.filename.replace("\\", "/"): item for item in archive.infolist()}
        manifest = safe_parse_xml(archive.read(index["META-INF/container.xml"]))
        for entry in manifest.iterfind("{*}rootfiles/{*}rootfile"):
            path = entry.get("full-path", "")
            if path.lower().endswith((".musicxml", ".xml")) and path in index:
                return archive.read(index[path])
    raise ValueError("MXL container has no MusicXML rootfile")


def _from_mei(raw: bytes) -> bytes:
    import verovio

    root = safe_parse_xml(raw)
    _normalize(root)
    if not hasattr(_local, "toolkit"):
        # The Python package only sets the default resources on its import
        # thread. A fresh worker would otherwise look for Leipzig in the cwd.
        toolkit = verovio.toolkit(False)
        if not toolkit.setResourcePath(str(files("verovio") / "data")):
            raise OSError("Missing Verovio font resources")
        _local.toolkit = toolkit
    toolkit = _local.toolkit
    if not toolkit.loadData(etree.tostring(root, encoding="unicode")):
        raise ValueError("Invalid MEI")
    xml = toolkit.exportToMusicXML()
    if not xml:
        raise ValueError("MEI export failed")
    return xml.encode("utf-8")


def _from_converter21(raw: bytes, kind: str) -> bytes:
    import converter21
    from music21.musicxml.m21ToXml import ScoreExporter

    text = normalize("NFC", raw.decode("utf-8-sig"))
    if kind == "abc" and any(line.lstrip().startswith(("%%abc-include", "I:abc-include"))
                             for line in text.splitlines()):
        raise SecurityError(ErrorCode.E104_UNSAFE_XML, "External ABC includes are disabled")
    with _converter_lock:
        parser = converter21.ABCConverter() if kind == "abc" else converter21.HumdrumConverter()
        score = parser.parseData(text)
        if not score.recurse().notesAndRests:
            raise ValueError("Empty score")
        # Export the element tree, before music21 adds an external DTD.
        tree = ScoreExporter(score).parse()
    # music21 generates random part/instrument IDs. Stabilize definitions
    # and references together before note IDs are derived from them.
    ids = {}
    for i, part in enumerate(tree.findall("part-list/score-part"), 1):
        ids[part.attrib["id"]] = f"P{i}"
        for j, inst in enumerate(part.findall("score-instrument"), 1):
            ids[inst.attrib["id"]] = f"P{i}-I{j}"
    for node in tree.iter():
        if node.get("id") in ids:
            node.set("id", ids[node.get("id")])
    return ElementTree.tostring(tree, encoding="utf-8")


def _from_musescore(raw: bytes, kind: str, settings: Settings,
                    job_id: str) -> bytes | StructuredError:
    if kind == "mscz":
        with ZipFile(BytesIO(raw)) as archive:
            for item in archive.infolist():
                if item.filename.lower().endswith((".mscx", ".xml")):
                    safe_parse_xml(archive.read(item))
    else:
        root = safe_parse_xml(raw)
        _normalize(root)
        raw = etree.tostring(root, encoding="UTF-8")
    cli = settings.musescore_cli_path
    if not cli or not cli.is_file():
        return StructuredError(
            code=ErrorCode.E303_ENGINE_UNAVAILABLE,
            message="Cài MuseScore Studio và đặt MUSESCORE_CLI_PATH trong .env "
                    "trỏ tới MuseScore4.exe, hoặc xuất bản nhạc dưới dạng MusicXML.",
        )
    work = proc_guard.to_ascii_work_path()
    try:
        source, target = work / f"score.{kind}", work / "score.musicxml"
        source.write_bytes(raw)
        result = proc_guard.run_guarded([cli.resolve(), "-o", target, source],
                                        job_id=job_id, timeout_sec=120, cwd=work)
        if result.returncode or not target.is_file():
            raise ValueError("MuseScore export failed")
        # Only the local exporter may emit this specific, inert public header.
        # Input files and all other declarations still go through safe_parse_xml.
        return re.sub(
            rb'<!DOCTYPE\s+score-partwise\s+PUBLIC\s+"-//Recordare//DTD MusicXML '
            rb'[\d.]+ Partwise//EN"\s+"https?://www.musicxml.org/dtds/partwise.dtd"\s*>',
            b"", target.read_bytes(), count=1,
        )
    finally:
        shutil.rmtree(work)


def ingest(source: bytes | Path, *, settings: Settings | None = None,
           job_id: str | None = None) -> bytes | StructuredError:
    """Identify by content, not by an untrusted filename. Propagate cancellation."""
    try:
        raw = source.read_bytes() if isinstance(source, Path) else source
        kind = detect_format(raw)
        if kind == "mxl":
            raw = _from_mxl(raw)
        elif kind == "mei":
            raw = _from_mei(raw)
        elif kind in ("abc", "krn"):
            raw = _from_converter21(raw, kind)
        elif kind in ("mscz", "mscx"):
            output = _from_musescore(raw, kind, settings or Settings(), job_id or uuid4().hex)
            if isinstance(output, StructuredError):
                return output
            raw = output
        elif kind != "musicxml":
            return StructuredError(code=ErrorCode.E101_UNSUPPORTED_FORMAT,
                                   message="Cần tệp bản nhạc số.")
        return etree.tostring(parse_musicxml(raw), encoding="UTF-8", xml_declaration=True)
    except proc_guard.JobCancelled:
        raise
    except SecurityError as exc:
        return exc.error
    except (BadZipFile, KeyError, NotImplementedError):
        return StructuredError(code=ErrorCode.E401_INVALID_SCORE,
                               message="Không đọc được nội dung tệp bản nhạc.")
    except (OSError, subprocess.TimeoutExpired) as exc:
        return StructuredError(code=ErrorCode.E303_ENGINE_UNAVAILABLE, message=str(exc))
    except Exception as exc:  # Third-party readers expose unrelated exception types.
        return StructuredError(code=ErrorCode.E401_INVALID_SCORE,
                               message=f"Không chuyển được bản nhạc sang MusicXML. {exc}")
