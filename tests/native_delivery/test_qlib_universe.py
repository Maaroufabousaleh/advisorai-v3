"""I7 universe builder: Yahoo parsing separation, provider gap alignment, smoke guard.

No network: parsing/provider tests use synthetic payloads. The live Qlib smoke
test runs only when the built provider exists under artifacts/ and qlib is
installed (the pinned /tmp/i7-clean venv), otherwise it skips cleanly.
"""

from __future__ import annotations

import importlib.util
import json
import math
import os
import struct
from datetime import UTC, datetime
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location(
    "qlib_universe_builder", ROOT / "scripts" / "build_qlib_universe.py"
)
builder = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(builder)


def _ts(date: str) -> int:
    # Noon UTC so the America/New_York calendar date equals the intended date.
    return int(datetime.fromisoformat(date + "T12:00:00").replace(tzinfo=UTC).timestamp())


def _payload() -> dict:
    dates = ["2020-08-27", "2020-08-28", "2020-08-31", "2020-09-01"]
    return {
        "chart": {
            "result": [
                {
                    "timestamp": [_ts(d) for d in dates],
                    "indicators": {
                        "quote": [
                            {
                                "open": [100.0, 101.0, 26.0, None],
                                "high": [102.0, 103.0, 27.0, 28.0],
                                "low": [99.0, 100.0, 25.0, 26.0],
                                "close": [400.0, 404.0, 102.0, None],
                                "volume": [1000, 1100, 4400, 4300],
                            }
                        ],
                        "adjclose": [{"adjclose": [396.0, 400.0, 101.0, 103.0]}],
                    },
                    "events": {
                        "splits": {
                            str(_ts("2020-08-31")): {
                                "numerator": 4,
                                "denominator": 1,
                                "splitRatio": "4:1",
                            }
                        },
                        "dividends": {
                            str(_ts("2020-08-28")): {"amount": 0.82, "date": _ts("2020-08-28")}
                        },
                    },
                }
            ],
            "error": None,
        }
    }


def test_parse_yahoo_separates_raw_and_adjusted():
    rows, meta = builder.parse_yahoo(_payload(), "TEST")
    # 2020-09-01 has null raw close -> dropped and counted, never filled
    assert [r["date"] for r in rows] == ["2020-08-27", "2020-08-28", "2020-08-31"]
    assert meta["dropped_null_close_rows"] == 1
    pre_split = rows[0]
    assert pre_split["close_raw"] == 400.0 and pre_split["close_adj"] == 396.0
    assert pre_split["adj_factor"] == pytest.approx(0.99)
    # NB: synthetic payload intentionally mixes levels; factor math is what is tested.
    assert meta["split_events"][0]["splitRatio"] == "4:1"
    assert meta["dividend_event_count"] == 1


def test_parse_yahoo_error_payload_raises():
    with pytest.raises(ValueError):
        builder.parse_yahoo(
            {"chart": {"result": None, "error": {"description": "No data found"}}}, "ZZZZ"
        )


def test_available_at_is_market_close_new_york():
    rows, _ = builder.parse_yahoo(_payload(), "TEST")
    # 2020-08-28 is EDT (UTC-4): 16:00 close must carry -04:00, not a fixed offset.
    assert rows[1]["available_at"].endswith("-04:00")
    assert rows[1]["available_at"].startswith("2020-08-28T16:00:00")


def test_adjusted_ohlc_scales_raw_by_factor():
    rows, _ = builder.parse_yahoo(_payload(), "TEST")
    adj = builder.adjusted_ohlc(rows[0])
    assert adj["close"] == 396.0
    assert adj["open"] == pytest.approx(100.0 * 0.99)
    assert adj["vwap"] == adj["close"]


def test_provider_gap_fills_nan_and_preserves_calendar_alignment(tmp_path):
    def row(date, close):
        return {
            "date": date,
            "open_raw": close,
            "high_raw": close,
            "low_raw": close,
            "close_raw": close,
            "volume": 10.0,
            "close_adj": close,
            "adj_factor": 1.0,
            "available_at": f"{date}T16:00:00-04:00",
        }

    bars = {
        "AAA": [row("2024-01-02", 10.0), row("2024-01-04", 12.0)],  # missing 2024-01-03
        "BBB": [row("2024-01-02", 20.0), row("2024-01-03", 21.0), row("2024-01-04", 22.0)],
    }
    dest = tmp_path / "provider"
    calendars = builder.write_provider(bars, dest)
    assert calendars == ["2024-01-02", "2024-01-03", "2024-01-04"]
    payload = (dest / "features" / "aaa" / "close.day.bin").read_bytes()
    start = struct.unpack("<f", payload[:4])[0]
    values = struct.unpack("<3f", payload[4:])
    assert int(start) == 0
    assert values[0] == pytest.approx(10.0)
    assert math.isnan(values[1])  # gap day is NaN, not the next bar shifted back
    assert values[2] == pytest.approx(12.0)


def test_universe_list_shape_and_no_duplicate_tickers():
    tickers = [t for t, _, _ in builder.UNIVERSE]
    assert len(tickers) == len(set(tickers))
    assert len(tickers) >= 100
    assert {"SPY", "TLT"} <= set(tickers)  # continuity with the #242 snapshot
    assert sum(1 for _, c, _ in builder.UNIVERSE if c == "delisted") >= 15


def test_committed_manifest_shape_when_present():
    manifest_path = ROOT / "docs" / "evidence" / "qlib-universe-manifest.json"
    if not manifest_path.exists():
        pytest.skip("universe manifest not built yet")
    m = json.loads(manifest_path.read_text())
    assert m["window"] == {
        "start": "2010-01-01",
        "end": "2025-12-31",
        "note": "2023-2025 is a VIEWED retrospective window; no untouched-holdout claim",
    }
    assert m["universe_in_provider_count"] >= 20
    assert m["provider_price_basis"].startswith("adjusted_basis_coherent")
    for sym in m["universe_in_provider"]:
        entry = m["tickers"][sym]
        assert entry["raw_download"]["sha256"]
        assert entry["processed_sha256"]
        assert entry["coverage"]["rows"] > 0
        assert entry["coverage"]["duplicate_dates"] == 0


_HAS_QLIB = (os.environ.get("I7_CLEAN_VENV") == "1") or Path("/tmp/i7-clean/bin/python").exists()


@pytest.mark.skipif(not _HAS_QLIB, reason="pinned qlib venv not present")
def test_live_alpha158_smoke_over_built_universe_when_present():
    provider = ROOT / "artifacts" / "qlib-universe" / "qlib_provider"
    if not (provider / "instruments" / "all.txt").exists():
        pytest.skip("universe provider not built (artifacts/ is gitignored)")
    import subprocess
    import sys

    clean_python = Path("/tmp/i7-clean/bin/python")
    python = str(clean_python) if clean_python.exists() else sys.executable
    result = subprocess.run(
        [python, str(ROOT / "scripts" / "run_qlib_universe_smoke.py"), "--provider", str(provider)],
        capture_output=True,
        text=True,
        timeout=900,
    )
    assert result.returncode == 0, result.stdout[-2000:] + result.stderr[-2000:]
    evidence = json.loads(result.stdout)
    assert evidence["instruments_passing_count"] >= 20
