"""I1.5 lifecycle variants on the real Nautilus SimulatedExchange path.

Extends the I1 replay slice (``test_i1_nautilus.py``) with, on the genuine
upstream ``BacktestEngine``:

(a) kill-switch and stale-marker gate variants — orders refused, zero engine
    submissions, zero fills;
(b) restart persistence — a fresh OMS/AccountLedger hydrated from the same
    SQLite ledger sees both orders filled, and replaying the identical
    planned commands (same deterministic ClientOrderIds) into a fresh engine
    instance submits nothing and creates no new fills;
(c) an ETHUSDT slice on the same harness. Only a labeled FIXTURE input exists
    (no qualified ETHUSDT snapshot is materialized in this environment), so
    this proves harness generality, not qualified ETH data.

The authorized paper-VENUE lifecycle (fake-funds venue route) remains open
and is not claimed by any test here.
"""

from __future__ import annotations

import importlib.util
import os
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import pytest

nautilus_trader = pytest.importorskip(
    "nautilus_trader", reason="I1 requires the pinned nautilus_trader runtime"
)

WORKTREE = Path(__file__).resolve().parents[2]


def _load_demo():
    path = WORKTREE / "scripts" / "run_i1_nautilus_backtest.py"
    spec = importlib.util.spec_from_file_location("i1_demo_lifecycle", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _snapshot_dir(tmp_path: Path) -> Path:
    candidates = [os.environ.get("ADVISORAI_BTC_SNAPSHOT_DIR"), "/tmp/p06-evidence/snapshot"]
    for candidate in candidates:
        if candidate and (Path(candidate) / "bars.json").exists():
            return Path(candidate)
    from advisorai.research.btc_spot import build_snapshot

    base = datetime(2024, 1, 1, tzinfo=UTC)
    rows = []
    for i in range(60):
        open_ms = int((base + timedelta(days=i)).timestamp() * 1000)
        price = Decimal("100") + i
        rows.append(
            [
                str(open_ms),
                str(price),
                str(price + 2),
                str(price - 1),
                str(price + 1),
                "10.0",
                str(open_ms + 86_400_000 - 1),
                "1000.0",
                "10",
                "50.0",
                "500.0",
                "0",
            ]
        )
    root = tmp_path / "fixture-snapshot"
    build_snapshot(rows, root, fetched_at="2024-03-01T00:00:00Z")
    return root


def _assert_zero_submissions(manifest):
    assert manifest["nautilus_version"] == "1.231.0"
    assert manifest["submitted_client_order_ids"] == []
    assert manifest["fills"] == []
    assert sorted(manifest["risk_rejected_order_ids"]) == sorted(manifest["planned_order_ids"])
    assert set(manifest["gate_verdicts"].values()) == {False}
    assert Decimal(manifest["engine_final_cash_usdt"]) == Decimal("100000")
    assert Decimal(manifest["ledger_cash_usdt"]) == Decimal("100000")
    assert set(manifest["oms_states"].values()) == {"rejected"}


def test_kill_switch_refuses_orders_with_zero_engine_submissions(tmp_path):
    demo = _load_demo()
    manifest = demo.run_demo(
        _snapshot_dir(tmp_path), tmp_path / "kill", kill_switch=True, second_run=False
    )
    assert manifest["gate_mode"]["kill_switch"] is True
    _assert_zero_submissions(manifest)


def test_stale_marker_refuses_orders_with_zero_engine_submissions(tmp_path):
    demo = _load_demo()
    manifest = demo.run_demo(
        _snapshot_dir(tmp_path), tmp_path / "stale", stale=True, second_run=False
    )
    assert manifest["gate_mode"]["stale"] is True
    _assert_zero_submissions(manifest)


def test_restart_hydrates_fills_and_replay_submits_nothing(tmp_path):
    demo = _load_demo()
    manifest = demo.run_restart_replay(_snapshot_dir(tmp_path), tmp_path / "restart")

    assert manifest["nautilus_version"] == "1.231.0"
    assert len(manifest["first_leg_fills"]) == 2
    # Hydration from the same ledger file: both orders + fills present again.
    assert manifest["hydrated_order_count"] == 2
    assert manifest["hydrated_fill_count"] == 2
    assert set(manifest["hydrated_filled_order_ids"]) == {
        f["client_order_id"] for f in manifest["first_leg_fills"]
    }
    assert set(manifest["hydrated_oms_states"].values()) == {"reconciled"}
    assert len(manifest["hydrated_applied_fill_ids"]) == 2
    assert Decimal(manifest["hydrated_cash_usdt"]) == Decimal(
        manifest["first_leg_ledger_cash_usdt"]
    )

    # Command replay into a FRESH engine instance: identical planned ids,
    # zero submissions, zero fills, starting cash untouched in the new engine.
    assert sorted(manifest["replay_risk_rejected_order_ids"]) == sorted(
        manifest["replay_planned_order_ids"]
    )
    assert manifest["replay_submitted_client_order_ids"] == []
    assert manifest["replay_fills"] == []
    assert manifest["replay_engine_bars_processed"] == 60
    assert Decimal(manifest["replay_engine_final_cash_usdt"]) == Decimal("100000")

    # Ledger untouched by the replay: no duplicate booking after restart.
    assert manifest["cash_unchanged_by_replay"] is True
    assert Decimal(manifest["cash_after_replay_usdt"]) == Decimal(
        manifest["first_leg_ledger_cash_usdt"]
    )


def test_ethusdt_fixture_slice_runs_on_same_harness(tmp_path):
    """ETHUSDT generality check. FIXTURE input only (no qualified ETH snapshot)."""
    from advisorai.execution.nautilus_backtest import (
        PlannedNativeOrder,
        expected_cash_after_fills,
        expected_position_after_fills,
        run_nautilus_backtest,
    )

    base = datetime(2024, 1, 1, tzinfo=UTC)
    bars = []
    for i in range(60):
        price = Decimal("2000") + i * 10
        bars.append(
            {
                "date": (base + timedelta(days=i)).date().isoformat(),
                "open": price,
                "high": price + 20,
                "low": price - 10,
                "adj_close": price + 5,
                "volume": Decimal("100"),
            }
        )
    buy_id, sell_id = uuid4(), uuid4()
    planned = [
        PlannedNativeOrder(
            advisor_order_id=buy_id, side="buy", quantity=Decimal("0.01"), trigger_bar_index=10
        ),
        PlannedNativeOrder(
            advisor_order_id=sell_id, side="sell", quantity=Decimal("0.01"), trigger_bar_index=40
        ),
    ]
    result = run_nautilus_backtest(
        bars,
        planned_orders=planned,
        risk_gate=lambda oid, price, ts: True,
        starting_cash_usdt=Decimal("100000"),
        symbol="ETHUSDT",
    )
    assert result.symbol == "ETHUSDT"
    assert result.nautilus_version == "1.231.0"
    assert result.bars_processed == 60
    assert [f.client_order_id for f in result.fills] == [str(buy_id), str(sell_id)]
    assert [f.side for f in result.fills] == ["buy", "sell"]
    assert all(f.fee > 0 for f in result.fills)
    assert result.final_cash_usdt == expected_cash_after_fills(Decimal("100000"), result.fills)
    assert result.final_base_asset == expected_position_after_fills(result.fills) == Decimal("0")
