"""Simple-baselines experiment: deterministic unit tests.

No provider needed: signal scores, gate, and segment accounting are
pure functions checked on synthetic fixtures with hand-computed values.
"""

from __future__ import annotations

import importlib.util
import math
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location(
    "simple_baselines", ROOT / "scripts" / "run_simple_baselines.py"
)
sb = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(sb)


def _calendar(n=300):
    return [f"2020-{(i // 28) + 1:02d}-{(i % 28) + 1:02d}" for i in range(n)]


def _series(calendar, values):
    return {d: float(v) for d, v in zip(calendar, values, strict=True)}


def test_mom12_1_skips_recent_month():
    cal = _calendar()
    # price 100 for 252d, then 120 (recent), flat thereafter
    vals = [100.0] * 252 + [120.0] * 48
    s = _series(cal, vals)
    idx = 299
    # close[idx-21] is in the 120 region for idx-21 >= 252 -> 120/100-1
    assert sb.mom12_1_score(s, cal, idx) == pytest.approx(0.20)
    # before enough history -> None
    assert sb.mom12_1_score(s, cal, 100) is None


def test_rev21_and_mom63_signs():
    cal = _calendar()
    vals = [100.0] * 237 + [110.0] * 63  # +10% step 63d ago, flat since
    s = _series(cal, vals)
    idx = 299
    assert sb.mom63_score(s, cal, idx) == pytest.approx(0.10)
    assert sb.rev21_score(s, cal, idx) == pytest.approx(0.0)  # flat last 21d
    # a recent drop makes reversal score positive, momentum still uses old base
    vals2 = [100.0] * 285 + [90.0] * 15
    s2 = _series(cal, vals2)
    assert sb.rev21_score(s2, cal, idx) == pytest.approx(0.10)
    assert sb.mom63_score(s2, cal, idx) == pytest.approx(-0.10)


def test_lowvol60_prefers_flat_series():
    cal = _calendar()
    flat = _series(cal, [100.0] * 300)
    # constant closes -> zero vol -> None (vol not > 0), never held on a tie
    assert sb.lowvol60_score(flat, cal, 299) is None
    noisy_vals = [100.0 + (5.0 if i % 2 else -5.0) for i in range(300)]
    noisy = _series(cal, noisy_vals)
    v = sb.lowvol60_score(noisy, cal, 299)
    assert v is not None and v < 0
    # insufficient history -> None
    assert sb.lowvol60_score(noisy, cal, 50) is None


def test_gate_verdict_preregistered_rule():
    assert sb.gate_verdict(0.02, 4, 7) is True  # IC at threshold, majority of 7
    assert sb.gate_verdict(0.0199, 7, 7) is False
    assert sb.gate_verdict(0.05, 3, 7) is False  # minority of folds
    assert sb.gate_verdict(None, 7, 7) is False


def test_run_segment_entry_cost_and_compounding():
    cal = ["2024-01-02", "2024-01-03", "2024-01-04", "2024-01-05"]
    cal_idx = {d: i for i, d in enumerate(cal)}
    open_mat = {
        "AAA": sb.ffilled_open_series(
            {"2024-01-02": 100.0, "2024-01-03": 110.0, "2024-01-04": 121.0}, cal, cal_idx
        ),
        "BBB": sb.ffilled_open_series(
            {"2024-01-02": 50.0, "2024-01-03": 50.0, "2024-01-04": 50.0}, cal, cal_idx
        ),
    }
    # AAA +10% then +10%; BBB flat. Day0: enter 50/50 (turnover units 1.0,
    # cost 1.0 * 5bps). Gross day0 = .5*.10 + .5*0 = .05; day1 = .05.
    weights = {"2024-01-02": {"AAA": 0.5, "BBB": 0.5}}
    m = sb.run_segment(weights, 0, 2, open_mat, cal_idx)
    expected_net = (1 - 0.0005) * 1.05 * 1.05 - 1.0
    assert (
        m["comp_net_pct"] == math.isclose(m["comp_net_pct"], expected_net * 100, rel_tol=1e-9)
        or abs(m["comp_net_pct"] - expected_net * 100) < 1e-9
    )
    assert m["turnover_units_sum"] == 1.0
    assert m["one_way_turnover"] == 0.5
    assert abs(m["cost_bps_sum"] - 5.0) < 1e-9


def test_ffill_never_before_first_bar():
    cal = ["2024-01-02", "2024-01-03", "2024-01-04"]
    cal_idx = {d: i for i, d in enumerate(cal)}
    arr = sb.ffilled_open_series({"2024-01-03": 10.0}, cal, cal_idx)
    assert math.isnan(arr[0])
    assert arr[1] == 10.0 and arr[2] == 10.0


def test_buy_and_hold_weights_equal():
    w = sb.buy_and_hold_weights(["A", "B"], "2024-01-02")
    assert w == {"2024-01-02": {"A": 0.5, "B": 0.5}}
    assert sb.buy_and_hold_weights([], "2024-01-02") == {}


def test_signal_dates_iso_new_year_week_chronological():
    # ISO week 2019-W01 spans 2018-12-31..2019-01-04: one signal, on the
    # week's last trading day, in chronological position (D3).
    cal = [
        "2018-12-24",
        "2018-12-25",
        "2018-12-26",
        "2018-12-27",
        "2018-12-28",
        "2018-12-31",
        "2019-01-02",
        "2019-01-03",
        "2019-01-04",
        "2019-01-07",
        "2019-01-08",
        "2019-01-09",
        "2019-01-10",
        "2019-01-11",
        "2019-12-30",
        "2019-12-31",
        "2020-01-02",
        "2020-01-03",
    ]
    out = sb.signal_dates_iso(cal, [2018, 2019])
    assert out == ["2018-12-28", "2019-01-04", "2019-01-11"]
    assert out == sorted(out)
