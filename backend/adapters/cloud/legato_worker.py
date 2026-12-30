"""Optional, separately deployable Legato 2 image. Returns ABC for local ingestion."""
import modal

app = modal.App("sheet2midi-legato")
image = (modal.Image.debian_slim(python_version="3.12")
         .apt_install("git", "libgl1", "libglib2.0-0", "libgomp1")
         .pip_install("torch==2.6.0", "torchvision==0.21.0", "transformers==4.54.0",
                      "accelerate==1.8.0", "numpy==1.26.4", "pillow==11.1.0",
                      "opencv-python==4.11.0.86", "ultralytics==8.4.14")
         .run_commands(
             "git clone --depth 1 --branch v2.0 https://github.com/guang-yng/legato.git /opt/legato"
             " && test $(git -C /opt/legato rev-parse HEAD) = 5dd07d9f494d63036c8bc77a3adefc79a2c27b8e",
             """python -c "from huggingface_hub import snapshot_download; snapshot_download(
                 'guang-yang/legato-2', revision='b45b36b9ed254c62b771da5d0bfd463f8fa87113',
                 local_dir='/opt/checkpoint')" """)
         .env({"PYTHONPATH": "/opt/legato", "HF_HUB_OFFLINE": "1"}))

_model = None


@app.function(image=image, gpu="L4", timeout=30, retries=0, max_containers=1, scaledown_window=2)
def legato_l4(png: bytes) -> str:
    from pathlib import Path
    from tempfile import TemporaryDirectory

    from legato.pipeline import Legato2

    global _model
    if _model is None:
        _model = Legato2.from_pretrained("/opt/checkpoint", device="cuda:0")
    with TemporaryDirectory() as tmp:
        source = Path(tmp) / "page.png"
        source.write_bytes(png)
        return _model(str(source))
