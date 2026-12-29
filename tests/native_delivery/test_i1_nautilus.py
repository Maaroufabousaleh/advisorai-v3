"""I1 native delivery: real NautilusTrader 1.231 backtest joined to OMS/ledger.

These tests drive the actual upstream ``BacktestEngine`` (no test double for
the engine) via ``scripts/run_i1_nautilus_backtest.py``. Input is the
qualified BTCUSDT snapshot (``bars_sha256`` pinned below) when present at
``$ADVISORAI_BTC_SNAPSHOT_DIR`` or ``/tmp/p06-evidence/snapshot``; otherwise a
deterministic 60-bar snapshot built through the same qualification tooling
(``build_snapshot``) and labeled FIXTURE in the manifest. Either way the
engine, fills, fees and account balances are genuine upstream output.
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
QUALIFIED_SHA256 = "1ee07b5b24a5640da47e8be89964daf63a9bee86e18e8488fbf7136a10e53dce"


def _load_demo():
    path = WORKTREE / "scripts" / "run_i1_nautilus_backtest.py"
    spec = importlib.util.spec_from_file_location("i1_demo", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _snapshot_dir(tmp_path: Path) -> Path:
    candidates = [os.environ.get("ADVISORAI_BTC_SNAPSHOT_DIR"), "/tmp/p06-evidence/snapshot"]
    for candidate in candidates:
        if candidate and (Path(candidate) / "bars.json").exists():
            return Path(candidate)
    # Fixture fallback: deterministic rising 60-bar snapshot via the same
    # builder the qualified snapshot was materialized with.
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


def test_real_nautilus_backtest_reconciles_engine_oms_and_ledger(tmp_path):
    demo = _load_demo()
    manifest = demo.run_demo(_snapshot_dir(tmp_path), tmp_path / "evidence")

    assert manifest["nautilus_version"] == nautilus_trader.__version__ == "1.231.0"
    assert manifest["engine_class"] == "nautilus_trader.backtest.engine.BacktestEngine"
    assert manifest["bars_processed"] == 60
    assert manifest["window"]["bars"] == 60

    fills = manifest["fills"]
    assert len(fills) == 2
    assert [f["side"] for f in fills] == ["buy", "sell"]
    # Explicit identity map: every fill's client_order_id is a planned
    # AdvisorAI order id, and both planned orders were submitted exactly once.
    assert [f["client_order_id"] for f in fills] == manifest["submitted_client_order_ids"]
    assert sorted(manifest["submitted_client_order_ids"]) == sorted(manifest["planned_order_ids"])
    assert {f["venue_fill_id"] for f in fills} == {f"nautilus:{f['trade_id']}" for f in fills}
    assert all(Decimal(f["fee"]) > 0 for f in fills)

    # Engine cash == independent AdvisorAI expectation == ledger cash (exact).
    assert Decimal(manifest["engine_final_cash_usdt"]) == Decimal(manifest["expected_cash_usdt"])
    assert Decimal(manifest["ledger_cash_usdt"]) == Decimal(manifest["expected_cash_usdt"])
    assert Decimal(manifest["engine_final_btc"]) == Decimal(manifest["expected_position_btc"])
    assert Decimal(manifest["ledger_position_btc"]) == Decimal(manifest["expected_position_btc"])
    assert Decimal(manifest["ledger_fees_usdt"]) == sum(Decimal(f["fee"]) for f in fills)

    # Identical second run: deterministic fills and cash.
    assert manifest["determinism_second_run_fills_equal"] is True
    assert manifest["determinism_second_run_cash_equal"] is True

    # Re-presenting a fill does not double-book; OMS orders fully reconciled.
    assert manifest["duplicate_fill_cash_unchanged"] is True
    assert set(manifest["oms_states"].values()) == {"reconciled"}

    if manifest["snapshot_is_qualified_pin"]:
        assert manifest["snapshot_hash"] == QUALIFIED_SHA256
        assert manifest["snapshot_label"] == "QUALIFIED"
    else:
        assert manifest["snapshot_label"] == "FIXTURE-or-other"


def _eth_fixture_snapshot_dir(tmp_path: Path) -> Path:
    from advisorai.research.btc_spot import build_snapshot

    base = datetime(2024, 1, 1, tzinfo=UTC)
    rows = []
    for i in range(60):
        open_ms = int((base + timedelta(days=i)).timestamp() * 1000)
        price = Decimal("2000") + i * 10
        rows.append(
            [
                str(open_ms),
                str(price),
                str(price + 20),
                str(price - 10),
                str(price + 5),
                "100.0",
                str(open_ms + 86_400_000 - 1),
                "10000.0",
                "10",
                "500.0",
                "200000.0",
                "0",
            ]
        )
    root = tmp_path / "fixture-eth-snapshot"
    build_snapshot(rows, root, fetched_at="2024-03-01T00:00:00Z", symbol="ETHUSDT")
    return root


def test_ethusdt_slice_reconciles_engine_oms_and_ledger(tmp_path):
    """ETHUSDT leg of I1.1 on the same harness. Fixture input here; the
    qualified ETHUSDT snapshot (pinned hash) is exercised in evidence."""
    demo = _load_demo()
    manifest = demo.run_demo(
        _eth_fixture_snapshot_dir(tmp_path), tmp_path / "evidence-eth", symbol="ETHUSDT"
    )
    assert manifest["symbol"] == "ETHUSDT"
    assert manifest["base_asset"] == "ETH"
    assert manifest["snapshot_label"] == "FIXTURE-or-other"
    assert manifest["nautilus_version"] == "1.231.0"
    assert manifest["bars_processed"] == 60
    fills = manifest["fills"]
    assert len(fills) == 2
    assert [f["side"] for f in fills] == ["buy", "sell"]
    assert [f["client_order_id"] for f in fills] == manifest["submitted_client_order_ids"]
    assert all(Decimal(f["fee"]) > 0 for f in fills)
    assert Decimal(manifest["engine_final_cash_usdt"]) == Decimal(manifest["expected_cash_usdt"])
    assert Decimal(manifest["ledger_cash_usdt"]) == Decimal(manifest["expected_cash_usdt"])
    assert Decimal(manifest["engine_final_base_asset"]) == Decimal(
        manifest["expected_position_base_asset"]
    )
    assert Decimal(manifest["ledger_position_base_asset"]) == Decimal(
        manifest["expected_position_base_asset"]
    )
    assert Decimal(manifest["ledger_fees_usdt"]) == sum(Decimal(f["fee"]) for f in fills)
    assert manifest["determinism_second_run_fills_equal"] is True
    assert manifest["determinism_second_run_cash_equal"] is True
    assert manifest["duplicate_fill_cash_unchanged"] is True
    assert set(manifest["oms_states"].values()) == {"reconciled"}


def test_risk_rejected_orders_produce_zero_engine_submissions(tmp_path):
    demo = _load_demo()
    manifest = demo.run_demo(
        _snapshot_dir(tmp_path), tmp_path / "evidence-neg", max_order_notional=Decimal("1")
    )
    assert manifest["submitted_client_order_ids"] == []
    assert manifest["fills"] == []
    assert sorted(manifest["risk_rejected_order_ids"]) == sorted(manifest["planned_order_ids"])
    assert set(manifest["gate_verdicts"].values()) == {False}
    assert Decimal(manifest["engine_final_cash_usdt"]) == Decimal("100000")
    assert Decimal(manifest["ledger_cash_usdt"]) == Decimal("100000")
    assert set(manifest["oms_states"].values()) == {"rejected"}


def test_native_fill_translation_rejects_unmapped_order_identity():
    from advisorai.execution.nautilus_backtest import NativeFill

    fill = NativeFill(
        trade_id="T-test-1",
        client_order_id=str(uuid4()),
        venue_order_id="BINANCE-1-001",
        side="buy",
        quantity=Decimal("0.01"),
        price=Decimal("100"),
        fee=Decimal("0.001"),
        fee_currency="USDT",
        ts_event_ns=1_700_000_000_000_000_000,
    )
    assert fill.venue_fill_id == "nautilus:T-test-1"
    with pytest.raises(ValueError, match="does not map"):
        fill.to_contract_fill(order_id=uuid4())
