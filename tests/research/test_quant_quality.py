"""Reproducibility and past-only tests for the quant-quality study.

Deterministic, seeded, CPU-only, tiny series — no private snapshot, no
network. These tests pin accounting semantics and determinism; they make
no market claim.
"""

from __future__ import annotations

import math
import random

import numpy as np
import pytest

from advisorai.research.quant_quality import (
    MODEL_NAMES,
    autocorrelation,
    buy_and_hold_accounting,
    evaluate_series,
    ewma_series,
    month_end_cutoffs,
    predict_all,
    trading_accounting,
)


def _series(n: int = 900, seed: int = 7) -> list[dict[str, object]]:
    rng = random.Random(seed)
    price = 100.0
    bars: list[dict[str, object]] = []
    # Weekdays from 2019-01-01 so windows screen+validation are populated.
    import datetime

    day = datetime.date(2019, 1, 1)
    while len(bars) < n:
        if day.weekday() < 5:
            price *= 1.0 + rng.gauss(0.0002, 0.01)
            bars.append(
                {
                    "date": day.isoformat(),
                    "open": price,
                    "high": price,
                    "low": price,
                    "adj_close": round(price, 6),
                    "volume": 1,
                }
            )
        day += datetime.timedelta(days=1)
    return bars


@pytest.fixture(scope="module")
def bars() -> list[dict[str, object]]:
    return _series(n=650)


def test_trading_accounting_hand_computed() -> None:
    # preds: +,-,0 -> positions +1,-1,0; realized 1%, -2%, 5%
    out = trading_accounting([0.01, -0.01, 0.0], [0.01, -0.02, 0.05], all_in_bps=4.0)
    # gross: 100 + 200 + 0 = 300 bps; changes: |1-0|+|-1-1|+|0+1| = 4 -> 16 bps cost
    assert out == {"gross_bps": 300.0, "net_bps": 284.0, "turnover": 4.0, "trades": 3}
    bh = buy_and_hold_accounting([0.01, -0.02, 0.05], all_in_bps=4.0)
    assert bh["net_bps"] == 400.0 - 4.0 and bh["gross_bps"] == 400.0


def test_ewma_and_autocorr_past_only() -> None:
    returns = np.array([0.01, -0.01, 0.02, 0.0])
    ewma = ewma_series(returns, halflife=63)
    assert ewma[0] == 0.01
    mutated = ewma_series(np.array([0.01, -0.01, 0.02, 9.9]), halflife=63)
    assert list(mutated[:3]) == list(ewma[:3])  # future return never changes past EWMA
    assert autocorrelation(np.zeros(50), 1) == 0.0


def test_predict_all_deterministic_past_only(bars: list[dict[str, object]]) -> None:
    pytest.importorskip("sklearn")
    pytest.importorskip("lightgbm")
    closes = [float(b["adj_close"]) for b in bars]
    dates = [str(b["date"]) for b in bars]
    cutoffs = month_end_cutoffs(dates)[-3:]
    first = predict_all(closes, cutoffs)
    assert set(first) == set(MODEL_NAMES)
    for name in MODEL_NAMES:
        for h in (1, 5, 21):
            assert len(first[name][h]) == len(cutoffs)
            assert all(math.isfinite(v) for v in first[name][h])
    assert first["naive_zero"][21] == [0.0] * len(cutoffs)
    # Mutating prices AFTER the last cutoff must not change its predictions.
    cut = cutoffs[-1]
    mutated = list(closes)
    for i in range(cut + 1, len(mutated)):
        mutated[i] *= 1.5
    second = predict_all(mutated, cutoffs)
    for name in MODEL_NAMES:
        assert second[name][21][-1] == pytest.approx(first[name][21][-1], abs=1e-12)


def test_predict_all_finite_at_early_cutoff(bars: list[dict[str, object]]) -> None:
    # Regression (2026-12-10): at index 251 mom_252 is undefined; every
    # model/horizon prediction must still be finite (naive-zero fallback).
    closes = [float(b["adj_close"]) for b in bars]
    preds = predict_all(closes, [251])
    for name in MODEL_NAMES:
        for h in (1, 5, 21):
            assert math.isfinite(preds[name][h][0]), (name, h)
    assert preds["momentum_drift"][21] == [0.0]


def test_evaluate_series_reproducible(bars: list[dict[str, object]]) -> None:
    pytest.importorskip("sklearn")
    pytest.importorskip("lightgbm")
    a = evaluate_series("SPY", bars, dataset_label="synthetic-fixture")
    b = evaluate_series("SPY", bars, dataset_label="synthetic-fixture")
    assert a == b
    assert a["n_cutoffs"] > 0
    assert "holdout" not in a["forecast"] or a["forecast"]["holdout"]["21"]["naive_zero"]["n"] > 0
    window = next(iter(a["forecast"]))
    assert set(a["forecast"][window]["21"]) == set(MODEL_NAMES)
    assert a["trading"][window]["buy_and_hold"]["turnover"] == 1.0
