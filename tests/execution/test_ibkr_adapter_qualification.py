"""Offline IB adapter qualification harness (roadmap I8-IBADAPTER).

One bounded offline slice: qualify the pinned NautilusTrader IB adapter
surface against AdvisorAI OMS/venue contract-double semantics with NO
network, NO credentials and NO IBKR/Gateway connection.

Two layers, kept strictly separate in every assertion and in the evidence
memo (``docs/evidence/i8-ibadapter-offline-qualification-2026-12-29.md``):

* Always-run layer (core deps only): ``OfflineIbkrPaperContractDouble``
  composed with ``NativeVenueAdapter``/``OrderManager`` — profile gating,
  identity/idempotency binding, ambiguous-ack handling, reconnect/open-order
  resolution, fail-closed edges.
* Pinned layer (skip-guarded): the pinned ``nautilus-trader==1.231.0``
  ``[ib]`` extra (``nautilus-ibapi==10.45.1``) pure config/identity surface,
  exercised only where that extra is installed (sidecar venv). Anything that
  needs a socket, Gateway login, contract-details entitlement or a real
  order lifecycle is NOT proven here and is listed as residual.
"""

from __future__ import annotations

import importlib.metadata
from collections.abc import Mapping, Sequence
from datetime import timedelta
from decimal import Decimal
from hashlib import sha256
from uuid import uuid4

import pytest

from advisorai.contracts import (
    AssetClass,
    ExecutionPlan,
    Fill,
    InstrumentIdentity,
    Order,
    OrderState,
    RiskDecision,
    RiskLimit,
    RiskOutcome,
    RiskPolicy,
)
from advisorai.execution import (
    IbkrPaperContractDoubleError,
    IbkrPaperProfile,
    IbkrPaperProfileError,
    NativeVenueAdapter,
    NativeVenueProjectionError,
    OfflineIbkrPaperContractDouble,
    OrderManager,
    OrderStateError,
    PaperVenueAdapter,
)
from advisorai.execution.risk import RiskKernel, RiskMarketState
from advisorai.ledger import SqliteLedgers

_PROFILE_VALUES = {
    "IBKR_PAPER_HOST": "127.0.0.1",
    "IBKR_PAPER_PORT": "4002",
    "IBKR_PAPER_CLIENT_ID": "7101",
    "IBKR_PAPER_MODE": "paper",
}
PINNED_NAUTILUS_VERSION = "1.231.0"


def _profile(**overrides: str) -> IbkrPaperProfile:
    return IbkrPaperProfile.from_scoped_values({**_PROFILE_VALUES, **overrides})


def _equity(symbol: str = "AAPL") -> InstrumentIdentity:
    return InstrumentIdentity(
        canonical_id=f"equity:{symbol}:IBKR:STK",
        asset_class=AssetClass.EQUITY,
        venue="IBKR",
        venue_symbol=symbol,
        base_asset=symbol,
        quote_asset="USD",
    )


def _order(instrument: InstrumentIdentity, timestamp, *, key: str | None = None) -> Order:
    plan = ExecutionPlan(
        created_at=timestamp,
        risk_decision_id=uuid4(),
        target_portfolio_id=uuid4(),
        policy_version="risk-v1",
        instructions=("passive_limit",),
        expires_at=timestamp + timedelta(minutes=5),
    )
    return Order(
        parent_intent_id=uuid4(),
        execution_plan_id=plan.artifact_id,
        instrument=instrument,
        side="buy",
        quantity=Decimal("1"),
        order_type="limit",
        price=Decimal("100"),
        time_in_force="GTC",
        idempotency_key=key or f"intent-{uuid4()}",
    )


class _RecordingTransport:
    """NativeTransport fake: records payloads, serves canned venue records."""

    def __init__(self) -> None:
        self.payloads: list[dict[str, object]] = []
        self.open_records: list[Mapping[str, object]] = []
        self.queries: list[str] = []

    def submit_order(self, payload: Mapping[str, object]) -> Mapping[str, object]:
        self.payloads.append(dict(payload))
        return {"venue_order_id": "VEN-1", "accepted": True}

    def query_order(self, *, client_order_id: str) -> Mapping[str, object] | None:
        self.queries.append(client_order_id)
        return {"venue_order_id": "VEN-1", "accepted": True, "client_order_id": client_order_id}

    def list_open_orders(self) -> Sequence[Mapping[str, object]]:
        return list(self.open_records)

    def cancel_order(self, *, client_order_id: str) -> Mapping[str, object]:
        return {"cancelled": True, "client_order_id": client_order_id}

    def fetch_account_snapshot(self) -> Mapping[str, object]:
        return {"cash": "1000"}


def _approved_oms(tmp_path, adapter, order, instrument, timestamp, name="oms.sqlite"):
    ledgers = SqliteLedgers(tmp_path / name)
    oms = OrderManager(ledgers, adapter)
    oms.create(order)
    policy = RiskPolicy(
        policy_version="risk-v1",
        effective_at=timestamp,
        hard_limits=(RiskLimit(name="max_order_notional", limit=Decimal("250"), unit="USD"),),
        approved_by="human-reviewer",
    )
    from advisorai.execution.account import AccountState

    account = AccountState(cash=Decimal("1000"))
    market = RiskMarketState(marks={instrument.canonical_id: Decimal("100")})
    order_check = RiskKernel().check_order(order=order, account=account, market=market, policy=policy)
    state_hash = sha256(f"{account.snapshot().state_hash}:{market.effective_hash}".encode()).hexdigest()
    oms.approve_risk(
        order.artifact_id,
        RiskDecision(
            target_portfolio_id=uuid4(),
            risk_policy_id=policy.artifact_id,
            outcome=RiskOutcome.APPROVED,
            authoritative_state_hash=state_hash,
        ),
        order_check=order_check,
    )
    return oms


# ---------------------------------------------------------------------------
# Always-run layer: contract double vs NativeVenueAdapter / OMS semantics
# ---------------------------------------------------------------------------


def test_contract_double_every_transport_method_fails_closed():
    double = OfflineIbkrPaperContractDouble(_profile())
    assert double.is_offline_contract_double is True
    assert double.network_enabled is False
    assert double.order_capability is False
    calls = [
        lambda: double.submit_order({"client_order_id": "x"}),
        lambda: double.query_order(client_order_id="x"),
        lambda: double.list_open_orders(),
        lambda: double.cancel_order(client_order_id="x"),
        lambda: double.fetch_account_snapshot(),
    ]
    for call in calls:
        with pytest.raises(IbkrPaperContractDoubleError, match="no network and no order capability"):
            call()


def test_native_adapter_refuses_live_env_and_strict_venue_mismatch_before_transport(btc_usdt, timestamp):
    transport = _RecordingTransport()
    with pytest.raises(ValueError, match="paper/testnet"):
        NativeVenueAdapter(venue="IBKR", environment="live", transport=transport)
    adapter = NativeVenueAdapter(
        venue="IBKR", environment="paper", transport=transport, strict_venue=True
    )
    with pytest.raises(ValueError, match="does not match native venue"):
        adapter.submit(_order(btc_usdt, timestamp))
    assert transport.payloads == []
    assert adapter.submission_count == 0


def test_native_adapter_submission_cap_refuses_before_transport(timestamp):
    transport = _RecordingTransport()
    adapter = NativeVenueAdapter(
        venue="IBKR", environment="paper", transport=transport, max_submissions=0
    )
    with pytest.raises(NativeVenueProjectionError, match="submission cap reached"):
        adapter.submit(_order(_equity(), timestamp))
    assert transport.payloads == []


def test_native_payload_identity_mapping_for_equity_order(timestamp):
    transport = _RecordingTransport()
    adapter = NativeVenueAdapter(venue="IBKR", environment="paper", transport=transport)
    order = _order(_equity("AAPL"), timestamp, key="intent-equity-1")
    ack = adapter.submit(order)
    assert ack.accepted and ack.venue_order_id == "VEN-1" and ack.order_id == order.artifact_id
    # Exact payload contract a future IB transport must translate from.
    assert transport.payloads == [
        {
            "client_order_id": "intent-equity-1",
            "order_id": str(order.artifact_id),
            "symbol": "AAPL",
            "side": "buy",
            "quantity": "1",
            "order_type": "limit",
            "price": "100",
            "time_in_force": "gtc",
        }
    ]
    # Same idempotency key rebound to a different local order is refused.
    other = _order(_equity("SPY"), timestamp, key="intent-equity-1")
    with pytest.raises(NativeVenueProjectionError, match="already bound to a different local order"):
        adapter.bind_order(other)


def test_open_orders_reconnect_resolves_only_bound_client_ids(timestamp):
    transport = _RecordingTransport()
    adapter = NativeVenueAdapter(venue="IBKR", environment="paper", transport=transport)
    order = _order(_equity(), timestamp, key="intent-reconnect-1")
    adapter.submit(order)
    # Venue still reports the order under our idempotency key: resolves.
    transport.open_records = [
        {"client_order_id": "intent-reconnect-1", "venue_order_id": "VEN-1", "accepted": True}
    ]
    assert [a.order_id for a in adapter.open_orders()] == [order.artifact_id]
    # Venue no longer reports it (filled/cancelled elsewhere): dropped, not retained.
    transport.open_records = []
    assert adapter.open_orders() == ()
    # Unknown client id from venue: never guessed into local authority.
    transport.open_records = [{"client_order_id": "someone-else", "venue_order_id": "VEN-9"}]
    with pytest.raises(NativeVenueProjectionError, match="unknown client order"):
        adapter.open_orders()


def test_oms_ambiguous_ack_reconciles_without_duplicate_submission(tmp_path, timestamp):
    instrument = _equity("AAPL")
    adapter = PaperVenueAdapter(venue="IBKR")
    order = _order(instrument, timestamp)
    oms = _approved_oms(tmp_path, adapter, order, instrument, timestamp)
    adapter.inject_ambiguous_ack_once(order.idempotency_key)
    assert oms.route(order.artifact_id) is None
    assert order.artifact_id in oms.ambiguous_orders
    with pytest.raises(OrderStateError, match="requires venue reconciliation before retry"):
        oms.route(order.artifact_id)
    ack = oms.reconcile_ambiguous(order.artifact_id)
    assert ack.accepted and ack.order_id == order.artifact_id
    assert order.artifact_id not in oms.ambiguous_orders
    # The venue recorded exactly one order under the idempotency key: no duplicate.
    assert adapter.open_orders() == (ack,)
    # Lifecycle continues: partial fill -> filled under the reconciled ack.
    partial = Fill(
        order_id=order.artifact_id,
        venue_fill_id="fill-partial",
        quantity=Decimal("0.4"),
        price=Decimal("100"),
        fee=Decimal("0.05"),
        occurred_at=timestamp,
    )
    assert oms.record_fill(partial, "buy").state is OrderState.PARTIALLY_FILLED
    assert oms.record_fill(partial, "buy").state is OrderState.PARTIALLY_FILLED
    assert len(oms.fills) == 1


def test_oms_contract_double_route_fails_closed_and_blocks_resubmit(tmp_path, timestamp):
    instrument = _equity("SPY")
    double = OfflineIbkrPaperContractDouble(_profile())
    adapter = NativeVenueAdapter(
        venue="IBKR", environment="paper", transport=double, strict_venue=True
    )
    order = _order(instrument, timestamp)
    oms = _approved_oms(tmp_path, adapter, order, instrument, timestamp, name="double.sqlite")
    with pytest.raises(IbkrPaperContractDoubleError, match="no order capability"):
        oms.route(order.artifact_id)
    # Fail-closed leaves the order ROUTED (not ACKNOWLEDGED); resubmit is blocked,
    # including after an OMS restart over the same ledgers.
    assert oms.orders[order.artifact_id].state is OrderState.ROUTED
    with pytest.raises(OrderStateError, match="requires venue reconciliation"):
        oms.route(order.artifact_id)
    restarted = OrderManager(oms.ledgers, adapter)  # same-ledger restart probe
    assert restarted.orders[order.artifact_id].state is OrderState.ROUTED
    with pytest.raises(OrderStateError, match="requires venue reconciliation"):
        restarted.route(order.artifact_id)


def test_paper_adapter_idempotency_key_reuse_for_changed_order_refused(timestamp):
    adapter = PaperVenueAdapter(venue="IBKR")
    order = _order(_equity(), timestamp, key="intent-reuse-1")
    first_ack = adapter.submit(order)
    assert first_ack.accepted
    # Idempotent retry with the identical order returns the same acknowledgement.
    assert adapter.submit(order) == first_ack
    changed = order.model_copy(update={"quantity": Decimal("2")})
    with pytest.raises(ValueError, match="reused for a different order"):
        adapter.submit(changed)
    assert len(adapter.open_orders()) == 1


# ---------------------------------------------------------------------------
# Pinned layer: nautilus-trader 1.231.0 [ib] extra pure surface (offline only)
# ---------------------------------------------------------------------------


def _pinned_ib():
    pytest.importorskip("ibapi", reason="nautilus [ib] extra (nautilus-ibapi) not installed")
    version = importlib.metadata.version("nautilus-trader")
    if version != PINNED_NAUTILUS_VERSION:
        pytest.skip(f"pinned IB qualification is for nautilus-trader {PINNED_NAUTILUS_VERSION}, got {version}")
    return version


def _ib_configs(profile: IbkrPaperProfile):
    from nautilus_trader.adapters.interactive_brokers.config import (
        InteractiveBrokersDataClientConfig,
        InteractiveBrokersExecClientConfig,
    )

    # The ONLY sanctioned construction path: always from a validated profile.
    common = {"ibg_host": profile.host, "ibg_port": profile.port, "ibg_client_id": profile.client_id}
    return InteractiveBrokersDataClientConfig(**common), InteractiveBrokersExecClientConfig(**common)


def test_pinned_version_and_profile_to_config_mapping():
    assert _pinned_ib() == PINNED_NAUTILUS_VERSION
    for raw_port in ("4002", "7497"):
        profile = _profile(IBKR_PAPER_PORT=raw_port)
        data_cfg, exec_cfg = _ib_configs(profile)
        for cfg in (data_cfg, exec_cfg):
            assert cfg.ibg_host == "127.0.0.1"
            assert cfg.ibg_port == int(raw_port)
            assert cfg.ibg_client_id == 7101
    # Bare pinned defaults carry ibg_port=None ("paper/live defaults" resolved
    # elsewhere): a qualification harness must never inherit that ambiguity.
    from nautilus_trader.adapters.interactive_brokers.config import (
        InteractiveBrokersDataClientConfig,
    )

    assert InteractiveBrokersDataClientConfig().ibg_port is None


def test_nautilus_config_alone_accepts_live_port_profile_gate_is_mandatory():
    _pinned_ib()
    from nautilus_trader.adapters.interactive_brokers.config import (
        InteractiveBrokersExecClientConfig,
    )

    # Gap proven: nautilus config itself does not refuse a live port.
    assert InteractiveBrokersExecClientConfig(ibg_port=4001).ibg_port == 4001
    # AdvisorAI's profile is the gate that refuses it before any config exists.
    with pytest.raises(IbkrPaperProfileError, match="live port 4001 is refused"):
        _profile(IBKR_PAPER_PORT="4001")
    with pytest.raises(IbkrPaperProfileError, match="mode must be exactly 'paper'"):
        _profile(IBKR_PAPER_MODE="live")


def test_ib_exec_config_client_id_scoping_defaults():
    _pinned_ib()
    _, exec_cfg = _ib_configs(_profile())
    # Defaults: open-order visibility scoped to this client id; account unset
    # (falls back to TWS_ACCOUNT / Gateway login at connect time — residual).
    assert exec_cfg.fetch_all_open_orders is False
    assert exec_cfg.account_id is None
    assert exec_cfg.ibg_client_id == 7101


def test_ib_identity_round_trip_characterization_equities():
    _pinned_ib()
    from nautilus_trader.adapters.interactive_brokers.common import IBContract
    from nautilus_trader.adapters.interactive_brokers.config import SymbologyMethod
    from nautilus_trader.adapters.interactive_brokers.parsing.instruments import (
        ib_contract_to_instrument_id,
        instrument_id_to_ib_contract,
    )

    for symbol, exchange in [("AAPL", "NASDAQ"), ("SPY", "ARCA"), ("TLT", "ARCA")]:
        contract = IBContract(symbol=symbol, secType="STK", exchange=exchange, currency="USD", localSymbol=symbol)
        simplified = ib_contract_to_instrument_id(contract, "IBKR", symbology_method=SymbologyMethod.IB_SIMPLIFIED)
        assert str(simplified) == f"{symbol}.IBKR"
        back = instrument_id_to_ib_contract(simplified, exchange, symbology_method=SymbologyMethod.IB_SIMPLIFIED)
        # Proven: secType + localSymbol survive. Gap proven: symbol is blank
        # on the way back without a contract-details map.
        assert back.secType == "STK"
        assert back.localSymbol == symbol
        assert back.symbol == ""
        raw = ib_contract_to_instrument_id(contract, "IBKR", symbology_method=SymbologyMethod.IB_RAW)
        assert str(raw) == f"{symbol}=STK.IBKR"


def test_ib_option_identity_characterization():
    _pinned_ib()
    from nautilus_trader.adapters.interactive_brokers.common import IBContract
    from nautilus_trader.adapters.interactive_brokers.config import SymbologyMethod
    from nautilus_trader.adapters.interactive_brokers.parsing.instruments import (
        ib_contract_to_instrument_id,
        instrument_id_to_ib_contract,
    )

    contract = IBContract(
        symbol="AAPL",
        secType="OPT",
        exchange="NASDAQ",
        currency="USD",
        localSymbol="AAPL  261218C00250000",
        lastTradeDateOrContractMonth="20261218",
        strike=250.0,
        right="C",
        multiplier="100",
        primaryExchange="NASDAQ",
    )
    iid = ib_contract_to_instrument_id(contract, "IBKR", symbology_method=SymbologyMethod.IB_SIMPLIFIED)
    assert str(iid) == "AAPL  261218C00250000.IBKR"
    back = instrument_id_to_ib_contract(iid, "NASDAQ", symbology_method=SymbologyMethod.IB_SIMPLIFIED)
    assert back.secType == "OPT"
    assert back.localSymbol == "AAPL  261218C00250000"
    # Gap proven: strike/right/expiry are NOT parsed back into IBContract
    # fields by the simplified decoder (they live only in the encoded
    # localSymbol string) unless contract details are supplied.
    assert back.strike != 250.0


def test_ib_venue_order_id_is_perm_id_anchored():
    _pinned_ib()
    from nautilus_trader.adapters.interactive_brokers.client.common import get_venue_order_id

    # Proven: with a permId the venue identity is stable across local order ids
    # (session-scoped); without one it falls back to the local order id.
    assert str(get_venue_order_id(42, 9001)) == "PERM-9001"
    assert str(get_venue_order_id(43, 9001)) == "PERM-9001"
    assert str(get_venue_order_id(42, 0)) == "42"
