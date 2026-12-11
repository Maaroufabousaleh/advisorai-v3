"""mom12-1 regime diagnostics: deterministic unit tests."""

from __future__ import annotations

import importlib.util
import math
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def _load(name, rel):
    spec = importlib.util.spec_from_file_location(name, ROOT / rel)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


rd = _load("mom12_regime_diagnostics", "scripts/run_mom12_regime_diagnostics.py")
sb = _load("simple_baselines_rd", "scripts/run_simple_baselines.py")


def test_trend_label_sign_and_zero():
    assert rd.trend_label(0.01) == "up"
    assert rd.trend_label(-0.01) == "down"
    assert rd.trend_label(0.0) == "down"  # preregistered: zero counts as down
    assert rd.trend_label(None) is None
    assert rd.trend_label(math.nan) is None


def test_vol_tercile_label_boundaries():
    th = (0.10, 0.20)
    assert rd.vol_tercile_label(0.05, th) == "low"
    assert rd.vol_tercile_label(0.10, th) == "low"
    assert rd.vol_tercile_label(0.15, th) == "mid"
    assert rd.vol_tercile_label(0.20, th) == "mid"
    assert rd.vol_tercile_label(0.25, th) == "high"
    assert rd.vol_tercile_label(None, th) is None


def test_tercile_thresholds_from_values():
    lo, hi = rd.tercile_thresholds([float(i) for i in range(1, 31)])
    assert lo < hi
    assert rd.vol_tercile_label(lo, (lo, hi)) == "low"
    with pytest.raises(ValueError):
        rd.tercile_thresholds([1.0, 2.0])


def test_spy_regime_past_only_and_missing():
    cal = [f"2020-{(i // 28) + 1:02d}-{(i % 28) + 1:02d}" for i in range(200)]
    rising = {d: 100.0 * (1.01 ** i) for i, d in enumerate(cal)}
    reg = rd.spy_regime(rising, cal, 150, (0.001, 0.002))
    assert reg is not None
    assert reg[0] == "up" and reg[2] > 0
    assert rd.spy_regime(rising, cal, 10, (0.001, 0.002)) is None  # insufficient history


def test_summarize_ics_mean_median_small_n():
    s = rd.summarize_ics([0.1, -0.1, 0.2])
    assert s["n"] == 3 and s["small_n"] is True
    assert s["mean_ic"] == pytest.approx(0.2 / 3)
    assert s["median_ic"] == pytest.approx(0.1)
    empty = rd.summarize_ics([])
    assert empty["mean_ic"] is None and empty["small_n"] is True


def test_cost_drag_share():
    d = rd.cost_drag(100.0, 90.0)
    assert d["drag_pp"] == pytest.approx(10.0)
    assert d["drag_share_of_gross"] == pytest.approx(0.10)
    assert rd.cost_drag(-5.0, -6.0)["drag_share_of_gross"] is None


def test_run_segment_cost_param_default_equals_5bps():
    cal = ["2024-01-02", "2024-01-03", "2024-01-04", "2024-01-05"]
    cal_idx = {d: i for i, d in enumerate(cal)}
    open_mat = {"A": [10.0, 11.0, 11.0, 12.0, 12.0]}
    w = {"2024-01-02": {"A": 1.0}, "2024-01-04": {"A": 0.5}}
    default = sb.run_segment(w, 0, 3, open_mat, cal_idx)
    explicit5 = sb.run_segment(w, 0, 3, open_mat, cal_idx, cost_bps=5.0)
    zero = sb.run_segment(w, 0, 3, open_mat, cal_idx, cost_bps=0.0)
    thirty = sb.run_segment(w, 0, 3, open_mat, cal_idx, cost_bps=30.0)
    assert default == explicit5
    assert zero["cost_bps_sum"] == 0.0
    assert zero["comp_net_pct"] == pytest.approx(zero["comp_gross_pct"])
    assert thirty["comp_net_pct"] < explicit5["comp_net_pct"] < zero["comp_net_pct"]
    assert default["one_way_turnover"] == pytest.approx(thirty["one_way_turnover"])
