"""Simple-baselines experiment runner (preregistered 2026-12-11).

Implements docs/plans/simple-baselines-preregistration-2026-12-11.md
exactly: four closed-form signals (12-1 momentum, 21d reversal, 63d
momentum, inverse 60d vol), weekly signals, next-open execution,
5-day open-to-open realised returns, Top20 equal-weight, flat 5 bps
per unit per asset, compounded accounting identical to the corrected
#263 runner (whose helpers are imported, not copied). Development
folds are test years 2016-2022 only; 2023-2025 is CONSUMED/VIEWED and
never evaluated here. No model is fitted.

The provider is read-only; its files are re-verified fail-closed
against the committed #262 manifest before any price is read. Only
aggregate evidence leaves --workdir.

Run: python3 scripts/run_simple_baselines.py \
  --provider-root artifacts/qlib-universe \
  --manifest docs/evidence/qlib-universe-manifest.json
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
    "qlib_corrected_experiment", ROOT / "scripts" / "run_qlib_corrected_experiment.py"
)
exp = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(exp)

TEST_YEARS = list(range(2016, 2023))  # development folds only; 2023-2025 CONSUMED
WINDOW_END = "2022-12-31"
COST_BPS = exp.COST_BPS  # flat 5 bps, identical to #263
TOP_K = exp.TOP_K  # 20


# ---------------------------------------------------------------------------
# Signal scores (pure functions over a close series; unit-tested)
# ---------------------------------------------------------------------------
def _close_at(series: dict[str, float], calendar: list[str], idx: int) -> float | None:
    if idx < 0 or idx >= len(calendar):
        return None
    v = series.get(calendar[idx])
    return v if v is not None and math.isfinite(v) and v > 0 else None


def mom12_1_score(series, calendar, idx):
    """close[idx-21] / close[idx-252] - 1 (recent month skipped)."""
    recent, old = _close_at(series, calendar, idx - 21), _close_at(series, calendar, idx - 252)
    if recent is None or old is None:
        return None
    return recent / old - 1.0


def rev21_score(series, calendar, idx):
    """-(close[idx] / close[idx-21] - 1): short-term reversal."""
    cur, old = _close_at(series, calendar, idx), _close_at(series, calendar, idx - 21)
    if cur is None or old is None:
        return None
    return -(cur / old - 1.0)


def mom63_score(series, calendar, idx):
    """close[idx] / close[idx-63] - 1."""
    cur, old = _close_at(series, calendar, idx), _close_at(series, calendar, idx - 63)
    if cur is None or old is None:
        return None
    return cur / old - 1.0


def lowvol60_score(series, calendar, idx):
    """Negative trailing-60d volatility (inverse-vol rank)."""
    vol = exp.trailing_vol(series, calendar, idx, window=60)
    return -vol if vol is not None and vol > 0 else None


SIGNAL_DEFS = {
    "mom12_1": mom12_1_score,
    "rev21": rev21_score,
    "mom63": mom63_score,
    "lowvol60": lowvol60_score,
}


def gate_verdict(pooled_mean_ic: float | None, fold_wins: int, n_folds: int) -> bool:
    """Preregistered gate: pooled IC >= 0.02 AND majority of folds beat EW."""
    if pooled_mean_ic is None or n_folds <= 0:
        return False
    return pooled_mean_ic >= 0.02 and fold_wins * 2 > n_folds


def signal_dates_iso(calendar, years):
    """Last trading day of each ISO week, chronological (D3 fix).

    Groups by ISO (year, week) — not (calendar year, ISO week) — so a
    week spanning New Year yields one signal and dates stay sorted.
    Filter is by the signal date's calendar year.
    """
    from datetime import date as _date

    by_week = {}
    for d in calendar:
        y, m, dd = (int(p) for p in d.split("-"))
        iso = _date(y, m, dd).isocalendar()
        by_week.setdefault((iso[0], iso[1]), []).append(d)
    out = []
    for dates in by_week.values():
        last = dates[-1]
        if int(last[:4]) in years:
            out.append(last)
    return sorted(out)


# ---------------------------------------------------------------------------
# Segment accounting (same convention as #263 D1-fixed runner)
# ---------------------------------------------------------------------------
def ffilled_open_series(opens_sym: dict[str, float], calendar: list[str], cal_idx) -> np.ndarray:
    """Forward-fill opens within the symbol's listed span only."""
    arr = np.full(len(calendar), np.nan)
    for d, v in opens_sym.items():
        arr[cal_idx[d]] = v
    last, started = np.nan, False
    for i in range(len(arr)):
        if math.isfinite(arr[i]):
            last, started = arr[i], True
        elif started:
            arr[i] = last
    return arr


def run_segment(weights_by_exec, start_idx, end_idx, open_mat, cal_idx, cost_bps=None) -> dict:
    """Compounded accounting over [start_idx, end_idx) calendar days.

    Day i applies executions at open_i (weights + cost) before that
    day's open-to-open return, exactly as #263. Turnover units are
    Σ|Δw| including entry from flat; one-way = ½Σ|Δw|.
    cost_bps defaults to the module COST_BPS (5 bps, #263/#276).
    """
    if cost_bps is None:
        cost_bps = COST_BPS
    exec_weights = {cal_idx[d]: w for d, w in weights_by_exec.items()}
    held: dict[str, float] = {}
    daily: list[tuple[float, float]] = []
    turnover_units = 0.0
    for i in range(start_idx, end_idx):
        day_cost = 0.0
        if i in exec_weights:
            target = exec_weights[i]
            syms = set(target) | set(held)
            turnover_units += sum(abs(target.get(s, 0.0) - held.get(s, 0.0)) for s in syms)
            day_cost = sum(
                abs(target.get(s, 0.0) - held.get(s, 0.0)) * cost_bps / 10000.0 for s in syms
            )
            held = target
        gross_t = 0.0
        for s, w in held.items():
            cur_o, next_o = open_mat[s][i], open_mat[s][i + 1]
            if math.isfinite(cur_o) and math.isfinite(next_o) and cur_o > 0:
                gross_t += w * (next_o / cur_o - 1.0)
        daily.append((gross_t, day_cost))
    metrics = exp.summarize_daily(daily)
    metrics["turnover_units_sum"] = turnover_units
    metrics["one_way_turnover"] = turnover_units / 2.0
    return metrics


def buy_and_hold_weights(syms: list[str], start_date: str) -> dict:
    return {start_date: {s: 1.0 / len(syms) for s in syms}} if syms else {}


def data_quality(opens, closes, calendar, instruments) -> dict:
    """Coverage per ticker/year computed from the provider bins."""
    cal_idx = {d: i for i, d in enumerate(calendar)}
    per_ticker: dict[str, dict] = {}
    for s in instruments:
        present = sorted(d for d in closes[s] if d in cal_idx)
        if not present:
            per_ticker[s] = {"rows": 0, "span": None, "missing_in_span": None}
            continue
        lo, hi = cal_idx[present[0]], cal_idx[present[-1]]
        per_ticker[s] = {
            "rows": len(present),
            "span": [present[0], present[-1]],
            "expected_in_span": hi - lo + 1,
            "missing_in_span": (hi - lo + 1) - len(present),
        }
    by_year: dict[str, dict] = {}
    for year in sorted({d[:4] for d in calendar}):
        days = [d for d in calendar if d[:4] == year]
        listed = bars = 0
        for s in instruments:
            span = per_ticker[s]["span"]
            if span and span[0] <= days[-1] and span[1] >= days[0]:
                listed += 1
                bars += sum(1 for d in closes[s] if d[:4] == year)
        by_year[year] = {
            "calendar_days": len(days),
            "tickers_listed": listed,
            "bars_present": bars,
            "bars_missing_in_span": None,  # filled below per-ticker-in-span count
        }
        # Missing = expected bars (span∩year calendar days per ticker) - present.
        miss = 0
        for s in instruments:
            span = per_ticker[s]["span"]
            if not span:
                continue
            lo = max(cal_idx[span[0]], cal_idx[days[0]])
            hi = min(cal_idx[span[1]], cal_idx[days[-1]])
            if hi >= lo:
                present_y = sum(1 for d in closes[s] if d[:4] == year)
                miss += (hi - lo + 1) - present_y
        by_year[year]["bars_missing_in_span"] = miss
    with_missing = [s for s, v in per_ticker.items() if (v["missing_in_span"] or 0) > 0]
    return {
        "per_ticker_rows_min": min((v["rows"] for v in per_ticker.values()), default=0),
        "per_ticker_rows_max": max((v["rows"] for v in per_ticker.values()), default=0),
        "tickers_with_missing_bars_in_span": sorted(with_missing),
        "n_tickers_with_missing": len(with_missing),
        "total_missing_in_span": sum(v["missing_in_span"] or 0 for v in per_ticker.values()),
        "per_ticker": per_ticker,
        "per_year": by_year,
    }


# ---------------------------------------------------------------------------
# Main experiment
# ---------------------------------------------------------------------------
def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--provider-root", required=True, help="dir containing qlib_provider/")
    ap.add_argument("--manifest", required=True)
    ap.add_argument("--workdir", default="/tmp/simple-baselines-work")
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

    signals = signal_dates_iso(calendar, TEST_YEARS)
    exec_of = {}
    for sig in signals:
        nxt = cal_idx[sig] + 1
        exec_of[sig] = calendar[nxt] if nxt < len(calendar) else None
    live = [s for s in signals if exec_of[s] is not None]
    intervals = []  # (signal, exec, end); drop ends after WINDOW_END (preregistered)
    for sig, nxt_sig in zip(live, live[1:], strict=False):  # intentional: pairs consecutive signals
        en = exec_of[nxt_sig]
        if en <= WINDOW_END:
            intervals.append((sig, exec_of[sig], en))
    if not intervals:
        raise ValueError("no intervals in 2016-2022: fail closed")

    def realised(sig_ex_en) -> dict[str, float]:
        _sig, ex, en = sig_ex_en
        out = {}
        for s in instruments:
            o1, o2 = opens[s].get(ex), opens[s].get(en)
            if o1 and o2 and o1 > 0:
                out[s] = o2 / o1 - 1.0
        return out

    realised_by_sig = {sig: realised(iv) for iv in intervals for sig in [iv[0]]}
    fold_of_sig = {iv[0]: int(iv[0][:4]) for iv in intervals}

    # Scores + weights + ICs per signal definition.
    strat: dict[str, dict] = {}
    for name, score_fn in SIGNAL_DEFS.items():
        weights: dict[str, dict[str, float]] = {}
        ics_by_fold: dict[int, list[float]] = defaultdict(list)
        eligible_counts: dict[str, int] = {}
        for sig, ex, _en in intervals:
            si = cal_idx[sig]
            scores = {}
            for s in instruments:
                if s not in realised_by_sig[sig]:
                    continue
                v = score_fn(closes[s], calendar, si)
                if v is not None and math.isfinite(v):
                    scores[s] = v
            ic = exp.spearman_ic(scores, realised_by_sig[sig])
            if ic is not None:
                ics_by_fold[fold_of_sig[sig]].append(ic)
            weights[ex] = exp.topk_weights(scores, k=TOP_K)
            eligible_counts[sig] = len(scores)
        all_ics = [ic for v in ics_by_fold.values() for ic in v]
        strat[name] = {
            "weights_by_exec": weights,
            "ics_by_fold": {str(y): v for y, v in sorted(ics_by_fold.items())},
            "all_ics": all_ics,
            "eligible_counts": eligible_counts,
        }

    print("building open matrix...", flush=True)
    open_mat = {s: ffilled_open_series(opens[s], calendar, cal_idx) for s in instruments}

    folds = sorted({fold_of_sig[sig] for sig, _ex, _en in intervals})

    def segment_bounds(fold_intervals):
        return cal_idx[fold_intervals[0][1]], cal_idx[fold_intervals[-1][2]]

    def baselines(start_date, end_date):
        ew_syms = [s for s in instruments if start_date in opens[s] and end_date in opens[s]]
        ew = buy_and_hold_weights(ew_syms, start_date)
        spy = (
            buy_and_hold_weights(["SPY"], start_date)
            if (start_date in opens["SPY"] and end_date in opens["SPY"])
            else {}
        )
        return ew, spy, ew_syms

    results: dict = {}
    for name, st in strat.items():
        pooled_start, pooled_end = segment_bounds(intervals)
        pooled = run_segment(st["weights_by_exec"], pooled_start, pooled_end, open_mat, cal_idx)
        ew_w, spy_w, _ = baselines(calendar[pooled_start], calendar[pooled_end])
        pooled_ew = run_segment(ew_w, pooled_start, pooled_end, open_mat, cal_idx)
        pooled_spy = run_segment(spy_w, pooled_start, pooled_end, open_mat, cal_idx)
        fold_rows: dict[str, dict] = {}
        wins = 0
        for year in folds:
            fivs = [iv for iv in intervals if fold_of_sig[iv[0]] == year]
            fs, fe = segment_bounds(fivs)
            fw = {ex: st["weights_by_exec"][ex] for _sig, ex, _en in fivs}
            fm = run_segment(fw, fs, fe, open_mat, cal_idx)
            few_w, fspy_w, few_syms = baselines(calendar[fs], calendar[fe])
            few = run_segment(few_w, fs, fe, open_mat, cal_idx)
            fspy = run_segment(fspy_w, fs, fe, open_mat, cal_idx)
            if fm["comp_net_pct"] > few["comp_net_pct"]:
                wins += 1
            fics = st["ics_by_fold"].get(str(year), [])
            fold_rows[str(year)] = {
                "n_intervals": len(fivs),
                "mean_ic": float(np.mean(fics)) if fics else None,
                "n_ic_signals": len(fics),
                "comp_net_pct": float(fm["comp_net_pct"]),
                "comp_gross_pct": fm["comp_gross_pct"],
                "ew_universe_net_pct": few["comp_net_pct"],
                "spy_net_pct": fspy["comp_net_pct"],
                "ew_n_instruments": len(few_syms),
                "one_way_turnover": fm["one_way_turnover"],
                "cost_bps_sum": fm["cost_bps_sum"],
                "beat_ew": bool(fm["comp_net_pct"] > few["comp_net_pct"]),
            }
        all_ics = st["all_ics"]
        mean_ic = float(np.mean(all_ics)) if all_ics else None
        icir = (
            float(np.mean(all_ics) / np.std(all_ics, ddof=1))
            if len(all_ics) > 1 and np.std(all_ics, ddof=1) > 0
            else None
        )
        elig = st["eligible_counts"]
        results[name] = {
            "pooled": {
                **pooled,
                "mean_ic": mean_ic,
                "icir": icir,
                "n_ic_signals": len(all_ics),
                "mean_eligible": float(np.mean(list(elig.values()))) if elig else None,
                "min_eligible": min(elig.values()) if elig else None,
            },
            "pooled_ew_universe_buy_and_hold": pooled_ew,
            "pooled_spy_buy_and_hold": pooled_spy,
            "folds": fold_rows,
            "fold_wins_vs_ew": wins,
            "n_folds": len(folds),
            "gate_pass": gate_verdict(mean_ic, wins, len(folds)),
        }
        print(
            f"{name}: pooled IC {mean_ic} net {pooled['comp_net_pct']:.2f}% "
            f"EW {pooled_ew['comp_net_pct']:.2f}% wins {wins}/{len(folds)} "
            f"gate={results[name]['gate_pass']}",
            flush=True,
        )

    evidence = {
        "experiment": "simple-baselines-2026-12-11",
        "preregistration": "docs/plans/simple-baselines-preregistration-2026-12-11.md",
        "window_label": "DEVELOPMENT folds 2016-2022 only; 2023-2025 CONSUMED/VIEWED, not evaluated; untouched holdout = post-2025 (no data yet)",
        "survivorship": manifest.get("survivorship"),
        "elapsed_s": time.time() - t0,
        "manifest_verified_files": len(manifest["provider_files"]),
        "instruments": len(instruments),
        "calendar": [calendar[0], calendar[-1], len(calendar)],
        "cost_bps_per_unit": COST_BPS,
        "top_k": TOP_K,
        "test_years": TEST_YEARS,
        "folds": folds,
        "n_intervals": len(intervals),
        "span": [intervals[0][1], intervals[-1][2]],
        "data_quality": data_quality(opens, closes, calendar, instruments),
        "results": results,
        "versions": {"python": __import__("sys").version.split()[0], "numpy": np.__version__},
    }
    (workdir / "simple-baselines-evidence.json").write_text(
        json.dumps(evidence, indent=1, sort_keys=True, default=float)
    )
    print(
        json.dumps(
            {k: evidence[k] for k in ("span", "n_intervals", "results")},
            indent=1,
            sort_keys=True,
            default=float,
        )
    )


if __name__ == "__main__":
    main()
