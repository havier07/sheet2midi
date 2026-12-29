"""Inspect the local S4A UVDoc model and verify the CPU image-to-image contract."""
from pathlib import Path

import numpy as np
import onnxruntime as ort


def main():
    model = Path(__file__).resolve().parents[1] / "models" / "UVDoc.onnx"
    session = ort.InferenceSession(str(model), providers=["CPUExecutionProvider"])
    for role, nodes in (("input", session.get_inputs()), ("output", session.get_outputs())):
        for node in nodes:
            print(role, node.name, node.type, node.shape)
    image = np.ones((1, 3, 256, 192), dtype=np.float32)
    image[:, :, 48:216:12, 24:168] = 0
    result = session.run(None, {session.get_inputs()[0].name: image})[0]
    if (result.shape != image.shape or result.dtype != image.dtype or not np.isfinite(result).all()
            or result.min() < -.001 or result.max() > 1.001):
        raise ValueError("Expected a normalized NCHW float image at the input resolution")
    print("CPU OK", result.shape, float(result.min()), float(result.max()))


if __name__ == "__main__":
    main()
