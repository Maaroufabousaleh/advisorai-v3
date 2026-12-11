"""mom12-1 regime/cost diagnostics (preregistered 2026-12-11).

Pure diagnostics on the #276 best dev signal. Imports the #276 runner
(run_simple_baselines.py, which imports the #263 helpers) — no copied
accounting. Dev folds 2016-2022 only; 2023+ untouched. Exploratory:
no gate re-evaluation, no promotion path (see preregistration).
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import math
import time
from collections import defaultdict
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location(
    "simple_baselines", ROOT / "scripts" / "run_simple_baselines.py"
)
sb = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(sb)
exp = sb.exp

TEST_YEARS = sb.TEST_YEARS
WINDOW_END = sb.WINDOW_END
TOP_K = sb.TOP_K
REGIME_LOOKBACK = 63
VOL_WINDOW = 63
COST_GRID_BPS = [0.0, 5.0, 15.0, 30.0]
# #276 pooled reproduction targets (sanity check, preregistered)
REPRO = {"mean_ic": 0.0179, "comp_net_pct": 417.42, "comp_gross_pct": 439.67,
         "cost_bps_sum": 421.0, "one_way_turnover": 42.10, "n_intervals": 363}


# ---------------------------------------------------------------------------
# Regime (pure functions; unit-tested)
# ---------------------------------------------------------------------------
def trend_label(trend: float | None) -> str | None:
    if trend is None or not math.isfinite(trend):
        return None
    return "up" if trend > 0 else "down"


def tercile_thresholds(values) -> tuple[float, float]:
    """1/3 and 2/3 quantiles (numpy linear) of a non-empty value list."""
    arr = np.asarray([v for v in values if v is not None and math.isfinite(v)], dtype=float)
    if arr.size < 3:
        raise ValueError("need >=3 values for tercile thresholds")
    lo, hi = np.quantile(arr, [1.0 / 3.0, 2.0 / 3.0])
    return float(lo), float(hi)


def vol_tercile_label(vol: float | None, thresholds: tuple[float, float]) -> str | None:
    if vol is None or not math.isfinite(vol):
        return None
    lo, hi = thresholds
    if vol <= lo:
        return "low"
    if vol <= hi:
        return "mid"
    return "high"


def spy_regime(spy_closes, calendar, idx, thresholds):
    """(trend_label, vol_label, trend_value, vol_value) at calendar idx, past-only."""
    trend = exp.trailing_return(spy_closes, calendar, idx, REGIME_LOOKBACK)
    vol = exp.trailing_vol(spy_closes, calendar, idx, window=VOL_WINDOW)
    tl, vl = trend_label(trend), vol_tercile_label(vol, thresholds)
    if tl is None or vl is None:
        return None
    return tl, vl, float(trend), float(vol)


def summarize_ics(ics) -> dict:
    vals = [float(v) for v in ics if v is not None and math.isfinite(v)]
    if not vals:
        return {"n": 0, "mean_ic": None, "median_ic": None, "std_ic": None, "small_n": True}
    arr = np.asarray(vals, dtype=float)
    return {
        "n": len(vals),
        "mean_ic": float(arr.mean()),
        "median_ic": float(np.median(arr)),
        "std_ic": float(arr.std(ddof=1)) if len(vals) > 1 else None,
        "small_n": len(vals) < 10,
    }


def cost_drag(gross_pct: float, net_pct: float) -> dict:
    drag_pp = float(gross_pct - net_pct)
    return {
        "drag_pp": drag_pp,
        "drag_share_of_gross": (drag_pp / gross_pct) if gross_pct > 0 else None,
    }


# ---------------------------------------------------------------------------
# Main diagnostic
# ---------------------------------------------------------------------------
def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--provider-root", required=True, help="dir containing qlib_provider/")
    ap.add_argument("--manifest", required=True)
    ap.add_argument("--workdir", default="/tmp/mom12-regime-diag-work")
    args = ap.parse_args()
    t0 = time.time()
    root, workdir = Path(args.provider_root), Path(args.workdir)
    workdir.mkdir(parents=True, exist_ok=True)

    manifest = exp.verify_provider_manifest(root, Path(args.manifest))
    provider = root / "qlib_provider"
    calendar = exp.read_calendar(provider)
    cal_idx = {d: i for i, d in enumerate(calendar)}
    instruments = exp.read_instruments(provider)
    if len(instruments) < 100:
        raise ValueError(f"provider has {len(instruments)} instruments (<100): fail closed")
    if "SPY" not in instruments:
        raise ValueError("SPY absent from provider: fail closed")

    opens = {s: exp.read_provider_series(provider, s, "open", calendar) for s in instruments}
    closes = {s: exp.read_provider_series(provider, s, "close", calendar) for s in instruments}
    spy_closes = closes["SPY"]

    # Pre-2016 SPY vol63 distribution fixes tercile thresholds (past-only).
    pre_vols = []
    for i, d in enumerate(calendar):
        if d >= "2016-01-01":
            break
        v = exp.trailing_vol(spy_closes, calendar, i, window=VOL_WINDOW)
        if v is not None:
            pre_vols.append(v)
    thresholds = tercile_thresholds(pre_vols)

    signals = sb.signal_dates_iso(calendar, TEST_YEARS)
    exec_of = {}
    for sig in signals:
        nxt = cal_idx[sig] + 1
        exec_of[sig] = calendar[nxt] if nxt < len(calendar) else None
    live = [s for s in signals if exec_of[s] is not None]
    intervals = []
    for sig, nxt_sig in zip(live, live[1:], strict=False):
        en = exec_of[nxt_sig]
        if en <= WINDOW_END:
            intervals.append((sig, exec_of[sig], en))
    if not intervals:
        raise ValueError("no intervals in 2016-2022: fail closed")

    def realised(iv) -> dict[str, float]:
        _sig, ex, en = iv
        out = {}
        for s in instruments:
            o1, o2 = opens[s].get(ex), opens[s].get(en)
            if o1 and o2 and o1 > 0:
                out[s] = o2 / o1 - 1.0
        return out

    score_fn = sb.SIGNAL_DEFS["mom12_1"]
    weights: dict[str, dict[str, float]] = {}
    ic_by_sig: dict[str, float] = {}
    regime_by_sig: dict[str, tuple] = {}
    n_regime_missing = 0
    for iv in intervals:
        sig, ex, _en = iv
        si = cal_idx[sig]
        realised_map = realised(iv)
        scores = {}
        for s in instruments:
            if s not in realised_map:
                continue
            v = score_fn(closes[s], calendar, si)
            if v is not None and math.isfinite(v):
                scores[s] = v
        ic = exp.spearman_ic(scores, realised_map)
        if ic is not None:
            ic_by_sig[sig] = float(ic)
        weights[ex] = exp.topk_weights(scores, k=TOP_K)
        reg = spy_regime(spy_closes, calendar, si, thresholds)
        if reg is None:
            n_regime_missing += 1
        else:
            regime_by_sig[sig] = reg

    # Q1: regime-conditional IC (cross-tab + marginals)
    cells: dict[str, list[float]] = defaultdict(list)
    trend_marg: dict[str, list[float]] = defaultdict(list)
    vol_marg: dict[str, list[float]] = defaultdict(list)
    fold_regime_counts: dict[str, dict[str, int]] = {}
    fold_ics: dict[int, list[float]] = defaultdict(list)
    for sig, ic in ic_by_sig.items():
        fold_ics[int(sig[:4])].append(ic)
        reg = regime_by_sig.get(sig)
        cell = f"{reg[0]}|{reg[1]}" if reg else "unknown|unknown"
        cells[cell].append(ic)
        if reg:
            trend_marg[reg[0]].append(ic)
            vol_marg[reg[1]].append(ic)
        fc = fold_regime_counts.setdefault(sig[:4], defaultdict(int))
        fc[cell] += 1

    regime_table = {
        "cross_tab": {k: summarize_ics(v) for k, v in sorted(cells.items())},
        "trend_marginal": {k: summarize_ics(v) for k, v in sorted(trend_marg.items())},
        "vol_marginal": {k: summarize_ics(v) for k, v in sorted(vol_marg.items())},
        "n_regime_missing_intervals": n_regime_missing,
        "n_intervals": len(intervals),
        "vol_tercile_thresholds_pre2016": {"low_mid_cut": thresholds[0], "mid_high_cut": thresholds[1],
                                           "n_pre2016_vol_obs": len(pre_vols)},
    }

    print("building open matrix...", flush=True)
    open_mat = {s: sb.ffilled_open_series(opens[s], calendar, cal_idx) for s in instruments}

    def segment_bounds(fivs):
        return cal_idx[fivs[0][1]], cal_idx[fivs[-1][2]]

    pooled_start, pooled_end = segment_bounds(intervals)
    gross_pct = None
    cost_rows = {}
    for bps in COST_GRID_BPS:
        m = sb.run_segment(weights, pooled_start, pooled_end, open_mat, cal_idx, cost_bps=bps)
        if bps == 0.0:
            gross_pct = float(m["comp_net_pct"])  # at 0 bps net == gross
        drag = cost_drag(float(gross_pct), float(m["comp_net_pct"])) if gross_pct is not None else {}
        cost_rows[str(bps)] = {
            "comp_net_pct": float(m["comp_net_pct"]),
            "comp_gross_pct": float(m["comp_gross_pct"]),
            "cost_bps_sum": float(m["cost_bps_sum"]),
            "one_way_turnover": float(m["one_way_turnover"]),
            "sharpe": float(m["sharpe"]),
            "max_drawdown_pct": float(m["max_drawdown_pct"]),
            **drag,
        }
    pooled5 = cost_rows["5.0"]
    n_days = pooled_end - pooled_start
    turnover_decomp = {
        "one_way_turnover": pooled5["one_way_turnover"],
        "annualised_one_way_turnover": pooled5["one_way_turnover"] / (n_days / 252.0),
        "n_trading_days": n_days,
        "n_years_trading": n_days / 252.0,
        "cost_bps_sum_at_5bps": pooled5["cost_bps_sum"],
        "gross_pct": float(gross_pct),
        "net_pct_at_5bps": pooled5["comp_net_pct"],
        "drag_pp_at_5bps": pooled5["drag_pp"],
        "drag_share_of_gross_at_5bps": pooled5["drag_share_of_gross"],
    }

    # Q4 + per-fold costs: stand-alone fold segments from flat (as #276)
    fold_table = {}
    for year in sorted({int(iv[0][:4]) for iv in intervals}):
        fivs = [iv for iv in intervals if int(iv[0][:4]) == year]
        fs, fe = segment_bounds(fivs)
        fw = {ex: weights[ex] for _sig, ex, _en in fivs}
        fold_costs = {}
        for bps in COST_GRID_BPS:
            fm = sb.run_segment(fw, fs, fe, open_mat, cal_idx, cost_bps=bps)
            fold_costs[str(bps)] = {"comp_net_pct": float(fm["comp_net_pct"]),
                                    "one_way_turnover": float(fm["one_way_turnover"]),
                                    "cost_bps_sum": float(fm["cost_bps_sum"])}
        ics = fold_ics.get(year, [])
        fold_table[str(year)] = {
            "n_intervals": len(fivs),
            "mean_ic": float(np.mean(ics)) if ics else None,
            "n_ic_signals": len(ics),
            "ic_sign": ("+" if ics and np.mean(ics) > 0 else ("-" if ics else None)),
            "regime_interval_counts": dict(sorted(fold_regime_counts.get(str(year), {}).items())),
            "costs": fold_costs,
        }

    pooled_ic_summary = summarize_ics(list(ic_by_sig.values()))
    repro_check = {
        "mean_ic": pooled_ic_summary["mean_ic"],
        "comp_net_pct_at_5bps": pooled5["comp_net_pct"],
        "comp_gross_pct": float(gross_pct),
        "cost_bps_sum_at_5bps": pooled5["cost_bps_sum"],
        "one_way_turnover": pooled5["one_way_turnover"],
        "n_intervals": len(intervals),
        "targets_276": REPRO,
        "match_within_rounding": bool(
            pooled_ic_summary["mean_ic"] is not None
            and abs(pooled_ic_summary["mean_ic"] - REPRO["mean_ic"]) < 5e-4
            and abs(pooled5["comp_net_pct"] - REPRO["comp_net_pct"]) < 0.05
            and abs(float(gross_pct) - REPRO["comp_gross_pct"]) < 0.05
            and len(intervals) == REPRO["n_intervals"]
        ),
    }
    print(json.dumps({"reproduction_check": repro_check, "regime": regime_table,
                      "costs": cost_rows, "turnover": turnover_decomp}, indent=1, default=float), flush=True)
    if not repro_check["match_within_rounding"]:
        raise ValueError(f"#276 reproduction mismatch (fail-closed): {repro_check}")

    evidence = {
        "experiment": "mom12-1-regime-diagnostics-2026-12-11",
        "preregistration": "docs/plans/mom12-1-regime-diagnostics-preregistration-2026-12-11.md",
        "label": "EXPLORATORY diagnostics only; no gate re-evaluation, no promotion path",
        "window_label": "DEVELOPMENT folds 2016-2022 only; 2023-2025 CONSUMED/VIEWED, not evaluated",
        "elapsed_s": time.time() - t0,
        "manifest_verified_files": len(manifest["provider_files"]),
        "instruments": len(instruments),
        "calendar": [calendar[0], calendar[-1], len(calendar)],
        "span": [intervals[0][1], intervals[-1][2]],
        "reproduction_check": repro_check,
        "pooled_ic": pooled_ic_summary,
        "regime": regime_table,
        "cost_sensitivity_pooled": cost_rows,
        "turnover_decomposition": turnover_decomp,
        "folds": fold_table,
        "versions": {"python": __import__("sys").version.split()[0], "numpy": np.__version__},
    }
    (workdir / "mom12-regime-diagnostics-evidence.json").write_text(
        json.dumps(evidence, indent=1, sort_keys=True, default=float)
    )
    print(f"evidence written: {workdir / 'mom12-regime-diagnostics-evidence.json'}")


if __name__ == "__main__":
    main()
