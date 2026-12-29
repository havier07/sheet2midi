"""Build the local score-only Partitura distribution before pip install -r."""
import hashlib
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile

ROOT = Path(__file__).resolve().parents[1]
SOURCE = "partitura-1.9.1"
DIGEST = "c6ea0344230ab629610debe26079e36dd473efacf3e468ba47eced8cfda23f3d"
PIP = [sys.executable, "-m", "pip"]
NOTICE = "# Modified by Sheet2Midi: disable Partitura MIDI I/O.\n"


def build(work: Path) -> None:
    # Verify before running the upstream build backend.
    import urllib.request

    url = f"https://files.pythonhosted.org/packages/source/p/partitura/{SOURCE}.tar.gz"
    archive = work / "source.tar.gz"
    with urllib.request.urlopen(url, timeout=60) as response:
        archive.write_bytes(response.read())
    if hashlib.sha256(archive.read_bytes()).hexdigest() != DIGEST:
        raise ValueError("Unexpected Partitura source hash")
    with tarfile.open(archive) as tar:
        tar.extractall(work, filter="data")

    src = work / SOURCE
    project = src / "pyproject.toml"
    metadata = project.read_text(encoding="utf-8").replace(
        'version = "1.9.1"', 'version = "1.9.1+s2m1"'
    ).replace('    "mido",\n', "")
    project.write_text(NOTICE + metadata, encoding="utf-8")
    # Both __init__ modules eagerly import these names, even for MusicXML.
    for module, names in {
        "importmidi": ["load_score_midi", "load_performance_midi", "midi_to_notearray"],
        "exportmidi": ["save_score_midi", "save_performance_midi"],
    }.items():
        disabled = (
            NOTICE + "def disabled(*args, **kwargs):\n"
            "    raise NotImplementedError('Sheet2Midi uses its own SMF implementation')\n"
        )
        (src / "partitura/io" / f"{module}.py").write_text(
            disabled + "".join(f"{name} = disabled\n" for name in names), encoding="utf-8"
        )
    subprocess.run([*PIP, "wheel", "--no-deps", "-w", ROOT / ".wheels", src], check=True)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        build(Path(tmp))
