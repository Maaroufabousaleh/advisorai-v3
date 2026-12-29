"""I1 native demonstration: real NautilusTrader backtest joined to OMS/ledger.

Loads the qualified BTCUSDT snapshot (hash pinned in
``docs/plans/btc-input-qualification-evidence.md``) or ETHUSDT snapshot
(hash pinned below; see ``docs/evidence/i1-ethusdt-2026-12-29.md``), runs
the pinned upstream
``BacktestEngine`` twice over a frozen 60-bar window with deterministic
planned orders gated by ``RiskKernel.check_order``, records the native fills
into ``OrderManager`` + ``AccountLedger`` exactly once (provider trade_id is
the idempotency key), and prints a JSON manifest. No credentials, no venue
writes: the Nautilus simulated exchange is the only execution venue.

Usage:
    PYTHONPATH=src .venv/bin/python scripts/run_i1_nautilus_backtest.py \
        --snapshot-dir /path/to/qualified-snapshot
"""

from __future__ import annotations

import argparse
import json
import resource
import sys
import time
import uuid
from decimal import Decimal
from pathlib import Path
from uuid import UUID

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from advisorai.contracts import (
    AssetClass,
    ExecutionPlan,
    InstrumentIdentity,
    Order,
    OrderState,
    RiskDecision,
    RiskLimit,
    RiskOutcome,
    RiskPolicy,
)
from advisorai.execution.account import AccountLedger, AccountState
from advisorai.execution.nautilus_backtest import (
    PlannedNativeOrder,
    expected_cash_after_fills,
    expected_position_after_fills,
    run_nautilus_backtest,
)
from advisorai.execution.oms import OrderManager
from advisorai.execution.paper import PaperVenueAdapter
from advisorai.execution.risk import KillSwitch, RiskKernel, RiskMarketState
from advisorai.ledger.sqlite import SqliteLedgers
from advisorai.research.replay import load_snapshot_bars

QUALIFIED_BARS_SHA256 = "1ee07b5b24a5640da47e8be89964daf63a9bee86e18e8488fbf7136a10e53dce"
QUALIFIED_ETH_BARS_SHA256 = "e05980989827b01b4c9a000216f4e543116b3f5146113d39ce75e2a73bc3ab67"
QUALIFIED_SHA256_BY_SYMBOL = {
    "BTCUSDT": QUALIFIED_BARS_SHA256,
    "ETHUSDT": QUALIFIED_ETH_BARS_SHA256,
}
STARTING_CASH = Decimal("100000")
QUANTITY = Decimal("0.01")
BUY_BAR = 10
SELL_BAR = 40
WINDOW_BARS = 60
_NS = uuid.UUID("a11ce000-1111-5111-8111-000000000001")


def _order_id(tag: str) -> UUID:
    return uuid.uuid5(_NS, tag)


def make_planned(
    window, *, symbol: str = "BTCUSDT"
) -> tuple[list[PlannedNativeOrder], dict[UUID, Order], InstrumentIdentity]:
    if not symbol.endswith("USDT") or len(symbol) <= 4:
        raise ValueError(f"symbol must be a USDT pair like BTCUSDT/ETHUSDT, got {symbol!r}")
    base_asset = symbol[:-4]
    instrument = InstrumentIdentity(
        canonical_id=f"crypto:{base_asset}-USDT:approved-venue:spot",
        asset_class=AssetClass.CRYPTO,
        venue="approved-venue",
        venue_symbol=symbol,
        base_asset=base_asset,
        quote_asset="USDT",
    )
    planned: list[PlannedNativeOrder] = []
    orders: dict[UUID, Order] = {}
    for side, trigger in (("buy", BUY_BAR), ("sell", SELL_BAR)):
        oid = _order_id(f"i1-demo-{symbol.lower()}-{side}")
        planned.append(
            PlannedNativeOrder(
                advisor_order_id=oid, side=side, quantity=QUANTITY, trigger_bar_index=trigger
            )
        )
        prior_close = Decimal(str(window[trigger - 1]["adj_close"])).quantize(Decimal("0.01"))
        plan = ExecutionPlan(
            created_at=window[trigger - 1]["_close_dt"],
            risk_decision_id=uuid.uuid5(_NS, "risk-decision"),
            target_portfolio_id=uuid.uuid5(_NS, "target"),
            policy_version="risk-v1",
            instructions=("market",),
            expires_at=window[trigger - 1]["_close_dt"]
            + __import__("datetime").timedelta(minutes=5),
        )
        orders[oid] = Order(
            parent_intent_id=uuid.uuid5(_NS, "intent"),
            execution_plan_id=plan.artifact_id,
            instrument=instrument,
            side=side,
            quantity=QUANTITY,
            order_type="market",
            price=prior_close,
            time_in_force="GTC",
            idempotency_key=f"i1-demo-{symbol.lower()}-{side}",
        )
        # Order identity is the pre-mapped UUID: patch artifact_id via model copy
        # is impossible (generated), so rebuild with explicit artifact id field.
        orders[oid] = orders[oid].model_copy(update={"artifact_id": oid})
    return planned, orders, instrument


def run_demo(
    snapshot_dir: Path,
    work_dir: Path,
    *,
    max_order_notional: Decimal = Decimal("100000"),
    kill_switch: bool = False,
    stale: bool = False,
    second_run: bool = True,
    symbol: str = "BTCUSDT",
):
    bars_by_symbol, snapshot_hash = load_snapshot_bars(snapshot_dir)
    if symbol not in bars_by_symbol:
        raise ValueError(
            f"snapshot has no {symbol} rows (available: {sorted(bars_by_symbol)})"
        )
    base_asset = symbol[:-4]
    bars = list(bars_by_symbol[symbol])
    window = bars[-WINDOW_BARS:]
    # materialize close datetimes for order/risk timestamps
    from datetime import UTC, datetime, timedelta

    window = [
        {
            **b,
            "_close_dt": datetime.fromisoformat(str(b["date"])).replace(tzinfo=UTC)
            + timedelta(days=1),
        }
        for b in window
    ]
    planned, orders, instrument = make_planned(window, symbol=symbol)

    work_dir.mkdir(parents=True, exist_ok=True)
    ledgers = SqliteLedgers(work_dir / "ledgers.sqlite")
    oms = OrderManager(ledgers, PaperVenueAdapter())
    gate_verdicts: dict[UUID, bool] = {}
    policy = RiskPolicy(
        policy_version="risk-v1",
        effective_at=window[0]["_close_dt"] - timedelta(days=1),
        hard_limits=(RiskLimit(name="max_order_notional", limit=max_order_notional, unit="USD"),),
        approved_by="i1-native-demonstration",
    )

    switch = KillSwitch()
    if kill_switch:
        switch.trip("i15-lifecycle-test")

    def risk_gate(order_id: UUID, prior_close: Decimal, prior_close_ts) -> bool:
        order = orders[order_id]
        account = AccountState(cash=STARTING_CASH, as_of=prior_close_ts)
        market = RiskMarketState(
            marks={instrument.canonical_id: prior_close},
            stale_instruments=(frozenset({instrument.canonical_id}) if stale else frozenset()),
        )
        check = RiskKernel(switch).check_order(
            order=order, account=account, market=market, policy=policy
        )
        gate_verdicts[order_id] = check.approved
        if check.approved:
            oms.create(order)
            oms.approve_risk(
                order.artifact_id,
                RiskDecision(
                    target_portfolio_id=uuid.uuid5(_NS, "target"),
                    risk_policy_id=policy.artifact_id,
                    outcome=RiskOutcome.APPROVED,
                    authoritative_state_hash=check.authoritative_state_hash or "",
                ),
                order_check=check,
            )
        return check.approved

    started = time.perf_counter()
    result = run_nautilus_backtest(
        window,
        planned_orders=planned,
        risk_gate=risk_gate,
        starting_cash_usdt=STARTING_CASH,
        symbol=symbol,
    )
    elapsed = time.perf_counter() - started
    if second_run:
        result2 = run_nautilus_backtest(
            window,
            planned_orders=planned,
            risk_gate=lambda oid, p, t: gate_verdicts[oid],
            starting_cash_usdt=STARTING_CASH,
            symbol=symbol,
        )
    else:
        result2 = result

    account_ledger = AccountLedger(
        ledgers, AccountState(cash=STARTING_CASH, as_of=window[0]["_close_dt"])
    )
    for oid in result.risk_rejected_order_ids:
        oms.create(orders[oid])
        oms.transition(oid, OrderState.REJECTED)
    contract_fills = {}
    for fill in result.fills:
        oid = UUID(fill.client_order_id)
        oms.transition(oid, OrderState.ROUTED)
        oms.transition(oid, OrderState.ACKNOWLEDGED)
        contract_fill = fill.to_contract_fill(order_id=oid)
        contract_fills[fill.venue_fill_id] = contract_fill
        oms.record_fill(contract_fill, fill.side)
        account_ledger.apply_fill(contract_fill, fill.side, instrument.canonical_id)
    # duplicate presentation must not double-book
    cash_before_dup = account_ledger.account.cash
    if result.fills:
        # Re-present the identical translated Fill (same artifact_id): this is
        # the retry-after-crash path the OMS/account idempotency keys defend.
        dup = contract_fills[result.fills[0].venue_fill_id]
        account_ledger.apply_fill(dup, result.fills[0].side, instrument.canonical_id)
        oms.record_fill(dup, result.fills[0].side)
    duplicate_unchanged = account_ledger.account.cash == cash_before_dup

    for oid in orders:
        if oms.orders[oid].state is OrderState.FILLED:
            oms.reconcile(oid)

    snapshot = account_ledger.account.snapshot()
    qualified_pin = QUALIFIED_SHA256_BY_SYMBOL.get(symbol)
    manifest = {
        "symbol": symbol,
        "base_asset": base_asset,
        "snapshot_hash": snapshot_hash,
        "snapshot_is_qualified_pin": qualified_pin is not None and snapshot_hash == qualified_pin,
        "snapshot_label": "QUALIFIED"
        if qualified_pin is not None and snapshot_hash == qualified_pin
        else "FIXTURE-or-other",
        "window": {
            "bars": len(window),
            "first_date": str(window[0]["date"]),
            "last_date": str(window[-1]["date"]),
        },
        "nautilus_version": result.nautilus_version,
        "engine_class": result.engine_class,
        "bars_processed": result.bars_processed,
        "planned_order_ids": [str(p) for p in result.planned_order_ids],
        "submitted_client_order_ids": list(result.submitted_client_order_ids),
        "risk_rejected_order_ids": [str(p) for p in result.risk_rejected_order_ids],
        "gate_verdicts": {str(k): v for k, v in gate_verdicts.items()},
        "gate_mode": {
            "kill_switch": kill_switch,
            "stale": stale,
            "max_order_notional": str(max_order_notional),
        },
        "fills": [
            {
                "trade_id": f.trade_id,
                "client_order_id": f.client_order_id,
                "venue_order_id": f.venue_order_id,
                "venue_fill_id": f.venue_fill_id,
                "side": f.side,
                "quantity": str(f.quantity),
                "price": str(f.price),
                "fee": str(f.fee),
                "fee_currency": f.fee_currency,
                "ts_event_ns": f.ts_event_ns,
            }
            for f in result.fills
        ],
        "determinism_second_run_fills_equal": result2.fills == result.fills,
        "determinism_second_run_cash_equal": result2.final_cash_usdt == result.final_cash_usdt,
        "engine_final_cash_usdt": str(result.final_cash_usdt),
        "engine_final_btc": str(result.final_btc),
        "engine_final_base_asset": str(result.final_base_asset),
        "expected_cash_usdt": str(expected_cash_after_fills(STARTING_CASH, result.fills)),
        "expected_position_btc": str(expected_position_after_fills(result.fills)),
        "expected_position_base_asset": str(expected_position_after_fills(result.fills)),
        "ledger_cash_usdt": str(account_ledger.account.cash),
        "ledger_position_btc": str(
            account_ledger.account.positions.get(instrument.canonical_id, Decimal(0))
        ),
        "ledger_position_base_asset": str(
            account_ledger.account.positions.get(instrument.canonical_id, Decimal(0))
        ),
        "ledger_fees_usdt": str(sum(f.fee for f in result.fills)),
        "ledger_state_hash": snapshot.state_hash,
        "duplicate_fill_cash_unchanged": duplicate_unchanged,
        "oms_states": {str(k): v.state.value for k, v in oms.orders.items()},
        "elapsed_seconds_first_run": round(elapsed, 3),
        "peak_rss_kb": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
        "account_summary": dict(result.account_summary),
        "run_id": result.run_id,
    }
    return manifest


def run_restart_replay(
    snapshot_dir: Path, work_dir: Path, *, symbol: str = "BTCUSDT"
) -> dict:
    """Restart leg: hydrate OMS/ledger from disk, replay commands, submit nothing.

    The Nautilus `BacktestEngine` is ephemeral; the canonical persistence is
    AdvisorAI's SQLite ledger (roadmap rule 4). After a simulated restart the
    hydrated OMS already holds both orders FILLED/RECONCILED and their fills,
    so replaying the identical planned orders (same deterministic
    ClientOrderIds) is refused by the gate before any engine submission.
    """
    first = run_demo(snapshot_dir, work_dir, second_run=False, symbol=symbol)
    bars_by_symbol, _ = load_snapshot_bars(snapshot_dir)
    from datetime import UTC, datetime, timedelta

    window = [
        {
            **b,
            "_close_dt": datetime.fromisoformat(str(b["date"])).replace(tzinfo=UTC)
            + timedelta(days=1),
        }
        for b in bars_by_symbol[symbol][-WINDOW_BARS:]
    ]
    planned, _orders, _instrument = make_planned(window, symbol=symbol)
    ledgers2 = SqliteLedgers(work_dir / "ledgers.sqlite")
    oms2 = OrderManager(ledgers2, PaperVenueAdapter())
    account2 = AccountLedger(
        ledgers2, AccountState(cash=STARTING_CASH, as_of=window[0]["_close_dt"])
    )
    filled_order_ids = {fill.order_id for fill in oms2.fills.values()}
    cash_before_replay = account2.account.cash
    replay = run_nautilus_backtest(
        window,
        planned_orders=planned,
        risk_gate=lambda oid, p, t: oid not in filled_order_ids,
        starting_cash_usdt=STARTING_CASH,
        symbol=symbol,
    )
    return {
        "first_leg_fills": first["fills"],
        "first_leg_ledger_cash_usdt": first["ledger_cash_usdt"],
        "hydrated_order_count": len(oms2.orders),
        "hydrated_fill_count": len(oms2.fills),
        "hydrated_filled_order_ids": sorted(str(o) for o in filled_order_ids),
        "hydrated_oms_states": {str(k): v.state.value for k, v in oms2.orders.items()},
        "hydrated_cash_usdt": str(cash_before_replay),
        "hydrated_applied_fill_ids": sorted(account2.applied_fill_ids),
        "replay_planned_order_ids": [str(p.advisor_order_id) for p in planned],
        "replay_submitted_client_order_ids": list(replay.submitted_client_order_ids),
        "replay_risk_rejected_order_ids": [str(p) for p in replay.risk_rejected_order_ids],
        "replay_fills": [
            {"trade_id": f.trade_id, "client_order_id": f.client_order_id} for f in replay.fills
        ],
        "replay_engine_final_cash_usdt": str(replay.final_cash_usdt),
        "replay_engine_bars_processed": replay.bars_processed,
        "cash_after_replay_usdt": str(account2.account.cash),
        "cash_unchanged_by_replay": account2.account.cash == cash_before_replay,
        "nautilus_version": replay.nautilus_version,
        "engine_class": replay.engine_class,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot-dir", required=True)
    parser.add_argument("--work-dir", default="/tmp/i1-nautilus-evidence")
    parser.add_argument("--max-order-notional", default="100000")
    parser.add_argument("--symbol", default="BTCUSDT", help="USDT pair in snapshot.")
    args = parser.parse_args()
    manifest = run_demo(
        Path(args.snapshot_dir),
        Path(args.work_dir),
        max_order_notional=Decimal(args.max_order_notional),
        symbol=args.symbol,
    )
    out = Path(args.work_dir) / "manifest.json"
    Path(args.work_dir).mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(manifest, indent=1) + "\n")
    print(json.dumps(manifest, indent=1))


if __name__ == "__main__":
    main()
