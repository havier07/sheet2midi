"""Standalone entry point copied into an ASCII workspace in the HOMR venv."""
import hashlib
import json
import os
import sys
from collections import Counter, OrderedDict
from functools import partial
from pathlib import Path
from time import perf_counter


def infer(source: Path) -> None:
    # Avoid homr.main.main, which can download weights or parse unrelated args.
    from homr.main import ProcessingConfig, XmlGeneratorArguments, process_image

    config = ProcessingConfig(enable_debug=False, enable_cache=False,
                              write_staff_positions=False, read_staff_positions=False,
                              selected_staff=-1, transformer_use_gpu=False,
                              segnet_use_gpu=False, coreml_encoder=False, title_detection=False)
    process_image(str(source), config, XmlGeneratorArguments())


def _configure(stats, *, tune, profile):
    """Confine session options and optional instrumentation to this interpreter."""
    started = perf_counter()
    import onnxruntime as ort
    from homr import main

    if tune:
        # Avoid retaining the workspace for eight full SegNet tiles alongside
        # the transformer. Each tile still sees the same pixels and weights.
        main.extract = partial(main.extract, batch_size=2)
        main.cv2.setNumThreads(2)

    class Session(ort.InferenceSession):
        def __init__(self, path, *args, **kwargs):
            self.stage = Path(path).stem.split("_")[0]
            if tune and not args and "sess_options" not in kwargs:
                options = ort.SessionOptions()
                options.intra_op_num_threads = min(4, os.cpu_count() or 1)
                options.add_session_config_entry("session.intra_op.allow_spinning", "0")
                kwargs["sess_options"] = options
            start = perf_counter()
            super().__init__(path, *args, **kwargs)
            stats["weights"] += perf_counter() - start

        def run_with_iobinding(self, *args, **kwargs):
            start = perf_counter()
            result = super().run_with_iobinding(*args, **kwargs)
            stats[self.stage] += perf_counter() - start
            return result

        def run(self, *args, **kwargs):
            start = perf_counter()
            result = super().run(*args, **kwargs)
            stats[self.stage] += perf_counter() - start
            return result

    ort.InferenceSession = Session
    if profile:
        def timed(fn):
            def measure(*args, **kwargs):
                start = perf_counter()
                result = fn(*args, **kwargs)
                stats[fn.__name__] += perf_counter() - start
                return result
            return measure

        for name in ("detect_staff", "predict_symbols"):
            setattr(main, name, timed(getattr(main, name)))
    stats["imports"] = perf_counter() - started


def serve(recognize=infer, *, profile=False):
    # Reserve the original pipe exclusively for replies, including when native
    # libraries write to stdout. EOF also shuts down an orphaned idle worker.
    reply = os.fdopen(os.dup(1), "w", encoding="ascii")
    os.dup2(2, 1)
    stats = Counter()
    cache = OrderedDict()
    for line in sys.stdin.buffer:
        source = Path(json.loads(line))
        output = source.with_suffix(".musicxml")
        stats.clear()
        try:
            key = hashlib.sha256(source.read_bytes()).digest()
            if key in cache:
                cache.move_to_end(key)
                output.write_bytes(cache[key])
                stats["cache_hit"] = 1
            else:
                if recognize is infer and "homr.main" not in sys.modules:
                    _configure(stats, tune=True, profile=profile)
                recognize(source)
                if output.is_file() and output.stat().st_size <= 1024 * 1024:
                    cache[key] = output.read_bytes()
                    if len(cache) > 3:
                        cache.popitem(last=False)
            print(json.dumps({"stats": stats}), file=reply, flush=True)
        except (MemoryError, ImportError, OSError, RuntimeError, ValueError) as exc:
            # A failed native session is never reused. The parent owns retries.
            print(json.dumps({"error": type(exc).__name__, "detail": str(exc)[-512:]}),
                  file=reply, flush=True)
            return


if __name__ == "__main__":
    if sys.argv[1] == "--worker":
        serve(profile="--profile" in sys.argv)
    else:
        source = Path(sys.argv[1])
        if "--profile" in sys.argv:
            stats = Counter()
            _configure(stats, tune=False, profile=True)
            infer(source)
            source.with_suffix(".json").write_text(json.dumps(stats), encoding="ascii")
        else:
            infer(source)
