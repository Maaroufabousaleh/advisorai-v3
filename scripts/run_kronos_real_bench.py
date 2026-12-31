#!/usr/bin/env python3
"""Real-market multi-origin Kronos bench (design frozen BEFORE the full run).

Question: on real dev bars (<=2022), does Kronos have cross-sectional skill
beyond trivial statistical baselines?

DESIGN (pre-registered in this header before any full run; results land in
docs/evidence/kronos-real-bench-2026-12-13.{md,json}):

- Data: manifest-verified Qlib provider (105-sym survivorship-labeled
  universe; present-day tickers + delisted/former, NOT point-in-time index
  membership — residual survivorship bias is HIGH and disclosed). Provider
  is rebuilt locally from Yahoo/SEC by scripts/build_qlib_universe.py and
  verified fail-closed against its manifest (every provider file sha256)
  via run_qlib_corrected_experiment.verify_provider_manifest before any
  price is read. Only bars <= 2022-12-31 are loaded (window_end guard in
  BarsData.from_provider); 2023+ is never read. Provider OHLC is the
  adjusted basis documented in the manifest (split+dividend adjusted
  close; OHLC scaled by the same per-day factor).
- Origins: 8 origins spread 2016-2022 (targets 2016-06-30, 2016-12-30,
  2017-12-29, 2018-12-31, 2019-12-31, 2020-12-31, 2021-12-31, 2022-06-30;
  each origin = last trading day <= target). Context 512 bars ending at the
  cutoff close; horizon 64 realized bars. An asset is eligible at an origin
  iff every calendar bar in [cutoff-511, cutoff+64] is present and finite
  (positive OHLC, finite volume) — no forward fill, no partial contexts.
- Models (GPU, one worker subprocess each, as #308/#320):
  Kronos-small (incumbent, NeoQuasar/Kronos-small@901c26c, upstream
  shiyu-coder/Kronos@67b630e loaded by file path), Kronos-base (preferred
  challenger per #320, NeoQuasar/Kronos-base@2b55474), Chronos-2-small
  reference (autogluon/chronos-2-small@ddec013, transformers
  Chronos2Pipeline). Kronos: 8 sampling seeds per (origin, asset)
  (SEEDS below, torch.manual_seed before every batch call), sample_count=1
  per seed, batched over assets via predict_batch; PRIMARY Kronos forecast
  = mean over the 8 seed paths (sample-averaged). Chronos is deterministic:
  one quantile forecast per (origin, asset), levels 10/25/50/75/90.
- Baselines per (origin, asset): naive-flat (cutoff close), naive-drift
  (mean log-return over the 512-bar context, compounded), momentum-sign
  (trailing-63d: forecast path compounds the trailing-63 mean daily log
  return; position sign = sign of trailing-63 summed log return).
- Metrics per origin (n = eligible assets):
  * bps MAE over the 64 steps vs cutoff close (mean over assets).
  * Per-step directional accuracy (mean over assets/steps).
  * Cross-sectional rank IC: Spearman across assets of predicted summed
    log return log(pred_t64/cutoff) vs realized log(realized_t64/cutoff).
    Cronos/Kronos per-seed ICs also reported (seed spread/stability).
  * Calibration: Kronos empirical coverage of the 8-seed envelope
    (50% = [q25,q75], 80% = [q10,q90], linear-interpolated percentiles of
    the 8 seed paths per step); Chronos native quantile coverage.
  * Downstream utility: daily-rebalance sign strategy — day-t target
    position per asset = sign(pred cumulative return to t) (momentum:
    sign(trailing-63 return), constant), earns realized day-t simple
    return, equal-weighted across assets; turnover charged 10 bps per
    side on |target_t - target_{t-1}| (start flat, liquidated after t=64).
    Reported net of costs over the 64d horizon (summed daily means).
- Latency/memory (per worker): load seconds, warm inference seconds per
  (origin) batch, peak VRAM (torch.cuda.max_memory_allocated), peak RAM
  delta (ru_maxrss). Chronos/Kronos on CUDA fp32.
- Panel amendment (pre-run, after a timing smoke at batch 32/96 showed
  ~0.4-0.6 s per asset-seed for Kronos-small batched): per origin the panel
  is the top-48 eligible assets by trailing-63d dollar volume at the cutoff
  (PIT, deterministic, computed from context only). The universe remains
  the 105-sym provider; the cap is a disclosed compute budget choice, applied
  identically to every model and baseline so comparisons stay paired.
  Eligible counts before the cap are recorded in the evidence JSON.
- VERDICT RULE (fixed now): a Kronos model is "superior" ONLY if it beats
  the statistical baseline (momentum-sign) on BOTH rank IC and net utility
  in the SAME origin (joint dual-win) in a majority of origins
  (> n_origins/2) AND is seed-stable. Separate IC-majority and
  utility-majority wins on disjoint origins do NOT count. Seed stability:
  per origin, per-seed IC sign and per-seed utility sign must each agree
  with the sample-averaged sign in >= ceil(SEED_STABILITY_FRACTION *
  n_seeds) seeds (n_seeds derived from the scored seed lists / SEEDS
  config, never hardcoded), and the seed-stable origins must number
  >= ceil(SEED_STABILITY_FRACTION * n_origins). Models without seed
  data (Chronos reference) get NO seed-agreement credit. Anything else
  is a valid negative result. No roster flips are made by this bench;
  evidence only.

CPU-safe: pure metric/origin/utility functions imported by
tests/native_delivery/test_kronos_real_bench.py without torch/GPU.
"""

from __future__ import annotations

import argparse
import json
import math
import statistics
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

if __package__:
    from .gpu_bench_guard import require_gpu_benchmark
else:
    from gpu_bench_guard import require_gpu_benchmark

REPO_ROOT = Path(__file__).resolve().parents[1]
SCHEMA_VERSION = "advisorai.research.kronos-real-bench.v1"
CONTEXT_BARS = 512
HORIZON = 64
DEV_END = "2022-12-31"
ORIGIN_TARGETS = (
    "2016-06-30", "2016-12-30", "2017-12-29", "2018-12-31",
    "2019-12-31", "2020-12-31", "2021-12-31", "2022-06-30",
)
SEEDS = (20261213, 20261214, 20261215, 20261216, 20261217, 20261218, 20261219, 20261220)
COST_BPS_PER_SIDE = 10.0
MOMENTUM_LOOKBACK = 63
KRONOS_SMALL_REPO = "NeoQuasar/Kronos-small"
KRONOS_SMALL_REVISION = "901c26c1332695a2a8f243eb2f37243a37bea320"
KRONOS_BASE_REPO = "NeoQuasar/Kronos-base"
KRONOS_BASE_REVISION = "2b554741eca47781b64468546e77fef3e85130e6"
KRONOS_TOKENIZER_REPO = "NeoQuasar/Kronos-Tokenizer-base"
KRONOS_TOKENIZER_REVISION = "0e0117387f39004a9016484a186a908917e22426"
CHRONOS_SMALL_REPO = "autogluon/chronos-2-small"
CHRONOS_SMALL_REVISION = "ddec01313e50b6bc58ebaa92ede81bc24a3d9f9a"
CHRONOS_QUANTILES = (0.1, 0.25, 0.5, 0.75, 0.9)
KRONOS_BATCH = 48
PANEL_TOP_N = 48
# Fraction of seeds (per origin) and of origins that must show seed-sign
# agreement for a model to count as seed-stable. Thresholds are derived
# from this fraction x the actual seed/origin counts (ceil), never as
# hardcoded integers tied to the current 8x8 design.
SEED_STABILITY_FRACTION = 0.75


def _ceil_fraction(frac: float, n: int) -> int:
    return math.ceil(frac * n) if n > 0 else 0


# ---------------------------------------------------------------------------
# Pure helpers (CPU-safe, unit-tested)
# ---------------------------------------------------------------------------

def mae_bps(pred: list[float], realized: list[float], cutoff_close: float) -> float:
    return sum(abs(p - r) for p, r in zip(pred, realized, strict=True)) / len(realized) / cutoff_close * 10_000


def _sign(v: float) -> int:
    return (v > 0) - (v < 0)


def directional_accuracy(pred: list[float], realized: list[float], cutoff_close: float) -> float:
    """Fraction of steps whose move sign matches (prev = cutoff close first)."""
    hits = 0
    pp, rp = cutoff_close, cutoff_close
    for p, r in zip(pred, realized, strict=True):
        hits += _sign(p - pp) == _sign(r - rp)
        pp, rp = p, r
    return hits / len(pred)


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
    if len(a) != len(b) or len(a) < 3:
        return None
    ra, rb = _ranks(a), _ranks(b)
    ma, mb = statistics.fmean(ra), statistics.fmean(rb)
    num = sum((x - ma) * (y - mb) for x, y in zip(ra, rb, strict=True))
    den = math.sqrt(sum((x - ma) ** 2 for x in ra) * sum((y - mb) ** 2 for y in rb))
    return None if den == 0 else num / den


def summed_log_return(values: list[float], cutoff_close: float) -> float:
    return math.log(values[-1] / cutoff_close)


def percentile(sorted_vals: list[float], q: float) -> float:
    """Linear-interpolated percentile of an already-sorted sample."""
    if not sorted_vals:
        raise ValueError("percentile of empty sample")
    if len(sorted_vals) == 1:
        return sorted_vals[0]
    pos = q * (len(sorted_vals) - 1)
    lo = math.floor(pos)
    hi = min(lo + 1, len(sorted_vals) - 1)
    frac = pos - lo
    return sorted_vals[lo] * (1.0 - frac) + sorted_vals[hi] * frac


def seed_envelope_coverage(
    seed_paths: list[list[float]], realized: list[float],
) -> dict[str, float]:
    """Coverage of per-step empirical 50%/80% envelopes of seed paths."""
    n = len(realized)
    hits50 = hits80 = 0
    for t in range(n):
        col = sorted(p[t] for p in seed_paths)
        if percentile(col, 0.25) <= realized[t] <= percentile(col, 0.75):
            hits50 += 1
        if percentile(col, 0.10) <= realized[t] <= percentile(col, 0.90):
            hits80 += 1
    return {"coverage50": hits50 / n, "coverage80": hits80 / n}


def quantile_coverage(
    quantiles: dict[float, list[float]], realized: list[float],
) -> dict[str, float]:
    n = len(realized)

    def cov(lo: float, hi: float) -> float:
        return sum(quantiles[lo][t] <= realized[t] <= quantiles[hi][t] for t in range(n)) / n

    return {"coverage50": cov(0.25, 0.75), "coverage80": cov(0.10, 0.90)}


def daily_rebalance_utility(
    pred_paths: list[list[float]],
    realized_paths: list[list[float]],
    cutoff_closes: list[float],
    *,
    cost_bps: float = COST_BPS_PER_SIDE,
) -> dict[str, Any]:
    """Equal-weight sign(pred-cumulative) daily-rebalance, net of costs.

    Day-t target per asset: sign(pred[t]/cutoff - 1). Earns realized day-t
    simple return. Turnover |target_t - target_{t-1}| (flat start, forced
    liquidation after the last day) charged cost_bps per side.
    """
    if not (len(pred_paths) == len(realized_paths) == len(cutoff_closes)):
        raise ValueError("ragged utility inputs")
    n_assets = len(pred_paths)
    horizon = len(realized_paths[0]) if n_assets else 0
    gross = net = turnover = 0.0
    prev_targets = [0] * n_assets
    for t in range(horizon):
        day_gross = 0.0
        day_turn = 0.0
        for i in range(n_assets):
            target = _sign(pred_paths[i][t] / cutoff_closes[i] - 1.0)
            prev_real = cutoff_closes[i] if t == 0 else realized_paths[i][t - 1]
            day_gross += target * (realized_paths[i][t] / prev_real - 1.0)
            day_turn += abs(target - prev_targets[i])
            prev_targets[i] = target
        turn = day_turn / n_assets
        turnover += turn
        gross += day_gross / n_assets
        net += day_gross / n_assets - turn * cost_bps / 10_000
    liquidation = sum(abs(v) for v in prev_targets) / n_assets if n_assets else 0.0
    turnover += liquidation
    net -= liquidation * cost_bps / 10_000
    return {
        "gross_return": gross,
        "net_return": net,
        "total_turnover": turnover,
        "cost_bps_per_side": cost_bps,
    }


def select_origin_indices(calendar: list[str], targets: tuple[str, ...] = ORIGIN_TARGETS) -> list[dict[str, Any]]:
    """Last trading day <= each target with full context+horizon available."""
    out: list[dict[str, Any]] = []
    for target in targets:
        idx = max((i for i, d in enumerate(calendar) if d <= target), default=-1)
        if idx < CONTEXT_BARS - 1 or idx + HORIZON >= len(calendar):
            raise ValueError(f"origin {target} lacks 512+64 bars (idx={idx}, n={len(calendar)})")
        if calendar[idx] > DEV_END or calendar[idx + HORIZON] > DEV_END:
            raise ValueError(f"origin {target} breaches dev end {DEV_END}")
        out.append({
            "target": target,
            "cutoff_index": idx,
            "cutoff_date": calendar[idx],
            "realized_end_date": calendar[idx + HORIZON],
        })
    return out


def eligible_assets(bars: Any, cutoff_idx: int) -> list[str]:
    """Symbols with complete finite bars over context+horizon (no fill)."""
    calendar = bars.calendar
    window = calendar[cutoff_idx - CONTEXT_BARS + 1 : cutoff_idx + HORIZON + 1]
    ok: list[str] = []
    for sym in sorted(bars.closes):
        complete = True
        for field in (bars.opens, bars.closes, bars.highs, bars.lows, bars.volumes):
            series = field.get(sym) or {}
            for d in window:
                v = series.get(d)
                if v is None or not math.isfinite(v):
                    complete = False
                    break
            if not complete:
                break
        if complete and all(bars.closes[sym][d] > 0 for d in window):
            ok.append(sym)
    return ok


def baseline_paths(context_closes: list[float], cutoff_close: float) -> dict[str, list[float]]:
    logrets = [math.log(b / a) for a, b in zip(context_closes[:-1], context_closes[1:], strict=True)]
    drift = statistics.fmean(logrets)
    tail = logrets[-MOMENTUM_LOOKBACK:]
    mom = statistics.fmean(tail)
    return {
        "naive-flat": [cutoff_close] * HORIZON,
        "naive-drift": [cutoff_close * math.exp(drift * (i + 1)) for i in range(HORIZON)],
        "momentum-sign": [cutoff_close * math.exp(mom * (i + 1)) for i in range(HORIZON)],
    }


# ---------------------------------------------------------------------------
# Parent: load provider (manifest-verified, dev-truncated), build panels
# ---------------------------------------------------------------------------

def load_panels(
    provider_root: Path, manifest_path: Path, targets: tuple[str, ...] = ORIGIN_TARGETS
) -> dict[str, Any]:
    sys.path.insert(0, str(REPO_ROOT / "src"))
    sys.path.insert(0, str(REPO_ROOT / "scripts"))
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "qlib_verified", REPO_ROOT / "scripts" / "run_qlib_corrected_experiment.py"
    )
    assert spec is not None and spec.loader is not None
    qv = importlib.util.module_from_spec(spec)
    sys.modules["qlib_verified"] = qv
    spec.loader.exec_module(qv)
    manifest = qv.verify_provider_manifest(provider_root, manifest_path)

    from advisorai.research.autoresearch import BarsData

    bars = BarsData.from_provider(provider_root, window_end=DEV_END)
    assert bars.max_date is not None and bars.max_date <= DEV_END
    calendar = list(bars.calendar)
    origins = select_origin_indices(calendar, targets)
    panels: list[dict[str, Any]] = []
    for origin in origins:
        idx = origin["cutoff_index"]
        ctx_dates = calendar[idx - CONTEXT_BARS + 1 : idx + 1]
        fut_dates = calendar[idx + 1 : idx + HORIZON + 1]
        assets = []
        for sym in eligible_assets(bars, idx):
            def row(field: dict[str, dict[str, float]], dates: list[str], _sym: str = sym) -> list[float]:
                return [float(field[_sym][d]) for d in dates]

            assets.append({
                "symbol": sym,
                "cutoff_close": float(bars.closes[sym][ctx_dates[-1]]),
                "context_dates": ctx_dates,
                "open": row(bars.opens, ctx_dates),
                "high": row(bars.highs, ctx_dates),
                "low": row(bars.lows, ctx_dates),
                "close": row(bars.closes, ctx_dates),
                "volume": row(bars.volumes, ctx_dates),
                "realized": row(bars.closes, fut_dates),
                "realized_dates": fut_dates,
            })
        # Top-N PIT liquid by trailing-63d dollar volume (context only).
        def trailing_dvol(a: dict[str, Any]) -> float:
            return sum(c * v for c, v in zip(a["close"][-MOMENTUM_LOOKBACK:], a["volume"][-MOMENTUM_LOOKBACK:], strict=True))

        assets_sorted = sorted(assets, key=trailing_dvol, reverse=True)
        panels.append({**origin, "n_eligible": len(assets), "assets": assets_sorted[:PANEL_TOP_N]})
    return {
        "manifest_verified_files": len(manifest.get("provider_files") or {}),
        "manifest_dataset": manifest.get("dataset"),
        "survivorship": manifest.get("survivorship"),
        "calendar_days_dev": len(calendar),
        "calendar_first": calendar[0],
        "calendar_last": calendar[-1],
        "n_symbols_provider": len(bars.closes),
        "panels": panels,
    }


# ---------------------------------------------------------------------------
# Workers (subprocess per model; torch only inside)
# ---------------------------------------------------------------------------

def _hf_snapshot_dir(repo: str, revision: str) -> Path:
    snap = Path.home() / ".cache" / "huggingface" / "hub" / f"models--{repo.replace('/', '--')}" / "snapshots" / revision
    if not (snap / "model.safetensors").is_file():
        raise RuntimeError(f"cached weights missing for {repo}@{revision}: {snap}")
    return snap


def run_kronos_worker(model_repo: str, revision: str, panels_path: Path, out_path: Path, kronos_src: Path) -> dict[str, Any]:
    require_gpu_benchmark()
    # Inline copy of modelfabric._load_kronos_modules (file-path loading):
    # the GPU venv intentionally carries only the pinned bench deps, so the
    # advisorai package import chain (duckdb etc.) must not be triggered.
    import importlib.util
    import random
    import types

    import pandas as pd
    import torch

    def _load_kronos_modules(kronos_src: Path):
        pkg_dir = kronos_src / "model"
        def _load(name: str, path: Path) -> types.ModuleType:
            spec = importlib.util.spec_from_file_location(name, path)
            if spec is None or spec.loader is None:
                raise ImportError(f"cannot load {name} from {path}")
            module = importlib.util.module_from_spec(spec)
            sys.modules[name] = module
            spec.loader.exec_module(module)
            return module

        upstream = _load("advisorai_kronos_module", pkg_dir / "module.py")
        stub = types.ModuleType("model")
        stub.__path__ = [str(pkg_dir)]
        stub.advisorai_kronos_src = str(pkg_dir)  # type: ignore[attr-defined]
        sys.modules["model"] = stub
        sys.modules["model.module"] = upstream
        kronos_mod = _load("advisorai_kronos_upstream", pkg_dir / "kronos.py")
        return kronos_mod.Kronos, kronos_mod.KronosTokenizer, kronos_mod.KronosPredictor

    import resource

    rss0 = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    t0 = time.monotonic()
    loaded = _load_kronos_modules(kronos_src)
    if loaded is None:
        raise RuntimeError("upstream Kronos code not loadable from kronos_src/model/")
    kronos_cls, tokenizer_cls, predictor_cls = loaded
    snap = _hf_snapshot_dir(model_repo, revision)
    tok = _hf_snapshot_dir(KRONOS_TOKENIZER_REPO, KRONOS_TOKENIZER_REVISION)
    torch.cuda.init()
    torch.cuda.reset_peak_memory_stats()
    random.seed(SEEDS[0])
    torch.manual_seed(SEEDS[0])
    tokenizer = tokenizer_cls.from_pretrained(str(tok))
    model = kronos_cls.from_pretrained(str(snap))
    predictor = predictor_cls(model, tokenizer, device="cuda", max_context=CONTEXT_BARS)
    load_s = time.monotonic() - t0

    data = json.loads(panels_path.read_text(encoding="utf-8"))
    results: dict[str, Any] = {}
    infer_s_total = 0.0
    n_calls = 0
    for panel in data["panels"]:
        # future timestamps: realized dates (known calendar only)
        per_seed: list[dict[str, list[float]]] = []
        for seed in SEEDS:
            seed_paths: dict[str, list[float]] = {}
            assets = panel["assets"]
            for start in range(0, len(assets), KRONOS_BATCH):
                chunk = assets[start : start + KRONOS_BATCH]
                frames = [pd.DataFrame({k: a[k] for k in ("open", "high", "low", "close", "volume")}) for a in chunk]
                x_ts = [pd.Series(pd.to_datetime(a["context_dates"])) for a in chunk]
                y_ts = [pd.Series(pd.to_datetime(a["realized_dates"])) for a in chunk]
                random.seed(seed)
                torch.manual_seed(seed)
                if torch.cuda.is_available():
                    torch.cuda.manual_seed_all(seed)
                t1 = time.monotonic()
                preds = predictor.predict_batch(
                    frames, x_ts, y_ts, pred_len=HORIZON, T=1.0, top_k=0, top_p=0.9,
                    sample_count=1, verbose=False,
                )
                infer_s_total += time.monotonic() - t1
                n_calls += 1
                for a, p in zip(chunk, preds, strict=True):
                    seed_paths[a["symbol"]] = [float(v) for v in p["close"].tolist()]
            per_seed.append(seed_paths)
        results[panel["cutoff_date"]] = {"per_seed_paths": per_seed}
    out = {
        "model_repo": model_repo,
        "revision": revision,
        "load_s": load_s,
        "infer_s_total": infer_s_total,
        "n_batch_calls": n_calls,
        "peak_vram_mib": torch.cuda.max_memory_allocated() // (1024 * 1024),
        "peak_rss_delta_mib": (resource.getrusage(resource.RUSAGE_SELF).ru_maxrss - rss0) // 1024,
        "seeds": list(SEEDS),
        "results": results,
    }
    out_path.write_text(json.dumps(out), encoding="utf-8")
    return out


def run_chronos_worker(panels_path: Path, out_path: Path) -> dict[str, Any]:
    require_gpu_benchmark()
    import random
    import resource

    import torch

    try:  # transformers first, chronos-forecasting second (modelfabric order)
        from transformers import Chronos2Pipeline
    except ImportError:
        from chronos import Chronos2Pipeline  # type: ignore[import]

    rss0 = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    t0 = time.monotonic()
    snap = _hf_snapshot_dir(CHRONOS_SMALL_REPO, CHRONOS_SMALL_REVISION)
    torch.cuda.init()
    torch.cuda.reset_peak_memory_stats()
    random.seed(SEEDS[0])
    torch.manual_seed(SEEDS[0])
    pipeline = None
    _errors = []
    for _extra in ({"dtype": torch.float32}, {"torch_dtype": torch.float32}, {}):
        try:
            pipeline = Chronos2Pipeline.from_pretrained(str(snap), local_files_only=True, **_extra)
            break
        except Exception as _exc:  # noqa: BLE001
            _errors.append(f"{type(_exc).__name__}: {_exc}")
    if pipeline is None:
        raise RuntimeError(f"Chronos load failed: {_errors}")
    inner = getattr(pipeline, "model", pipeline)
    if hasattr(inner, "to"):
        inner.to(device="cuda", dtype=torch.float32)
    load_s = time.monotonic() - t0
    data = json.loads(panels_path.read_text(encoding="utf-8"))
    results: dict[str, Any] = {}
    infer_s_total = 0.0
    for panel in data["panels"]:
        assets = panel["assets"]
        # Chronos2Pipeline (chronos-forecasting) wants [n_series, 1, context].
        tensor = torch.tensor([a["close"] for a in assets], dtype=torch.float32).unsqueeze(1)  # CPU: pipeline pins/moves internally
        t1 = time.monotonic()
        out = pipeline.predict_quantiles(
            tensor, prediction_length=HORIZON, quantile_levels=list(CHRONOS_QUANTILES),
        )
        infer_s_total += time.monotonic() - t1
        per_asset: dict[str, Any] = {}
        if isinstance(out, tuple):  # chronos-forecasting: (list_of_series_tensors, means)
            series_list = out[0]
            for i, a in enumerate(assets):
                t = series_list[i].detach().cpu().float()
                if t.shape[0] == len(CHRONOS_QUANTILES) and t.shape[1] == HORIZON:
                    t = t.t().contiguous()
                cols = t.reshape(HORIZON, len(CHRONOS_QUANTILES)).tolist()
                per_asset[a["symbol"]] = {
                    str(q): [float(cols[tt][j]) for tt in range(HORIZON)]
                    for j, q in enumerate(CHRONOS_QUANTILES)
                }
        else:
            arr = out.detach().cpu().float()
            if arr.ndim == 3 and arr.shape[1] == len(CHRONOS_QUANTILES) and arr.shape[2] == HORIZON:
                arr = arr.permute(0, 2, 1)
            for i, a in enumerate(assets):
                cols = arr[i].tolist()
                per_asset[a["symbol"]] = {
                    str(q): [float(cols[tt][j]) for tt in range(HORIZON)]
                    for j, q in enumerate(CHRONOS_QUANTILES)
                }
        results[panel["cutoff_date"]] = {"quantiles_per_asset": per_asset}
    out = {
        "model_repo": CHRONOS_SMALL_REPO,
        "revision": CHRONOS_SMALL_REVISION,
        "load_s": load_s,
        "infer_s_total": infer_s_total,
        "peak_vram_mib": torch.cuda.max_memory_allocated() // (1024 * 1024),
        "peak_rss_delta_mib": (resource.getrusage(resource.RUSAGE_SELF).ru_maxrss - rss0) // 1024,
        "results": results,
    }
    out_path.write_text(json.dumps(out), encoding="utf-8")
    return out


# ---------------------------------------------------------------------------
# Parent scoring
# ---------------------------------------------------------------------------

def score_panel(panel: dict[str, Any], forecasts: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """forecasts: name -> {symbol: {path?, seed_paths?, quantiles?}}"""
    assets = panel["assets"]
    per_model: dict[str, Any] = {}
    for name, fc in forecasts.items():
        maes, dirs = [], []
        pred_summed, real_summed = [], []
        paths, reals, cuts = [], [], []
        cov50s, cov80s = [], []
        for a in assets:
            sym = a["symbol"]
            path = fc[sym]["path"]
            maes.append(mae_bps(path, a["realized"], a["cutoff_close"]))
            dirs.append(directional_accuracy(path, a["realized"], a["cutoff_close"]))
            pred_summed.append(summed_log_return(path, a["cutoff_close"]))
            real_summed.append(summed_log_return(a["realized"], a["cutoff_close"]))
            paths.append(path)
            reals.append(a["realized"])
            cuts.append(a["cutoff_close"])
            if "seed_paths" in fc[sym]:
                c = seed_envelope_coverage(fc[sym]["seed_paths"], a["realized"])
                cov50s.append(c["coverage50"])
                cov80s.append(c["coverage80"])
            elif "quantiles" in fc[sym]:
                c = quantile_coverage(fc[sym]["quantiles"], a["realized"])
                cov50s.append(c["coverage50"])
                cov80s.append(c["coverage80"])
        entry: dict[str, Any] = {
            "n_assets": len(assets),
            "mae_bps_mean": statistics.fmean(maes),
            "mae_bps_median": statistics.median(maes),
            "directional_acc_mean": statistics.fmean(dirs),
            "rank_ic": spearman(pred_summed, real_summed),
            "utility": daily_rebalance_utility(paths, reals, cuts),
            "coverage50_mean": statistics.fmean(cov50s) if cov50s else None,
            "coverage80_mean": statistics.fmean(cov80s) if cov80s else None,
        }
        if "seed_paths" in next(iter(fc.values())):
            seed_ics, seed_utils = [], []
            n_seeds = len(next(iter(fc.values()))["seed_paths"])
            for s in range(n_seeds):
                sp = [summed_log_return(fc[a["symbol"]]["seed_paths"][s], a["cutoff_close"]) for a in assets]
                seed_ics.append(spearman(sp, real_summed))
                seed_utils.append(daily_rebalance_utility(
                    [fc[a["symbol"]]["seed_paths"][s] for a in assets], reals, cuts,
                )["net_return"])
            entry["seed_rank_ics"] = seed_ics
            entry["seed_net_utilities"] = seed_utils
            entry["seed_ic_std"] = statistics.pstdev([v for v in seed_ics if v is not None]) if len(seed_ics) > 1 else None
        per_model[name] = entry
    return {
        "target": panel["target"],
        "cutoff_date": panel["cutoff_date"],
        "realized_end_date": panel["realized_end_date"],
        "n_assets": len(assets),
        "assets": [a["symbol"] for a in assets],
        "per_model": per_model,
    }


def build_verdict(scored: list[dict[str, Any]]) -> dict[str, Any]:
    """Superiority = JOINT dual-win majority + derived seed stability.

    An origin is a joint dual-win only when the model beats the baseline
    on rank IC *and* net utility in that same origin. Separate IC/utility
    majorities on disjoint origins do not combine. Seed thresholds are
    derived: per origin, agreement counts must reach
    ceil(SEED_STABILITY_FRACTION * n_seeds) (n_seeds from the scored
    seed lists); across origins, seed-stable origins must reach
    ceil(SEED_STABILITY_FRACTION * n_origins). Models without seed data
    (e.g. the deterministic Chronos reference) receive no seed-agreement
    credit and therefore cannot be declared seed-stable/superior.
    """
    baseline = "momentum-sign"
    verdicts: dict[str, Any] = {}
    for model in ("kronos-small", "kronos-base", "chronos-2-small"):
        ic_wins = util_wins = joint_wins = 0
        ic_sign_seed_agree = util_sign_seed_agree = seed_stable_origins = 0
        n = 0
        seed_threshold = 0
        for row in scored:
            pm = row["per_model"]
            if model not in pm or baseline not in pm:
                continue
            n += 1
            mic, bic = pm[model]["rank_ic"], pm[baseline]["rank_ic"]
            mutil = pm[model]["utility"]["net_return"]
            butil = pm[baseline]["utility"]["net_return"]
            ic_win = mic is not None and bic is not None and mic > bic
            util_win = mutil > butil
            if ic_win:
                ic_wins += 1
            if util_win:
                util_wins += 1
            if ic_win and util_win:
                joint_wins += 1
            if "seed_rank_ics" in pm[model] and mic is not None:
                seed_ics = pm[model]["seed_rank_ics"]
                seed_utils = pm[model].get("seed_net_utilities") or []
                # Derive from the actual scored seed lists (config SEEDS
                # is the fallback), never a hardcoded count.
                n_seeds = len(seed_ics) or len(SEEDS)
                seed_threshold = _ceil_fraction(SEED_STABILITY_FRACTION, n_seeds)
                agree = sum(1 for v in seed_ics if v is not None and _sign(v) == _sign(mic))
                ic_stable = agree >= seed_threshold
                if ic_stable:
                    ic_sign_seed_agree += 1
                uagree = sum(1 for v in seed_utils if _sign(v) == _sign(mutil))
                util_stable = bool(seed_utils) and uagree >= seed_threshold
                if util_stable:
                    util_sign_seed_agree += 1
                if ic_stable and util_stable:
                    seed_stable_origins += 1
            # No seed data: no agreement credit (no Chronos auto-credit).
        stable_threshold = _ceil_fraction(SEED_STABILITY_FRACTION, n)
        superior = bool(
            n > 0
            and joint_wins > n / 2
            and seed_stable_origins >= stable_threshold
        )
        verdicts[model] = {
            "rank_ic_wins_vs_momentum": ic_wins,
            "utility_wins_vs_momentum": util_wins,
            "joint_dual_wins_vs_momentum": joint_wins,
            "origins": n,
            "ic_seed_sign_agree_origins": ic_sign_seed_agree,
            "utility_seed_sign_agree_origins": util_sign_seed_agree,
            "seed_stable_origins": seed_stable_origins,
            "seed_agree_threshold_per_origin": seed_threshold,
            "seed_stable_origins_threshold": stable_threshold,
            "seed_stability_fraction": SEED_STABILITY_FRACTION,
            "superior": superior,
        }
    return {"baseline": baseline, "per_model": verdicts}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--provider-root", type=Path, required=True)
    ap.add_argument("--manifest", type=Path, required=True)
    ap.add_argument("--kronos-src", type=Path, default=Path("/tmp/kronos-src"))
    ap.add_argument("--work-dir", type=Path, default=Path("/tmp/kronos-real-work"))
    ap.add_argument("--evidence-out", type=Path, default=REPO_ROOT / "docs/evidence/kronos-real-bench-2026-12-13.json")
    ap.add_argument("--skip-gpu", action="store_true", help="load+score baselines only (smoke)")
    ap.add_argument("--gpu-python", type=Path, default=Path("/tmp/gpu-bench-venv/bin/python"),
                    help="pinned GPU venv python for worker subprocesses (parent may run under project venv)")
    args = ap.parse_args()
    if not args.skip_gpu:
        require_gpu_benchmark()

    t_start = time.monotonic()
    loaded = load_panels(args.provider_root, args.manifest)
    panels = loaded.pop("panels")
    args.work_dir.mkdir(parents=True, exist_ok=True)
    panels_path = args.work_dir / "panels.json"
    panels_path.write_text(json.dumps({"panels": panels}), encoding="utf-8")

    worker_summaries: dict[str, Any] = {}
    kronos_results: dict[str, Any] = {}
    chronos_quantiles: dict[str, Any] = {}
    if not args.skip_gpu:
        py = str(args.gpu_python)
        jobs = [
            ("kronos-small", [py, __file__, "--worker-kronos", KRONOS_SMALL_REPO, KRONOS_SMALL_REVISION,
                              str(panels_path), str(args.work_dir / "kronos-small.json"), str(args.kronos_src)]),
            ("kronos-base", [py, __file__, "--worker-kronos", KRONOS_BASE_REPO, KRONOS_BASE_REVISION,
                             str(panels_path), str(args.work_dir / "kronos-base.json"), str(args.kronos_src)]),
            ("chronos-2-small", [py, __file__, "--worker-chronos", str(panels_path),
                                 str(args.work_dir / "chronos.json")]),
        ]
        for label, cmd in jobs:
            print(f"[bench] running worker {label} ...", flush=True)
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=7200)
            if proc.returncode != 0:
                raise RuntimeError(f"worker {label} failed:\n{proc.stdout[-3000:]}\n{proc.stderr[-3000:]}")
            out_file = {"kronos-small": "kronos-small.json", "kronos-base": "kronos-base.json",
                        "chronos-2-small": "chronos.json"}[label]
            res = json.loads((args.work_dir / out_file).read_text(encoding="utf-8"))
            worker_summaries[label] = {k: res[k] for k in res if k != "results"}
            if label.startswith("kronos"):
                kronos_results[label] = res["results"]
            else:
                chronos_quantiles = res["results"]

    scored: list[dict[str, Any]] = []
    for panel in panels:
        forecasts: dict[str, dict[str, Any]] = {}
        base: dict[str, dict[str, Any]] = {name: {} for name in ("naive-flat", "naive-drift", "momentum-sign")}
        for a in panel["assets"]:
            for name, path in baseline_paths(a["close"], a["cutoff_close"]).items():
                base[name][a["symbol"]] = {"path": path}
        forecasts.update(base)
        if not args.skip_gpu:
            for label in ("kronos-small", "kronos-base"):
                per_seed_by_date = kronos_results[label][panel["cutoff_date"]]["per_seed_paths"]
                fc: dict[str, dict[str, Any]] = {}
                for a in panel["assets"]:
                    seed_paths = [sp[a["symbol"]] for sp in per_seed_by_date]
                    mean_path = [statistics.fmean(p[t] for p in seed_paths) for t in range(HORIZON)]
                    fc[a["symbol"]] = {"path": mean_path, "seed_paths": seed_paths}
                forecasts[label] = fc
            fc = {}
            qp = chronos_quantiles[panel["cutoff_date"]]["quantiles_per_asset"]
            for a in panel["assets"]:
                q = {float(k): v for k, v in qp[a["symbol"]].items()}
                fc[a["symbol"]] = {"path": q[0.5], "quantiles": q}
            forecasts["chronos-2-small"] = fc
        scored.append(score_panel(panel, forecasts))
        print(f"[bench] scored {panel['cutoff_date']} n={len(panel['assets'])}", flush=True)

    verdict = build_verdict(scored) if not args.skip_gpu else {"status": "skip-gpu smoke only"}
    evidence = {
        "schema": SCHEMA_VERSION,
        "design": "see scripts/run_kronos_real_bench.py header (frozen before full run)",
        "data": {k: loaded[k] for k in loaded},
        "origins": [
            {"target": p["target"], "cutoff_date": p["cutoff_date"],
             "realized_end_date": p["realized_end_date"], "n_assets": len(p["assets"]), "n_eligible": p.get("n_eligible")}
            for p in panels
        ],
        "seeds": list(SEEDS),
        "cost_bps_per_side": COST_BPS_PER_SIDE,
        "workers": worker_summaries,
        "scored": scored,
        "verdict": verdict,
        "wall_s": time.monotonic() - t_start,
    }
    args.evidence_out.parent.mkdir(parents=True, exist_ok=True)
    args.evidence_out.write_text(json.dumps(evidence, indent=1, allow_nan=False), encoding="utf-8")
    print(f"[bench] wrote {args.evidence_out}")
    return 0


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--worker-kronos":
        run_kronos_worker(sys.argv[2], sys.argv[3], Path(sys.argv[4]), Path(sys.argv[5]), Path(sys.argv[6]))
    elif len(sys.argv) > 1 and sys.argv[1] == "--worker-chronos":
        run_chronos_worker(Path(sys.argv[2]), Path(sys.argv[3]))
    else:
        raise SystemExit(main())
