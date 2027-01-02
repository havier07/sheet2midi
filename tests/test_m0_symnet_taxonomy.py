"""M0 contracts. Never invoke production OMR or require a network connection."""
import json
import re
import subprocess
import sys
from collections import Counter

import pytest

from backend.pipeline.omr import symnet_taxonomy as taxonomy
from scripts import audit_omr_onnx as audit


def test_classes_and_smufl():
    rows = taxonomy.load_labels()
    assert [r["id"] for r in rows] == list(range(64))
    assert len(set(r["code"] for r in rows)) == 64
    assert Counter(r["category"] for r in rows) == taxonomy.GROUPS
    glyphs = {}
    for row in rows:
        assert (row["musicxml_mapping"] is None) == (row["id"] < 5)
        for name, code in row["smufl_glyphs"].items():
            assert re.fullmatch("[a-z][a-zA-Z0-9]*", name)
            assert 0xE000 <= int(code[2:], 16) <= 0xF3FF
            assert code not in glyphs.values()
            glyphs[name] = code
    assert glyphs["gClef"] == "U+E050"
    assert glyphs["tuplet3"] == "U+E883"
    assert glyphs["augmentationDot"] == "U+E1E7"
    assert glyphs["keyboardPedalPed"] == "U+E650"
    assert glyphs["dynamicPiano"] == "U+E520"
    assert glyphs["articAccentAbove"] == "U+E4A0"


def test_digest_and_edits(tmp_path):
    data = json.loads(taxonomy.LABELS_PATH.read_bytes())
    sha = taxonomy.labels_sha256()
    assert sha == taxonomy.LABELS_SHA256
    assert taxonomy.labels_sha256(dict(reversed(list(data.items())))) == sha
    data["labels"][-1]["code"] = "other"
    assert taxonomy.labels_sha256(data) != sha
    file = tmp_path / "labels.json"
    file.write_text(json.dumps(data), encoding="utf8")
    with pytest.raises(ValueError, match="digest"):
        taxonomy.load_labels(file)
    data["labels"][-1]["id"] = 1
    file.write_text(json.dumps(data), encoding="utf8")
    with pytest.raises(ValueError, match="Invalid class"):
        taxonomy.load_labels(file)


def test_manifest():
    import jsonschema

    doc = audit.check_contract()
    schema = json.loads((audit.ROOT / "shared/data/manifest.schema.json").read_bytes())
    net = doc["symnet"]
    assert net["input"]["shape"] == ["N", 1, 64, 64]
    assert net["output"]["shape"] == ["N", 64]
    assert net["labels_sha256"] == taxonomy.labels_sha256()
    net.update(state="ready", sha256=None, geometry=None)
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(doc, schema)
    net["sha256"] = "a" * 64
    jsonschema.validate(doc, schema)
    net["labels_sha256"] = "b" * 64
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(doc, schema)


def test_graph_and_license(tmp_path):
    import onnx
    from onnx import TensorProto, helper

    x = helper.make_tensor_value_info("x", TensorProto.FLOAT, ["N", 1, 64, 64])
    y = helper.make_tensor_value_info("y", TensorProto.FLOAT, ["N", 1, 64, 64])
    g = helper.make_graph([helper.make_node("Identity", ["x"], ["y"])], "probe", [x], [y])
    path = tmp_path / "test.onnx"
    onnx.save(helper.make_model(g), path)
    row = audit.graph(path)
    assert row["ops"] == {"Identity": 1}
    assert row["inputs"][0]["shape"] == ["N", 1, 64, 64]
    assert row["outputs"][0]["dynamic"]
    assert row["sha256"] == audit.digest(path)
    assert audit.license_for(path, row["sha256"], {})["distribution"] == "hold"
    assert not audit.license_for(tmp_path / "homr/a.onnx", "unknown", {})["s2mbin_allowed"]


def test_audit_cli():
    result = subprocess.run([sys.executable, str(audit.ROOT / "scripts/audit_omr_onnx.py"), "--check"],
                            check=True, capture_output=True, timeout=180)
    assert b"schema OK" in result.stdout and b"graphs" in result.stdout

