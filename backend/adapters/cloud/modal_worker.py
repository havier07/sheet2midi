"""Deploy separately with modal deploy backend/adapters/cloud/modal_worker.py."""
import modal

app = modal.App("sheet2midi")
image = (modal.Image.debian_slim(python_version="3.12")
         .apt_install("libgomp1", "libglib2.0-0")
         .pip_install("homr[cuda]==1.0.0")
         .run_commands('python -c "from homr.main import download_weights; download_weights(True, True, False)"'))


@app.function(image=image, gpu="T4", timeout=30, retries=0, max_containers=1, scaledown_window=2)
def homr_t4(png: bytes) -> bytes:
    from pathlib import Path
    from tempfile import TemporaryDirectory

    import onnxruntime as ort

    ort.preload_dlls(directory="")
    if "CUDAExecutionProvider" not in ort.get_available_providers():
        raise RuntimeError("Missing CUDA provider")
    from homr.main import ProcessingConfig, XmlGeneratorArguments, process_image

    with TemporaryDirectory() as tmp:
        source = Path(tmp) / "page.png"
        source.write_bytes(png)
        config = ProcessingConfig(enable_debug=False, enable_cache=False,
                                  write_staff_positions=False, read_staff_positions=False,
                                  selected_staff=-1, transformer_use_gpu=True,
                                  segnet_use_gpu=True, coreml_encoder=False, title_detection=False)
        process_image(str(source), config, XmlGeneratorArguments())
        return source.with_suffix(".musicxml").read_bytes()
