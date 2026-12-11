"""I7 CVXPY-in-the-loop experiment (preregistered 2026-12-11).

Stage 1 ``signals`` (pinned /tmp/i7-clean python: qlib + LightGBM):
recomputes #263's fold LightGBM predictions for every eligible name at
every test signal and writes them to <workdir>/signals.json.
Stage 2 ``optimize`` (shared venv python: CVXPY 1.9.4): builds the
AdvisorAI `PortfolioOptimizerPort` problem per rebalance on the union
of the current Top20 and last week's holdings, solves with
``enabled=True`` (the port's documented research opt-in), falls back
to equal-weight Top20 on any typed failure (counted), and accounts
exactly as #263's fixed runner (next-open execution, 5 bps, compounded).

See docs/plans/qlib-cvxpy-experiment-preregistration-2026-12-11.md.
The 2016-2025 window is VIEWED data; no untouched-test claim.
Only aggregate evidence leaves --workdir.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import math
import sys
import time
from collections import Counter
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location(
    "qlib_corrected_experiment", ROOT / "scripts" / "run_qlib_corrected_experiment.py"
)
exp = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(exp)

# Preregistered optimizer constants (no tuning).
RISK_AVERSION = 2.0
MAX_WEIGHT = 0.20
MAX_TURNOVER_L1 = 1.0
COV_WINDOW_DAYS = 60
COV_MIN_ROWS = 40
EQ_NET_PCT_263 = 860.49
MOMENTUM_NET_PCT_263 = 880.37
LGBM_IC_263 = 0.012452402532482927


# ---------------------------------------------------------------------------
# Pure helpers (unit-tested, no CVXPY needed)
# ---------------------------------------------------------------------------
def trailing_return_matrix(
    closes: dict[str, dict[str, float]],
    calendar: list[str],
    idx: int,
    syms: list[str],
    window: int = COV_WINDOW_DAYS,
) -> np.ndarray | None:
    """Complete-row daily-return matrix (rows=window days ending at idx).

    Returns None when fewer than COV_MIN_ROWS complete rows exist.
    """
    rows = []
    for j in range(idx - window + 1, idx + 1):
        if j <= 0 or j >= len(calendar):
            continue
        row = []
        complete = True
        for s in syms:
            prev = closes.get(s, {}).get(calendar[j - 1])
            cur = closes.get(s, {}).get(calendar[j])
            if prev is None or cur is None or prev <= 0:
                complete = False
                break
            row.append(cur / prev - 1.0)
        if complete:
            rows.append(row)
    if len(rows) < COV_MIN_ROWS:
        return None
    return np.asarray(rows, dtype=float)


def covariance_from_returns(returns: np.ndarray, horizon: int = exp.HORIZON) -> np.ndarray:
    """Symmetrised horizon covariance from complete daily-return rows."""
    cov = np.cov(returns, rowvar=False) * float(horizon)
    return (cov + cov.T) / 2.0


def current_weights_for(prev: dict[str, float], universe: list[str]) -> list[float]:
    """Previous executed weights restricted to ``universe``, summing to 1."""
    raw = [float(prev.get(s, 0.0)) for s in universe]
    total = sum(raw)
    if total <= 0:
        raise ValueError("previous weights have no mass in current universe")
    return [w / total for w in raw]


def clip_and_renormalize(weights: dict[str, float]) -> dict[str, float]:
    """Clip solver dust to [0, inf) and renormalize to sum 1 (recorded)."""
    clipped = {s: max(0.0, float(w)) for s, w in weights.items() if float(w) > 1e-12}
    total = sum(clipped.values())
    if total <= 0:
        raise ValueError("optimizer returned no positive weights")
    return {s: w / total for s, w in sorted(clipped.items())}


def top20_names(scores: dict[str, float], k: int = exp.TOP_K) -> list[str]:
    return sorted(scores, key=lambda s: (-scores[s], s))[:k]


# ---------------------------------------------------------------------------
# Stage 1: signals in the pinned Qlib venv
# ---------------------------------------------------------------------------
def stage_signals(provider_root: Path, manifest_path: Path, workdir: Path) -> dict:
    t0 = time.time()
    manifest = exp.verify_provider_manifest(provider_root, manifest_path)
    provider = provider_root / "qlib_provider"
    calendar = exp.read_calendar(provider)
    cal_idx = {d: i for i, d in enumerate(calendar)}
    instruments = exp.read_instruments(provider)
    frame = exp.load_feature_frame(provider, instruments)
    feat_cols = [c for c in frame.columns if c != "LABEL0"]
    dates_arr = np.array([cal_idx[str(d)[:10]] for d in frame.index.get_level_values(0)])
    sym_arr = np.array([str(s).upper() for s in frame.index.get_level_values(1)])
    x_all = frame[feat_cols].to_numpy(dtype=float)
    y_all = frame["LABEL0"].to_numpy(dtype=float)
    finite_rows = np.isfinite(x_all).all(axis=1) & np.isfinite(y_all)
    row_of = {(int(dates_arr[i]), sym_arr[i]): i for i in range(len(dates_arr))}

    signals_all = exp.signal_dates(calendar, exp.TEST_YEARS)
    live = [s for s in signals_all if cal_idx[s] + 1 < len(calendar)]

    def year_start_idx(year: int) -> int:
        for i, d in enumerate(calendar):
            if d >= f"{year}-01-01":
                return i
        return len(calendar)

    scores_by_signal: dict[str, dict[str, float]] = {}
    fold_diag: dict = {}
    for year in exp.TEST_YEARS:
        valid_start = year_start_idx(year - 1)
        test_start = year_start_idx(year)
        train_cut = exp.last_usable_sample_idx(valid_start)
        valid_cut = exp.last_usable_sample_idx(test_start)
        train_mask = finite_rows & (dates_arr <= train_cut)
        valid_mask = finite_rows & (dates_arr >= valid_start) & (dates_arr <= valid_cut)
        _lgbm, _ridge, diag = exp.fit_models(
            x_all[train_mask], y_all[train_mask], x_all[valid_mask], y_all[valid_mask]
        )
        fold_diag[str(year)] = diag
        for sig in [s for s in live if int(s[:4]) == year]:
            si = cal_idx[sig]
            rows, syms = [], []
            for sym in instruments:
                r = row_of.get((si, sym))
                if r is not None and finite_rows[r]:
                    rows.append(r)
                    syms.append(sym)
            preds = _lgbm.predict(x_all[np.asarray(rows)]) if rows else []
            scores_by_signal[sig] = {s: float(p) for s, p in zip(syms, preds, strict=True)}
        print(f"signals fold {year} done", flush=True)
    payload = {
        "signals": scores_by_signal,
        "folds": fold_diag,
        "manifest_verified_files": len(manifest["provider_files"]),
        "elapsed_s": time.time() - t0,
        "n_signals": len(scores_by_signal),
    }
    (workdir / "signals.json").write_text(json.dumps(payload))
    return payload


# ---------------------------------------------------------------------------
# Stage 2: optimize + account in the shared venv (CVXPY)
# ---------------------------------------------------------------------------
def build_open_matrices(provider: Path, calendar: list[str], instruments: list[str]):
    cal_idx = {d: i for i, d in enumerate(calendar)}
    opens = {s: exp.read_provider_series(provider, s, "open", calendar) for s in instruments}
    closes = {s: exp.read_provider_series(provider, s, "close", calendar) for s in instruments}

    def ffilled(sym: str, series: dict[str, dict[str, float]]) -> np.ndarray:
        arr = np.full(len(calendar), np.nan)
        for d, v in series[sym].items():
            arr[cal_idx[d]] = v
        last, started = np.nan, False
        for i in range(len(arr)):
            if math.isfinite(arr[i]):
                last, started = arr[i], True
            elif started:
                arr[i] = last
        return arr

    open_mat = {s: ffilled(s, opens) for s in instruments}
    return opens, closes, open_mat


def run_accounting(weights_by_exec, calendar, open_mat, start_idx, end_idx) -> dict:
    """#263 fixed accounting: day i = [open_i, open_{i+1}), execution at open_i
    applies weights+cost before that day's return."""
    cal_idx = {d: i for i, d in enumerate(calendar)}
    exec_weights = {cal_idx[d]: w for d, w in weights_by_exec.items()}
    held: dict[str, float] = {}
    daily: list[tuple[float, float]] = []
    turnover_units = 0.0
    for i in range(start_idx, end_idx):
        day_cost = 0.0
        if i in exec_weights:
            target = exec_weights[i]
            syms = set(target) | set(held)
            day_cost = sum(
                abs(target.get(s, 0.0) - held.get(s, 0.0)) * exp.COST_BPS / 10000.0 for s in syms
            )
            turnover_units += sum(abs(target.get(s, 0.0) - held.get(s, 0.0)) for s in syms)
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
    metrics["annualised_one_way_turnover"] = metrics["one_way_turnover"] / max(
        1.0, (end_idx - start_idx) / 252.0
    )
    return metrics


def stage_optimize(provider_root: Path, manifest_path: Path, workdir: Path) -> dict:
    t0 = time.time()
    sys.path.insert(0, str(ROOT / "src"))
    import cvxpy

    from advisorai.portfolio.optimizer import (
        OptimizerInfeasible,
        OptimizerInput,
        solve_mean_variance,
    )

    manifest = exp.verify_provider_manifest(provider_root, manifest_path)
    provider = provider_root / "qlib_provider"
    calendar = exp.read_calendar(provider)
    cal_idx = {d: i for i, d in enumerate(calendar)}
    instruments = exp.read_instruments(provider)
    payload = json.loads((workdir / "signals.json").read_text())
    scores_by_signal: dict[str, dict[str, float]] = payload["signals"]

    opens, closes, open_mat = build_open_matrices(provider, calendar, instruments)
    all_signals = exp.signal_dates(calendar, exp.TEST_YEARS)
    live = [s for s in all_signals if cal_idx[s] + 1 < len(calendar) and s in scores_by_signal]
    exec_of = {s: calendar[cal_idx[s] + 1] for s in live}
    intervals = [(sig, exec_of[sig], exec_of[nxt]) for sig, nxt in zip(live, live[1:], strict=False)]
    start_idx, end_idx = cal_idx[intervals[0][1]], cal_idx[intervals[-1][2]]

    def realised(sig: str, ex: str, en: str) -> dict[str, float]:
        out = {}
        for s in instruments:
            o1, o2 = opens[s].get(ex), opens[s].get(en)
            if o1 and o2 and o1 > 0:
                out[s] = o2 / o1 - 1.0
        return out

    # --- sanity recomputations (must reproduce #263 before optimizing) ---
    eq_weights: dict[str, dict[str, float]] = {}
    ics: list[float] = []
    for sig, ex, en in intervals:
        scores = {s: v for s, v in scores_by_signal[sig].items()}
        r = realised(sig, ex, en)
        scores = {s: v for s, v in scores.items() if s in r}
        ic = exp.spearman_ic(scores, r)
        if ic is not None:
            ics.append(ic)
        names = top20_names(scores)
        eq_weights[ex] = {s: 1.0 / len(names) for s in names}
    eq_metrics = run_accounting(eq_weights, calendar, open_mat, start_idx, end_idx)
    eq_ic = float(np.mean(ics)) if ics else None
    sanity = {
        "eq_recomputed_net_pct": eq_metrics["comp_net_pct"],
        "eq_263_net_pct": EQ_NET_PCT_263,
        "eq_recomputed_ic": eq_ic,
        "eq_263_ic": LGBM_IC_263,
    }
    if abs(eq_metrics["comp_net_pct"] - EQ_NET_PCT_263) > 1.0 or eq_ic is None or abs(eq_ic - LGBM_IC_263) > 1e-6:
        raise ValueError(f"stage-1 sanity mismatch vs #263, refusing to optimize: {sanity}")

    mom_weights: dict[str, dict[str, float]] = {}
    for sig, ex, en in intervals:
        si = cal_idx[sig]
        r = realised(sig, ex, en)
        scores = {}
        for s in instruments:
            if s not in r:
                continue
            m = exp.trailing_return(closes[s], calendar, si, 252)
            if m is not None:
                scores[s] = m
        names = top20_names(scores)
        mom_weights[ex] = {s: 1.0 / len(names) for s in names}
    mom_metrics = run_accounting(mom_weights, calendar, open_mat, start_idx, end_idx)
    sanity["momentum_recomputed_net_pct"] = mom_metrics["comp_net_pct"]
    sanity["momentum_263_net_pct"] = MOMENTUM_NET_PCT_263
    if abs(mom_metrics["comp_net_pct"] - MOMENTUM_NET_PCT_263) > 1.0:
        raise ValueError(f"momentum sanity mismatch vs #263, refusing to optimize: {sanity}")

    # --- CVXPY weights ---
    opt_weights: dict[str, dict[str, float]] = {}
    reasons: Counter[str] = Counter()
    statuses: Counter[str] = Counter()
    solve_ms: list[float] = []
    prev: dict[str, float] = {}
    for k, (sig, ex, _en) in enumerate(intervals):
        scores_all = scores_by_signal[sig]
        names_top = top20_names({s: v for s, v in scores_all.items()})
        eq_w = {s: 1.0 / len(names_top) for s in names_top}
        if k == 0:
            opt_weights[ex] = eq_w
            prev = eq_w
            reasons["entry_equal_weight"] += 1
            continue
        universe = sorted(set(names_top) | set(prev))
        if any(s not in scores_all for s in universe):
            opt_weights[ex] = eq_w
            prev = eq_w
            reasons["fallback_missing_score"] += 1
            continue
        rets = trailing_return_matrix(closes, calendar, cal_idx[sig], universe)
        if rets is None:
            opt_weights[ex] = eq_w
            prev = eq_w
            reasons["fallback_insufficient_cov_rows"] += 1
            continue
        cov = covariance_from_returns(rets)
        cov_list = [[float(cov[i][j]) for j in range(len(universe))] for i in range(len(universe))]
        try:
            problem = OptimizerInput(
                symbols=tuple(universe),
                expected_returns=tuple(float(scores_all[s]) for s in universe),
                covariance=tuple(tuple(row) for row in cov_list),
                current_weights=tuple(current_weights_for(prev, universe)),
                risk_aversion=RISK_AVERSION,
                max_weight=MAX_WEIGHT,
                max_turnover=MAX_TURNOVER_L1,
                cost_bps=exp.COST_BPS,
                solver="CLARABEL",
                snapshot_id=f"qlib-cvxpy-{sig}",
                as_of=sig,
            )
            cand = solve_mean_variance(problem, enabled=True)
        except OptimizerInfeasible:
            opt_weights[ex] = eq_w
            prev = eq_w
            reasons["fallback_infeasible"] += 1
            continue
        except Exception as exc:  # recorded, eq fallback (preregistered)
            opt_weights[ex] = eq_w
            prev = eq_w
            reasons[f"fallback_{type(exc).__name__}"] += 1
            continue
        statuses[cand.solver_status] += 1
        solve_ms.append(cand.solve_ms)
        w = clip_and_renormalize(dict(zip(cand.symbols, cand.weights, strict=True)))
        opt_weights[ex] = w
        prev = w

    opt_metrics = run_accounting(opt_weights, calendar, open_mat, start_idx, end_idx)
    gate = {
        "leg1_beats_equal_weight": bool(opt_metrics["comp_net_pct"] > eq_metrics["comp_net_pct"]),
        "leg2_beats_momentum": bool(opt_metrics["comp_net_pct"] > mom_metrics["comp_net_pct"]),
        "leg3_ic_gt_0_02": bool(eq_ic is not None and eq_ic > 0.02),
    }
    gate["passes"] = bool(all(gate.values()))
    evidence = {
        "experiment": "qlib-cvxpy-in-loop-2026-12-11",
        "window_label": "VIEWED retrospective 2016-2025 (same span as #263; NO untouched-test claim)",
        "elapsed_s": time.time() - t0,
        "manifest_verified_files": len(manifest["provider_files"]),
        "stage1_folds": payload.get("folds", {}),
        "sanity_vs_263": sanity,
        "optimizer": {
            "risk_aversion": RISK_AVERSION,
            "max_weight": MAX_WEIGHT,
            "max_turnover_l1": MAX_TURNOVER_L1,
            "cost_bps": exp.COST_BPS,
            "solver": "CLARABEL",
            "cvxpy_version": str(cvxpy.__version__),
            "cov_window_days": COV_WINDOW_DAYS,
            "cov_min_rows": COV_MIN_ROWS,
            "fallback_reasons": dict(reasons),
            "solver_statuses": dict(statuses),
            "mean_solve_ms": float(np.mean(solve_ms)) if solve_ms else None,
            "max_solve_ms": float(np.max(solve_ms)) if solve_ms else None,
            "n_solves": len(solve_ms),
        },
        "results": {
            "cvxpy_top20": {**opt_metrics, "mean_ic_signal": eq_ic},
            "equal_weight_top20_lgbm": {**eq_metrics, "mean_ic": eq_ic},
            "momentum252_top20": mom_metrics,
        },
        "gate": gate,
        "n_intervals": len(intervals),
        "span": [intervals[0][1], intervals[-1][2]],
        "versions": {"python": sys.version.split()[0], "cvxpy": str(cvxpy.__version__)},
    }
    (workdir / "evidence.json").write_text(json.dumps(evidence, indent=1, sort_keys=True))
    print(json.dumps({k: evidence[k] for k in ("results", "gate", "optimizer", "sanity_vs_263")}, indent=1, sort_keys=True))
    return evidence


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("stage", choices=["signals", "optimize"])
    ap.add_argument("--provider-root", required=True)
    ap.add_argument("--manifest", required=True)
    ap.add_argument("--workdir", default="/tmp/qlib-cvxpy-work")
    args = ap.parse_args()
    workdir = Path(args.workdir)
    workdir.mkdir(parents=True, exist_ok=True)
    if args.stage == "signals":
        out = stage_signals(Path(args.provider_root), Path(args.manifest), workdir)
        print(f"signals written: {out['n_signals']} signals in {out['elapsed_s']:.1f}s")
    else:
        stage_optimize(Path(args.provider_root), Path(args.manifest), workdir)


if __name__ == "__main__":
    main()
