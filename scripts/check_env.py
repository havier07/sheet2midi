"""Check the S0 runtime without downloading anything or requiring OMR tools."""
from importlib import import_module, metadata
import io
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main() -> int:
    errors = []
    print(f"Python {sys.version.split()[0]} ({sys.executable})")
    if sys.version_info[:2] not in ((3, 11), (3, 12)) or sys.prefix == sys.base_prefix:
        errors.append("Use the Python 3.11/3.12 venv.")
    node = shutil.which("node")
    if node and shutil.which("npm"):
        version = subprocess.check_output([node, "--version"], text=True).strip()
        print(f"Node {version}")
        if int(version.lstrip("v").split(".")[0]) < 20:
            errors.append("Node 20+ required.")
    else:
        errors.append("Node and npm required.")
    if not (ROOT / "frontend/node_modules/vite/bin/vite.js").is_file():
        errors.append("Run npm ci in frontend.")
    for name in ("mido", "python-rtmidi", "PyMuPDF", "homr"):
        try:
            metadata.version(name)
        except metadata.PackageNotFoundError:
            continue
        errors.append(f"Prohibited in core venv: {name}")
    for name in ("fastapi", "uvicorn", "aiosqlite", "lxml.etree", "verovio", "partitura",
                 "converter21", "python_multipart", "pydantic_settings", "pytest",
                 "httpx", "hypothesis"):
        try:
            import_module(name)
        except Exception as exc:
            errors.append(f"{name}: {exc}")
    if errors:
        print(*errors, sep="\n", file=sys.stderr)
        return 1

    import partitura
    from backend.core.config import Settings

    score = partitura.load_musicxml(io.BytesIO(b"""
    <score-partwise version="4.0">
      <part-list><score-part id="P1"><part-name>Test</part-name></score-part></part-list>
      <part id="P1"><measure number="1"><attributes><divisions>1</divisions></attributes>
        <note><rest/><duration>1</duration></note>
      </measure></part>
    </score-partwise>"""))
    if len(score.parts) != 1:
        raise RuntimeError("MusicXML smoke check failed")
    print(f"Partitura {partitura.__version__} MusicXML OK")
    print(f"S0 dependencies OK, APP_MODE={Settings().app_mode}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
