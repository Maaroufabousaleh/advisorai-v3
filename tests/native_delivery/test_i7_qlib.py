"""I7 Qlib spike: provider conversion, evaluator math, skip-guarded live run.

Converter/evaluator tests need no third-party packages beyond the stdlib.
The live Qlib test runs only when qlib+lightgbm are installed (same
optional-dependency pattern as tests/research/test_lightgbm_runner.py);
in CI without the research extras it skips cleanly. The real-snapshot
test additionally requires ADVISORAI_I7_SNAPSHOT pointing at the frozen
private snapshot, which is never committed.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import math
import os
import struct
from datetime import date, timedelta
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location(
    "i7_qlib_benchmark", ROOT / "scripts" / "run_i7_qlib_benchmark.py"
)
bench = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(bench)

HAS_QLIB = (
    importlib.util.find_spec("qlib") is not None
    and importlib.util.find_spec("lightgbm") is not None
)
needs_qlib = pytest.mark.skipif(not HAS_QLIB, reason="qlib/lightgbm research extras not installed")


def _bars(sym: str, start: float, drift: float, ndays: int, first: date) -> list[dict]:
    rows, price = [], start
    for i in range(ndays):
        price *= 1.0 + drift + 0.01 * math.sin(i / 7.0)
        rows.append(
            {
                "date": (first + timedelta(days=i)).isoformat(),
                "open": price * 0.999,
                "high": price * 1.002,
                "low": price * 0.998,
                "adj_close": price,
                "volume": 1_000_000 + i,
            }
        )
    return rows


def test_provider_layout_and_binary_roundtrip(tmp_path):
    bars = {
        "SPY": _bars("SPY", 100.0, 0.001, 5, date(2023, 1, 2)),
        "TLT": _bars("TLT", 90.0, -0.0005, 5, date(2023, 1, 3)),  # offset start
    }
    dest = tmp_path / "provider"
    calendar = bench.write_qlib_provider(bars, dest)
    assert calendar[0] == "2023-01-02" and len(calendar) == 6
    instruments = (dest / "instruments" / "all.txt").read_text().strip().splitlines()
    assert instruments[0].startswith("SPY\t2023-01-02\t2023-01-06")
    raw = (dest / "features" / "tlt" / "close.day.bin").read_bytes()
    start_index, values = struct.unpack("<f", raw[:4])[0], struct.unpack("<5f", raw[4:])
    assert start_index == 1.0  # TLT starts one calendar day after SPY
    assert values[0] == pytest.approx(bars["TLT"][0]["adj_close"], rel=1e-6)


def test_evaluate_top1_known_math_and_switch_cost():
    dates = [f"2023-01-0{i}" for i in range(1, 5)]
    bars = {
        "SPY": [
            {"date": d, "adj_close": v}
            for d, v in zip(dates, [100.0, 101.0, 101.0, 103.0], strict=True)
        ],
        "TLT": [
            {"date": d, "adj_close": v}
            for d, v in zip(dates, [50.0, 50.0, 51.0, 51.0], strict=True)
        ],
    }
    # Day1-2: SPY wins; day3: TLT wins (switch SPY->TLT costs 4+5=9bps)
    preds = {
        "SPY": {dates[0]: 2.0, dates[1]: 2.0, dates[2]: 1.0},
        "TLT": {dates[0]: 1.0, dates[1]: 1.0, dates[2]: 2.0},
    }
    m = bench.evaluate_top1(preds, bars, dates)
    assert m["obs_days"] == 3
    assert m["rank_ic_mean"] == pytest.approx(-1 / 3)  # +1, -1, -1
    # gross: +1% (SPY d1), 0% (SPY d2), 0% (TLT d3); costs: 4 + 0 + 9 = 13bps
    assert m["cost_bps_sum"] == pytest.approx(13.0)
    assert m["gross_bps_sum"] == pytest.approx(100.0)
    assert m["net_bps_sum"] == pytest.approx(m["gross_bps_sum"] - 13.0)


def test_compounded_totals_known_math():
    # gross: 1.10 * 0.95 - 1 = +450bps; net: (1-0.01)*1.10 * 0.95 - 1 = +345.5bps
    out = bench.compounded_totals([0.10, -0.05], [0.01, 0.0])
    assert out["gross_compounded_bps"] == pytest.approx(450.0)
    assert out["net_compounded_bps"] == pytest.approx(345.5)
    with pytest.raises(ValueError, match="equal length"):
        bench.compounded_totals([0.01], [])


def test_evaluate_top1_compounded_like_for_like():
    dates = [f"2023-01-0{i}" for i in range(1, 5)]
    bars = {
        "SPY": [
            {"date": d, "adj_close": v}
            for d, v in zip(dates, [100.0, 110.0, 110.0, 121.0], strict=True)
        ],
        "TLT": [
            {"date": d, "adj_close": v}
            for d, v in zip(dates, [50.0, 50.0, 50.0, 50.0], strict=True)
        ],
    }
    # SPY wins all three earning days; preds also cover the final date so the
    # endpoint buy-hold span aligns with the earning intervals.
    preds = {
        "SPY": {d: 2.0 for d in dates},
        "TLT": {d: 1.0 for d in dates},
    }
    m = bench.evaluate_top1_compounded(preds, bars, dates)
    assert m["obs_days"] == 3
    assert m["switch_days"] == 0
    # arithmetic: +1000 + 0 + 1000 = 2000bps gross, entry cost 4bps
    assert m["arith_gross_bps"] == pytest.approx(2000.0)
    assert m["arith_cost_bps"] == pytest.approx(4.0)
    assert m["arith_net_bps"] == pytest.approx(1996.0)
    # compounded: (1.1 * 1.0 * 1.1 - 1) gross; entry cost applied day 1
    assert m["gross_compounded_bps"] == pytest.approx(2100.0)
    assert m["net_compounded_bps"] == pytest.approx((0.9996 * 1.21 - 1.0) * 10000.0)
    # buy-hold reported both ways over the same intervals (TLT flat: 0/0)
    assert m["buy_hold"]["SPY"]["arithmetic_bps"] == pytest.approx(2000.0)
    assert m["buy_hold"]["SPY"]["compounded_bps"] == pytest.approx(2100.0)
    assert m["buy_hold"]["TLT"]["arithmetic_bps"] == pytest.approx(0.0)
    assert m["buy_hold"]["TLT"]["compounded_bps"] == pytest.approx(0.0)
    # arithmetic fields agree with the historical evaluator on the same inputs
    legacy = bench.evaluate_top1(preds, bars, dates)
    assert m["arith_gross_bps"] == pytest.approx(legacy["gross_bps_sum"])
    assert m["arith_net_bps"] == pytest.approx(legacy["net_bps_sum"])


def test_snapshot_hash_mismatch_fails_closed(tmp_path):
    (tmp_path / "bars.json").write_text("{}")
    (tmp_path / "manifest.json").write_text(json.dumps({"bars_sha256": "0" * 64, "counts": {}}))
    with pytest.raises(ValueError, match="sha256 mismatch"):
        bench.load_bars(tmp_path)


def test_frozen_snapshot_hash_when_pointed_at_private_data():
    snap = os.environ.get("ADVISORAI_I7_SNAPSHOT")
    if not snap or not (Path(snap) / "bars.json").exists():
        pytest.skip("ADVISORAI_I7_SNAPSHOT not set to the frozen private snapshot")
    bars = bench.load_bars(Path(snap))  # raises unless sha256/counts match manifest
    assert set(bars) == {"SPY", "TLT"}
    assert hashlib.sha256((Path(snap) / "bars.json").read_bytes()).hexdigest() == (
        "86183246194fb71274114b5ef98fe713963ffd98825ceb0592ac06a3af1231e3"
    )


@needs_qlib
def test_live_qlib_alpha158_lightgbm_on_synthetic(tmp_path):
    first = date(2015, 1, 1)
    bars = {
        "SPY": _bars("SPY", 100.0, 0.0004, 4020, first),
        "TLT": _bars("TLT", 90.0, -0.0001, 4020, first),
    }
    provider = tmp_path / "provider"
    bench.write_qlib_provider(bars, provider)
    preds = bench.run_qlib(provider, tmp_path / "work")
    assert preds["SPY"] and preds["TLT"]
    assert all("2023-01-01" <= d <= "2025-12-30" for d in preds["SPY"])
    test_dates = [r["date"] for r in bars["SPY"] if "2023-01-01" <= r["date"] <= "2025-12-30"]
    metrics = bench.evaluate_top1(preds, bars, test_dates)
    assert metrics["obs_days"] > 100
    assert math.isfinite(metrics["net_bps_sum"])
