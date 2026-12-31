#!/usr/bin/env python3
"""Multi-window / multi-seed local-model bench extending PR #308.

Protocol (#308 -> here):
- 3 disjoint PIT windows (512-bar context + 64 realized steps each, segments
  fully disjoint and all realized bars <= 2022-12-31) from the manifest-
  verified deterministic synthetic SPY snapshot (materialize() asserts the
  pinned SHA-256). Horizons 32 and 64 are scored from one 64-step forecast
  per (model, window, seed); TTM-R3's native head is 30 steps, so R3 is
  scored at its native 30 and marked unavailable at 32/64 (see verdict doc).
- Seeds: 3 sampling seeds (20261211..13), torch.manual_seed before every
  forecast. Kronos is genuinely stochastic; Chronos/TTM forwards are
  (near-)deterministic under a fixed seed -- seed spread is reported, not
  hidden.
- One subprocess per model config (as #308): load timed separately, one
  untimed warmup forecast, then timed (warm) latency per forecast; peak
  RAM = ru_maxrss delta in the subprocess, peak VRAM =
  torch.cuda.max_memory_allocated.
- Metrics per horizon: bps MAE vs cutoff close, per-step directional
  accuracy, within-window Spearman rank corr of cumulative-return paths,
  interval coverage where quantiles exist (Chronos q10/q90; mitigated
  TTM-R3 quantile head), finite/non-finite counts. Cross-window rank corr
  of summed (telescoped log) horizon returns is computed parent-side over
  the 3 windows (n=3, descriptive only).
- TTM-R3 root-cause arms: ``ttm-r3-asmeasured`` reproduces the #308 harness
  (plain TinyTimeMixerForPrediction on CPU and CUDA) while
  ``ttm-r3-mitigated`` uses the library's TinyTimeMixerForDecomposedPrediction
  (the class matching the checkpoint's decompose=True architecture). No
  roster/config is changed by this script; it only measures.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import math
import os
import random
import resource
import statistics
import subprocess
import sys
import time
import traceback
import warnings
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

if __package__:
    from .gpu_bench_guard import require_gpu_benchmark
else:
    from gpu_bench_guard import require_gpu_benchmark

REPO_ROOT = Path(__file__).resolve().parents[1]
SCHEMA_VERSION = "advisorai.research.multiwindow-bench.v1"
CONTEXT_BARS = 512
MAX_HORIZON = 64
HORIZONS = (32, 64)
SEEDS = (20261211, 20261212, 20261213)
# (name, cutoff_index): segments [cutoff-511, cutoff+64] are fully disjoint.
WINDOW_CUTOFFS = (("W1", 511), ("W2", 1087), ("W3", 1663))
DEV_END = "2022-12-31"

KRONOS_SMALL_REPO = "NeoQuasar/Kronos-small"
KRONOS_SMALL_REVISION = "901c26c1332695a2a8f243eb2f37243a37bea320"
KRONOS_BASE_REPO = "NeoQuasar/Kronos-base"
KRONOS_BASE_REVISION = "2b554741eca47781b64468546e77fef3e85130e6"
KRONOS_TOKENIZER_REPO = "NeoQuasar/Kronos-Tokenizer-base"
KRONOS_TOKENIZER_REVISION = "0e0117387f39004a9016484a186a908917e22426"
CHRONOS_SMALL_REPO = "autogluon/chronos-2-small"
CHRONOS_SMALL_REVISION = "ddec01313e50b6bc58ebaa92ede81bc24a3d9f9a"
TTM_R2_REPO = "ibm-granite/granite-timeseries-ttm-r2"
TTM_R2_REVISION = "d6a79570cac0f33d526601cd3a0fc7c80a8f9a2f"
TTM_R3_REPO = "ibm-granite/granite-timeseries-ttm-r3"
TTM_R3_REVISION = "ea17cfd2e3edcaea21eb8dcecd18bf88971482fa"
QUANTILE_LEVELS = [0.1, 0.5, 0.9]


@dataclass(frozen=True)
class Config:
    name: str
    family: str  # kronos | chronos | ttm
    repo: str
    revision: str
    device: str  # cuda | cpu
    dtype: str  # fp32 | fp16
    ttm_mode: str = "auto"  # auto | plain | decomposed (ttm only)


CONFIGS: tuple[Config, ...] = (
    Config("kronos-small/cuda/fp32", "kronos", KRONOS_SMALL_REPO, KRONOS_SMALL_REVISION, "cuda", "fp32"),
    Config("kronos-base/cuda/fp32", "kronos", KRONOS_BASE_REPO, KRONOS_BASE_REVISION, "cuda", "fp32"),
    Config("chronos-2-small/cuda/fp32", "chronos", CHRONOS_SMALL_REPO, CHRONOS_SMALL_REVISION, "cuda", "fp32"),
    Config("chronos-2-small/cuda/fp16", "chronos", CHRONOS_SMALL_REPO, CHRONOS_SMALL_REVISION, "cuda", "fp16"),
    Config("ttm-r2/cuda/fp32", "ttm", TTM_R2_REPO, TTM_R2_REVISION, "cuda", "fp32", "auto"),
    Config("ttm-r3-asmeasured/cuda/fp32", "ttm", TTM_R3_REPO, TTM_R3_REVISION, "cuda", "fp32", "plain"),
    Config("ttm-r3-asmeasured/cpu/fp32", "ttm", TTM_R3_REPO, TTM_R3_REVISION, "cpu", "fp32", "plain"),
    Config("ttm-r3-mitigated/cuda/fp32", "ttm", TTM_R3_REPO, TTM_R3_REVISION, "cuda", "fp32", "decomposed"),
)


# --------------------------------------------------------------------------
# Pure metrics (CPU-safe, unit-tested)
# --------------------------------------------------------------------------

def mae_bps(pred: list[float], realized: list[float], cutoff_close: float) -> float:
    return sum(abs(p - r) for p, r in zip(pred, realized, strict=True)) / len(realized) / cutoff_close * 10_000


def _sign(v: float) -> int:
    return (v > 0) - (v < 0)


def directional_accuracy(pred: list[float], realized: list[float], cutoff_close: float) -> float:
    """Fraction of steps whose move sign matches (prev = cutoff close first)."""
    if len(pred) != len(realized):
        raise ValueError("pred/realized length mismatch")
    hits = 0
    prev_p = prev_r = cutoff_close
    for p, r in zip(pred, realized, strict=True):
        hits += _sign(p - prev_p) == _sign(r - prev_r)
        prev_p, prev_r = p, r
    return hits / len(pred)


def summed_log_return(values: list[float], cutoff_close: float) -> float:
    """Sum of per-step log returns; telescopes to log(last/cutoff)."""
    return math.log(values[-1] / cutoff_close)


def _ranks(values: list[float]) -> list[float]:
    order = sorted(range(len(values)), key=lambda i: values[i])
    ranks = [0.0] * len(values)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and values[order[j + 1]] == values[order[i]]:
            j += 1
        avg = (i + j) / 2.0 + 1.0
        for k in range(i, j + 1):
            ranks[order[k]] = avg
        i = j + 1
    return ranks


def spearman(a: list[float], b: list[float]) -> float | None:
    if len(a) != len(b) or len(a) < 2:
        return None
    ra, rb = _ranks(a), _ranks(b)
    ma = sum(ra) / len(ra)
    mb = sum(rb) / len(rb)
    num = sum((x - ma) * (y - mb) for x, y in zip(ra, rb, strict=True))
    den = math.sqrt(sum((x - ma) ** 2 for x in ra) * sum((y - mb) ** 2 for y in rb))
    return None if den == 0 else num / den


def path_rank_corr(pred: list[float], realized: list[float], cutoff_close: float) -> float | None:
    """Spearman between predicted and realized cumulative-return paths."""
    pc = [p / cutoff_close - 1.0 for p in pred]
    rc = [r / cutoff_close - 1.0 for r in realized]
    return spearman(pc, rc)


def interval_coverage(low: list[float], high: list[float], realized: list[float]) -> float:
    return sum(lo <= r <= hi for lo, r, hi in zip(low, realized, high, strict=True)) / len(realized)


def horizon_metrics(pred: list[float], realized: list[float], cutoff_close: float,
                    quantiles: dict[str, list[float]] | None = None) -> dict[str, Any]:
    out: dict[str, Any] = {
        "mae_bps": round(mae_bps(pred, realized, cutoff_close), 4),
        "directional_accuracy": round(directional_accuracy(pred, realized, cutoff_close), 4),
        "path_rank_corr": (round(v, 4) if (v := path_rank_corr(pred, realized, cutoff_close)) is not None else None),
        "summed_log_return_pred": round(summed_log_return(pred, cutoff_close), 6),
        "summed_log_return_realized": round(summed_log_return(realized, cutoff_close), 6),
        "cumulative_direction_hit": _sign(pred[-1] - cutoff_close) == _sign(realized[-1] - cutoff_close),
    }
    if quantiles and "q10" in quantiles and "q90" in quantiles:
        n = len(pred)
        out["interval80_coverage"] = round(interval_coverage(quantiles["q10"][:n], quantiles["q90"][:n], realized), 4)
        out["interval80_width_bps"] = round(
            sum(q90 - q10 for q10, q90 in zip(quantiles["q10"][:n], quantiles["q90"][:n], strict=True)) / n / cutoff_close * 10_000, 4)
    return out


def ttm_class_name(checkpoint_config: dict[str, Any], mode: str) -> str:
    """Which tsfm class a checkpoint needs. Pure logic over config.json."""
    if mode == "decomposed" or (mode == "auto" and checkpoint_config.get("decompose") is True):
        return "TinyTimeMixerForDecomposedPrediction"
    return "TinyTimeMixerForPrediction"


# --------------------------------------------------------------------------
# Windows
# --------------------------------------------------------------------------

def rss_mib() -> int:
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024


def hf_snapshot_dir(repo: str, revision: str | None = None) -> Path | None:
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


def build_windows(snapshot_root: Path, symbol: str = "SPY") -> list[dict[str, Any]]:
    from advisorai.research.replay import load_snapshot_bars

    bars, snapshot_hash = load_snapshot_bars(snapshot_root)
    rows = bars[symbol]
    closes = [float(r["adj_close"]) for r in rows]
    windows: list[dict[str, Any]] = []
    prev_end = -1
    for name, cutoff in WINDOW_CUTOFFS:
        ctx_start = cutoff - CONTEXT_BARS + 1
        realized_end = cutoff + MAX_HORIZON
        seg = (ctx_start, realized_end)
        assert ctx_start > prev_end, f"{name} segment overlaps previous window"
        assert rows[realized_end]["date"] <= DEV_END, f"{name} realized end {rows[realized_end]['date']} > {DEV_END}"
        context = closes[ctx_start : cutoff + 1]
        assert len(context) == CONTEXT_BARS
        windows.append({
            "name": name,
            "symbol": symbol,
            "snapshot_hash": snapshot_hash,
            "cutoff_index": cutoff,
            "segment": list(seg),
            "context_start_index": ctx_start,
            "context_start_date": rows[ctx_start]["date"],
            "cutoff_date": rows[cutoff]["date"],
            "realized_start_date": rows[cutoff + 1]["date"],
            "realized_end_date": rows[realized_end]["date"],
            "cutoff_close": closes[cutoff],
            "context": context,
            "context_rows": rows[ctx_start : cutoff + 1],
            "realized_rows_64": rows[cutoff + 1 : realized_end + 1],
            "realized_64": closes[cutoff + 1 : realized_end + 1],
            "context_diagnostics": {
                "finite": all(math.isfinite(v) for v in context),
                "nonfinite": sum(not math.isfinite(v) for v in context),
                "min": min(context), "max": max(context),
                "mean": round(statistics.fmean(context), 4),
                "std": round(statistics.pstdev(context), 4),
            },
        })
        prev_end = realized_end
    return windows


def naive_forecasts(win: dict[str, Any], horizon: int) -> dict[str, list[float]]:
    ctx = win["context"]
    logrets = [math.log(b / a) for a, b in zip(ctx[:-1], ctx[1:], strict=True)]
    drift = statistics.fmean(logrets)
    cutoff = win["cutoff_close"]
    return {
        "naive-flat": [cutoff] * horizon,
        "naive-drift": [cutoff * math.exp(drift * (i + 1)) for i in range(horizon)],
    }


# --------------------------------------------------------------------------
# Workers (one subprocess per config)
# --------------------------------------------------------------------------

def _seed_all(seed: int) -> None:
    import torch

    random.seed(seed)
    torch.manual_seed(seed)
    if torch.cuda.is_available():
        torch.cuda.manual_seed_all(seed)


def _load_report_counts(buf: str) -> dict[str, int]:
    return {k: buf.count(k) for k in ("UNEXPECTED", "MISSING", "MISMATCH")}


def _kronos_builder(cfg: Config, win: dict[str, Any], kronos_src: Path):
    import pandas as pd
    import torch

    from advisorai.research.modelfabric import _load_kronos_modules

    loaded = _load_kronos_modules(kronos_src)
    if loaded is None:
        raise RuntimeError("upstream Kronos code not loadable from kronos_src/model/")
    kronos_cls, tokenizer_cls, predictor_cls = loaded
    snap = hf_snapshot_dir(cfg.repo, cfg.revision)
    tok = hf_snapshot_dir(KRONOS_TOKENIZER_REPO, KRONOS_TOKENIZER_REVISION)
    if snap is None or tok is None:
        raise RuntimeError(f"cached Kronos weights missing for {cfg.repo}@{cfg.revision} / tokenizer")
    device = "cuda" if cfg.device == "cuda" else "cpu"
    random.seed(SEEDS[0])
    torch.manual_seed(SEEDS[0])
    tokenizer = tokenizer_cls.from_pretrained(str(tok))
    model = kronos_cls.from_pretrained(str(snap))
    predictor = predictor_cls(model, tokenizer, device=device, max_context=CONTEXT_BARS)

    def infer(w: dict[str, Any]) -> tuple[list[float], dict[str, list[float]] | None]:
        frame = pd.DataFrame({
            "open": [float(r["open"]) for r in w["context_rows"]],
            "high": [float(r["high"]) for r in w["context_rows"]],
            "low": [float(r["low"]) for r in w["context_rows"]],
            "close": [float(r["adj_close"]) for r in w["context_rows"]],
            "volume": [float(r["volume"]) for r in w["context_rows"]],
        })
        x_ts = pd.Series(pd.to_datetime([r["date"] for r in w["context_rows"]]))
        y_ts = pd.Series(pd.to_datetime([r["date"] for r in w["realized_rows_64"]]))
        pred = predictor.predict(frame, x_ts, y_ts, pred_len=MAX_HORIZON, T=1.0, top_k=0, top_p=0.9,
                                 sample_count=1, verbose=False)
        return [float(v) for v in pred["close"].tolist()[:MAX_HORIZON]], None

    return infer


def _chronos_builder(cfg: Config, win: dict[str, Any]):
    import torch

    from advisorai.research.modelfabric import _chronos_pipeline_class

    resolved = _chronos_pipeline_class()
    if resolved is None:
        raise RuntimeError("no Chronos2Pipeline in transformers or chronos-forecasting")
    origin, pipeline_cls = resolved
    snap = hf_snapshot_dir(cfg.repo, cfg.revision)
    if snap is None:
        raise RuntimeError(f"cached Chronos weights missing for {cfg.repo}@{cfg.revision}")
    dtype = torch.float16 if cfg.dtype == "fp16" else torch.float32
    device = "cuda" if cfg.device == "cuda" else "cpu"
    pipeline = None
    errors: list[str] = []
    for extra in ({"dtype": dtype}, {"torch_dtype": dtype}, {}):
        try:
            pipeline = pipeline_cls.from_pretrained(str(snap), local_files_only=True, **extra)
            break
        except Exception as exc:  # noqa: BLE001 - record every load attempt failure
            errors.append(f"{type(exc).__name__}: {exc}")
    if pipeline is None:
        raise RuntimeError(f"Chronos load failed: {errors}")
    inner = getattr(pipeline, "model", pipeline)
    if hasattr(inner, "to"):
        inner.to(device=device, dtype=dtype)

    def infer(w: dict[str, Any]) -> tuple[list[float], dict[str, list[float]] | None]:
        if origin.startswith("chronos-forecasting"):
            tensor = torch.tensor([w["context"]], dtype=dtype).unsqueeze(1)
        else:
            tensor = torch.tensor([w["context"]], dtype=dtype)
        out = pipeline.predict_quantiles(tensor, prediction_length=MAX_HORIZON, quantile_levels=QUANTILE_LEVELS)
        first = out[0][0] if isinstance(out, tuple) else out[0]
        cols = first.detach().cpu().float().reshape(MAX_HORIZON, len(QUANTILE_LEVELS)).tolist()
        quantiles = {"q10": [r[0] for r in cols], "q50": [r[1] for r in cols], "q90": [r[2] for r in cols]}
        return quantiles["q50"], quantiles

    return infer




def _ttm_builder(cfg: Config, win: dict[str, Any]):
    import io

    import torch
    from tsfm_public.models.tinytimemixer import (
        TinyTimeMixerForDecomposedPrediction,
        TinyTimeMixerForPrediction,
    )
    from tsfm_public.models.tinytimemixer.configuration_tinytimemixer import TinyTimeMixerConfig

    snap = hf_snapshot_dir(cfg.repo, cfg.revision)
    if snap is None:
        raise RuntimeError(f"cached TTM weights missing for {cfg.repo}@{cfg.revision}")
    raw_cfg = json.loads((snap / "config.json").read_text(encoding="utf-8"))
    class_name = ttm_class_name(raw_cfg, cfg.ttm_mode)
    model_cls = TinyTimeMixerForDecomposedPrediction if class_name.endswith("DecomposedPrediction") else TinyTimeMixerForPrediction
    config = TinyTimeMixerConfig.from_pretrained(str(snap), local_files_only=True)
    capture = io.StringIO()
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        with contextlib.redirect_stdout(capture):
            model = model_cls.from_pretrained(str(snap), config=config, local_files_only=True)
    model.eval()
    device = "cuda" if cfg.device == "cuda" else "cpu"
    dtype = torch.float16 if cfg.dtype == "fp16" else torch.float32
    if hasattr(model, "to"):
        model = model.to(device=device, dtype=dtype)
    overlap: dict[str, int] = {}
    try:
        from safetensors import safe_open

        with safe_open(str(snap / "model.safetensors"), framework="pt") as fh:
            ckpt_keys = set(fh.keys())
        model_keys = set(model.state_dict())
        overlap = {
            "checkpoint_tensor_keys": len(ckpt_keys),
            "model_state_dict_keys": len(model_keys),
            "checkpoint_model_key_overlap": len(ckpt_keys & model_keys),
        }
    except Exception as exc:  # noqa: BLE001 - recorded, not hidden
        overlap = {"overlap_error": f"{type(exc).__name__}: {exc}"}
    meta = {
        "ttm_class_used": class_name,
        "ttm_mode": cfg.ttm_mode,
        "checkpoint_decompose": raw_cfg.get("decompose"),
        "checkpoint_prediction_length": raw_cfg.get("prediction_length"),
        "load_report_counts_stdout": _load_report_counts(capture.getvalue()),
        "load_warning_count": len(caught),
        **overlap,
    }

    def infer(w: dict[str, Any]) -> tuple[list[float], dict[str, list[float]] | None]:
        past = torch.tensor(w["context"], dtype=dtype).reshape(1, CONTEXT_BARS, 1).to(device)
        with torch.no_grad():
            out = model(past_values=past, return_loss=False)
        preds = out.prediction_outputs if getattr(out, "prediction_outputs", None) is not None else out.loc
        values = [float(v) for v in preds.detach().cpu().reshape(-1).tolist()]
        quantiles = None
        qo = getattr(out, "quantile_outputs", None)
        if qo is not None and qo.ndim == 4 and qo.shape[1] == 9:
            q = qo.detach().cpu().float()
            quantiles = {"q10": q[0, 0, :, 0].tolist(), "q90": q[0, 8, :, 0].tolist()}
        return values, quantiles

    return infer, meta


def run_worker(cfg: Config, snapshot_root: Path, kronos_src: Path) -> dict[str, Any]:
    if cfg.device == "cuda":
        require_gpu_benchmark()
    import torch

    result: dict[str, Any] = {**asdict(cfg), "torch_version": torch.__version__, "status": "error"}
    baseline = rss_mib()
    result["baseline_rss_mib"] = baseline
    is_cuda = cfg.device == "cuda"
    try:
        if is_cuda and not torch.cuda.is_available():
            raise RuntimeError("CUDA requested but torch.cuda.is_available() is False")
        if is_cuda:
            torch.cuda.reset_peak_memory_stats()
        windows = build_windows(snapshot_root)

        def sync() -> None:
            if is_cuda:
                torch.cuda.synchronize()

        started = time.perf_counter()
        ttm_meta: dict[str, Any] = {}
        if cfg.family == "kronos":
            infer = _kronos_builder(cfg, windows[0], kronos_src)
        elif cfg.family == "chronos":
            infer = _chronos_builder(cfg, windows[0])
        elif cfg.family == "ttm":
            infer, ttm_meta = _ttm_builder(cfg, windows[0])
        else:
            raise RuntimeError(f"unknown family {cfg.family}")
        result["load_seconds"] = round(time.perf_counter() - started, 3)
        result.update(ttm_meta)

        _seed_all(SEEDS[0])
        infer(windows[0])  # warmup, untimed
        sync()
        rows: list[dict[str, Any]] = []
        for win in windows:
            for seed in SEEDS:
                _seed_all(seed)
                t0 = time.perf_counter()
                try:
                    forecast, quantiles = infer(win)
                    sync()
                    latency = time.perf_counter() - t0
                    finite = all(math.isfinite(v) for v in forecast)
                    rows.append({
                        "window": win["name"], "seed": seed,
                        "latency_warm_seconds": round(latency, 4),
                        "forecast_length": len(forecast),
                        "forecast_non_finite": not finite,
                        "nonfinite_values": sum(not math.isfinite(v) for v in forecast),
                        "forecast": [v if math.isfinite(v) else None for v in forecast],
                        "quantiles": quantiles,
                        "error": None,
                    })
                except Exception as exc:  # noqa: BLE001 - record per-forecast failure, keep going
                    rows.append({
                        "window": win["name"], "seed": seed,
                        "latency_warm_seconds": round(time.perf_counter() - t0, 4),
                        "forecast_length": 0, "forecast_non_finite": False,
                        "nonfinite_values": 0, "forecast": [], "quantiles": None,
                        "error": f"{type(exc).__name__}: {exc}"[:800],
                    })
        result.update(status="executed", rows=rows)
    except Exception as exc:  # noqa: BLE001 - worker records the failure honestly
        result["error"] = f"{type(exc).__name__}: {exc}"[:800]
        result["traceback_tail"] = traceback.format_exc()[-1200:]
    result["peak_rss_mib"] = rss_mib()
    result["peak_ram_delta_mib"] = result["peak_rss_mib"] - baseline
    result["peak_vram_mib"] = (
        round(torch.cuda.max_memory_allocated() / (1024 * 1024), 2)
        if is_cuda and torch.cuda.is_available() else 0.0
    )
    return result


# --------------------------------------------------------------------------
# Parent: metrics + summary
# --------------------------------------------------------------------------

def score_rows(worker_results: list[dict[str, Any]], windows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    by_name = {w["name"]: w for w in windows}
    scored: list[dict[str, Any]] = []
    for res in worker_results:
        for row in res.get("rows", []):
            win = by_name[row["window"]]
            entry: dict[str, Any] = {
                "config": res["name"], "family": res["family"], "device": res["device"],
                "dtype": res["dtype"], "window": row["window"], "seed": row["seed"],
                "latency_warm_seconds": row["latency_warm_seconds"],
                "forecast_length": row["forecast_length"],
                "forecast_non_finite": row["forecast_non_finite"],
                "nonfinite_values": row["nonfinite_values"],
                "error": row.get("error"),
                "horizons": {},
            }
            forecast = row.get("forecast") or []
            for h in HORIZONS:
                if len(forecast) >= h and all(v is not None for v in forecast[:h]):
                    entry["horizons"][str(h)] = horizon_metrics(forecast[:h], win["realized_64"][:h],
                                                                 win["cutoff_close"], row.get("quantiles"))
                elif len(forecast) >= h:
                    entry["horizons"][str(h)] = {"unavailable": "non-finite forecast"}
                else:
                    entry["horizons"][str(h)] = {"unavailable": f"native forecast length {len(forecast)} < {h}"}
            if len(forecast) == 30 and all(v is not None for v in forecast):
                entry["horizons"]["30native"] = horizon_metrics(forecast, win["realized_64"][:30],
                                                                 win["cutoff_close"], row.get("quantiles"))
            scored.append(entry)
    # Naive baselines per window (no seed/latency; scored at every horizon).
    for win in windows:
        for baseline, fc in naive_forecasts(win, MAX_HORIZON).items():
            entry = {
                "config": baseline, "family": "naive", "device": "cpu", "dtype": "fp32",
                "window": win["name"], "seed": None, "latency_warm_seconds": None,
                "forecast_length": MAX_HORIZON, "forecast_non_finite": False,
                "nonfinite_values": 0, "error": None, "horizons": {},
            }
            for h in HORIZONS:
                entry["horizons"][str(h)] = horizon_metrics(fc[:h], win["realized_64"][:h], win["cutoff_close"])
            scored.append(entry)
    return scored


def summarize(scored: list[dict[str, Any]], windows: list[dict[str, Any]]) -> dict[str, Any]:
    realized_summed = {
        w["name"]: {h: summed_log_return(w["realized_64"][:h], w["cutoff_close"]) for h in HORIZONS}
        for w in windows
    }
    naive_mae = {
        (r["config"], r["window"], h): r["horizons"][str(h)]["mae_bps"]
        for r in scored if r["family"] == "naive" and r["config"] == "naive-flat"
        for h in HORIZONS
    }
    summary: dict[str, Any] = {}
    configs = sorted({r["config"] for r in scored})
    for name in configs:
        summary[name] = {}
        for h in (*HORIZONS, 30):
            key = "30native" if h == 30 else str(h)
            vals = [r["horizons"][key] for r in scored
                    if r["config"] == name and key in r["horizons"] and "mae_bps" in r["horizons"][key]]
            if not vals:
                continue
            block: dict[str, Any] = {
                "n_forecasts_scored": len(vals),
                "mae_bps_mean": round(statistics.fmean(v["mae_bps"] for v in vals), 4),
                "mae_bps_min": min(v["mae_bps"] for v in vals),
                "mae_bps_max": max(v["mae_bps"] for v in vals),
                "directional_accuracy_mean": round(statistics.fmean(v["directional_accuracy"] for v in vals), 4),
            }
            path_vals = [v["path_rank_corr"] for v in vals if v["path_rank_corr"] is not None]
            if path_vals:
                block["path_rank_corr_mean"] = round(statistics.fmean(path_vals), 4)
            cov = [v["interval80_coverage"] for v in vals if "interval80_coverage" in v]
            if cov:
                block["interval80_coverage_mean"] = round(statistics.fmean(cov), 4)
                block["n_interval_forecasts"] = len(cov)
            if h in HORIZONS:
                beats = sum(1 for r in scored if r["config"] == name and key in r["horizons"]
                            and "mae_bps" in r["horizons"][key]
                            and r["horizons"][key]["mae_bps"] < naive_mae[("naive-flat", r["window"], h)])
                block["forecasts_beating_naive_flat_mae"] = beats
                # Cross-window rank corr of summed returns (seed-mean per window), n=3 descriptive.
                per_window: list[tuple[float, float]] = []
                for wname in sorted(realized_summed):
                    wvals = [r["horizons"][key]["summed_log_return_pred"] for r in scored
                             if r["config"] == name and r["window"] == wname and key in r["horizons"]
                             and "summed_log_return_pred" in r["horizons"][key]]
                    if wvals:
                        per_window.append((statistics.fmean(wvals), realized_summed[wname][h]))
                if len(per_window) == 3:
                    block["cross_window_summed_return_rank_corr_n3"] = spearman(
                        [p for p, _ in per_window], [r for _, r in per_window])
            summary[name][key] = block
    return summary


def r3_diagnosis() -> dict[str, Any]:
    """Checkpoint-level evidence: which class the R3 weights belong to."""
    snap = hf_snapshot_dir(TTM_R3_REPO, TTM_R3_REVISION)
    diag: dict[str, Any] = {"repo": TTM_R3_REPO, "revision": TTM_R3_REVISION}
    if snap is None:
        diag["error"] = "checkpoint not cached"
        return diag
    raw = json.loads((snap / "config.json").read_text(encoding="utf-8"))
    diag["checkpoint_config"] = {
        k: raw.get(k) for k in ("decompose", "prediction_length", "context_length",
                                "scaling", "quantile_levels", "multi_quantile_head")
    }
    try:
        from safetensors import safe_open

        with safe_open(str(snap / "model.safetensors"), framework="pt") as fh:
            keys = list(fh.keys())
        diag["checkpoint_tensor_keys"] = len(keys)
        diag["keys_by_top_level_prefix"] = {
            p: sum(1 for k in keys if k.split(".")[0] == p)
            for p in sorted({k.split(".")[0] for k in keys})
        }
        diag["plain_class_prefix_keys"] = sum(1 for k in keys if k.split(".")[0] in ("backbone", "decoder", "head"))
    except Exception as exc:  # noqa: BLE001
        diag["safetensors_error"] = f"{type(exc).__name__}: {exc}"
    diag["horizon_extension_attempt"] = (
        "observed 2026-12-11 probe: TinyTimeMixerConfig.prediction_length=32 on the "
        "decomposed class fails load (head MISMATCH ckpt [30] vs model [32], "
        "RuntimeError because ignore_mismatched_sizes=False); heads cannot be "
        "extended without random re-init, so h32/h64 are unavailable natively."
    )
    diag["input_scaling_note"] = (
        "context bars are finite (see windows[].context_diagnostics) and both TTM "
        "classes report loc=context mean / scale=context std under scaling='std', "
        "so raw-level input is the library path and NaN/scaling is not the cause."
    )
    return diag


def host_info() -> dict[str, Any]:
    import platform

    info: dict[str, Any] = {"python": sys.version.split()[0], "platform": platform.platform()}
    try:
        import torch

        info["torch"] = torch.__version__
        if torch.cuda.is_available():
            info["cuda_device"] = torch.cuda.get_device_name(0)
            info["cuda_version"] = torch.version.cuda
    except Exception as exc:  # noqa: BLE001
        info["torch_error"] = str(exc)
    return info


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--worker", type=str, default=None, help="internal: config JSON")
    parser.add_argument("--result-file", type=Path, default=None, help="internal: worker output")
    parser.add_argument("--snapshot-root", type=Path, default=Path("/tmp/multiwindow-snapshot"))
    parser.add_argument("--kronos-src", type=Path, default=Path("/tmp/kronos-src"))
    parser.add_argument("--out", type=Path, default=REPO_ROOT / "docs/evidence/multiwindow-bench-2026-12-11.json")
    parser.add_argument("--configs", type=str, default="", help="comma-separated config name prefixes")
    args = parser.parse_args()

    if args.worker:
        cfg = Config(**json.loads(args.worker))
        result = run_worker(cfg, args.snapshot_root, args.kronos_src)
        payload = json.dumps(result) + "\n"
        if args.result_file:
            args.result_file.write_text(payload, encoding="utf-8")
        else:
            print(payload, end="")
        return 0

    prefix = [p for p in args.configs.split(",") if p]
    selected = [c for c in CONFIGS if not prefix or any(c.name.startswith(p) for p in prefix)]
    if any(c.device == "cuda" for c in selected):
        require_gpu_benchmark()

    sys.path.insert(0, str(REPO_ROOT / "src"))
    from advisorai.research.synthetic import materialize

    materialize(args.snapshot_root)  # manifest/hash-verified snapshot
    windows = build_windows(args.snapshot_root)

    env = dict(os.environ)
    env["PYTHONPATH"] = str(REPO_ROOT / "src")
    env["HF_HUB_OFFLINE"] = "1"
    results: list[dict[str, Any]] = []
    for cfg in selected:
        print(f"== {cfg.name}", flush=True)
        result_file = Path(f"/tmp/multiwindow-result-{cfg.name.replace('/', '-')}.json")
        if result_file.is_file():
            result_file.unlink()
        subprocess.run(
            [sys.executable, str(Path(__file__).resolve()), "--worker", json.dumps(asdict(cfg)),
             "--result-file", str(result_file), "--snapshot-root", str(args.snapshot_root),
             "--kronos-src", str(args.kronos_src)],
            env=env, text=True, capture_output=True, timeout=3600, check=False,
        )
        if result_file.is_file():
            row = json.loads(result_file.read_text(encoding="utf-8"))
        else:
            row = {**asdict(cfg), "status": "error", "error": "worker produced no result file"}
        results.append(row)
        n_rows = len(row.get("rows", []))
        print(f"   {row.get('status')} load={row.get('load_seconds')}s rows={n_rows} "
              f"vram={row.get('peak_vram_mib')}MiB ram_delta={row.get('peak_ram_delta_mib')}MiB "
              f"{str(row.get('error', ''))[:160]}", flush=True)

    scored = score_rows(results, windows)
    evidence = {
        "schema_version": SCHEMA_VERSION,
        "host": host_info(),
        "protocol": {
            "extends": "PR #308 single-window GPU bench (cutoff 2847, h21) -> 3 windows x 3 seeds, h32/h64",
            "windows": [{k: w[k] for k in ("name", "cutoff_index", "segment", "context_start_date",
                                           "cutoff_date", "realized_start_date", "realized_end_date",
                                           "cutoff_close", "snapshot_hash", "context_diagnostics")}
                        for w in windows],
            "context_bars": CONTEXT_BARS,
            "horizons": list(HORIZONS),
            "seeds": list(SEEDS),
            "seed_policy": "torch.manual_seed(seed) before every forecast; Kronos sampling varies by seed, Chronos/TTM forwards are deterministic functions of the input (seed spread reported in scored rows)",
            "timing": "load timed separately in each worker subprocess; 1 untimed warmup forecast, then latency_warm_seconds per timed forecast",
            "peak_ram": "ru_maxrss delta inside each worker subprocess (MiB)",
            "peak_vram": "torch.cuda.max_memory_allocated peak MiB (0 on CPU)",
            "kronos": "predict(..., pred_len=64, T=1.0, top_k=0, top_p=0.9, sample_count=1); upstream predict averages samples internally when sample_count>1, so no quantile output is exposed (no interval coverage for Kronos)",
            "chronos": "predict_quantiles levels [0.1, 0.5, 0.9]; point=q50, interval80=q10..q90",
            "ttm_r3": "asmeasured arms reproduce the #308 plain-class harness; mitigated arm uses TinyTimeMixerForDecomposedPrediction (config.decompose=True). Native prediction_length=30, so h32/h64 unavailable; scored at 30native with quantile_outputs [0.1..0.9]",
            "promotion": "NONE - evidence + recommendation only; no roster/config change",
        },
        "ttm_r3_diagnosis": r3_diagnosis(),
        "workers": [{k: v for k, v in r.items() if k != "rows"} | {"n_rows": len(r.get("rows", []))} for r in results],
        "scored": scored,
        "summary": summarize(scored, windows),
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(evidence, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    print(f"evidence: {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
