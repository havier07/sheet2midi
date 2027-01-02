"""Offline M0 audit. Run with .venv Python and the separate HOMR environment."""
import argparse
import hashlib
import json
import os
import platform
import re
import sys
import threading
from collections import Counter
from pathlib import Path
from statistics import mean
from time import perf_counter
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "tmp_out/m0"
HOMR = ROOT / ".venv-homr"
PYTHON = HOMR / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
sys.path[:0] = [str(ROOT), str(OUT / "deps")]


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf8")


def worker():
    # HomrWorker copies this entry point to its own ASCII workspace under -I.
    # Use v4.6 session settings, but bypass the three-image XML result cache.
    reply = os.fdopen(os.dup(1), "w", encoding="ascii")
    os.dup2(2, 1)
    sys.path.insert(0, str(Path(os.environ["M0_ROOT"]) / "backend/pipeline/omr"))
    import _homr_inference as runner

    stats = Counter()
    runner._configure(stats, tune=True, profile=False)
    import onnxruntime as ort
    from homr.transformer.decoder_inference import ScoreDecoder
    from homr.transformer import configs

    tokens, calls, batches = [], Counter(), Counter()
    generate = ScoreDecoder.generate

    def count(self, *args, **kwargs):
        symbols = generate(self, *args, **kwargs)
        tokens.append(len(symbols))
        return symbols

    ScoreDecoder.generate = count
    session = ort.InferenceSession
    original_run = session.run

    def run(self, *args, **kwargs):
        if self.stage == "segnet":
            feed = args[1] if len(args) > 1 else kwargs["input_feed"]
            batches[str(list(next(iter(feed.values())).shape))] += 1
        return original_run(self, *args, **kwargs)

    session.run = run
    original_bind = ort.IOBinding.bind_cpu_input

    def bind(self, name, arr):
        if name == "input" and arr.ndim == 4 and arr.shape[1] == 3:
            batches[str(list(arr.shape))] += 1
        return original_bind(self, name, arr)

    ort.IOBinding.bind_cpu_input = bind
    original_bound = session.run_with_iobinding

    def bound(self, *args, **kwargs):
        calls[self.stage] += 1
        return original_bound(self, *args, **kwargs)

    session.run_with_iobinding = bound
    config = configs.Config()
    for line in sys.stdin.buffer:
        try:
            runner.infer(Path(json.loads(line)))
            data = dict(seconds=dict(stats), tokens=tokens, bound_calls=dict(calls),
                        batches=dict(batches), ort=ort.__version__, providers=ort.get_available_providers(),
                        decoder=dict(layers=config.decoder_depth, num_heads=config.decoder_heads,
                                     head_dim=config.decoder_dim // config.decoder_heads))
            print(json.dumps({"stats": data}), file=reply, flush=True)
            stats.clear()
            tokens.clear()
            calls.clear()
            batches.clear()
        except Exception as exc:
            print(json.dumps({"error": type(exc).__name__, "detail": str(exc)}), file=reply, flush=True)
            return


def profile():
    import psutil
    from scripts import profile_noir as noir
    from backend.pipeline.omr import homr_engine as homr

    settings = noir.Settings(app_mode="local", homr_python_path=PYTHON)
    engine = homr.HomrEngine(settings, persistent=True, profile=True)
    pool = homr.HomrWorker(runner=Path(__file__).resolve())
    proc = psutil.Process()

    def measure(mode):
        pages, votes, scores, stages = [], [], [], Counter()
        router = noir.router.OMRRouter(settings, homr=engine)
        finished = threading.Event()
        memory = dict(peak_rss=0, peak_private=0, processes=0,
                      min_available=psutil.virtual_memory().available, samples=0)

        def sample():
            children = []
            while not finished.is_set():
                if memory["samples"] % 10 == 0:
                    children = proc.children(recursive=True)
                rss = private = 0
                for process in [proc, *children]:
                    try:
                        info = process.memory_info()
                        rss += info.rss
                        private += getattr(info, "private", info.vms)
                    except psutil.NoSuchProcess:
                        pass
                memory["processes"] = max(memory["processes"], 1 + len(children))
                memory["peak_private"] = max(memory["peak_private"], private)
                memory["peak_rss"] = max(memory["peak_rss"], rss)
                memory["min_available"] = min(memory["min_available"], psutil.virtual_memory().available)
                memory["samples"] += 1
                finished.wait(.05)

        def timed(name, fn, *args, **kwargs):
            start = perf_counter()
            result = fn(*args, **kwargs)
            stages[name] += perf_counter() - start
            return result

        recognize = engine.recognize_once
        verify = noir.stitcher.verify_page

        def infer(*args, **kwargs):
            # Audit-only watchdog. Preserve the production deadline in the trace.
            deadline = kwargs["timeout_sec"]
            kwargs["timeout_sec"] = max(deadline, 600)
            start = perf_counter()
            xml = recognize(*args, **kwargs)
            elapsed = perf_counter() - start
            stats = engine.last_profile.copy()
            if not stats.get("tokens"):
                raise RuntimeError("Missing decoder sequences or XML cache hit")
            stats.update(wall=elapsed, raw_sha256=noir.digest(xml), production_timeout=deadline)
            row["requests"].append(stats)
            stages.update(stats["seconds"])
            stages["homr_other"] += elapsed - sum(stats["seconds"].values())
            return xml

        thread = threading.Thread(target=sample, daemon=True)
        thread.start()
        try:
            start = perf_counter()
            with patch.object(engine, "recognize_once", infer), patch.object(
                noir.stitcher, "verify_page", lambda *a, **kw: timed("cv", verify, *a, **kw)
            ):
                stream = noir.preprocess.preprocess_pdf(noir.PDF, prefetch=True)
                for i in range(3):
                    page = timed("pdf_preprocess_wait", next, stream)
                    row = {"requests": [], "staves": len(page.staves)}
                    pages.append(row)
                    before = perf_counter()
                    previous = sum(stages.values())
                    scores.append(router.recognize_page("m0", page, page_count=3, slash_votes=votes))
                    row["wall"] = perf_counter() - before
                    stages["fusion_router"] += row["wall"] - (sum(stages.values()) - previous)
                    print(mode, i + 1, round(row["wall"], 3), row["requests"][0]["tokens"], flush=True)
                    del page
                if next(stream, None) is not None:
                    raise ValueError("Expected three Noir pages")
            raw = timed("stitch", noir.stitcher.stitch_pages, scores, slash_votes=votes)
            sanitizer = noir.DeterministicSanitizer()
            clean = timed("sanitizer", sanitizer.sanitize, raw)
            out = OUT / mode
            out.mkdir(parents=True, exist_ok=True)
            result = timed("compiler", noir.DeterministicMidiCompiler().compile_clean,
                           clean, out, player=True, omr=True)
            wall = perf_counter() - start
            stages["other"] += wall - sum(stages.values())
        finally:
            finished.set()
            thread.join()
        checks = noir.validate(result, sanitizer)
        sequences = [n for p in pages for n in p["requests"][0]["tokens"]]
        return dict(wall=wall, stages=dict(stages), memory=memory, pages=pages, checks=checks,
                    tokens=dict(count=len(sequences), mean=mean(sequences), max=max(sequences)))

    import numpy as np
    profile_data = dict(pdf_sha256=digest(noir.PDF), ram=psutil.virtual_memory().total,
                        vnni=bool(np._core._multiarray_umath.__cpu_features__.get("AVX512VNNI")),
                        cores=psutil.cpu_count(logical=False), threads=psutil.cpu_count(),
                        os=platform.platform(), cpu=platform.processor())
    try:
        with patch.dict(os.environ, M0_ROOT=str(ROOT)), patch.object(homr, "_worker", pool):
            for mode in ("cold", "warm"):
                profile_data[mode] = measure(mode)
                save(OUT / "profile.json", profile_data)
    finally:
        pool.close()
    if profile_data["cold"]["checks"] != profile_data["warm"]["checks"]:
        raise RuntimeError("Cold/warm output mismatch")
    return profile_data


if __name__ == "__main__" and "--worker" in sys.argv:
    worker()
    sys.exit()


def tensor(value, onnx):
    meta = value.type.tensor_type
    dims = [d.dim_value if d.HasField("dim_value") else d.dim_param or None
            for d in meta.shape.dim] if meta.HasField("shape") else None
    return dict(name=value.name, dtype=onnx.TensorProto.DataType.Name(meta.elem_type),
                shape=dims, dynamic=dims is None or any(type(d) != int for d in dims))


def graph(path):
    import onnx

    model = onnx.load(path, load_external_data=False)
    g = model.graph
    ops = Counter(n.op_type for n in g.node)
    weights = {v.name: onnx.TensorProto.DataType.Name(v.data_type) for v in g.initializer}
    matmuls = [n for n in g.node if n.op_type == "MatMul" and n.input[1] in weights]
    producers = {output: n for n in g.node for output in n.output}
    heads = {}
    for out in g.output:
        # Trace the data operand only, never the shape, scale or bias operand.
        edge = out.name
        chain = []
        while edge in producers:
            node = producers[edge]
            chain.append(node.op_type)
            if node.op_type not in {"Reshape", "Add", "Mul", "Cast", "Identity"}:
                break
            edge = node.input[0]
        if chain and chain[-1] == "MatMulInteger":
            heads[out.name] = chain
    def nested_ops(graph):
        for node in graph.node:
            yield node.op_type
            for attr in node.attribute:
                if attr.HasField("g"):
                    yield from nested_ops(attr.g)
                for subgraph in attr.graphs:
                    yield from nested_ops(subgraph)

    recursive = Counter(nested_ops(g))
    return dict(bytes=path.stat().st_size, sha256=digest(path),
                producer=model.producer_name, initializer_types=dict(Counter(weights.values())),
                integer_heads=heads, quantized_gathers=[n.input[0] for n in g.node
                    if n.op_type == "Gather" and weights.get(n.input[0]) in {"INT8", "UINT8"}],
                recursive_nodes=sum(recursive.values()), recursive_ops=dict(recursive.most_common()),
                opset={o.domain or "ai.onnx": o.version for o in model.opset_import},
                inputs=[tensor(v, onnx) for v in g.input if v.name not in weights],
                outputs=[tensor(v, onnx) for v in g.output],
                nodes=len(g.node), ops=dict(ops.most_common()), constant_rhs_matmul=len(matmuls),
                metadata={m.key: m.value for m in model.metadata_props if "license" in m.key.lower()})


def license_for(path, sha, registry):
    # File names alone are not proof of the right to redistribute a checkpoint.
    family, code, weights, policy = "unverified", None, None, "hold"
    if "homr" in path.parts:
        family, code, weights = "HOMR", "AGPL-3.0 + homr app permission", "CC-BY-SA-4.0"
        policy = "open-with-credit-review-datasets"
    elif sha in registry:
        family, code, weights, policy = "RapidOCR", "Apache-2.0", "Apache-2.0", "notice"
    elif sha == "3f5ec09f1c6c5947ae7cc8db93ed7dd6dd2d164d3d99a6a70387c98848cfb00c":
        family, code, weights, policy = "UVDoc", "MIT (original) / Apache-2.0 (PaddleOCR)", "Apache-2.0", "notice"
    elif "vietocr" in path.parts:
        family, code = "VietOCR", "Apache-2.0 (upstream)"
    elif "onnxruntime" in path.parts and "datasets" in path.parts:
        family, code, policy = "ORT samples", "MIT", "exclude"
    return dict(family=family, source=code, weights=weights, distribution=policy,
                registry_url=registry.get(sha), s2mbin_allowed=policy == "notice")


def inventory():
    from importlib.metadata import distributions
    import onnxruntime as ort

    packages, registry, evidence = {}, {}, {}
    for env in (ROOT / ".venv", HOMR):
        for site in [env / "Lib/site-packages", *env.glob("lib/python*/site-packages")]:
            if not site.is_dir():
                continue
            for dist in distributions(path=[str(site)]):
                if dist.name.lower() not in {"rapidocr", "rapidocr-onnxruntime", "homr", "onnxruntime"}:
                    continue
                key = env.name + "/" + dist.name
                packages[key] = dict(version=dist.version, license=dist.metadata.get("License-Expression")
                                     or dist.metadata.get("License"))
                for file in dist.files or []:
                    if file.name in {"METADATA", "LICENSE", "LICENSE_EXCEPTION.md", "MODEL_LICENSES.md",
                                     "default_models.yaml"}:
                        p = Path(dist.locate_file(file))
                        evidence[p.relative_to(ROOT).as_posix()] = digest(p)
                        if file.name == "default_models.yaml":
                            for url, sha in re.findall(r"model_dir:\s+(\S+\.onnx)\s+SHA256:\s+([a-f0-9]{64})",
                                                       p.read_text(encoding="utf8")):
                                registry[sha] = url
    files = {}
    for folder in (ROOT / "models", ROOT / ".venv", HOMR):
        for path in sorted(folder.rglob("*.onnx")):
            info = graph(path)
            info["license"] = license_for(path, info["sha256"], registry)
            files[path.relative_to(ROOT).as_posix()] = info
    return dict(models=files, packages=packages, evidence_sha256=evidence,
                ort=ort.__version__, providers=ort.get_available_providers())


def analyse(data, profile):
    models = data["models"]
    decoder = next(g for p, g in models.items() if "/homr/transformer/decoder_" in p)
    first = profile["cold"]["pages"][0]["requests"][0]
    config = first["decoder"]
    for direction, prefix in (("inputs", "cache_in"), ("outputs", "cache_out")):
        cache = {v["name"]: v for v in decoder[direction] if v["name"].startswith(prefix)}
        if set(cache) != {prefix + str(i) for i in range(config["layers"] * 4)}:
            raise ValueError("Unexpected HOMR cache topology")
        if direction == "inputs" and any(v["shape"][1::2] != [config["num_heads"], config["head_dim"]]
                                         for v in cache.values()):
            raise ValueError("Cache dimensions disagree with installed HOMR")
    data["decoder"] = dict(config, cache_pairs=len(cache), mode="incremental")
    data["profile"] = profile
    cold, warm = profile["cold"], profile["warm"]
    for a, b in zip(cold["pages"], warm["pages"], strict=True):
        for left, right in zip(a["requests"], b["requests"], strict=True):
            if any(left[k] != right[k] for k in ("raw_sha256", "tokens", "decoder", "ort", "providers")):
                raise ValueError("Noir request parity failed")
    for mode in ("cold", "warm"):
        run = profile[mode]
        if run["memory"]["samples"] < 1 or run["memory"]["processes"] < 2:
            raise ValueError("Incomplete memory trace")
        shares = {k: v / run["wall"] for k, v in run["stages"].items()}
        run["percent"] = {k: v * 100 for k, v in shares.items()}
        run["amdahl"] = {}
        for group in ("segnet", "encoder", "decoder", "encoder+decoder", "segnet+encoder+decoder"):
            f = sum(shares[k] for k in group.split("+"))
            run["amdahl"][group] = dict(limit=1 / (1 - f), floor_s=run["wall"] * (1 - f),
                                        at_2x_s=run["wall"] * (1 - f / 2))
    if cold["checks"] != warm["checks"]:
        raise ValueError("Noir parity failed")


def render(data):
    p = data["profile"]
    cold, warm = p["cold"], p["warm"]
    first = cold["pages"][0]["requests"][0]
    models = data["models"]
    counts = Counter(m["license"]["family"] for m in models.values())
    checks = warm["checks"]
    t = warm["tokens"]
    decoder = data["decoder"]
    dec = next(g for path, g in models.items() if "/homr/transformer/decoder_" in path)
    enc = next(g for path, g in models.items() if "/homr/transformer/encoder_" in path)
    batch = Counter()
    for page in warm["pages"]:
        batch.update(page["requests"][0]["batches"])
    stages = sorted(set(cold["stages"]) | set(warm["stages"]),
                    key=lambda k: -warm["stages"].get(k, 0))
    lines = [
        "# M0 · HOMR và s2m-symnet",
        "",
        f"Noir.pdf · 3 trang · {cold['wall']:.2f} s lạnh, **{warm['wall']:.2f} s ấm**. "
        f"Chặng lớn nhất khi ấm là **{stages[0]}** ({warm['percent'][stages[0]]:.1f}%). "
        f"Mục tiêu 45 s cần tăng tốc {warm['wall']/45:.2f}×.",
        "",
        "## Đo trên máy cục bộ",
        "",
        f"Windows 11 Pro, i5-1135G7 {p['cores']}C/{p['threads']}T, Iris Xe, "
        f"{p['ram']/2**30:.2f} GiB RAM khả dụng cho OS, AVX512VNNI={p['vnni']}. "
        f"ORT ứng dụng {data['ort']} ({', '.join(data['providers'])}), "
        f"HOMR {first['ort']} ({', '.join(first['providers'])}).",
        "",
        "Một cặp đo trên cùng worker CPU. Lạnh gồm import và tạo session, không xóa cache đĩa OS. "
        "Ấm chạy lại suy luận thật, bỏ cache XML. Đồng hồ bắt đầu trước khi đọc PDF, dừng sau compile. "
        "Không tính validate, audit graph và khởi động Python cha. Prefetch song song chỉ tính thời gian đợi trang. "
        "homr_other gồm xử lý ảnh, tìm khuông, vòng Python, I/O và IPC ngoài session. "
        "fusion_router gồm PNG, ngữ cảnh, OCR và phần router ngoài CV. staff là graph quan hệ khuông.",
        "",
        "| Chặng | Lạnh (s) | % | Ấm (s) | % |", "|---|---:|---:|---:|---:|",
    ]
    for name in stages:
        cells = "".join(f" {r['stages'].get(name,0):.3f} | {r['percent'].get(name,0):.2f} |"
                        for r in (cold, warm))
        lines.append(f"| {name} |" + cells)
    lines += ["", "| Lượt | Trang 1/2/3 (s, router) | RSS đỉnh MiB | Private đỉnh MiB | RAM trống thấp nhất MiB |",
              "|---|---|---:|---:|---:|"]
    for name, run in (("Lạnh", cold), ("Ấm", warm)):
        m = run["memory"]
        times = " / ".join(f"{v['wall']:.2f}" for v in run["pages"])
        lines.append(f"| {name} | {times} | {m['peak_rss']/2**20:.1f} | {m['peak_private']/2**20:.1f} "
                     f"| {m['min_available']/2**20:.2f} |")
    exceeded = [f"{mode} p{i}" for mode in ("cold","warm")
                for i, page in enumerate(p[mode]["pages"], 1)
                for req in page["requests"] if req["wall"] > req["production_timeout"]]
    lines += [
        "",
        f"Lấy mẫu cây tiến trình mỗi ~50 ms, cập nhật PID sau 10 mẫu. RSS có thể đếm trùng trang dùng chung, "
        "private là bộ nhớ cam kết riêng, không đồng nghĩa với RAM cư trú. Lượt khảo sát trước gặp E311 "
        "khi chạy ấm ở 180 s. Watchdog audit 600 s, giữ timeout sản xuất. "
        f"Yêu cầu vượt ngân sách gốc trong cặp đo này gồm {', '.join(exceeded) or '0 trường hợp'}. "
        "RAM thấp và tải nền làm thời gian dao động. Không coi một cặp đo là phân vị hay lợi ích nhân quả của cache.",
        "",
        f"Đối chiếu lạnh/ấm bằng profile_noir.validate và SHA-256 của XML sạch, MIDI thường và strict. "
        f"XSD đạt, {checks['ids']} ID, {checks['events']} sự kiện, {checks['warnings']} cảnh báo, "
        f"drift {checks['drift_ms']:.3g} ms.",
        "",
        "## Phản biện và lựa chọn M1",
        "",
        f"Decoder có {decoder['layers']} lớp × {decoder['num_heads']} đầu × {decoder['head_dim']}, "
        f"{decoder['cache_pairs']} cache_in/out, cache_len và token [1,1]. "
        "ScoreDecoder.generate dùng token cuối, tái sử dụng OrtValue và thu ngắn context sau bước đầu. "
        f"Trên {sum(v['staves'] for v in warm['pages'])} khuông in, HOMR giải mã {t['count']} hệ piano hai khuông, "
        f"trung bình **{t['mean']:.2f}**, tối đa **{t['max']}** token/hệ (không BOS/EOS). "
        "Không có chuỗi tách theo từng tay. Độ dài theo trang là "
        + " / ".join(str(v["requests"][0]["tokens"]) for v in warm["pages"]) + ".",
        "",
        "| Giả thuyết | Quyết định và rủi ro |", "|---|---|",
        "| Thêm KV-cache | Đã có. Đo bind/copy, xử lý logits và vòng Python trước khi thay graph. Kiểm tra parity từng token. |",
        f"| FP16 DirectML, tile theo trang | SegNet đã cố định 320×320, chỉ N động. "
        + ", ".join(f"{n} batch {shape}" for shape, n in batch.items()) + ". "
        "Không có DmlExecutionProvider. Thử riêng N=1/2 với ORT DML biệt lập, đo copy và khởi tạo DX12. "
        "Chưa có bằng chứng shader biên dịch lại theo trang. |",
        f"| Dynamic INT8 decoder | Đã lượng tử hóa động, {dec['ops'].get('MatMulInteger',0)} MatMulInteger "
        f"và {dec['ops'].get('DynamicQuantizeLinear',0)} DynamicQuantizeLinear. Không lượng tử lại. "
        f"{len(dec['quantized_gathers'])} bảng embedding UINT8 và {len(dec['integer_heads'])} đầu logits dùng "
        "MatMulInteger dù output FLOAT. Muốn giữ FP32 nguyên bản cần checkpoint gốc và xuất lại. |",
        f"| Dynamic INT8 encoder | {enc['ops'].get('Gemm',0)} Gemm, {enc['ops'].get('Conv',0)} Conv, "
        f"{enc['ops'].get('MatMul',0)} MatMul. Thử chuyển Gemm đủ điều kiện sang MatMul + Add trên bản sao. "
        "Giữ Conv, LayerNorm, Softmax và cache theo độ chính xác gốc. Đối chiếu XML, hai MIDI và RAM. |",
        "| Nhãn hình học và lời dài | Giữ ngữ cảnh CV cho pedal, tuplet, mũi tên. "
        "Để wedge, tie, gạch grace và dashes cho CV, chữ dài cho s2m-text. |",
        "",
        "Amdahl trên lượt ấm, giữ nguyên mọi chi phí khác, với tỷ phần f và giới hạn 1/(1−f).",
        "",
        "| Graph | Nếu nhanh gấp đôi (s) | Sàn lý tưởng (s) | Trần tăng tốc |", "|---|---:|---:|---:|",
    ]
    for key, v in warm["amdahl"].items():
        lines.append(f"| {key} | {v['at_2x_s']:.2f} | {v['floor_s']:.2f} | {v['limit']:.2f}× |")
    floor = warm["amdahl"]["segnet+encoder+decoder"]["floor_s"]
    private = max(r["memory"]["peak_private"] for r in (cold, warm)) / 2**30
    lines += [
        "",
        f"Ngay cả khi bỏ thời gian ba graph, phần còn lại cần giảm thêm {max(0, floor-45):.2f} s để chạm 45 s. "
        "Tách chi phí ngoài graph trước. Ưu tiên tái sử dụng worker và cache XML khi trang giống hệt.",
        "",
        f"Điểm khởi đầu scheduler M1, chưa benchmark A/B. Một job, CPU với decoder INT8 hiện tại, ORT tối đa 4 luồng không spin, "
        f"OpenCV 2, SegNet batch 2. Private đỉnh {private:.2f} GiB. Dự trù thêm 1 GiB cho OS khi nhận job mới. "
        "Khi RAM khả dụng dưới 1 GiB, thử batch 1, tắt prefetch và không nạp thêm session GPU. "
        "Chỉ thử nâng lại khi trên 2 GiB sau hai trang. Đo lại theo tải, không tăng timeout sản xuất.",
        "",
        f"## {len(models)} tệp ONNX · kể cả bản trùng",
        "",
        "Đếm node graph chính trước tối ưu ORT. JSON lưu toàn bộ tên, shape, dtype, opset theo domain, "
        "histogram op, cả số node đệ quy qua nhánh If, số MatMul có vế phải hằng, SHA-256, bằng chứng license và từng request.",
        "",
        "| Tệp | MiB | Opset | Node | Top 3 op | MatMul hằng |",
        "|---|---:|---|---:|---|---:|",
    ]
    for path, g in models.items():
        top = ", ".join(f"{op} ×{n}" for op, n in list(g["ops"].items())[:3])
        lines.append(f"| {path.split('/')[0]}/{Path(path).name} | {g['bytes']/2**20:.2f} | "
                     f"{','.join(map(str,g['opset'].values()))} | {g['nodes']} | {top} | "
                     f"{g['constant_rhs_matmul']} |")
    lines.extend(["", "Phân loại theo tệp · " + ", ".join(f"{k} {v}" for k, v in counts.items())])
    cols = ("MatMul", "MatMulInteger", "Gemm", "Conv", "Attention", "MultiHeadAttention",
            "LayerNormalization", "SkipLayerNormalization", "Loop", "If")
    lines.extend(["", "| HOMR | " + " | ".join(cols) + " |", "|---|" + "---:|" * len(cols)])
    for path, g in models.items():
        if g["license"]["family"] == "HOMR":
            key = Path(path).stem.split("-")[0]
            lines.append(f"| {key} | " + " | ".join(str(g["ops"].get(op, 0)) for op in cols) + " |")
    lines.extend(["", "Đếm theo tên op. Attention phân rã vẫn có thể xuất hiện dưới dạng MatMul và Softmax."])
    return "\n".join(lines) + "\n"


REPORT = ROOT / "docs/AI_AUDIT_M0.md"
MARKER = "<!-- M0:spec -->"


def check_contract():
    from backend.pipeline.omr.symnet_taxonomy import labels_sha256, load_labels
    import jsonschema

    labels = load_labels()
    manifest = json.loads((ROOT / "models/manifest.json").read_bytes())
    schema = json.loads((ROOT / "shared/data/manifest.schema.json").read_bytes())
    jsonschema.validate(manifest, schema)
    if manifest["symnet"]["labels_sha256"] != labels_sha256():
        raise ValueError("Wrong taxonomy in manifest")
    print(f"SymNet {len(labels)} classes, schema OK, {labels_sha256()}")
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--reuse-profile", action="store_true", help="Use local measured profile.json")
    group.add_argument("--check", action="store_true", help="Validate taxonomy, schema and local graphs without inference")
    args = parser.parse_args()
    manifest = check_contract()
    if args.check:
        data = inventory()
        print(f"Read {len(data['models'])} graphs")
        return
    measured = json.loads((OUT / "profile.json").read_bytes()) if args.reuse_profile else profile()
    if measured["pdf_sha256"] != digest(ROOT / "tests/fixtures/Noir.pdf"):
        raise ValueError("Stale Noir input")
    data = inventory()
    data["manifest"] = manifest
    analyse(data, measured)
    report = render(data)
    spec = REPORT.read_text(encoding="utf8").split(MARKER, 1)[1]
    save(OUT / "onnx_audit.json", data)
    REPORT.write_text(report + "\n" + MARKER + spec, encoding="utf8", newline="\n")
    print(f"Audited {len(data['models'])} graphs. {REPORT}")


if __name__ == "__main__":
    main()


