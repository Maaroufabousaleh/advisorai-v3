"""I7 Qlib audit rerun (2026-12-10): corrected accounting on the #242 experiment.

NEW dated experiment, not a modification of the historical spike: re-runs
the pinned Qlib Alpha158 + LightGBM configuration from
``run_i7_qlib_benchmark.py`` on the same frozen private snapshot, captures
the predictions and model diagnostics the original run did not persist,
and recomputes the suspect accounting paths (arithmetic vs compounded,
execution timing, turnover/costs, concentration counterfactuals) on those
same predictions. The 2023-2025 window is VIEWED data (retrospective
audit); no untouched-test claim is made.

Only aggregate metrics are written (under --workdir, default /tmp) and
printed; private bars and per-day predictions never enter the repo.

Requires the pinned clean venv (pyqlib==0.9.7, mlflow==3.18.1,
lightgbm==4.7.0, pandas==3.0.5, numpy==2.5.1) -- see the I7 roadmap
evidence. Run with that venv's python.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import math
import statistics
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

_spec = importlib.util.spec_from_file_location(
    "i7_qlib_benchmark", Path(__file__).resolve().parent / "run_i7_qlib_benchmark.py"
)
bench = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(bench)

SYMS = ["SPY", "TLT"]


def summarize_series(holdings: list[dict], rets_by_day: list[dict]) -> dict:
    """Arithmetic + compounded accounting for arbitrary daily target weights.

    Costs follow the script contract: per-asset bps on |weight change|,
    charged at the start of the holding day (multiplicative in the
    compounded total). One-way turnover is half the script's
    turnover-units definition (sum over assets of |weight change|).
    """
    position = {s: 0.0 for s in SYMS}
    gross = net = cost = turnover = 0.0
    gross_factor = net_factor = 1.0
    equity: list[float] = []
    daily_net: list[float] = []
    switches = 0
    prev: dict | None = None
    for target, rets in zip(holdings, rets_by_day, strict=True):
        day_cost = sum(abs(target[s] - position[s]) * bench.COST_BPS[s] / 10000.0 for s in SYMS)
        day_gross = sum(target[s] * rets[s] for s in SYMS)
        if prev is not None and target != prev:
            switches += 1
        gross += day_gross
        net += day_gross - day_cost
        cost += day_cost
        turnover += sum(abs(target[s] - position[s]) for s in SYMS)
        gross_factor *= 1.0 + day_gross
        net_factor *= (1.0 - day_cost) * (1.0 + day_gross)
        daily_net.append(day_gross - day_cost)
        equity.append(net_factor)
        position = dict(target)
        prev = dict(target)
    peak, maxdd = 1.0, 0.0
    for value in equity:
        peak = max(peak, value)
        maxdd = min(maxdd, value / peak - 1.0)
    vol = statistics.pstdev(daily_net) * math.sqrt(252) * 10000.0 if len(daily_net) > 1 else 0.0
    return {
        "n_days": len(holdings),
        "arith_gross_bps": gross * 10000.0,
        "arith_cost_bps": cost * 10000.0,
        "arith_net_bps": net * 10000.0,
        "comp_gross_bps": (gross_factor - 1.0) * 10000.0,
        "comp_net_bps": (net_factor - 1.0) * 10000.0,
        "turnover_units_sum": turnover,
        "one_way_turnover": turnover / 2.0,
        "weight_change_days": switches,
        "ann_vol_bps": vol,
        "max_drawdown_pct": maxdd * 100.0,
    }


def run_qlib_capturing(provider: Path, workdir: Path) -> tuple[dict, dict]:
    """Same handler/label/model config as bench.run_qlib, plus diagnostics.

    Returns (preds by symbol/date, diagnostics) where diagnostics capture
    best_iteration, per-iteration train/valid L2 head/tail, segment label
    date ranges, and per-segment constant feature columns.
    """
    import qlib
    from qlib.contrib.data.handler import Alpha158
    from qlib.contrib.model.gbdt import LGBModel
    from qlib.data.dataset import DatasetH
    from qlib.workflow import R

    qlib.init(provider_uri=str(provider), region="us")
    handler = Alpha158(
        instruments=SYMS,
        start_time="2015-01-01",
        end_time="2025-12-30",
        label=(["Ref($close, -1)/$close - 1"], ["LABEL0"]),
    )
    dataset = DatasetH(handler=handler, segments=bench.SPLITS)
    model = LGBModel(
        **{
            "loss": "mse",
            "learning_rate": 0.05,
            "num_leaves": 31,
            "num_threads": 1,
            "verbose": -1,
            "seed": 20261210,
            "bagging_seed": 20261210,
            "feature_fraction_seed": 20261210,
        }
    )
    evals: dict = {}
    with R.start(experiment_name="i7_qlib_audit", uri=f"sqlite:///{workdir}/mlflow.db"):
        model.fit(dataset, evals_result=evals)
        pred = model.predict(dataset, segment="test")
    out: dict[str, dict[str, float]] = {"SPY": {}, "TLT": {}}
    pdf = pred.reset_index()
    pdf.columns = ["datetime", "instrument", "score"]
    for row in pdf.itertuples():
        sym = str(row.instrument).upper()
        if sym in out:
            out[sym][str(row.datetime)[:10]] = float(row.score)

    def head_tail(values: list[float]) -> dict:
        return {"first": [float(v) for v in values[:3]], "last": [float(v) for v in values[-2:]]}

    diag: dict = {
        "best_iteration": model.model.best_iteration,
        "num_trees_trained": len(evals.get("train", {}).get("l2", [])),
        "num_boost_round_default": model.num_boost_round,
        "early_stopping_rounds_default": model.early_stopping_rounds,
        "l2_head_tail": {
            name: head_tail(vals) for name, series in evals.items() for vals in series.values()
        },
        "segments": {},
    }
    for seg in ("train", "valid", "test"):
        feats = dataset.prepare(seg, col_set="feature", data_key="learn" if seg != "test" else "infer")
        labels = dataset.prepare(seg, col_set=["label"], data_key="learn")
        days = labels.index.get_level_values(0)
        diag["segments"][seg] = {
            "feature_rows": int(len(feats)),
            "feature_cols": int(feats.shape[1]),
            "constant_feature_cols": [c for c in feats.columns if feats[c].nunique(dropna=True) <= 1],
            "label_rows": int(len(labels)),
            "label_first_date": str(days.min())[:10],
            "label_last_date": str(days.max())[:10],
            "label_distinct_values_rounded6": sorted(
                {round(float(v), 6) for v in labels.iloc[:, 0]}
            ),
        }
    return out, diag


def ohlc_consistency(bars: dict[str, list[dict]]) -> dict:
    """Snapshot-internal adjustment-consistency aggregates (no price levels)."""
    out: dict = {}
    for sym, rows in bars.items():
        by_year: dict[str, list[float]] = defaultdict(list)
        for row in rows:
            by_year[row["date"][:4]].append(float(row["open"]) / float(row["adj_close"]))
        out[sym] = {
            "open_over_adjclose_yearly_mean_min": min(statistics.fmean(v) for v in by_year.values()),
            "open_over_adjclose_yearly_mean_max": max(statistics.fmean(v) for v in by_year.values()),
            "adj_close_above_high_bars": sum(1 for r in rows if float(r["adj_close"]) > float(r["high"])),
            "adj_close_below_low_bars": sum(1 for r in rows if float(r["adj_close"]) < float(r["low"])),
            "open_outside_hl_bars": sum(
                1 for r in rows if not (float(r["low"]) <= float(r["open"]) <= float(r["high"]))
            ),
            "n_bars": len(rows),
        }
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--snapshot", required=True)
    ap.add_argument("--workdir", default="/tmp/i7-qlib-audit-work")
    args = ap.parse_args()
    t0 = time.time()
    snapshot, workdir = Path(args.snapshot), Path(args.workdir)
    workdir.mkdir(parents=True, exist_ok=True)
    bars = bench.load_bars(snapshot)
    provider = workdir / "qlib_provider"
    calendars = bench.write_qlib_provider(bars, provider)
    preds, diag = run_qlib_capturing(provider, workdir)

    closes = {s: {r["date"]: float(r["adj_close"]) for r in rows} for s, rows in bars.items()}
    opens = {s: {r["date"]: float(r["open"]) for r in rows} for s, rows in bars.items()}
    test_dates = [d for d in calendars if bench.SPLITS["test"][0] <= d <= bench.SPLITS["test"][1]]
    original = bench.evaluate_top1(preds, bars, test_dates)
    corrected = bench.evaluate_top1_compounded(preds, bars, test_dates)

    pred_dates = sorted(preds["SPY"])
    obs = [(pred_dates[i], pred_dates[i + 1]) for i in range(len(pred_dates) - 1)]
    rets = [{s: closes[s][nxt] / closes[s][d] - 1.0 for s in SYMS} for d, nxt in obs]
    winners = [max(SYMS, key=lambda s: preds[s][d]) for d, _ in obs]
    top1 = [{s: (1.0 if s == w else 0.0) for s in SYMS} for w in winners]

    transitions = Counter()
    prev_w: str | None = None
    for w in winners:
        transitions[(prev_w or "ENTRY", w)] += 1
        prev_w = w
    runs: list[tuple[str, int]] = []
    cur, length = winners[0], 1
    for w in winners[1:]:
        if w == cur:
            length += 1
        else:
            runs.append((cur, length))
            cur, length = w, 1
    runs.append((cur, length))

    ic_pos = ic_neg = ic_tie = 0
    for (d, _nxt), r in zip(obs, rets, strict=True):
        dp = preds["SPY"][d] - preds["TLT"][d]
        dr = r["SPY"] - r["TLT"]
        if dp == 0 or dr == 0:
            ic_tie += 1
        elif (dp > 0) == (dr > 0):
            ic_pos += 1
        else:
            ic_neg += 1

    lag1 = [{"SPY": 0.0, "TLT": 0.0}] + top1[:-1]
    static5050 = [{"SPY": 0.5, "TLT": 0.5}] * len(obs)
    cash_holdings = []
    for d, _ in obs:
        if preds["SPY"][d] < 0 and preds["TLT"][d] < 0:
            cash_holdings.append({"SPY": 0.0, "TLT": 0.0})
        else:
            cash_holdings.append(
                {s: (1.0 if s == max(SYMS, key=lambda x: preds[x][d]) else 0.0) for s in SYMS}
            )
    open_holdings, open_rets = [], []
    for i in range(len(pred_dates) - 2):
        w = max(SYMS, key=lambda s: preds[s][pred_dates[i]])
        open_holdings.append({s: (1.0 if s == w else 0.0) for s in SYMS})
        open_rets.append({s: opens[s][pred_dates[i + 2]] / opens[s][pred_dates[i + 1]] - 1.0 for s in SYMS})

    bh_net_roundtrip = {}
    for s in SYMS:
        ratio = closes[s][obs[-1][1]] / closes[s][obs[0][0]]
        c = bench.COST_BPS[s] / 10000.0
        bh_net_roundtrip[s] = ((1.0 - c) * ratio * (1.0 - c) - 1.0) * 10000.0
    last_winner = winners[-1]
    exit_adj_net = (1.0 + corrected["net_compounded_bps"] / 10000.0) * (
        1.0 - bench.COST_BPS[last_winner] / 10000.0
    ) - 1.0

    evidence = {
        "experiment": "i7-qlib-audit-corrected-accounting-2026-12-10",
        "window_label": "VIEWED retrospective 2023-2025 (no untouched-test claim)",
        "elapsed_s": time.time() - t0,
        "snapshot_bars_sha256": hashlib.sha256((snapshot / "bars.json").read_bytes()).hexdigest(),
        "versions": {
            "python": sys.version.split()[0],
        },
        "original_accounting_as_recorded": original,
        "corrected_same_predictions": corrected,
        "ic_decomposition": {
            "positive_days": ic_pos,
            "negative_days": ic_neg,
            "tie_days": ic_tie,
            "tie_pred_days": sum(1 for d, _ in obs if preds["SPY"][d] == preds["TLT"][d]),
        },
        "winner_counts": dict(Counter(winners)),
        "transitions": {f"{a}->{b}": n for (a, b), n in sorted(transitions.items())},
        "run_lengths": {
            "n_runs": len(runs),
            "mean_spy_run_days": statistics.fmean([ln for s, ln in runs if s == "SPY"]),
            "mean_tlt_run_days": statistics.fmean([ln for s, ln in runs if s == "TLT"]),
        },
        "both_predictions_negative_obs_days": sum(
            1 for d, _ in obs if preds["SPY"][d] < 0 and preds["TLT"][d] < 0
        ),
        "pred_value_counts": {
            s: {"n_distinct": len({round(v, 12) for v in preds[s].values()})} for s in SYMS
        },
        "timing_variants": {
            "original_close_t_trade": summarize_series(top1, rets),
            "lag1_close_trade": summarize_series(lag1, rets),
            "next_open_trade_open_to_open": summarize_series(open_holdings, open_rets),
        },
        "concentration_counterfactuals_same_timing": {
            "static_50_50_daily": summarize_series(static5050, rets),
            "cash_when_both_predictions_negative": summarize_series(cash_holdings, rets),
        },
        "buy_hold_entry_exit_cost_net_bps": bh_net_roundtrip,
        "strategy_net_compounded_with_final_exit_bps": exit_adj_net * 10000.0,
        "last_winner": last_winner,
        "ohlc_consistency": ohlc_consistency(bars),
        "model_diagnostics": diag,
    }
    import lightgbm
    import mlflow
    import numpy
    import pandas
    import qlib

    evidence["versions"].update(
        {
            "qlib": qlib.__version__,
            "mlflow": mlflow.__version__,
            "lightgbm": lightgbm.__version__,
            "pandas": pandas.__version__,
            "numpy": numpy.__version__,
        }
    )
    (workdir / "audit-evidence.json").write_text(json.dumps(evidence, indent=1, sort_keys=True))
    print(json.dumps(evidence, indent=1, sort_keys=True))


if __name__ == "__main__":
    main()
