"""I7 spike: real Qlib Alpha158 + LightGBM on the frozen private ETF snapshot.

Converts the frozen bars.json (SPY/TLT, yahoo-finance-chart-v8) into a Qlib
file-provider directory, trains qlib's LGBModel on Alpha158 features, and
evaluates out-of-sample predictions with the same recorded cost contract as
the AdvisorAI replay (SPY 4bps / TLT 5bps per unit position change).

Labels: 1-day-ahead return Ref($close,-1)/$close-1 (custom label, unlike
Alpha158's upstream 2-day label) so a prediction at close t maps to the
return earned holding t -> t+1. Train/valid sample dates end 1 trading day
before the next split starts, so every train/valid label is observed before
the following split begins (no label leakage across splits).

Price fields: Qlib `close` and `vwap` are set to adj_close from bars;
open/high/low are used as stored. (Audit correction 2026-12-10: the stored
OHLC in this snapshot are adjustment-consistent with adj_close -- yearly
mean open/adj_close 0.9993-1.0008 and adj_close inside [low, high] on every
bar -- so the earlier "raw OHLC" description was wrong; see
docs/plans/i7-qlib-audit-2026-12-10.md.) The `vwap` := adj_close
substitution makes Alpha158's only vwap feature, VWAP0 = $vwap/$close,
identically 1.0. Spike-grade, not execution-grade data.

Private snapshot data never leaves the machine: the Qlib provider dir and
evidence JSON are written under --workdir (default under /tmp), and only
aggregate metrics are printed/recorded.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import struct
import time
from pathlib import Path

COST_BPS = {"SPY": 4.0, "TLT": 5.0}
SPLITS = {
    "train": ("2015-01-01", "2019-12-30"),
    "valid": ("2020-01-01", "2022-12-29"),
    "test": ("2023-01-01", "2025-12-30"),
}
FIELDS = ("open", "high", "low", "close", "volume", "vwap")


def load_bars(snapshot: Path) -> dict[str, list[dict]]:
    bars = json.loads((snapshot / "bars.json").read_text())
    manifest = json.loads((snapshot / "manifest.json").read_text())
    digest = hashlib.sha256((snapshot / "bars.json").read_bytes()).hexdigest()
    if digest != manifest["bars_sha256"]:
        raise ValueError(f"bars.json sha256 mismatch: {digest} != {manifest['bars_sha256']}")
    for sym, rows in bars.items():
        if len(rows) != manifest["counts"][sym]:
            raise ValueError(f"{sym}: {len(rows)} bars != manifest {manifest['counts'][sym]}")
    return bars


def write_qlib_provider(bars: dict[str, list[dict]], dest: Path) -> list[str]:
    """Write Qlib file-provider layout: calendars/day.txt, instruments/all.txt,
    features/<sym>/<field>.day.bin (float32 LE, first value = start index)."""
    calendars = sorted({row["date"] for rows in bars.values() for row in rows})
    cal_index = {d: i for i, d in enumerate(calendars)}
    (dest / "calendars").mkdir(parents=True, exist_ok=True)
    (dest / "instruments").mkdir(parents=True, exist_ok=True)
    (dest / "calendars" / "day.txt").write_text("\n".join(calendars) + "\n")
    with open(dest / "instruments" / "all.txt", "w") as fh:
        for sym in sorted(bars):
            rows = bars[sym]
            fh.write(f"{sym}\t{rows[0]['date']}\t{rows[-1]['date']}\n")
    for sym, rows in bars.items():
        fdir = dest / "features" / sym.lower()
        fdir.mkdir(parents=True, exist_ok=True)
        start = cal_index[rows[0]["date"]]
        series: dict[str, list[float]] = {f: [] for f in FIELDS}
        for row in rows:
            series["open"].append(float(row["open"]))
            series["high"].append(float(row["high"]))
            series["low"].append(float(row["low"]))
            series["close"].append(float(row["adj_close"]))
            series["vwap"].append(float(row["adj_close"]))
            series["volume"].append(float(row["volume"]))
        for field, values in series.items():
            payload = struct.pack("<f", float(start)) + struct.pack(f"<{len(values)}f", *values)
            (fdir / f"{field}.day.bin").write_bytes(payload)
    return calendars


def spearman2(pred_a: float, pred_b: float, ret_a: float, ret_b: float) -> float:
    """Rank IC for a 2-asset universe: +1/-1 agreement, 0 on any tie."""
    dp, dr = pred_a - pred_b, ret_a - ret_b
    if dp == 0 or dr == 0:
        return 0.0
    return 1.0 if (dp > 0) == (dr > 0) else -1.0


def evaluate_top1(
    preds: dict[str, dict[str, float]], bars: dict[str, list[dict]], dates: list[str]
) -> dict:
    """Long-only top-1 (100% in predicted winner), earn next-day return,
    pay per-asset bps on position change. Returns aggregate bps metrics."""
    closes = {s: {r["date"]: float(r["adj_close"]) for r in rows} for s, rows in bars.items()}
    syms = sorted(bars)
    assert len(syms) == 2
    position = {s: 0.0 for s in syms}
    gross = net = turnover = cost = 0.0
    ics: list[float] = []
    n = 0
    held_days = 0
    for i, date in enumerate(dates):
        if date not in preds[syms[0]] or i + 1 >= len(dates):
            continue
        nxt = dates[i + 1]
        day_pred = {s: preds[s].get(date) for s in syms}
        if any(v is None or (isinstance(v, float) and math.isnan(v)) for v in day_pred.values()):
            continue
        rets = {s: closes[s][nxt] / closes[s][date] - 1.0 for s in syms}
        ics.append(spearman2(day_pred[syms[0]], day_pred[syms[1]], rets[syms[0]], rets[syms[1]]))
        winner = max(syms, key=lambda s: day_pred[s])
        target = {s: (1.0 if s == winner else 0.0) for s in syms}
        day_cost = sum(abs(target[s] - position[s]) * COST_BPS[s] / 10000.0 for s in syms)
        day_gross = sum(target[s] * rets[s] for s in syms)
        gross += day_gross
        net += day_gross - day_cost
        cost += day_cost
        turnover += sum(abs(target[s] - position[s]) for s in syms)
        position = target
        n += 1
        held_days += 1
    # buy-and-hold baselines over the same evaluated span
    span = [d for d in dates if d in preds[syms[0]]]
    bh = {}
    for s in syms:
        bh[s] = (closes[s][span[-1]] / closes[s][span[0]] - 1.0) * 10000.0 if len(span) > 1 else 0.0
    return {
        "obs_days": n,
        "rank_ic_mean": sum(ics) / len(ics) if ics else 0.0,
        "ic_hit_rate": sum(1 for v in ics if v > 0) / len(ics) if ics else 0.0,
        "gross_bps_sum": gross * 10000.0,
        "cost_bps_sum": cost * 10000.0,
        "net_bps_sum": net * 10000.0,
        "turnover_units_sum": turnover,
        "buy_hold_bps": bh,
        "span": [span[0], span[-1]] if span else [],
    }


def compounded_totals(daily_gross: list[float], daily_costs: list[float]) -> dict:
    """Compound daily gross returns and costs (fractions, not bps).

    Cost on day t is a fraction of equity at the trade (close t), before
    that day's holding return, so the daily net factor is
    ``(1 - cost_t) * (1 + gross_t)``. Returns compounded totals in bps.
    """
    if len(daily_gross) != len(daily_costs):
        raise ValueError("daily_gross and daily_costs must have equal length")
    gross_factor = 1.0
    net_factor = 1.0
    for gross_t, cost_t in zip(daily_gross, daily_costs, strict=True):
        gross_factor *= 1.0 + gross_t
        net_factor *= (1.0 - cost_t) * (1.0 + gross_t)
    return {
        "gross_compounded_bps": (gross_factor - 1.0) * 10000.0,
        "net_compounded_bps": (net_factor - 1.0) * 10000.0,
    }


def evaluate_top1_compounded(
    preds: dict[str, dict[str, float]], bars: dict[str, list[dict]], dates: list[str]
) -> dict:
    """Corrected-accounting companion to ``evaluate_top1`` (added 2026-12-10).

    Same top-1 selection, earning intervals and costs as ``evaluate_top1``,
    but reports compounded totals via ``compounded_totals`` and, for each
    buy-and-hold baseline, BOTH the arithmetic sum of daily returns over the
    strategy earning intervals and the compounded endpoint total, so every
    comparison is like-for-like. ``evaluate_top1`` itself is unchanged
    (historical spike accounting).
    """
    closes = {s: {r["date"]: float(r["adj_close"]) for r in rows} for s, rows in bars.items()}
    syms = sorted(bars)
    assert len(syms) == 2
    position = {s: 0.0 for s in syms}
    daily_gross: list[float] = []
    daily_costs: list[float] = []
    turnover = 0.0
    switches = 0
    prev_winner: str | None = None
    bh_arith = {s: 0.0 for s in syms}
    for i, date in enumerate(dates):
        if date not in preds[syms[0]] or i + 1 >= len(dates):
            continue
        nxt = dates[i + 1]
        day_pred = {s: preds[s].get(date) for s in syms}
        if any(v is None or (isinstance(v, float) and math.isnan(v)) for v in day_pred.values()):
            continue
        rets = {s: closes[s][nxt] / closes[s][date] - 1.0 for s in syms}
        for s in syms:
            bh_arith[s] += rets[s]
        winner = max(syms, key=lambda s: day_pred[s])
        target = {s: (1.0 if s == winner else 0.0) for s in syms}
        day_cost = sum(abs(target[s] - position[s]) * COST_BPS[s] / 10000.0 for s in syms)
        daily_gross.append(sum(target[s] * rets[s] for s in syms))
        daily_costs.append(day_cost)
        turnover += sum(abs(target[s] - position[s]) for s in syms)
        if prev_winner is not None and winner != prev_winner:
            switches += 1
        prev_winner = winner
        position = target
    span = [d for d in dates if d in preds[syms[0]]]
    bh_comp = {}
    for s in syms:
        bh_comp[s] = (closes[s][span[-1]] / closes[s][span[0]] - 1.0) * 10000.0 if len(span) > 1 else 0.0
    comp = compounded_totals(daily_gross, daily_costs)
    return {
        "obs_days": len(daily_gross),
        "arith_gross_bps": sum(daily_gross) * 10000.0,
        "arith_cost_bps": sum(daily_costs) * 10000.0,
        "arith_net_bps": (sum(daily_gross) - sum(daily_costs)) * 10000.0,
        "gross_compounded_bps": comp["gross_compounded_bps"],
        "net_compounded_bps": comp["net_compounded_bps"],
        "turnover_units_sum": turnover,
        "switch_days": switches,
        "buy_hold": {
            s: {
                "arithmetic_bps": bh_arith[s] * 10000.0,
                "compounded_bps": bh_comp[s],
            }
            for s in syms
        },
    }


def run_qlib(provider: Path, workdir: Path) -> dict[str, dict[str, float]]:
    import qlib
    from qlib.contrib.data.handler import Alpha158
    from qlib.contrib.model.gbdt import LGBModel
    from qlib.data.dataset import DatasetH
    from qlib.workflow import R

    qlib.init(provider_uri=str(provider), region="us")
    handler = Alpha158(
        instruments=["SPY", "TLT"],
        start_time="2015-01-01",
        end_time="2025-12-30",
        label=(["Ref($close, -1)/$close - 1"], ["LABEL0"]),
    )
    dataset = DatasetH(handler=handler, segments=SPLITS)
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
    with R.start(experiment_name="i7_qlib_spike", uri=f"sqlite:///{workdir}/mlflow.db"):
        model.fit(dataset)
        pred = model.predict(dataset, segment="test")
    out: dict[str, dict[str, float]] = {"SPY": {}, "TLT": {}}
    pdf = pred.reset_index()
    pdf.columns = ["datetime", "instrument", "score"]
    for row in pdf.itertuples():
        sym = str(row.instrument).upper()
        if sym in out:
            out[sym][str(row.datetime)[:10]] = float(row.score)
    # sanity: dataset really materialised both splits' labels
    train_df = dataset.prepare("train", col_set=["label"], data_key="learn")
    assert len(train_df) > 1000, len(train_df)
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--snapshot", required=True)
    ap.add_argument("--workdir", default="/tmp/i7-qlib-work")
    args = ap.parse_args()
    t0 = time.time()
    snapshot, workdir = Path(args.snapshot), Path(args.workdir)
    bars = load_bars(snapshot)
    provider = workdir / "qlib_provider"
    calendars = write_qlib_provider(bars, provider)
    preds = run_qlib(provider, workdir)
    test_dates = [d for d in calendars if SPLITS["test"][0] <= d <= SPLITS["test"][1]]
    metrics = evaluate_top1(preds, bars, test_dates)
    import sys

    import lightgbm
    import mlflow
    import numpy
    import pandas
    import qlib

    evidence = {
        "versions": {
            "python": sys.version.split()[0],
            "qlib": qlib.__version__,
            "mlflow": mlflow.__version__,
            "lightgbm": lightgbm.__version__,
            "pandas": pandas.__version__,
            "numpy": numpy.__version__,
        },
        "snapshot_bars_sha256": hashlib.sha256((snapshot / "bars.json").read_bytes()).hexdigest(),
        "splits": SPLITS,
        "label": "Ref($close,-1)/$close-1",
        "costs_bps": COST_BPS,
        "metrics_test_top1": metrics,
        "elapsed_s": time.time() - t0,
    }
    (workdir / "evidence.json").write_text(json.dumps(evidence, indent=1, sort_keys=True))
    print(json.dumps(evidence, indent=1, sort_keys=True))


if __name__ == "__main__":
    main()
