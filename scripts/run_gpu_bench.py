#!/usr/bin/env python3
"""GPU-first local-model benchmarks on the frozen synthetic SPY window.

Same single-window protocol as PR #240 (cutoff 2847, 512-bar context,
21 realized steps, naive MAE 107.83 bps): every forecasting case runs
past-only inference on the identical window and is scored in bps against
``adj_close``. BGE-small embedding cases encode 100 deterministic
synthetic texts in batches of 32.

Each case runs in its own subprocess (``--worker``) so memory is honest:
peak RAM is the ``ru_maxrss`` delta inside the worker (baseline taken
after ``torch`` import, before model load) and peak VRAM is
``torch.cuda.max_memory_allocated`` for the whole load+inference span.
Timing is warmup (1 untimed inference) + median of 3 timed inferences;
model load is timed separately. CPU cases in this script re-measure the
recorded CPU baselines in the same environment.

Single-window evidence only -- no promotion claim. Weights are read
``local_files_only`` from the shared HF cache; pass ``--download-missing``
to fetch the pinned revisions listed here (once) into that cache.

Usage:
    PYTHONPATH=src /tmp/gpu-bench-venv/bin/python scripts/run_gpu_bench.py \
        --snapshot-root /tmp/gpu-bench-snapshot \
        --kronos-src /tmp/kronos-src \
        --out docs/evidence/gpu-bench-2026-12-11.json
"""

from __future__ import annotations

import argparse
import json
import math
import os
import resource
import statistics
import subprocess
import sys
import time
import traceback
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

if __package__:
    from .gpu_bench_guard import require_gpu_benchmark
else:
    from gpu_bench_guard import require_gpu_benchmark

REPO_ROOT = Path(__file__).resolve().parents[1]
SCHEMA_VERSION = "advisorai.research.gpu-bench.v1"
CONTEXT_BARS = 512
HORIZON = 21
EXPECTED_CUTOFF = 2847
SEED = 20261114
WARMUP_REPS = 1
TIMED_REPS = 3

KRONOS_SMALL_REPO = "NeoQuasar/Kronos-small"
KRONOS_SMALL_REVISION = "901c26c1332695a2a8f243eb2f37243a37bea320"
KRONOS_BASE_REPO = "NeoQuasar/Kronos-base"
# HF registry metadata 2026-12-11 (blobs=true): 409,264,008 B safetensors, MIT.
KRONOS_BASE_REVISION = "2b554741eca47781b64468546e77fef3e85130e6"
KRONOS_BASE_BYTES = 409_264_008
KRONOS_TOKENIZER_REPO = "NeoQuasar/Kronos-Tokenizer-base"
KRONOS_TOKENIZER_REVISION = "0e0117387f39004a9016484a186a908917e22426"
KRONOS_CODE_COMMIT = "67b630e67f6a18c9e9be918d9b4337c960db1e9a"

CHRONOS_SMALL_REPO = "autogluon/chronos-2-small"
CHRONOS_SMALL_REVISION = "ddec01313e50b6bc58ebaa92ede81bc24a3d9f9a"
# Larger candidate from the same catalogue: 477,930,472 B, apache-2.0 (<=2 GB).
CHRONOS2_REPO = "autogluon/chronos-2"
CHRONOS2_REVISION = "60088152a34e242427b44c3100014473a0157d53"
CHRONOS2_BYTES = 477_930_472

TTM_R2_REPO = "ibm-granite/granite-timeseries-ttm-r2"
TTM_R2_REVISION = "d6a79570cac0f33d526601cd3a0fc7c80a8f9a2f"
# 5,729,424 B safetensors, apache-2.0 (<=1 GB download gate met).
TTM_R3_REPO = "ibm-granite/granite-timeseries-ttm-r3"
TTM_R3_REVISION = "ea17cfd2e3edcaea21eb8dcecd18bf88971482fa"
TTM_R3_BYTES = 5_729_424

BGE_REPO = "BAAI/bge-small-en-v1.5"
BGE_REVISION = "5c38ec7c405ec4b44b94cc5a9bb96e735b38267a"
BGE_BATCH = 32
BGE_TEXT_COUNT = 100


@dataclass(frozen=True)
class Case:
    name: str
    family: str  # kronos | chronos | ttm | bge
    repo: str
    revision: str
    device: str  # cpu | cuda
    dtype: str  # fp32 | fp16 | fp16-autocast (kronos only; see worker note)


CASES: tuple[Case, ...] = (
    Case("kronos-small/cpu/fp32", "kronos", KRONOS_SMALL_REPO, KRONOS_SMALL_REVISION, "cpu", "fp32"),
    Case("kronos-small/cuda/fp32", "kronos", KRONOS_SMALL_REPO, KRONOS_SMALL_REVISION, "cuda", "fp32"),
    Case("kronos-small/cuda/fp16", "kronos", KRONOS_SMALL_REPO, KRONOS_SMALL_REVISION, "cuda", "fp16-autocast"),
    Case("kronos-base/cuda/fp32", "kronos", KRONOS_BASE_REPO, KRONOS_BASE_REVISION, "cuda", "fp32"),
    Case("kronos-base/cuda/fp16", "kronos", KRONOS_BASE_REPO, KRONOS_BASE_REVISION, "cuda", "fp16-autocast"),
    Case("chronos-2-small/cpu/fp32", "chronos", CHRONOS_SMALL_REPO, CHRONOS_SMALL_REVISION, "cpu", "fp32"),
    Case("chronos-2-small/cuda/fp32", "chronos", CHRONOS_SMALL_REPO, CHRONOS_SMALL_REVISION, "cuda", "fp32"),
    Case("chronos-2-small/cuda/fp16", "chronos", CHRONOS_SMALL_REPO, CHRONOS_SMALL_REVISION, "cuda", "fp16"),
    Case("chronos-2/cuda/fp32", "chronos", CHRONOS2_REPO, CHRONOS2_REVISION, "cuda", "fp32"),
    Case("chronos-2/cuda/fp16", "chronos", CHRONOS2_REPO, CHRONOS2_REVISION, "cuda", "fp16"),
    Case("ttm-r2/cpu/fp32", "ttm", TTM_R2_REPO, TTM_R2_REVISION, "cpu", "fp32"),
    Case("ttm-r2/cuda/fp32", "ttm", TTM_R2_REPO, TTM_R2_REVISION, "cuda", "fp32"),
    Case("ttm-r2/cuda/fp16", "ttm", TTM_R2_REPO, TTM_R2_REVISION, "cuda", "fp16"),
    Case("ttm-r3/cpu/fp32", "ttm", TTM_R3_REPO, TTM_R3_REVISION, "cpu", "fp32"),
    Case("ttm-r3/cuda/fp32", "ttm", TTM_R3_REPO, TTM_R3_REVISION, "cuda", "fp32"),
    Case("bge-small/cpu/fp32", "bge", BGE_REPO, BGE_REVISION, "cpu", "fp32"),
    Case("bge-small/cuda/fp32", "bge", BGE_REPO, BGE_REVISION, "cuda", "fp32"),
    Case("bge-small/cuda/fp16", "bge", BGE_REPO, BGE_REVISION, "cuda", "fp16"),
)

BGE_TOPICS: tuple[str, ...] = (
    "SPY closes higher as banks report stronger quarterly earnings",
    "the ten-year Treasury yield rose after the jobs report",
    "small-cap stocks fell on weak retail sales data",
    "the Federal Reserve held rates steady and signaled patience",
    "oil prices declined amid concerns over slowing global demand",
)


def bge_texts(count: int = BGE_TEXT_COUNT) -> list[str]:
    """100 deterministic synthetic headlines (no market data)."""
    return [
        f"Headline {i}: {BGE_TOPICS[i % len(BGE_TOPICS)]}; turnover and breadth "
        f"were mixed in session {i}."
        for i in range(count)
    ]


def mae_bps(pred: list[float], realized: list[float], cutoff_close: float) -> float:
    return (
        sum(abs(p - r) for p, r in zip(pred, realized, strict=True))
        / len(realized)
        / cutoff_close
        * 10_000
    )


def rss_mib() -> int:
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024


def hf_snapshot_dir(repo: str, revision: str | None = None) -> Path | None:
    """Cached snapshot dir for a repo (pinned revision preferred)."""
    cache = Path.home() / ".cache" / "huggingface" / "hub"
    root = cache / f"models--{repo.replace('/', '--')}" / "snapshots"
    if not root.is_dir():
        return None
    if revision and (root / revision / "model.safetensors").is_file():
        return root / revision
    for candidate in sorted(root.iterdir(), reverse=True):
        if (candidate / "model.safetensors").is_file():
            return candidate
    return None


def window(snapshot_root: Path, symbol: str = "SPY") -> dict[str, Any]:
    """The #240 window: min rows such that cutoff_index == 2847 expected."""
    from advisorai.research.replay import load_snapshot_bars

    bars, snapshot_hash = load_snapshot_bars(snapshot_root)
    rows = bars[symbol]
    closes = [float(r["adj_close"]) for r in rows]
    cutoff = len(closes) - HORIZON - 1
    return {
        "snapshot_hash": snapshot_hash,
        "rows": rows,
        "closes": closes,
        "cutoff_index": cutoff,
        "context": closes[cutoff - CONTEXT_BARS + 1 : cutoff + 1],
        "context_rows": rows[cutoff - CONTEXT_BARS + 1 : cutoff + 1],
        "realized_rows": rows[cutoff + 1 : cutoff + 1 + HORIZON],
        "realized": closes[cutoff + 1 : cutoff + 1 + HORIZON],
        "cutoff_close": closes[cutoff],
    }


def _sync(torch: Any, device: str) -> None:
    if device == "cuda":
        torch.cuda.synchronize()


def _timed_reps(torch: Any, device: str, infer: Any) -> tuple[list[float], list[Any]]:
    """Warmup (untimed) + TIMED_REPS timed inferences; returns (times, outputs)."""
    torch.manual_seed(SEED)
    infer()  # warmup, untimed
    _sync(torch, device)
    times: list[float] = []
    outputs: list[Any] = []
    for _ in range(TIMED_REPS):
        torch.manual_seed(SEED)
        started = time.perf_counter()
        outputs.append(infer())
        _sync(torch, device)
        times.append(time.perf_counter() - started)
    return times, outputs


def _kronos_infer(case: Case, snapshot_root: Path, kronos_src: Path) -> tuple[Any, Any, float, dict]:
    import pandas as pd
    import torch

    from advisorai.research.modelfabric import _load_kronos_modules

    loaded = _load_kronos_modules(kronos_src)
    if loaded is None:
        raise RuntimeError("upstream Kronos code not loadable from kronos_src/model/")
    kronos_cls, tokenizer_cls, predictor_cls = loaded
    win = window(snapshot_root)
    small_dir = hf_snapshot_dir(case.repo, case.revision)
    tok_dir = hf_snapshot_dir(KRONOS_TOKENIZER_REPO, KRONOS_TOKENIZER_REVISION)
    if small_dir is None or tok_dir is None:
        raise RuntimeError(f"cached Kronos weights missing for {case.repo}@{case.revision}")
    device = "cuda" if case.device == "cuda" else "cpu"
    started = time.perf_counter()
    torch.manual_seed(SEED)
    tokenizer = tokenizer_cls.from_pretrained(str(tok_dir))
    model = kronos_cls.from_pretrained(str(small_dir))
    if case.dtype == "fp16":
        model = model.to(torch.float16)
        tokenizer = tokenizer.to(torch.float16)
    predictor = predictor_cls(model, tokenizer, device=device, max_context=CONTEXT_BARS)
    load_s = time.perf_counter() - started
    frame = pd.DataFrame(
        {
            "open": [float(r["open"]) for r in win["context_rows"]],
            "high": [float(r["high"]) for r in win["context_rows"]],
            "low": [float(r["low"]) for r in win["context_rows"]],
            "close": [float(r["adj_close"]) for r in win["context_rows"]],
            "volume": [float(r["volume"]) for r in win["context_rows"]],
        }
    )
    x_ts = pd.Series(pd.to_datetime([r["date"] for r in win["context_rows"]]))
    y_ts = pd.Series(pd.to_datetime([r["date"] for r in win["realized_rows"]]))

    def infer() -> list[float]:
        # Upstream `generate` hard-casts inputs to float32, so a plain
        # .half() model fails on dtype mismatch; fp16 runs under autocast
        # with fp32 weights (labelled fp16-autocast in the case dtype).
        kwargs: dict[str, Any] = {}
        if case.dtype == "fp16-autocast" and device == "cuda":
            ctx = torch.autocast("cuda", dtype=torch.float16)
            kwargs["ctx"] = ctx
        else:
            import contextlib

            kwargs["ctx"] = contextlib.nullcontext()
        with kwargs["ctx"]:
            pred = predictor.predict(
                frame, x_ts, y_ts, pred_len=HORIZON, T=1.0, top_k=0, top_p=0.9,
                sample_count=1, verbose=False,
            )
        return [float(v) for v in pred["close"].tolist()[:HORIZON]]

    return torch, infer, load_s, win


def _chronos_infer(case: Case, snapshot_root: Path) -> tuple[Any, Any, float, dict]:
    import torch

    from advisorai.research.modelfabric import _chronos_pipeline_class

    resolved = _chronos_pipeline_class()
    if resolved is None:
        raise RuntimeError("no Chronos2Pipeline in transformers or chronos-forecasting")
    origin, pipeline_cls = resolved
    win = window(snapshot_root)
    snap_dir = hf_snapshot_dir(case.repo, case.revision)
    if snap_dir is None:
        raise RuntimeError(f"cached Chronos weights missing for {case.repo}@{case.revision}")
    dtype = torch.float16 if case.dtype == "fp16" else torch.float32
    device = "cuda" if case.device == "cuda" else "cpu"
    started = time.perf_counter()
    pipeline = None
    errors: list[str] = []
    for extra in ({"dtype": dtype}, {"torch_dtype": dtype}, {}):
        try:
            pipeline = pipeline_cls.from_pretrained(str(snap_dir), local_files_only=True, **extra)
            break
        except Exception as exc:  # noqa: BLE001 - record every load attempt failure
            errors.append(f"{type(exc).__name__}: {exc}")
    if pipeline is None:
        raise RuntimeError(f"Chronos load failed: {errors}")
    # chronos-forecasting Chronos2Pipeline has no .to(); the inner
    # Chronos2Model (pipeline.model) is the nn.Module to move/cast. Its
    inner = getattr(pipeline, "model", pipeline)
    if hasattr(inner, "to"):
        inner.to(device=device, dtype=dtype)
    load_s = time.perf_counter() - started
    if origin.startswith("chronos-forecasting"):
        tensor = torch.tensor([win["context"]], dtype=dtype).unsqueeze(1)
    else:
        tensor = torch.tensor([win["context"]], dtype=dtype)
    # Keep inputs on CPU: Chronos2Pipeline.predict moves context to
    # model.device itself, and CUDA tensors trip its pin_memory DataLoader.

    def infer() -> list[float]:
        quantiles_out = pipeline.predict_quantiles(
            tensor, prediction_length=HORIZON, quantile_levels=[0.5]
        )
        if isinstance(quantiles_out, tuple):
            first = quantiles_out[0][0]
            median_t = first[0, :, 0] if first.ndim == 3 else first[:, 0]
        else:
            median_t = quantiles_out[0, :, 6]
        return [float(v) for v in median_t.detach().cpu().reshape(-1).tolist()[:HORIZON]]

    return torch, infer, load_s, win


def _ttm_infer(case: Case, snapshot_root: Path) -> tuple[Any, Any, float, dict]:
    import torch
    from tsfm_public.models.tinytimemixer.configuration_tinytimemixer import (
        TinyTimeMixerConfig,
    )

    from advisorai.research.modelfabric import _ttm_model_class, verify_loaded_checkpoint

    win = window(snapshot_root)
    snap_dir = hf_snapshot_dir(case.repo, case.revision)
    if snap_dir is None:
        raise RuntimeError(f"cached TTM weights missing for {case.repo}@{case.revision}")
    dtype = torch.float16 if case.dtype == "fp16" else torch.float32
    device = "cuda" if case.device == "cuda" else "cpu"
    started = time.perf_counter()
    config = TinyTimeMixerConfig.from_pretrained(str(snap_dir), local_files_only=True)
    decompose = getattr(config, "decompose", False) is True
    model_cls = _ttm_model_class(decompose=decompose)
    if model_cls is None:
        raise RuntimeError(f"tsfm_public TTM class for decompose={decompose} unavailable")
    model = model_cls.from_pretrained(str(snap_dir), config=config, local_files_only=True)
    verify_loaded_checkpoint(model, snap_dir, context="ttm")
    model.eval()
    if hasattr(model, "to"):
        model = model.to(device=device, dtype=dtype)
    load_s = time.perf_counter() - started
    past = torch.tensor(win["context"], dtype=dtype).reshape(1, CONTEXT_BARS, 1).to(device)

    def infer() -> list[float]:
        with torch.no_grad():
            output = model(past_values=past, return_loss=False)
        preds = output.prediction_outputs
        if preds is None:
            preds = output.loc
        if preds is None:
            raise RuntimeError("TTM forward pass returned no point forecast")
        return [float(v) for v in preds.detach().cpu().reshape(-1).tolist()[:HORIZON]]

    return torch, infer, load_s, win


def _bge_infer(case: Case, snapshot_root: Path) -> tuple[Any, Any, float, dict]:
    import torch
    from transformers import AutoModel, AutoTokenizer

    snap_dir = hf_snapshot_dir(case.repo, case.revision)
    if snap_dir is None:
        raise RuntimeError(f"cached BGE weights missing for {case.repo}@{case.revision}")
    dtype = torch.float16 if case.dtype == "fp16" else torch.float32
    device = "cuda" if case.device == "cuda" else "cpu"
    texts = bge_texts()
    started = time.perf_counter()
    tokenizer = AutoTokenizer.from_pretrained(str(snap_dir), local_files_only=True)
    model = AutoModel.from_pretrained(
        str(snap_dir), local_files_only=True, dtype=dtype
    ).to(device)
    model.eval()
    load_s = time.perf_counter() - started

    def infer() -> list[list[float]]:
        embeddings: list[list[float]] = []
        with torch.no_grad():
            for start in range(0, len(texts), BGE_BATCH):
                batch = texts[start : start + BGE_BATCH]
                encoded = tokenizer(
                    batch, padding=True, truncation=True, return_tensors="pt"
                ).to(device)
                out = model(**encoded)
                hidden = out.last_hidden_state  # mean pooling per 1_Pooling config
                mask = encoded["attention_mask"].unsqueeze(-1).to(hidden.dtype)
                pooled = (hidden * mask).sum(1) / mask.sum(1)
                pooled = torch.nn.functional.normalize(pooled, p=2, dim=1)
                embeddings.extend(pooled.detach().cpu().float().tolist())
        return embeddings

    return torch, infer, load_s, {}


def run_worker(case: Case, snapshot_root: Path, kronos_src: Path) -> dict[str, Any]:
    """One benchmark case in-process (parent invokes this via --worker)."""
    if case.device == "cuda":
        require_gpu_benchmark()
    import torch

    result: dict[str, Any] = {
        "case": case.name,
        "family": case.family,
        "repo": case.repo,
        "revision": case.revision,
        "device": case.device,
        "dtype": case.dtype,
        "torch_version": torch.__version__,
        "status": "error",
    }
    baseline_rss = rss_mib()
    result["baseline_rss_mib"] = baseline_rss
    is_cuda = case.device == "cuda"
    try:
        if is_cuda and not torch.cuda.is_available():
            raise RuntimeError("CUDA requested but torch.cuda.is_available() is False")
        if is_cuda:
            torch.cuda.reset_peak_memory_stats()
        builders = {
            "kronos": lambda: _kronos_infer(case, snapshot_root, kronos_src),  # noqa: E731
            "chronos": lambda: _chronos_infer(case, snapshot_root),  # noqa: E731
            "ttm": lambda: _ttm_infer(case, snapshot_root),  # noqa: E731
            "bge": lambda: _bge_infer(case, snapshot_root),  # noqa: E731
        }
        torch_mod, infer, load_s, win = builders[case.family]()
        times, outputs = _timed_reps(torch_mod, case.device, infer)
        result.update(
            status="ok",
            load_seconds=round(load_s, 3),
            infer_seconds_median=round(statistics.median(times), 4),
            infer_seconds_reps=[round(t, 4) for t in times],
        )
        if win:
            finite = all(math.isfinite(v) for o in outputs for v in o)
            result.update(
                cutoff_index=win["cutoff_index"],
                cutoff_close=win["cutoff_close"],
                forecast_non_finite=not finite,
                mae_bps=(
                    round(mae_bps(outputs[0], win["realized"], win["cutoff_close"]), 4)
                    if finite
                    else None
                ),
                mae_bps_reps=[
                    round(mae_bps(o, win["realized"], win["cutoff_close"]), 4)
                    if all(math.isfinite(v) for v in o)
                    else None
                    for o in outputs
                ],
                naive_mae_bps=round(
                    mae_bps([win["cutoff_close"]] * HORIZON, win["realized"], win["cutoff_close"]),
                    4,
                ),
                forecast=[v if math.isfinite(v) else None for v in outputs[0]],
            )
        else:
            result["embeddings"] = [[round(float(v), 6) for v in row] for row in outputs[0]]
            result["embedding_count"] = len(outputs[0])
            result["embedding_dim"] = len(outputs[0][0]) if outputs[0] else 0
        result["peak_rss_mib"] = rss_mib()
        result["peak_ram_delta_mib"] = result["peak_rss_mib"] - baseline_rss
        if is_cuda:
            _sync(torch_mod, "cuda")
            result["peak_vram_mib"] = round(
                torch.cuda.max_memory_allocated() / (1024 * 1024), 2
            )
        else:
            result["peak_vram_mib"] = 0.0
    except Exception as exc:  # noqa: BLE001 - worker records the failure honestly
        result["error"] = f"{type(exc).__name__}: {exc}"[:800]
        result["traceback_tail"] = traceback.format_exc()[-1200:]
        result["peak_rss_mib"] = rss_mib()
        result["peak_ram_delta_mib"] = result["peak_rss_mib"] - baseline_rss
        result["peak_vram_mib"] = (
            round(torch.cuda.max_memory_allocated() / (1024 * 1024), 2)
            if is_cuda and torch.cuda.is_available()
            else 0.0
        )
    return result


def download_missing() -> None:
    """Fetch pinned checkpoints once into the shared HF cache."""
    from huggingface_hub import snapshot_download

    targets = [
        (KRONOS_BASE_REPO, KRONOS_BASE_REVISION, ["model.safetensors", "config.json"]),
        (CHRONOS2_REPO, CHRONOS2_REVISION, ["model.safetensors", "config.json"]),
        (TTM_R3_REPO, TTM_R3_REVISION, ["model.safetensors", "config.json"]),
        (BGE_REPO, BGE_REVISION, ["model.safetensors", "config.json", "tokenizer.json",
                                   "tokenizer_config.json", "special_tokens_map.json",
                                   "vocab.txt", "sentence_bert_config.json",
                                   "config_sentence_transformers.json", "modules.json"]),
    ]
    for repo, revision, patterns in targets:
        snapshot_download(
            repo_id=repo, revision=revision, allow_patterns=patterns, local_files_only=False
        )
        print(f"downloaded {repo}@{revision}", flush=True)


def host_info() -> dict[str, Any]:
    import platform

    info: dict[str, Any] = {"platform": platform.platform(), "python": sys.version.split()[0]}
    try:
        import torch

        info["torch_version"] = torch.__version__
        info["torch_cuda_version"] = torch.version.cuda
        info["cuda_available"] = bool(torch.cuda.is_available())
        if torch.cuda.is_available():
            props = torch.cuda.get_device_properties(0)
            info["gpu_name"] = props.name
            info["gpu_total_vram_mib"] = round(props.total_memory / (1024 * 1024), 1)
    except Exception as exc:  # noqa: BLE001
        info["torch_error"] = f"{type(exc).__name__}: {exc}"
    try:
        out = subprocess.run(
            ["nvidia-smi", "--query-gpu=name,driver_version,memory.total",
             "--format=csv,noheader"],
            capture_output=True, text=True, timeout=30, check=False,
        )
        info["nvidia_smi"] = out.stdout.strip()
    except Exception as exc:  # noqa: BLE001
        info["nvidia_smi_error"] = f"{type(exc).__name__}: {exc}"
    return info


def embedding_similarity(results: list[dict[str, Any]]) -> dict[str, Any]:
    """Cosine of every BGE case vs the bge-small/cpu/fp32 reference."""
    ref = next(
        (r for r in results if r["case"] == "bge-small/cpu/fp32" and r["status"] == "ok"), None
    )
    out: dict[str, Any] = {}
    if ref is None:
        return out
    import math

    for row in results:
        if row["family"] != "bge" or row["status"] != "ok" or row is ref:
            continue
        sims = []
        for a, b in zip(ref["embeddings"], row["embeddings"], strict=True):
            dot = sum(x * y for x, y in zip(a, b, strict=True))
            na = math.sqrt(sum(x * x for x in a))
            nb = math.sqrt(sum(y * y for y in b))
            sims.append(dot / (na * nb) if na and nb else 0.0)
        out[row["case"]] = {
            "cosine_mean_vs_cpu_fp32": round(statistics.fmean(sims), 6),
            "cosine_min_vs_cpu_fp32": round(min(sims), 6),
        }
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--worker", type=str, default=None, help="internal: case JSON")
    parser.add_argument("--result-file", type=Path, default=None, help="internal: worker output")
    parser.add_argument("--snapshot-root", type=Path, default=Path("/tmp/gpu-bench-snapshot"))
    parser.add_argument("--kronos-src", type=Path, default=Path("/tmp/kronos-src"))
    parser.add_argument("--out", type=Path, default=REPO_ROOT / "docs/evidence/gpu-bench-2026-12-11.json")
    parser.add_argument("--cases", type=str, default="", help="comma-separated case name prefixes")
    parser.add_argument("--download-missing", action="store_true")
    args = parser.parse_args()

    if args.worker:
        case = Case(**json.loads(args.worker))
        result = run_worker(case, args.snapshot_root, args.kronos_src)
        payload = json.dumps(result) + "\n"
        if args.result_file:
            args.result_file.write_text(payload, encoding="utf-8")
        else:
            print(payload, end="")
        return 0

    prefix = [p for p in args.cases.split(",") if p]
    selected = [c for c in CASES if not prefix or any(c.name.startswith(p) for p in prefix)]
    if any(c.device == "cuda" for c in selected):
        require_gpu_benchmark()

    if args.download_missing:
        download_missing()

    sys.path.insert(0, str(REPO_ROOT / "src"))
    from advisorai.research.synthetic import materialize

    materialize(args.snapshot_root)
    win = window(args.snapshot_root)
    naive = mae_bps([win["cutoff_close"]] * HORIZON, win["realized"], win["cutoff_close"])

    env = dict(os.environ)
    env["PYTHONPATH"] = str(REPO_ROOT / "src")
    env["HF_HUB_OFFLINE"] = "1"
    results: list[dict[str, Any]] = []
    for case in selected:
        print(f"== {case.name}", flush=True)
        result_file = Path(f"/tmp/gpu-bench-result-{case.name.replace('/', '-')}.json")
        completed = subprocess.run(
            [sys.executable, str(Path(__file__).resolve()), "--worker", json.dumps(asdict(case)),
             "--result-file", str(result_file),
             "--snapshot-root", str(args.snapshot_root),
             "--kronos-src", str(args.kronos_src)],
            env=env, text=True, capture_output=True, timeout=3600, check=False,
        )
        if result_file.is_file():
            row = json.loads(result_file.read_text(encoding="utf-8"))
        else:
            row = {
                **asdict(case), "status": "error",
                "error": f"worker exit {completed.returncode}: {completed.stderr[-800:]}",
            }
        results.append(row)
        detail = (
            f"MAE {row.get('mae_bps')} bps" if "mae_bps" in row
            else f"emb {row.get('embedding_count')}x{row.get('embedding_dim')}"
            if row.get("status") == "ok" else row.get("error", "")[:120]
        )
        print(
            f"   {row['status']} load={row.get('load_seconds')}s "
            f"infer_median={row.get('infer_seconds_median')}s "
            f"vram={row.get('peak_vram_mib')}MiB ram_delta={row.get('peak_ram_delta_mib')}MiB "
            f"{detail}",
            flush=True,
        )

    bge_similarity = embedding_similarity(results)
    # Evidence keeps checksums, not 100x384 floats per BGE case
    # (worker result files under /tmp retain the full embeddings).
    for row in results:
        embeddings = row.pop("embeddings", None)
        if embeddings is not None:
            row["embedding_sum"] = round(
                sum(sum(r) for r in embeddings), 6
            )
    evidence = {
        "schema_version": SCHEMA_VERSION,
        "host": host_info(),
        "protocol": {
            "source": "PR #240 single synthetic SPY window",
            "expected_cutoff_index": EXPECTED_CUTOFF,
            "cutoff_index": win["cutoff_index"],
            "context_bars": CONTEXT_BARS,
            "horizon": HORIZON,
            "cutoff_close": win["cutoff_close"],
            "naive_mae_bps": round(naive, 4),
            "snapshot_hash": win["snapshot_hash"],
            "seed": SEED,
            "warmup_reps": WARMUP_REPS,
            "timed_reps": TIMED_REPS,
            "timing": "median of 3 timed inferences after 1 warmup; load timed separately",
            "peak_ram": "ru_maxrss delta inside each worker subprocess (MiB)",
            "peak_vram": "torch.cuda.max_memory_allocated peak MiB (0 on CPU)",
            "kronos_fp16_note": (
                "upstream Kronos generate() hard-casts inputs to float32, so fp16 "
                "cases run fp32 weights under torch.autocast(16); labelled fp16-autocast"
            ),
            "promotion": "NONE - single-window evidence only; no promotion claim",
        },
        "catalogue": {
            "kronos-base": {"repo": KRONOS_BASE_REPO, "revision": KRONOS_BASE_REVISION,
                            "safetensors_bytes": KRONOS_BASE_BYTES, "license": "mit"},
            "chronos-2 (larger)": {"repo": CHRONOS2_REPO, "revision": CHRONOS2_REVISION,
                                   "safetensors_bytes": CHRONOS2_BYTES, "license": "apache-2.0"},
            "ttm-r3": {"repo": TTM_R3_REPO, "revision": TTM_R3_REVISION,
                       "safetensors_bytes": TTM_R3_BYTES, "license": "apache-2.0"},
            "bge-small-en-v1.5": {"repo": BGE_REPO, "revision": BGE_REVISION, "license": "mit"},
        },
        "results": results,
        "bge_similarity_vs_cpu_fp32": bge_similarity,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(
        json.dumps(evidence, indent=2, allow_nan=False) + "\n", encoding="utf-8"
    )
    print(f"evidence: {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
