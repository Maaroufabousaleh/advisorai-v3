"""Quant-quality diagnosis study (preregistered 2026-12-10).

Implements docs/plans/quant-quality-preregistration-2026-12-10.md exactly:
month-end cutoffs, screen/validation/holdout windows, horizons {1, 5, 21},
pinned costs, and five fixed candidate models (naive-zero, momentum-drift,
EWMA63, ridge, LightGBM). Research measurement only: no promotion, no
orders, no tuning on any evaluation window. Deterministic: fixed seeds,
single-threaded LightGBM, closed-form/deterministic ridge.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

from advisorai.research.costs import all_in_for
from advisorai.research.lightgbm_runner import LIGHTGBM_PARAMS, past_only_features
from advisorai.research.replay import FORMATION_BARS, HOLDING_BARS, assign_window

STUDY_VERSION = "advisorai.research.quant-quality.v1"
HORIZONS = (1, 5, 21)
SEED = 20261114
RIDGE_ALPHA = 1.0
EWMA_HALFLIFE = 63
MODEL_NAMES = ("naive_zero", "momentum_drift", "ewma63", "ridge", "lightgbm")


def month_end_cutoffs(dates: Sequence[str], *, holding_bars: int = HOLDING_BARS) -> list[int]:
    """Month-end indices with a full holding window in sample (mirrors replay)."""
    cutoffs: list[int] = []
    for index in range(FORMATION_BARS - 1, len(dates) - holding_bars):
        if dates[index][:7] != dates[index + 1][:7]:
            cutoffs.append(index)
    return cutoffs


def daily_returns(closes: np.ndarray) -> np.ndarray:
    out = np.zeros(len(closes))
    out[1:] = closes[1:] / closes[:-1] - 1.0
    return out


def ewma_series(returns: np.ndarray, *, halflife: int = EWMA_HALFLIFE) -> np.ndarray:
    """EWMA of daily returns; value at t uses returns at or before t only."""
    alpha = 1.0 - 0.5 ** (1.0 / halflife)
    out = np.zeros(len(returns))
    state = 0.0
    for i, r in enumerate(returns):
        state = r if i == 0 else alpha * r + (1.0 - alpha) * state
        out[i] = state
    return out


def feature_matrix(closes: Sequence[float]) -> np.ndarray:
    """Past-only lagged-return features per bar (NaN before 252 bars)."""
    rows = np.full((len(closes), 4), np.nan)
    for end in range(252, len(closes)):
        rows[end] = past_only_features(closes, end)
    return rows


def _labels(closes: np.ndarray, horizon: int) -> np.ndarray:
    """label_h[i] = close[i+h]/close[i]-1 (NaN where i+h out of sample)."""
    out = np.full(len(closes), np.nan)
    if horizon < len(closes):
        out[: len(closes) - horizon] = closes[horizon:] / closes[: len(closes) - horizon] - 1.0
    return out


def _ridge_predict(x_train: np.ndarray, y_train: np.ndarray, x_row: np.ndarray) -> float:
    from sklearn.linear_model import Ridge

    model = Ridge(alpha=RIDGE_ALPHA)
    model.fit(x_train, y_train)
    return float(model.predict(x_row.reshape(1, -1))[0])


def _lightgbm_predict(
    x_train: np.ndarray, y_train: np.ndarray, x_row: np.ndarray, feature_names: Sequence[str]
) -> float:
    import lightgbm

    dataset = lightgbm.Dataset(x_train, label=y_train, feature_name=list(feature_names))
    booster = lightgbm.train(dict(LIGHTGBM_PARAMS), dataset)
    return float(booster.predict(x_row.reshape(1, -1))[0])


def predict_all(
    closes: Sequence[float], cutoffs: Sequence[int]
) -> dict[str, dict[int, list[float]]]:
    """Predictions per model per horizon, aligned with `cutoffs` order.

    Ridge/LightGBM retrain per cutoff on expanding rows whose labels are
    fully realized at or before the cutoff (i+h <= T). Momentum/EWMA are
    closed-form past-only transforms. Everything is deterministic.
    """
    from advisorai.research.lightgbm_runner import FEATURE_NAMES

    arr = np.asarray(closes, dtype=float)
    feats = feature_matrix(closes)
    returns = daily_returns(arr)
    ewma = ewma_series(returns)
    labels = {h: _labels(arr, h) for h in HORIZONS}
    out: dict[str, dict[int, list[float]]] = {
        name: {h: [] for h in HORIZONS} for name in MODEL_NAMES
    }
    for t in cutoffs:
        mom252 = float(feats[t][3]) if np.isfinite(feats[t][3]) else 0.0
        for h in HORIZONS:
            out["naive_zero"][h].append(0.0)
            out["momentum_drift"][h].append(mom252 * h / 252.0)
            out["ewma63"][h].append(float(ewma[t]) * h)
            train_idx = np.arange(252, t - h + 1)
            mask = np.isfinite(feats[train_idx]).all(axis=1) & np.isfinite(labels[h][train_idx])
            idx = train_idx[mask]
            if len(idx) < 10:
                # Prereg deviation 2026-12-10: <10 completed rows (earliest
                # cutoffs) -> predict naive-zero, cutoff retained.
                out["ridge"][h].append(0.0)
                out["lightgbm"][h].append(0.0)
                continue
            x_train, y_train = feats[idx], labels[h][idx]
            out["ridge"][h].append(_ridge_predict(x_train, y_train, feats[t]))
            out["lightgbm"][h].append(
                _lightgbm_predict(x_train, y_train, feats[t], FEATURE_NAMES)
            )
    return out


def realized_returns(closes: Sequence[float], cutoffs: Sequence[int], horizon: int) -> np.ndarray:
    arr = np.asarray(closes, dtype=float)
    return np.array([arr[t + horizon] / arr[t] - 1.0 for t in cutoffs])


def realized_vol_63(returns: np.ndarray, t: int, *, window: int = 63) -> float:
    sample = returns[max(0, t - window + 1) : t + 1]
    return float(sample.std()) if len(sample) >= 2 else 0.0


def vol_terciles(vols: Sequence[float]) -> tuple[float, float]:
    ordered = sorted(vols)
    return ordered[len(ordered) // 3], ordered[2 * len(ordered) // 3]


def regime_of(vol: float, terciles: tuple[float, float]) -> str:
    lo, hi = terciles
    return "realized-vol-low" if vol <= lo else "realized-vol-high" if vol >= hi else "realized-vol-mid"


def autocorrelation(returns: np.ndarray, lag: int) -> float:
    x = returns[1:]  # drop the synthetic zero at index 0
    if len(x) <= lag + 1:
        return 0.0
    a, b = x[lag:], x[:-lag]
    if a.std() == 0 or b.std() == 0:
        return 0.0
    return float(np.corrcoef(a, b)[0, 1])


def trading_accounting(
    predictions_21: Sequence[float],
    realized_21: Sequence[float],
    *,
    all_in_bps: float,
) -> dict[str, float]:
    """Sign-trading net/gross/turnover over one chronological window slice."""
    gross = net = turnover = 0.0
    trades = 0
    previous = 0.0
    for pred, real in zip(predictions_21, realized_21, strict=True):
        position = 1.0 if pred > 0 else -1.0 if pred < 0 else 0.0
        change = abs(position - previous)
        if change:
            trades += 1
        turnover += change
        gross += position * real * 10_000.0
        net += position * real * 10_000.0 - change * all_in_bps
        previous = position
    return {
        "gross_bps": round(gross, 4),
        "net_bps": round(net, 4),
        "turnover": round(turnover, 4),
        "trades": trades,
    }


def buy_and_hold_accounting(realized_21: Sequence[float], *, all_in_bps: float) -> dict[str, float]:
    gross = sum(realized_21) * 10_000.0
    return {
        "gross_bps": round(gross, 4),
        "net_bps": round(gross - all_in_bps, 4),
        "turnover": 1.0,
        "trades": 1 if realized_21 else 0,
    }


def _mae_bps(pred: np.ndarray, real: np.ndarray) -> float:
    return round(float(np.abs(pred - real).mean()) * 10_000.0, 4)


def _rmse_bps(pred: np.ndarray, real: np.ndarray) -> float:
    return round(float(np.sqrt(np.mean((pred - real) ** 2))) * 10_000.0, 4)


def _dir_metrics(pred: np.ndarray, real: np.ndarray) -> tuple[float | None, float]:
    active = pred != 0
    coverage = float(active.mean()) if len(pred) else 0.0
    if not active.any():
        return None, round(coverage, 4)
    acc = float(((pred[active] > 0) == (real[active] > 0)).mean())
    return round(acc, 4), round(coverage, 4)


def evaluate_series(
    symbol: str,
    bars: Sequence[dict[str, Any]],
    *,
    dataset_label: str,
) -> dict[str, Any]:
    """Full evaluation for one (dataset, symbol) series. Deterministic."""
    closes = [float(b["adj_close"]) for b in bars]
    dates = [str(b["date"]) for b in bars]
    cutoffs = month_end_cutoffs(dates)
    windows = [assign_window(int(dates[t][:4])) for t in cutoffs]
    preds = predict_all(closes, cutoffs)
    arr = np.asarray(closes)
    returns = daily_returns(arr)
    vols = [realized_vol_63(returns, t) for t in cutoffs]
    terc = vol_terciles(vols)
    regimes = [regime_of(v, terc) for v in vols]
    all_in = float(all_in_for(symbol))
    result: dict[str, Any] = {
        "dataset": dataset_label,
        "symbol": symbol,
        "n_bars": len(bars),
        "n_cutoffs": len(cutoffs),
        "cutoff_first": dates[cutoffs[0]],
        "cutoff_last": dates[cutoffs[-1]],
        "autocorrelation_daily_returns": {
            str(lag): round(autocorrelation(returns, lag), 6) for lag in (1, 5, 21)
        },
        "forecast": {},
        "trading": {},
        "regime_mae_h21": {},
    }
    real_by_h = {h: realized_returns(closes, cutoffs, h) for h in HORIZONS}
    for window in ("screen", "validation", "holdout"):
        idx = np.array([i for i, w in enumerate(windows) if w == window])
        if len(idx) == 0:
            continue
        result["forecast"][window] = {}
        for h in HORIZONS:
            result["forecast"][window][str(h)] = {}
            for name in MODEL_NAMES:
                p = np.asarray(preds[name][h])[idx]
                r = real_by_h[h][idx]
                acc, cov = _dir_metrics(p, r)
                result["forecast"][window][str(h)][name] = {
                    "n": int(len(idx)),
                    "mae_bps": _mae_bps(p, r),
                    "rmse_bps": _rmse_bps(p, r),
                    "dir_acc": acc,
                    "active_fraction": cov,
                }
        result["trading"][window] = {}
        for name in MODEL_NAMES:
            p21 = [preds[name][21][i] for i in idx]
            r21 = [float(real_by_h[21][i]) for i in idx]
            result["trading"][window][name] = trading_accounting(p21, r21, all_in_bps=all_in)
        result["trading"][window]["buy_and_hold"] = buy_and_hold_accounting(
            [float(real_by_h[21][i]) for i in idx], all_in_bps=all_in
        )
    for regime in ("realized-vol-low", "realized-vol-mid", "realized-vol-high"):
        idx = np.array([i for i, r in enumerate(regimes) if r == regime])
        if len(idx) == 0:
            continue
        result["regime_mae_h21"][regime] = {
            name: _mae_bps(np.asarray(preds[name][21])[idx], real_by_h[21][idx])
            for name in MODEL_NAMES
        }
        result["regime_mae_h21"][regime]["n"] = int(len(idx))
    result["vol_terciles"] = [round(terc[0], 8), round(terc[1], 8)]
    return result


def verdicts(
    series_results: Sequence[dict[str, Any]],
) -> dict[str, Any]:
    """Apply preregistered gate C1-C3 to private holdout/validation results."""
    private = [r for r in series_results if r["dataset"] == "real-private-snapshot"]
    out: dict[str, Any] = {}
    for name in MODEL_NAMES:
        if name == "naive_zero":
            continue
        c1 = all(
            r["forecast"]["holdout"]["21"][name]["mae_bps"]
            < r["forecast"]["holdout"]["21"]["naive_zero"]["mae_bps"]
            for r in private
        )
        c2 = all(
            r["trading"]["holdout"][name]["net_bps"] > r["trading"]["holdout"]["buy_and_hold"]["net_bps"]
            for r in private
        )
        pooled_val = sum(
            r["forecast"]["validation"]["21"][name]["mae_bps"] * r["forecast"]["validation"]["21"][name]["n"]
            for r in private
        )
        pooled_naive = sum(
            r["forecast"]["validation"]["21"]["naive_zero"]["mae_bps"]
            * r["forecast"]["validation"]["21"]["naive_zero"]["n"]
            for r in private
        )
        c3 = pooled_val < pooled_naive
        out[name] = {
            "C1_holdout_mae_beats_naive_both_symbols": bool(c1),
            "C2_holdout_net_beats_buyhold_both_symbols": bool(c2),
            "C3_validation_mae_beats_naive_pooled": bool(c3),
            "proceed_to_forward_research": bool(c1 and c2 and c3),
            "verdict": "PROCEED_TO_FORWARD_RESEARCH (not promotion)"
            if (c1 and c2 and c3)
            else "REJECTED_FOR_PROMOTION",
        }
    return out


def canonical_payload(results: Sequence[dict[str, Any]]) -> bytes:
    """Scientific payload bytes (no timestamps) for reproducibility hashing."""
    payload = {
        "study_version": STUDY_VERSION,
        "seed": SEED,
        "horizons": list(HORIZONS),
        "costs_all_in_bps": {s: str(all_in_for(s)) for s in ("SPY", "TLT")},
        "series": list(results),
        "verdicts_private_gate": verdicts(results),
    }
    return json.dumps(payload, sort_keys=True, indent=1).encode() + b"\n"


def payload_sha256(results: Sequence[dict[str, Any]]) -> str:
    return hashlib.sha256(canonical_payload(results)).hexdigest()


def load_bars_json(path: Path) -> dict[str, list[dict[str, Any]]]:
    data = json.loads(path.read_text())
    return {str(k): list(v) for k, v in data.items()}


@dataclass(frozen=True, slots=True)
class DatasetSpec:
    label: str
    bars: dict[str, list[dict[str, Any]]]
    source_hash: str


__all__ = [
    "DatasetSpec",
    "HORIZONS",
    "MODEL_NAMES",
    "STUDY_VERSION",
    "autocorrelation",
    "buy_and_hold_accounting",
    "canonical_payload",
    "daily_returns",
    "evaluate_series",
    "ewma_series",
    "feature_matrix",
    "load_bars_json",
    "month_end_cutoffs",
    "payload_sha256",
    "predict_all",
    "realized_returns",
    "realized_vol_63",
    "regime_of",
    "trading_accounting",
    "verdicts",
    "vol_terciles",
]
