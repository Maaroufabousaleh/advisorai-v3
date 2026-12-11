"""Scorer horizon: a final-day trade must wait for its fill, then score.

Reviewer repro (synthetic fixture, never real forward bars): a trade on the
last decision date 2027-06-02 fills T+2 at the 2027-06-04 open under 01:30
recording. Scoring fixed at the window end rejects that fill forever. The
scorer must report INCOMPLETE while the fill bar is unobservable and score
once it arrives, marking both sides at the fill horizon (Amendment 10).
"""

from __future__ import annotations

import importlib.util
import json
from datetime import date, timedelta
from pathlib import Path

from advisorai.research.btc_shadow_log import MODEL_ID, bar_close_ms

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "score_btc_forward.py"
WINDOW_START = date(2026, 12, 4)
WINDOW_END = date(2027, 6, 2)
FILL_DATE = date(2027, 6, 4)


def _load():
    spec = importlib.util.spec_from_file_location("score_btc_forward", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _signal(day: date) -> int:
    w = (day - WINDOW_START).days
    return 1 if (w < 58 or 82 <= w < 180) else 0


def _price(day: date) -> float:
    n = (day - date(2026, 10, 1)).days
    w = (day - WINDOW_START).days
    if 60 <= w < 80:
        peak = 100.0 * 1.002**124
        return round(peak * 0.97 ** (w - 60), 2)
    if w >= 80:
        peak = 100.0 * 1.002**124
        low = peak * 0.97**20
        return round(low * 1.01 ** (w - 80), 2)
    return round(100.0 * 1.002**n, 2)


def _bars(first: date, last: date, price_fn=_price) -> list[dict]:
    rows, prev, day = [], 100.0, first
    while day <= last:
        close = price_fn(day)
        rows.append({"date": day.isoformat(), "open": prev,
                     "high": round(max(prev, close) * 1.001, 2),
                     "low": round(min(prev, close) * 0.999, 2),
                     "adj_close": close, "volume": 1000})
        prev, day = close, day + timedelta(days=1)
    return rows


def _fixture(tmp_path: Path, forward_end: date, with_final_fill: bool,
             signal_fn=_signal, price_fn=_price) -> tuple[Path, Path, Path]:
    snap = tmp_path / "snapshot"
    fwd = tmp_path / "forward"
    state = tmp_path / "state"
    snap.mkdir()
    fwd.mkdir()
    state.mkdir()
    (snap / "bars.json").write_text(json.dumps(
        {"BTCUSDT": _bars(date(2026, 10, 1), date(2026, 11, 30), price_fn)}))
    rows = _bars(date(2026, 12, 1), forward_end, price_fn)
    (fwd / "bars.json").write_text(json.dumps({"BTCUSDT": rows}))
    opens = {row["date"]: row["open"] for row in rows}
    (snap / "manifest.json").write_text(json.dumps({"bars_sha256": "fixture-snap"}))
    (fwd / "manifest.json").write_text(json.dumps({"bars_sha256": "fixture-fwd"}))

    decisions, fills = [], []
    day = WINDOW_START
    while day <= WINDOW_END:
        signal = signal_fn(day)
        recorded = bar_close_ms(day.isoformat()) + 90 * 60 * 1000
        decisions.append({"date": day.isoformat(), "signal": signal,
                          "position": signal, "bars_hash": "fixture",
                          "received_through": forward_end.isoformat(),
                          "recorded_at_ms": recorded, "model_id": MODEL_ID,
                          "costs_bps": "20", "abstained": False,
                          "reason": "", "missed": False})
        day += timedelta(days=1)
    # Trades follow the signal flips; fills print T+2.
    position = 0
    for entry in decisions:
        target = int(entry["signal"])
        if target == position:
            continue
        position = target
        trade = entry["date"]
        if trade == "2027-06-02" and not with_final_fill:
            continue
        fill_day = (date.fromisoformat(trade) + timedelta(days=2)).isoformat()
        fills.append({"date": trade, "fill_date": fill_day,
                      "fill_price": str(opens[fill_day]),
                      "observable_after": fill_day,
                      "recorded_at_ms": bar_close_ms(fill_day) + 3_600_000})
    (state / "decisions.jsonl").write_text(
        "\n".join(json.dumps(d, sort_keys=True) for d in decisions) + "\n")
    (state / "fills.jsonl").write_text(
        "\n".join(json.dumps(f, sort_keys=True) for f in fills) + "\n")
    return state, snap, fwd


def _run(module, monkeypatch, tmp_path, state, snap, fwd) -> tuple[int, dict]:
    out = tmp_path / "report.json"
    monkeypatch.setattr("sys.argv", ["score_btc_forward.py",
                                     "--state-dir", str(state),
                                     "--snapshot-dir", str(snap),
                                     "--forward-dir", str(fwd),
                                     "--out", str(out)])
    rc = module.main()
    return rc, json.loads(out.read_text())


def test_final_day_trade_pending_until_fill_bar(tmp_path, monkeypatch):
    module = _load()
    state, snap, fwd = _fixture(tmp_path, WINDOW_END, with_final_fill=False)
    rc, report = _run(module, monkeypatch, tmp_path, state, snap, fwd)
    assert rc == 2
    assert report["verdict"] == "INCOMPLETE"
    assert report["pending_fills"] == {"2027-06-02": None}
    assert "wait for the first bar after 2027-06-02" in report["reason"]


def test_final_day_trade_scores_once_fill_observable(tmp_path, monkeypatch):
    module = _load()
    state, snap, fwd = _fixture(tmp_path, date(2027, 6, 6), with_final_fill=True)
    rc, report = _run(module, monkeypatch, tmp_path, state, snap, fwd)
    assert rc == 0
    assert report["window_complete"] is True
    assert report["mark_date"] == "2027-06-04"
    assert report["turnover"] == 4
    assert report["strategy_bps"] > report["benchmark_bps"] > 0
    assert report["verdict"] == "ACCEPT"


def test_horizon_drop_included_in_drawdown(tmp_path, monkeypatch):
    module = _load()
    state, snap, fwd = _fixture(
        tmp_path, date(2027, 6, 6), with_final_fill=True,
        signal_fn=lambda day: 1 if day == WINDOW_END else 0,
        price_fn=lambda day: 50.0 if day >= date(2027, 6, 4) else 100.0,
    )
    rc, report = _run(module, monkeypatch, tmp_path, state, snap, fwd)
    assert rc == 0
    assert report["mark_date"] == "2027-06-04"
    assert report["turnover"] == 1
    # Entered at the 06-04 open (100), marked at the 06-04 close (50):
    # the horizon drop must appear in drawdown, not report 0.0.
    assert report["max_drawdown_bps"] < -4000.0
    assert report["verdict"] == "REJECT"
