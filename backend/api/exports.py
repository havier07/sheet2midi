"""Download names never determine local storage paths or CLI arguments."""
import re
import shutil
from pathlib import Path
from unicodedata import normalize
from urllib.parse import quote
from uuid import uuid4

from backend.core import proc_guard
from backend.core.security import detect_format, safe_parse_xml
from backend.pipeline.ingestion import _from_mxl

# The player and sync_map use the expressive mix. Plain MIDI is quantized.
FORMATS = {
    "midi": ("output_strict.mid", ".mid", "audio/midi"),
    "expressive-midi": ("output.mid", "_expressive.mid", "audio/midi"),
    "musicxml": ("clean.mxl", ".musicxml", "application/vnd.recordare.musicxml+xml"),
    "mxl": ("clean.mxl", ".mxl", "application/vnd.recordare.musicxml"),
    "mei": ("output.mei", ".mei", "application/mei+xml"),
    "mscz": ("clean.mxl", ".mscz", "application/vnd.musescore.mscz"),
}


def available_formats(settings):
    cli = settings.musescore_cli_path
    return [fmt for fmt in FORMATS if fmt != "mscz" or (cli and cli.is_file())]


def download_headers(original, suffix):
    leaf = normalize("NFC", original).replace("\\", "/").split("/")[-1]
    name = re.sub(r'[\x00-\x1f\x7f<>:"|?*]', "_", Path(leaf).stem).strip(" .") or "sheet"
    encoded = quote(name + suffix, safe="")
    return {"Content-Disposition": f"""attachment; filename="sheet{suffix}"; filename*=UTF-8''{encoded}""",
            "Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"}


def unpack_score(path):
    raw = path.read_bytes()
    if detect_format(raw) != "mxl":
        raise ValueError("Invalid compiled MXL")
    xml = _from_mxl(raw)
    safe_parse_xml(xml)
    return xml


def export_mscz(path, cli):
    """Produce a new archive from the latest compiled exchange score."""
    work = proc_guard.to_ascii_work_path()
    try:
        source, target = work / "score.musicxml", work / "score.mscz"
        source.write_bytes(unpack_score(path))
        result = proc_guard.run_guarded([cli.resolve(), "-o", target, source],
                                        job_id=uuid4().hex, timeout_sec=120, cwd=work)
        if result.returncode or not target.is_file():
            raise ValueError(f"MuseScore export failed (exit {result.returncode})")
        data = target.read_bytes()
        if detect_format(data) != "mscz":
            raise ValueError("Invalid MuseScore archive")
        return data
    finally:
        shutil.rmtree(work)

