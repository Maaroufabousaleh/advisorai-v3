"""Direct upstream NautilusTrader 1.231 backtest joined to AdvisorAI semantics.

The pinned ``nautilus_trader`` package owns bar processing, matching, fills,
fees and account balances (``BacktestEngine`` + ``SimulatedExchange``). This
module only translates frozen daily bars into Nautilus ``Bar`` objects,
submits pre-mapped market orders at deterministic bar indices through a
caller-supplied risk gate, and translates engine ``OrderFilled`` events back
into typed fills. It never builds a substitute matching engine.

Identity mapping (explicit, no guessing):

- AdvisorAI ``Order.artifact_id`` (UUID string) becomes the Nautilus
  ``ClientOrderId`` for that order.
- Nautilus ``venue_order_id`` and ``trade_id`` from the fill event are kept
  verbatim on the translated fill; ``venue_fill_id`` is
  ``nautilus:<trade_id>`` so AdvisorAI's OMS/account idempotency keyed on
  ``venue_fill_id`` deduplicates a re-presented engine fill.
- A planned order the risk gate denies is never submitted to the engine:
  ``submitted_client_order_ids`` stays empty for it and the caller records
  the OMS order as rejected. That is the zero-submission guarantee.

AdvisorAI orders carry ``price`` = prior-bar close as the deterministic
risk-check reference price (``RiskKernel.check_order`` requires it); the
engine itself executes market orders against the bars. Fill economics are
reconciled cash-exactly against engine commission/notionals in
:func:`expected_cash_after_fills`.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from advisorai.contracts import Fill

NAUTILUS_PINNED_VERSION = "1.231.0"
VENUE_NAME = "BINANCE"
INSTRUMENT_ID = "BTCUSDT.BINANCE"

RiskGate = Callable[[UUID, Decimal, datetime], bool]
"""(advisor_order_id, prior_bar_close, prior_bar_close_time) -> submit?"""


@dataclass(frozen=True, slots=True)
class PlannedNativeOrder:
    """One pre-mapped order: AdvisorAI identity in, Nautilus ClientOrderId out."""

    advisor_order_id: UUID
    side: str  # "buy" | "sell"
    quantity: Decimal
    trigger_bar_index: int  # 0-based index into the bars sequence


@dataclass(frozen=True, slots=True)
class NativeFill:
    trade_id: str
    client_order_id: str  # == str(advisor_order_id)
    venue_order_id: str
    side: str
    quantity: Decimal
    price: Decimal
    fee: Decimal
    fee_currency: str
    ts_event_ns: int

    @property
    def venue_fill_id(self) -> str:
        return f"nautilus:{self.trade_id}"

    def to_contract_fill(self, *, order_id: UUID) -> Fill:
        if str(order_id) != self.client_order_id:
            raise ValueError(
                f"native fill client_order_id {self.client_order_id!r} does not map "
                f"to AdvisorAI order {order_id}"
            )
        return Fill(
            order_id=order_id,
            venue_fill_id=self.venue_fill_id,
            quantity=self.quantity,
            price=self.price,
            fee=self.fee,
            fee_currency=self.fee_currency,
            occurred_at=datetime.fromtimestamp(self.ts_event_ns / 1e9, tz=UTC),
        )


@dataclass(frozen=True, slots=True)
class NativeBacktestResult:
    nautilus_version: str
    engine_class: str
    bars_processed: int
    planned_order_ids: tuple[UUID, ...]
    submitted_client_order_ids: tuple[str, ...]
    risk_rejected_order_ids: tuple[UUID, ...]
    fills: tuple[NativeFill, ...]
    account_summary: Mapping[str, str]
    final_cash_usdt: Decimal | None
    final_btc: Decimal | None  # base-asset balance (BTC for BTCUSDT); see final_base_asset
    run_id: str
    symbol: str = "BTCUSDT"
    final_base_asset: Decimal | None = None

    def expected_cash(self, starting_cash: Decimal) -> Decimal:
        return expected_cash_after_fills(starting_cash, self.fills)


def expected_cash_after_fills(starting_cash: Decimal, fills: Sequence[NativeFill]) -> Decimal:
    """Independent AdvisorAI-side cash expectation from engine fills."""
    cash = starting_cash
    for fill in fills:
        notional = fill.quantity * fill.price
        if fill.side == "buy":
            cash -= notional + fill.fee
        elif fill.side == "sell":
            cash += notional - fill.fee
        else:  # pragma: no cover - guarded at capture time
            raise ValueError(f"unknown native fill side {fill.side!r}")
    return cash


def expected_position_after_fills(fills: Sequence[NativeFill]) -> Decimal:
    position = Decimal("0")
    for fill in fills:
        position += fill.quantity if fill.side == "buy" else -fill.quantity
    return position


def _bar_close_time_ns(bar: Mapping[str, Any]) -> int:
    day = datetime.fromisoformat(str(bar["date"])).replace(tzinfo=UTC)
    return int(day.timestamp()) * 1_000_000_000 + 86_400_000_000_000 - 1_000_000


def run_nautilus_backtest(
    bars: Sequence[Mapping[str, Any]],
    *,
    planned_orders: Sequence[PlannedNativeOrder],
    risk_gate: RiskGate,
    starting_cash_usdt: Decimal = Decimal("100000"),
    fee_rate: Decimal = Decimal("0.001"),
    trader_id: str = "ADVISORAI-001",
    symbol: str = "BTCUSDT",
) -> NativeBacktestResult:
    """Run one real upstream ``BacktestEngine`` backtest over ``bars``.

    Bars are dicts as returned by ``load_snapshot_bars`` (``date``, ``open``,
    ``high``, ``low``, ``adj_close``, ``volume``). Prices are quantized to the
    instrument tick (2dp) Nautilus requires; the same quantized values drive
    both the engine bars and the AdvisorAI-side expectations.
    """
    import nautilus_trader
    from nautilus_trader.backtest.config import BacktestEngineConfig
    from nautilus_trader.backtest.engine import BacktestEngine
    from nautilus_trader.backtest.models import BestPriceFillModel
    from nautilus_trader.model.data import Bar, BarSpecification, BarType
    from nautilus_trader.model.enums import (
        AccountType,
        AggregationSource,
        BarAggregation,
        OmsType,
        OrderSide,
        PriceType,
    )
    from nautilus_trader.model.identifiers import (
        ClientOrderId,
        InstrumentId,
        Symbol,
        TraderId,
        Venue,
    )
    from nautilus_trader.model.instruments import CurrencyPair
    from nautilus_trader.model.objects import Currency, Money, Price, Quantity
    from nautilus_trader.trading.strategy import Strategy

    if nautilus_trader.__version__ != NAUTILUS_PINNED_VERSION:
        raise RuntimeError(
            f"expected pinned nautilus_trader {NAUTILUS_PINNED_VERSION}, "
            f"got {nautilus_trader.__version__}"
        )
    if not bars:
        raise ValueError("bars must be nonempty")
    by_trigger: dict[int, list[PlannedNativeOrder]] = {}
    for planned in planned_orders:
        if planned.side not in {"buy", "sell"}:
            raise ValueError(f"planned order side must be buy/sell, got {planned.side!r}")
        if planned.quantity <= 0:
            raise ValueError("planned order quantity must be positive")
        if not 0 < planned.trigger_bar_index < len(bars):
            raise ValueError(
                f"trigger_bar_index {planned.trigger_bar_index} needs a prior bar "
                f"within the {len(bars)} supplied bars"
            )
        by_trigger.setdefault(planned.trigger_bar_index, []).append(planned)

    if not symbol.endswith("USDT") or len(symbol) <= 4:
        raise ValueError(f"symbol must be a USDT pair like BTCUSDT/ETHUSDT, got {symbol!r}")
    base_asset = symbol[:-4]
    iid = InstrumentId.from_str(f"{symbol}.{VENUE_NAME}")
    bar_type = BarType(
        iid,
        BarSpecification(1, BarAggregation.DAY, PriceType.LAST),
        AggregationSource.EXTERNAL,
    )
    instrument = CurrencyPair(
        instrument_id=iid,
        raw_symbol=Symbol(symbol),
        base_currency=Currency.from_str(base_asset),
        quote_currency=Currency.from_str("USDT"),
        price_precision=2,
        size_precision=8,
        price_increment=Price.from_str("0.01"),
        size_increment=Quantity.from_str("0.00000001"),
        ts_event=0,
        ts_init=0,
        maker_fee=fee_rate,
        taker_fee=fee_rate,
    )

    closes = [Decimal(str(bar["adj_close"])).quantize(Decimal("0.01")) for bar in bars]
    close_times = [datetime.fromtimestamp(_bar_close_time_ns(bar) / 1e9, tz=UTC) for bar in bars]
    submitted: list[str] = []
    rejected: list[UUID] = []
    fills: list[NativeFill] = []

    class _PlannedStrategy(Strategy):
        def __init__(self) -> None:
            super().__init__()
            self._index = 0

        def on_start(self) -> None:
            self.subscribe_bars(bar_type)

        def on_bar(self, bar: Bar) -> None:
            index = self._index
            self._index += 1
            for planned in by_trigger.get(index, ()):
                prior_close = closes[index - 1]
                if not risk_gate(planned.advisor_order_id, prior_close, close_times[index - 1]):
                    rejected.append(planned.advisor_order_id)
                    continue
                order = self.order_factory.market(
                    instrument_id=iid,
                    order_side=OrderSide.BUY if planned.side == "buy" else OrderSide.SELL,
                    quantity=Quantity.from_str(f"{planned.quantity:.8f}"),
                    client_order_id=ClientOrderId(str(planned.advisor_order_id)),
                )
                submitted.append(str(order.client_order_id))
                self.submit_order(order)

        def on_order_filled(self, event: Any) -> None:
            side = "buy" if str(event.order_side) == "1" else "sell"
            fills.append(
                NativeFill(
                    trade_id=str(event.trade_id),
                    client_order_id=str(event.client_order_id),
                    venue_order_id=str(event.venue_order_id),
                    side=side,
                    quantity=Decimal(str(event.last_qty)),
                    price=Decimal(str(event.last_px)),
                    fee=Decimal(event.commission.as_decimal()),
                    fee_currency=str(event.commission.currency),
                    ts_event_ns=int(event.ts_event),
                )
            )

    engine = BacktestEngine(
        config=BacktestEngineConfig(trader_id=TraderId(trader_id), logging=None)
    )
    try:
        engine.add_venue(
            venue=Venue(VENUE_NAME),
            oms_type=OmsType.NETTING,
            account_type=AccountType.CASH,
            starting_balances=[Money(starting_cash_usdt, Currency.from_str("USDT"))],
            base_currency=None,  # multi-currency spot (BTC + USDT balances)
            fill_model=BestPriceFillModel(),
            bar_execution=True,
        )
        engine.add_instrument(instrument)
        strategy = _PlannedStrategy()
        engine.add_strategy(strategy)
        engine.add_data(
            [
                Bar(
                    bar_type=bar_type,
                    open=Price.from_str(f"{Decimal(str(bar['open'])):.2f}"),
                    high=Price.from_str(f"{Decimal(str(bar['high'])):.2f}"),
                    low=Price.from_str(f"{Decimal(str(bar['low'])):.2f}"),
                    close=Price.from_str(f"{Decimal(str(bar['adj_close'])):.2f}"),
                    volume=Quantity.from_str(f"{Decimal(str(bar['volume'])):.8f}"),
                    ts_event=_bar_close_time_ns(bar),
                    ts_init=_bar_close_time_ns(bar),
                )
                for bar in bars
            ]
        )
        engine.run()
        result = engine.get_result()
        summary = dict(result.summary)
    finally:
        engine.dispose()

    def _balance(currency: str) -> Decimal | None:
        raw = summary.get(f"account.{VENUE_NAME}.balance.{currency}.total")
        return Decimal(raw.split()[0]) if raw else None

    return NativeBacktestResult(
        nautilus_version=nautilus_trader.__version__,
        engine_class="nautilus_trader.backtest.engine.BacktestEngine",
        bars_processed=int(summary.get("iterations", 0)),
        planned_order_ids=tuple(p.advisor_order_id for p in planned_orders),
        submitted_client_order_ids=tuple(submitted),
        risk_rejected_order_ids=tuple(rejected),
        fills=tuple(fills),
        account_summary=summary,
        final_cash_usdt=_balance("USDT"),
        final_btc=_balance(base_asset),
        run_id=str(result.run_id),
        symbol=symbol,
        final_base_asset=_balance(base_asset),
    )


__all__ = [
    "INSTRUMENT_ID",
    "NAUTILUS_PINNED_VERSION",
    "NativeBacktestResult",
    "NativeFill",
    "PlannedNativeOrder",
    "RiskGate",
    "VENUE_NAME",
    "expected_cash_after_fills",
    "expected_position_after_fills",
    "run_nautilus_backtest",
]
