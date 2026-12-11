"""I7 corrected Qlib experiment runner (preregistered 2026-12-10).

Implements docs/plans/qlib-corrected-experiment-preregistration-2026-12-10.md
exactly: Qlib Alpha158 features over the verified 105-ticker universe
provider, horizon-matched 5-day open-to-open labels, yearly expanding
walk-forward folds (2016-2025) with >=6-trading-day purge, next-open
execution on weekly signals, flat 5 bps per unit per asset, compounded
accounting. Strategies: Top20 LightGBM / Ridge (equal-weight primary,
inverse-vol secondary), momentum-252 Top20, buy-and-hold equal-weight.

The 2023-2025 window is VIEWED data; results are retrospective only.
Only aggregate metrics leave --workdir (default /tmp); the provider is
read-only and its manifest hashes are re-verified fail-closed.

Run with the pinned venv: /tmp/i7-clean/bin/python \
  scripts/run_qlib_corrected_experiment.py \
  --provider-root /tmp/omp-qlib-universe/artifacts/qlib-universe \
  --manifest docs/evidence/qlib-universe-manifest.json
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import struct
import time
from collections import defaultdict
from pathlib import Path

import numpy as np

COST_BPS = 5.0
TOP_K = 20
HORIZON = 5  # trading days held; label uses opens at +1 .. +6
PURGE = HORIZON + 1  # label realised at open t+6 -> 6-day embargo
SEED = 20261210
TEST_YEARS = list(range(2016, 2026))
LABEL_EXPR = "Ref($open,-6)/Ref($open,-1)-1"


# ---------------------------------------------------------------------------
# Provider access (read-only, manifest-verified)
# ---------------------------------------------------------------------------
def verify_provider_manifest(root: Path, manifest_path: Path) -> dict:
    """Fail closed unless every provider file matches the manifest sha256."""
    manifest = json.loads(manifest_path.read_text())
    files = manifest["provider_files"]
    for rel, info in files.items():
        path = root / rel
        if not path.exists():
            raise ValueError(f"provider file missing: {rel}")
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        if digest != info["sha256"]:
            raise ValueError(f"provider sha256 mismatch: {rel}")
    return manifest


def read_calendar(provider: Path) -> list[str]:
    return [
        line.strip()
        for line in (provider / "calendars" / "day.txt").read_text().splitlines()
        if line.strip()
    ]


def read_instruments(provider: Path) -> list[str]:
    instruments = []
    for line in (provider / "instruments" / "all.txt").read_text().splitlines():
        if line.strip():
            instruments.append(line.split("\t")[0].strip().upper())
    return sorted(instruments)


def read_provider_series(
    provider: Path, sym: str, field: str, calendar: list[str]
) -> dict[str, float]:
    """date -> finite value from a Qlib .day.bin (start-index header + f32)."""
    raw = (provider / "features" / sym.lower() / f"{field}.day.bin").read_bytes()
    start = int(struct.unpack("<f", raw[:4])[0])
    values = struct.unpack(f"<{(len(raw) - 4) // 4}f", raw[4:])
    out: dict[str, float] = {}
    for offset, value in enumerate(values):
        idx = start + offset
        if 0 <= idx < len(calendar) and math.isfinite(value):
            out[calendar[idx]] = float(value)
    return out


# ---------------------------------------------------------------------------
# Calendar / purge / scoring helpers (unit-tested)
# ---------------------------------------------------------------------------
def signal_dates(calendar: list[str], years: list[int]) -> list[str]:
    """Last trading day of each ISO week whose dates fall in ``years``."""
    by_week: dict[tuple[int, int], list[str]] = {}
    for date in calendar:
        if int(date[:4]) not in years:
            continue
        by_week.setdefault((int(date[:4]), _iso_week(date)), []).append(date)
    return [dates[-1] for _key, dates in sorted(by_week.items())]


def _iso_week(date: str) -> int:
    from datetime import date as _date

    y, m, d = (int(part) for part in date.split("-"))
    return _date(y, m, d).isocalendar()[1]


def last_usable_sample_idx(next_segment_start_idx: int, purge: int = PURGE) -> int:
    """Last sample idx whose label (realised purge days later) precedes the
    next segment: sample t usable iff t + purge < next_segment_start_idx."""
    return next_segment_start_idx - purge - 1


def topk_weights(
    scores: dict[str, float], k: int = TOP_K, vols: dict[str, float] | None = None
) -> dict[str, float]:
    """Top-k by score (ties by symbol), equal-weight or inverse-vol."""
    ranked = sorted(scores, key=lambda s: (-scores[s], s))[:k]
    if vols is None:
        return {s: 1.0 / len(ranked) for s in ranked} if ranked else {}
    inv = {s: 1.0 / vols[s] for s in ranked if vols.get(s, 0.0) > 0}
    total = sum(inv.values())
    if total <= 0:
        return {s: 1.0 / len(ranked) for s in ranked} if ranked else {}
    return {s: inv[s] / total for s in sorted(inv)}


def trailing_return(series: dict[str, float], calendar: list[str], idx: int, lookback: int) -> float | None:
    """series[idx] / series[idx-lookback] - 1, or None if either is missing."""
    if idx - lookback < 0:
        return None
    end = series.get(calendar[idx])
    start = series.get(calendar[idx - lookback])
    if end is None or start is None or start <= 0:
        return None
    return end / start - 1.0


def trailing_vol(
    series: dict[str, float], calendar: list[str], idx: int, window: int = 60, min_obs: int = 55
) -> float | None:
    """Std (ddof=1) of daily returns over the trailing calendar window."""
    rets = []
    for j in range(idx - window + 1, idx + 1):
        if j <= 0:
            continue
        prev, cur = series.get(calendar[j - 1]), series.get(calendar[j])
        if prev is not None and cur is not None and prev > 0:
            rets.append(cur / prev - 1.0)
    if len(rets) < min_obs:
        return None
    return float(np.std(rets, ddof=1))


def spearman_ic(scores: dict[str, float], realised: dict[str, float]) -> float | None:
    """Spearman rank correlation over the common symbols (average ties)."""
    syms = sorted(set(scores) & set(realised))
    if len(syms) < 3:
        return None
    def ranks(values: dict[str, float]) -> np.ndarray:
        order = sorted(syms, key=lambda s: (values[s], s))
        out = np.empty(len(syms))
        i = 0
        while i < len(order):
            j = i
            while j + 1 < len(order) and values[order[j + 1]] == values[order[i]]:
                j += 1
            avg = (i + j) / 2.0 + 1.0
            for t in range(i, j + 1):
                out[syms.index(order[t])] = avg
            i = j + 1
        return out

    xs, ys = ranks(scores), ranks(realised)
    if xs.std() == 0 or ys.std() == 0:
        return None
    return float(np.corrcoef(xs, ys)[0, 1])


def summarize_daily(daily: list[tuple[float, float]]) -> dict:
    """Metrics from (gross_return, cost_frac) daily pairs, compounded.

    Net daily factor = (1-cost)*(1+gross). Sharpe/Sortino annualised x√252
    on net daily returns (cost-inclusive); 0.0 when dispersion is 0.
    """
    gross_factor = net_factor = 1.0
    equity = []
    net_rets: list[float] = []
    total_cost = 0.0
    for gross_t, cost_t in daily:
        gross_factor *= 1.0 + gross_t
        net_factor *= (1.0 - cost_t) * (1.0 + gross_t)
        total_cost += cost_t
        net_rets.append((1.0 - cost_t) * (1.0 + gross_t) - 1.0)
        equity.append(net_factor)
    peak, maxdd = 1.0, 0.0
    for value in equity:
        peak = max(peak, value)
        maxdd = min(maxdd, value / peak - 1.0)
    arr = np.asarray(net_rets, dtype=float)
    if len(arr) > 1 and arr.std(ddof=1) > 0:
        sharpe = float(arr.mean() / arr.std(ddof=1) * math.sqrt(252))
        downside = arr[arr < 0]
        sortino = (
            float(arr.mean() / downside.std(ddof=1) * math.sqrt(252))
            if len(downside) > 1 and downside.std(ddof=1) > 0
            else 0.0
        )
    else:
        sharpe = sortino = 0.0
    return {
        "n_days": len(daily),
        "comp_gross_pct": (gross_factor - 1.0) * 100.0,
        "comp_net_pct": (net_factor - 1.0) * 100.0,
        "cost_bps_sum": total_cost * 10000.0,
        "sharpe": sharpe,
        "sortino": sortino,
        "max_drawdown_pct": maxdd * 100.0,
    }


# ---------------------------------------------------------------------------
# Main experiment
# ---------------------------------------------------------------------------
def load_feature_frame(provider: Path, instruments: list[str]):
    """Materialise Alpha158 features + horizon label once via Qlib."""
    import qlib
    from qlib.contrib.data.handler import Alpha158
    from qlib.data.dataset import DatasetH

    qlib.init(provider_uri=str(provider), region="us")
    handler = Alpha158(
        instruments=instruments,
        start_time="2010-01-01",
        end_time="2025-12-31",
        label=([LABEL_EXPR], ["LABEL0"]),
        learn_processors=[],
    )
    dataset = DatasetH(handler=handler, segments={"all": ("2010-01-01", "2025-12-31")})
    # Columns come back as (group, name) tuples; flatten to plain names.
    frame = dataset.prepare("all", col_set=["feature", "label"], data_key="learn")
    frame.columns = [c[1] if isinstance(c, tuple) else c for c in frame.columns]
    return frame


def fit_models(x_train, y_train, x_valid, y_valid):
    """One LightGBM (early-stopped on valid) + one Ridge. Returns models, diag."""
    import lightgbm as lgb
    from sklearn.linear_model import Ridge
    from sklearn.pipeline import Pipeline
    from sklearn.preprocessing import StandardScaler

    lgbm = lgb.LGBMRegressor(
        objective="mse",
        learning_rate=0.05,
        num_leaves=31,
        n_estimators=1000,
        random_state=SEED,
        bagging_seed=SEED,
        feature_fraction_seed=SEED,
        data_random_seed=SEED,
        bagging_freq=1,
        feature_fraction=0.8,
        n_jobs=4,
        deterministic=True,
        verbose=-1,
    )
    lgbm.fit(
        x_train,
        y_train,
        eval_set=[(x_valid, y_valid)],
        callbacks=[lgb.early_stopping(50, verbose=False)],
    )
    ridge = Pipeline([("scaler", StandardScaler()), ("ridge", Ridge(alpha=1.0))])
    ridge.fit(x_train, y_train)
    diag = {
        "lgbm_best_iteration": int(lgbm.best_iteration_),
        "lgbm_n_trees_used": int(lgbm.best_iteration_) if lgbm.best_iteration_ else 0,
        "n_train": int(len(x_train)),
        "n_valid": int(len(x_valid)),
    }
    return lgbm, ridge, diag


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--provider-root", required=True, help="dir containing qlib_provider/ + manifest-verified files")
    ap.add_argument("--manifest", required=True)
    ap.add_argument("--workdir", default="/tmp/qlib-exp-work")
    ap.add_argument("--wall-clock-cap-s", type=int, default=3600)
    ap.add_argument("--test-years", default=",".join(str(y) for y in TEST_YEARS))
    args = ap.parse_args()
    t0 = time.time()
    root, workdir = Path(args.provider_root), Path(args.workdir)
    workdir.mkdir(parents=True, exist_ok=True)
    test_years = [int(y) for y in args.test_years.split(",") if y.strip()]
    if test_years != TEST_YEARS:
        print(f"WARNING non-preregistered test years: {test_years}", flush=True)

    manifest = verify_provider_manifest(root, Path(args.manifest))
    provider = root / "qlib_provider"
    calendar = read_calendar(provider)
    cal_idx = {d: i for i, d in enumerate(calendar)}
    instruments = read_instruments(provider)
    if len(instruments) < 100:
        raise ValueError(f"provider has {len(instruments)} instruments (<100): fail closed")

    opens = {s: read_provider_series(provider, s, "open", calendar) for s in instruments}
    closes = {s: read_provider_series(provider, s, "close", calendar) for s in instruments}

    frame = load_feature_frame(provider, instruments)
    feat_cols = [c for c in frame.columns if c != "LABEL0"]
    # Label alignment spot-check against provider opens (fail closed).
    # Absolute tolerance: relative diff explodes when the true return is ~0
    # (float32 provider noise), which is not misalignment.
    label_check_max_abs = 0.0
    for (dt, inst), row in frame.iloc[::9973].iterrows():
        d, s = str(dt)[:10], str(inst).upper()
        i = cal_idx.get(d)
        if i is None or i + 6 >= len(calendar):
            continue
        o1 = opens.get(s, {}).get(calendar[i + 1])
        o6 = opens.get(s, {}).get(calendar[i + 6])
        lab = float(row["LABEL0"])
        if o1 and o6 and math.isfinite(lab):
            expected = o6 / o1 - 1.0
            label_check_max_abs = max(label_check_max_abs, abs(lab - expected))
    if label_check_max_abs > 1e-4:
        raise ValueError(f"label alignment check failed: max abs diff {label_check_max_abs}")

    # Flatten frame to arrays with calendar/symbol codes for fast slicing.
    dates_arr = np.array([cal_idx[str(d)[:10]] for d in frame.index.get_level_values(0)])
    sym_arr = np.array([str(s).upper() for s in frame.index.get_level_values(1)])
    x_all = frame[feat_cols].to_numpy(dtype=float)
    y_all = frame["LABEL0"].to_numpy(dtype=float)
    finite_rows = np.isfinite(x_all).all(axis=1) & np.isfinite(y_all)
    row_of = {(int(dates_arr[i]), sym_arr[i]): i for i in range(len(dates_arr))}

    signals = signal_dates(calendar, test_years)
    exec_of = {}
    for sig in signals:
        nxt = cal_idx[sig] + 1
        exec_of[sig] = calendar[nxt] if nxt < len(calendar) else None
    live_signals = [s for s in signals if exec_of[s] is not None]
    # Holding intervals: execution open -> next execution open; drop last (no end).
    intervals = []  # (signal, exec_date, end_date)
    for sig, nxt_sig in zip(live_signals, live_signals[1:], strict=False):
        intervals.append((sig, exec_of[sig], exec_of[nxt_sig]))
    span_first_exec = intervals[0][1]

    def year_start_idx(year: int) -> int:
        for i, d in enumerate(calendar):
            if d >= f"{year}-01-01":
                return i
        return len(calendar)

    lgbm_scores: dict[str, dict[str, float]] = defaultdict(dict)
    ridge_scores: dict[str, dict[str, float]] = defaultdict(dict)
    fold_diag: dict = {}
    fold_failures: dict = {}
    stopped_early = False
    for year in test_years:
        if time.time() - t0 > args.wall_clock_cap_s:
            stopped_early = True
            fold_diag[str(year)] = {"status": "not_started_wall_clock_cap"}
            continue
        valid_start = year_start_idx(year - 1)
        test_start = year_start_idx(year)
        train_cut = last_usable_sample_idx(valid_start)
        valid_cut = last_usable_sample_idx(test_start)
        train_mask = finite_rows & (dates_arr <= train_cut)
        valid_mask = finite_rows & (dates_arr >= valid_start) & (dates_arr <= valid_cut)
        sig_in_year = [s for s in live_signals if int(s[:4]) == year]
        sig_rows = []
        sig_keys = []
        for sig in sig_in_year:
            si = cal_idx[sig]
            for sym in instruments:
                r = row_of.get((si, sym))
                if r is not None and finite_rows[r]:
                    sig_rows.append(r)
                    sig_keys.append((sig, sym))
        if train_mask.sum() < 1000 or valid_mask.sum() < 100:
            fold_failures[str(year)] = "insufficient train/valid rows"
            continue
        try:
            lgbm, ridge, diag = fit_models(
                x_all[train_mask], y_all[train_mask], x_all[valid_mask], y_all[valid_mask]
            )
        except Exception as exc:  # recorded, run continues (preregistered)
            fold_failures[str(year)] = f"fit failed: {type(exc).__name__}: {exc}"
            continue
        diag.update(
            {
                "status": "ok",
                "train_last_sample_idx": int(train_cut),
                "valid_last_sample_idx": int(valid_cut),
                "n_signal_rows": len(sig_rows),
                "elapsed_s": time.time() - t0,
            }
        )
        fold_diag[str(year)] = diag
        if sig_rows:
            xs = x_all[np.array(sig_rows)]
            for (sig, sym), pv in zip(sig_keys, lgbm.predict(xs), strict=True):
                lgbm_scores[sig][sym] = float(pv)
            for (sig, sym), pv in zip(sig_keys, ridge.predict(xs), strict=True):
                ridge_scores[sig][sym] = float(pv)
        if year == test_years[0]:
            # Determinism spot-check: refit smallest fold, compare exactly.
            lgbm2, _ridge2, _diag2 = fit_models(
                x_all[train_mask], y_all[train_mask], x_all[valid_mask], y_all[valid_mask]
            )
            if sig_rows:
                diff = float(np.max(np.abs(lgbm2.predict(xs) - lgbm.predict(xs))))
            else:
                diff = 0.0
            diag["determinism_refit_max_abs_pred_diff"] = diff

    completed_years = [int(y) for y, d in fold_diag.items() if d.get("status") == "ok"]
    done_intervals = [
        (sig, ex, en) for sig, ex, en in intervals if int(sig[:4]) in completed_years
    ]
    if not done_intervals:
        raise ValueError("no completed folds/intervals: fail closed")

    def realised_interval_returns(sig: str, ex: str, en: str) -> dict[str, float]:
        out = {}
        for s in instruments:
            o1, o2 = opens[s].get(ex), opens[s].get(en)
            if o1 and o2 and o1 > 0:
                out[s] = o2 / o1 - 1.0
        return out

    realised = {sig: realised_interval_returns(sig, ex, en) for sig, ex, en in done_intervals}

    def momentum_scores_at(sig: str, ex: str, en: str) -> dict[str, float]:
        si = cal_idx[sig]
        out = {}
        for s in instruments:
            if s not in realised[sig]:
                continue
            r = trailing_return(closes[s], calendar, si, 252)
            if r is not None:
                out[s] = r
        return out

    def vols_at(sig: str) -> dict[str, float]:
        si = cal_idx[sig]
        out = {}
        for s in instruments:
            v = trailing_vol(closes[s], calendar, si)
            if v is not None and v > 0:
                out[s] = v
        return out

    def weights_for(score_map, use_vol: bool):
        weights, ics, counts = {}, [], {}
        for sig, ex, en in done_intervals:
            scores = score_map(sig, ex, en)
            # eligibility: executable interval return must exist
            scores = {s: v for s, v in scores.items() if s in realised[sig]}
            ic = spearman_ic(scores, realised[sig])
            if ic is not None:
                ics.append(ic)
            vols = vols_at(sig) if use_vol else None
            if use_vol:
                scores = {s: v for s, v in scores.items() if s in vols}
            weights[ex] = topk_weights(scores, vols=vols)
            counts[sig] = len(scores)
        return weights, ics, counts

    strategies: dict[str, dict] = {}
    strat_defs = {
        "lgbm_top20_eq": (lambda sig, ex, en: lgbm_scores.get(sig, {}), False),
        "lgbm_top20_vol": (lambda sig, ex, en: lgbm_scores.get(sig, {}), True),
        "ridge_top20_eq": (lambda sig, ex, en: ridge_scores.get(sig, {}), False),
        "ridge_top20_vol": (lambda sig, ex, en: ridge_scores.get(sig, {}), True),
        "momentum252_top20_eq": (momentum_scores_at, False),
    }
    for name, (score_fn, use_vol) in strat_defs.items():
        wmap, ics, counts = weights_for(score_fn, use_vol)
        strategies[name] = {"weights_by_exec": wmap, "ics": ics, "eligible_counts": counts}

    # Daily open-to-open accounting per strategy.
    # Forward-filled opens within each symbol's listed span.
    def ffilled_open_series(sym: str) -> np.ndarray:
        arr = np.full(len(calendar), np.nan)
        for d, v in opens[sym].items():
            arr[cal_idx[d]] = v
        last = np.nan
        started = False
        for i in range(len(arr)):
            if math.isfinite(arr[i]):
                last, started = arr[i], True
            elif started:
                arr[i] = last
        return arr

    print("building daily series...", flush=True)
    open_mat = {s: ffilled_open_series(s) for s in instruments}
    start_idx = cal_idx[span_first_exec]
    end_idx = cal_idx[done_intervals[-1][2]]

    def run_strategy(weights_by_exec: dict[str, dict[str, float]]) -> dict:
        daily: list[tuple[float, float]] = []
        exec_weights: dict[int, dict[str, float]] = {
            cal_idx[d]: w for d, w in weights_by_exec.items()
        }
        held: dict[str, float] = {}
        turnover_units = 0.0
        # Day i is the holding interval [open_i, open_{i+1}): an execution at
        # open_i updates weights and charges cost BEFORE that day's return.
        # (Deviation D1 fix: the first run updated weights then used the
        # pre-execution [open_{i-1}, open_i) return, and skipped the first
        # execution day entirely - breaking buy-and-hold and shifting every
        # rebalance one day early. See preregistration Deviations.)
        for i in range(start_idx, end_idx):
            day_cost = 0.0
            if i in exec_weights:
                target = exec_weights[i]
                syms = set(target) | set(held)
                day_cost = sum(
                    abs(target.get(s, 0.0) - held.get(s, 0.0)) * COST_BPS / 10000.0 for s in syms
                )
                turnover_units += sum(abs(target.get(s, 0.0) - held.get(s, 0.0)) for s in syms)
                held = target
            gross_t = 0.0
            for s, w in held.items():
                cur_o, next_o = open_mat[s][i], open_mat[s][i + 1]
                if math.isfinite(cur_o) and math.isfinite(next_o) and cur_o > 0:
                    gross_t += w * (next_o / cur_o - 1.0)
            daily.append((gross_t, day_cost))
        metrics = summarize_daily(daily)
        metrics["turnover_units_sum"] = turnover_units
        metrics["one_way_turnover"] = turnover_units / 2.0
        n_years = max(1, (end_idx - start_idx) / 252.0)
        metrics["annualised_one_way_turnover"] = metrics["one_way_turnover"] / n_years
        return metrics

    results: dict = {}
    for name, strat in strategies.items():
        m = run_strategy(strat["weights_by_exec"])
        ics = strat["ics"]
        results[name] = {
            **m,
            "mean_ic": float(np.mean(ics)) if ics else None,
            "n_ic_signals": len(ics),
        }
        print(f"{name}: net {m['comp_net_pct']:.2f}% sharpe {m['sharpe']:.3f}", flush=True)

    # Per-year IC (recompute from stored weights' score maps is costly; derive
    # from a fresh pass over done_intervals per strategy using its scores).
    def per_year_ic(score_map):
        by_year: dict[int, list[float]] = defaultdict(list)
        for sig, ex, en in done_intervals:
            scores = {s: v for s, v in score_map(sig, ex, en).items() if s in realised[sig]}
            ic = spearman_ic(scores, realised[sig])
            if ic is not None:
                by_year[int(sig[:4])].append(ic)
        return {str(y): float(np.mean(v)) for y, v in sorted(by_year.items())}

    for name, (score_fn, _use_vol) in strat_defs.items():
        results[name]["ic_by_year"] = per_year_ic(score_fn)
        results[name]["mean_eligible"] = float(
            np.mean(list(strategies[name]["eligible_counts"].values()))
        )

    # Buy-and-hold equal weight from first execution.
    bh_syms = [s for s in instruments if span_first_exec in opens[s] and done_intervals[-1][2] in opens[s]]
    bh_weights = {span_first_exec: {s: 1.0 / len(bh_syms) for s in bh_syms}}
    bh = run_strategy(bh_weights)
    bh_net_with_exit_pct = ((1.0 - COST_BPS / 10000.0) * (1.0 + bh["comp_net_pct"] / 100.0) - 1.0) * 100.0
    results["buy_and_hold_ew"] = {
        **bh,
        "n_instruments": len(bh_syms),
        "net_with_final_exit_pct": bh_net_with_exit_pct,
        "mean_ic": None,
    }

    evidence = {
        "experiment": "qlib-corrected-experiment-2026-12-10",
        "window_label": "VIEWED retrospective 2016-2025 test folds (walk-forward within viewed data; NO untouched-test claim)",
        "survivorship": "HIGH (105 present-day tickers, 0 delisted; not PIT membership)",
        "elapsed_s": time.time() - t0,
        "manifest_verified_files": len(manifest["provider_files"]),
        "instruments": len(instruments),
        "calendar": [calendar[0], calendar[-1], len(calendar)],
        "label_expr": LABEL_EXPR,
        "label_alignment_check_max_abs_diff": label_check_max_abs,
        "cost_bps_per_unit": COST_BPS,
        "test_years_completed": completed_years,
        "stopped_early_wall_clock": stopped_early,
        "fold_failures": fold_failures,
        "folds": fold_diag,
        "n_intervals": len(done_intervals),
        "span": [span_first_exec, done_intervals[-1][2]],
        "results": results,
        "versions": {},
    }
    import lightgbm
    import qlib
    import sklearn

    evidence["versions"] = {
        "python": sys_version(),
        "qlib": qlib.__version__,
        "lightgbm": lightgbm.__version__,
        "sklearn": sklearn.__version__,
        "numpy": np.__version__,
    }
    (workdir / "evidence.json").write_text(json.dumps(evidence, indent=1, sort_keys=True))
    print(json.dumps({k: evidence[k] for k in ("results", "folds", "fold_failures")}, indent=1, sort_keys=True))


def sys_version() -> str:
    import sys

    return sys.version.split()[0]


if __name__ == "__main__":
    main()
