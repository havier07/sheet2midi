"""Provision S4B once, outside the worker. Never overwrite custom local weights."""

from hashlib import sha256
from pathlib import Path
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1] / "models/ocr"
RAPID = "https://www.modelscope.cn/models/RapidAI/RapidOCR/resolve/v3.10.0/onnx/PP-OCRv5/rec/"
VIET = (
    "https://huggingface.co/dzngo/vietocr-models/resolve/a21568c13de5455052e78b8e76978259aab393da/"
)
# RapidOCR 3.10.1 default_models.yaml and VietOCR encoder/decoder with matching vocabulary.
HASHES = {
    "arabic_PP-OCRv5_rec_mobile.onnx": "c1192e632d0baa9146ae5b756a0e635e3dc63c1733737ebfd1629e87144e9295",
    "ch_PP-OCRv5_rec_mobile.onnx": "5825fc7ebf84ae7a412be049820b4d86d77620f204a041697b0494669b1742c5",
    "cyrillic_PP-OCRv5_rec_mobile.onnx": "90f761b4bfcce0c8c561c0cb5c887b0971d3ec01c32164bdf7374a35b0982711",
    "devanagari_PP-OCRv5_rec_mobile.onnx": "d6f0a906580e3fa6b324a318718f1f31f268b6ea8ef985f91c2012a37f52c91e",
    "korean_PP-OCRv5_rec_mobile.onnx": "cd6e2ea50f6943ca7271eb8c56a877a5a90720b7047fe9c41a2e541a25773c9b",
    "latin_PP-OCRv5_rec_mobile.onnx": "b20bd37c168a570f583afbc8cd7925603890efbcdc000a59e22c269d160b5f5a",
    "th_PP-OCRv5_rec_mobile.onnx": "de541dd83161c241ff426f7ecfd602a0ba77d686cf3ab9a6c255ea82fd08006e",
    "vietocr/decoder_fp16.onnx": "f7bbdfc59493697c9d04768f74df9eb47d3a55601d54c99774c19ef89cfb7e31",
    "vietocr/encoder_fp16.onnx": "e712d82d708384e6df4e524ec763e418c65d16985d5d4971edf940cae430f2ae",
    "vietocr/vocab.txt": "48795e0b373d0e0eeb1acbfc6b0cb067b179375250ab5a78066e436256693d7c",
}


def prepare():
    for name, digest in HASHES.items():
        path = ROOT / name
        if path.exists():
            data = path.read_bytes()
        else:
            base = VIET if name.startswith("vietocr/") else RAPID
            with urlopen(base + name, timeout=120) as response:
                data = response.read(64 * 1024 * 1024)
        if sha256(data).hexdigest() != digest:
            raise ValueError(f"Unexpected SHA-256 for {path}")
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("xb") as stream:
                stream.write(data)
        print(f"Verified {name}")


if __name__ == "__main__":
    prepare()
