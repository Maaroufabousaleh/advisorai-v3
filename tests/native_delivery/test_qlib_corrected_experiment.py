"""Corrected Qlib experiment: deterministic unit tests for accounting helpers.

No qlib/lightgbm needed: provider reading, calendar/purge rules, weighting,
momentum/vol lookbacks, Spearman IC and compounded-metrics summarisation are
pure functions over synthetic fixtures.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import math
import struct
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location(
    "qlib_corrected_experiment", ROOT / "scripts" / "run_qlib_corrected_experiment.py"
)
exp = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(exp)


def test_verify_provider_manifest_ok_and_mismatch_fails_closed(tmp_path):
    provider_file = tmp_path / "qlib_provider" / "calendars" / "day.txt"
    provider_file.parent.mkdir(parents=True)
    provider_file.write_text("2024-01-02\n")
    digest = hashlib.sha256(provider_file.read_bytes()).hexdigest()
    manifest = tmp_path / "manifest.json"
    manifest.write_text(
        json.dumps(
            {
                "provider_files": {
                    "qlib_provider/calendars/day.txt": {"sha256": digest, "bytes": len(provider_file.read_bytes())}
                }
            }
        )
    )
    exp.verify_provider_manifest(tmp_path, manifest)
    manifest.write_text(
        json.dumps({"provider_files": {"qlib_provider/calendars/day.txt": {"sha256": "0" * 64}}})
    )
    with pytest.raises(ValueError, match="sha256 mismatch"):
        exp.verify_provider_manifest(tmp_path, manifest)
    manifest.write_text(
        json.dumps({"provider_files": {"qlib_provider/calendars/missing.txt": {"sha256": digest}}})
    )
    with pytest.raises(ValueError, match="missing"):
        exp.verify_provider_manifest(tmp_path, manifest)


def test_read_provider_series_start_index_and_nan_gap(tmp_path):
    calendar = ["2024-01-02", "2024-01-03", "2024-01-04", "2024-01-05"]
    fdir = tmp_path / "features" / "spy"
    fdir.mkdir(parents=True)
    payload = struct.pack("<f", 1.0) + struct.pack("<3f", 10.0, float("nan"), 12.0)
    (fdir / "open.day.bin").write_bytes(payload)
    series = exp.read_provider_series(tmp_path, "SPY", "open", calendar)
    assert series == {"2024-01-03": 10.0, "2024-01-05": 12.0}


def test_signal_dates_last_trading_day_per_week():
    calendar = [
        "2024-01-01", "2024-01-02", "2024-01-03", "2024-01-04", "2024-01-05",  # Mon-Fri wk1
        "2024-01-08", "2024-01-09", "2024-01-10",  # Mon-Wed wk2 (short week)
        "2024-01-15", "2024-01-16", "2024-01-17", "2024-01-18", "2024-01-19",
        "2025-01-06",
    ]
    assert exp.signal_dates(calendar, [2024]) == ["2024-01-05", "2024-01-10", "2024-01-19"]
    assert exp.signal_dates(calendar, [2025]) == ["2025-01-06"]


def test_purge_last_usable_sample():
    # Next segment starts at idx 100; label of sample t realised at t+6 must
    # be < 100, so t <= 93.
    assert exp.last_usable_sample_idx(100) == 93
    assert exp.last_usable_sample_idx(100, purge=6) == 93


def test_topk_weights_equal_vol_and_tiebreak():
    scores = {"BBB": 0.3, "AAA": 0.3, "CCC": 0.1, "DDD": 0.2}
    eq = exp.topk_weights(scores, k=2)
    assert eq == {"AAA": 0.5, "BBB": 0.5}  # tie at 0.3 broken by symbol
    vols = {"AAA": 0.01, "BBB": 0.03, "CCC": 0.02, "DDD": 0.02}
    vw = exp.topk_weights(scores, k=2, vols=vols)
    assert vw["AAA"] == pytest.approx(0.75)
    assert vw["BBB"] == pytest.approx(0.25)
    # names without a positive vol are excluded from the vol-weighted book
    vw2 = exp.topk_weights(scores, k=3, vols={"AAA": 0.02, "BBB": 0.0, "DDD": 0.02})
    assert set(vw2) == {"AAA", "DDD"}
    assert sum(vw2.values()) == pytest.approx(1.0)


def test_trailing_return_and_vol():
    calendar = [f"2024-01-{d:02d}" for d in range(1, 10)]
    series = {d: 100.0 * (1.01**i) for i, d in enumerate(calendar)}
    assert exp.trailing_return(series, calendar, 8, 4) == pytest.approx(1.01**4 - 1.0)
    assert exp.trailing_return(series, calendar, 3, 4) is None
    assert exp.trailing_vol(series, calendar, 8, window=9, min_obs=5) == pytest.approx(0.0, abs=1e-12)
    broken = dict(series)
    del broken[calendar[8]]
    assert exp.trailing_return(broken, calendar, 8, 4) is None


def test_spearman_ic_known_values():
    realised = {"A": 0.01, "B": 0.02, "C": 0.03, "D": 0.04}
    assert exp.spearman_ic({"A": 1.0, "B": 2.0, "C": 3.0, "D": 4.0}, realised) == pytest.approx(1.0)
    assert exp.spearman_ic({"A": 4.0, "B": 3.0, "C": 2.0, "D": 1.0}, realised) == pytest.approx(-1.0)
    tied = exp.spearman_ic({"A": 1.0, "B": 1.0, "C": 3.0, "D": 4.0}, realised)
    assert tied is not None and 0.0 < tied < 1.0
    assert exp.spearman_ic({"A": 1.0}, realised) is None
    assert exp.spearman_ic({"A": 1.0, "B": 1.0, "C": 1.0, "D": 1.0}, realised) is None


def test_summarize_daily_compounded_and_drawdown():
    daily = [(0.10, 0.01), (-0.05, 0.0), (0.0, 0.001)]
    m = exp.summarize_daily(daily)
    # gross: 1.10*0.95*1.0 - 1 = +4.5%; net: *0.99*0.999
    assert m["comp_gross_pct"] == pytest.approx(4.5)
    assert m["comp_net_pct"] == pytest.approx(((0.99 * 1.10) * 0.95 * 0.999 - 1.0) * 100.0)
    assert m["cost_bps_sum"] == pytest.approx(110.0)
    # equity path: 1.089, 1.03455, 1.03351545 -> maxDD from peak 1.089
    assert m["max_drawdown_pct"] == pytest.approx((0.95 * 0.999 - 1.0) * 100.0)
    assert math.isfinite(m["sharpe"]) and math.isfinite(m["sortino"])
    flat = exp.summarize_daily([(0.0, 0.0)] * 5)
    assert flat["sharpe"] == 0.0 and flat["max_drawdown_pct"] == 0.0
