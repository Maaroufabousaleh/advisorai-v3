"""I5-SPLITFIX: synthetic split/dividend/renamed fixture through PIT loaders.

Inventory item (docs/evidence/roadmap-gaps-inventory-2026-12-29.md, ranked
CPU queue #2): "synthetic split+dividend+renamed/inactive symbols through the
existing PIT loaders, fail-closed on look-ahead. No market data needed."

All expected adjusted values below are hand-computed from the fixture's raw
closes (see fixtures/i5_splitdiv_fixture.json), not derived from the code
under test:

- DIVCO pays $2.00, ex-date 2024-01-04; prior raw close (2024-01-03) is 100,
  so pre-ex bars scale by (100 - 2) / 100 = 0.98 once the dividend is known.
- SPLTY splits 4-for-1, effective 2024-02-05; pre-split bars scale by 1/4 in
  price and 4x in volume once the split is known.
"""

from __future__ import annotations

import json
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from hashlib import sha256
from pathlib import Path

import pytest
from pydantic import ValidationError

from advisorai.contracts import InstrumentIdentity, PointInTimeObservation, Snapshot, SourceGrade
from advisorai.expansion.equity import CorporateAction, EquityDailyCouncil
from advisorai.identity import InstrumentRegistry
from advisorai.lake import (
    PointInTimeViolation,
    RawBar,
    SnapshotBuilder,
    pit_adjusted_series,
    simple_returns,
)

FIXTURE_PATH = Path(__file__).parent / "fixtures" / "i5_splitdiv_fixture.json"


def _load() -> dict:
    return json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))


def _instruments() -> dict[str, InstrumentIdentity]:
    return {
        item["venue_symbol"]: InstrumentIdentity.model_validate(item)
        for item in _load()["instruments"]
    }


def _bars(symbol: str) -> tuple[RawBar, ...]:
    instruments = _instruments()
    bars = []
    for item in _load()["bars"]:
        if item["symbol"] != symbol:
            continue
        bars.append(
            RawBar(
                instrument=instruments[symbol],
                traded_on=date.fromisoformat(item["traded_on"]),
                close=Decimal(item["close"]),
                volume=Decimal(item["volume"]),
                available_at=datetime.fromisoformat(item["available_at"]),
            )
        )
    return tuple(bars)


def _observations(symbol: str) -> tuple[PointInTimeObservation, ...]:
    instruments = _instruments()
    observations = []
    for item in _load()["bars"]:
        if item["symbol"] != symbol:
            continue
        traded_on = date.fromisoformat(item["traded_on"])
        available_at = datetime.fromisoformat(item["available_at"])
        market_open = datetime(traded_on.year, traded_on.month, traded_on.day, 14, 30, tzinfo=UTC)
        observations.append(
            PointInTimeObservation(
                instrument=instruments[symbol],
                event_time=market_open,
                source_published_at=available_at,
                first_available_at=available_at,
                ingested_at=available_at + timedelta(minutes=5),
                raw_artifact_hash=sha256(
                    f"{symbol}:{item['traded_on']}:{item['close']}:{item['volume']}".encode()
                ).hexdigest(),
                parser_version="i5-splitdiv-fixture-v1",
                source_family="synthetic_fixture",
                origin="i5-splitdiv-fixture",
                quality_grade=SourceGrade.RESEARCH,
                intended_use="paper_research",
                value=item["close"],
            )
        )
    return tuple(observations)


def _actions(symbol: str) -> tuple[CorporateAction, ...]:
    return tuple(
        CorporateAction.model_validate(item)
        for item in _load()["corporate_actions"]
        if item["instrument"]["venue_symbol"] == symbol
    )


def _frame(symbol: str, as_of: datetime):
    bars = tuple(bar for bar in _bars(symbol) if bar.available_at <= as_of)
    return pit_adjusted_series(bars, _actions(symbol), as_of=as_of)


def _raw_returns(symbol: str, as_of: datetime) -> tuple[Decimal, ...]:
    bars = tuple(bar for bar in _bars(symbol) if bar.available_at <= as_of)
    return tuple(
        (current.close - previous.close) / previous.close
        for previous, current in zip(bars, bars[1:], strict=False)
    )


# --- Dividend leg -----------------------------------------------------------


def test_dividend_adjustment_matches_hand_computed_series():
    as_of = datetime(2024, 1, 5, 22, 0, tzinfo=UTC)
    series = _frame("DIVCO", as_of)
    assert [bar.close_adjusted for bar in series] == [
        Decimal("96.04"),  # 98 * 0.98
        Decimal("98"),  # 100 * 0.98
        Decimal("98"),  # ex-date bar: unscaled
        Decimal("99"),
    ]
    assert [bar.adjustment_factor for bar in series] == [
        Decimal("0.98"),
        Decimal("0.98"),
        Decimal(1),
        Decimal(1),
    ]
    # Dividend does not restate volume.
    assert [bar.volume_adjusted for bar in series] == [bar.volume_raw for bar in series]
    # Adjusted return across the ex-date is flat (98 -> 98); the raw series
    # shows a fake -2% drop on 2024-01-04.
    assert simple_returns(series)[1] == Decimal(0)
    assert _raw_returns("DIVCO", as_of)[1] == Decimal("-0.02")


def test_dividend_no_lookahead_before_announcement():
    # Before the dividend's first_available_at (2024-01-02 22:00Z) the only
    # available bar stays at its raw close with factor 1.
    before_announcement = datetime(2024, 1, 2, 21, 30, tzinfo=UTC)
    series = _frame("DIVCO", before_announcement)
    assert [bar.close_adjusted for bar in series] == [Decimal("98")]
    assert series[0].adjustment_factor == Decimal(1)

    after_announcement = datetime(2024, 1, 3, 21, 30, tzinfo=UTC)
    series = _frame("DIVCO", after_announcement)
    assert [bar.close_adjusted for bar in series] == [Decimal("96.04"), Decimal("98")]


def test_council_blocks_dividend_unknown_at_cutoff():
    action = _actions("DIVCO")[0]
    blocked = EquityDailyCouncil().evaluate(
        snapshot=Snapshot(as_of=datetime(2024, 1, 2, 21, 30, tzinfo=UTC), purpose="i5-splitdiv"),
        evidence=(),
        corporate_actions=(action,),
    )
    assert not blocked.passed
    assert "corporate_action_unavailable_at_cutoff" in blocked.reasons

    admitted = EquityDailyCouncil().evaluate(
        snapshot=Snapshot(as_of=datetime(2024, 1, 3, 21, 30, tzinfo=UTC), purpose="i5-splitdiv"),
        evidence=(),
        corporate_actions=(action,),
    )
    assert "corporate_action_unavailable_at_cutoff" not in admitted.reasons


# --- Split leg --------------------------------------------------------------


def test_split_adjustment_matches_hand_computed_series():
    as_of = datetime(2024, 2, 6, 22, 0, tzinfo=UTC)
    series = _frame("SPLTY", as_of)
    assert [bar.close_adjusted for bar in series] == [
        Decimal("99"),  # 396 / 4
        Decimal("100"),  # 400 / 4
        Decimal("101"),  # 404 / 4
        Decimal("102"),
        Decimal("103"),
    ]
    assert [bar.adjustment_factor for bar in series] == [
        Decimal("0.25"),
        Decimal("0.25"),
        Decimal("0.25"),
        Decimal(1),
        Decimal(1),
    ]
    assert [bar.volume_adjusted for bar in series] == [
        Decimal("3600"),
        Decimal("4000"),
        Decimal("4400"),
        Decimal("4400"),
        Decimal("4500"),
    ]
    # Across the split the adjusted return is +0.99% (101 -> 102); the raw
    # series shows a fake -74.75% collapse.
    adjusted_returns = simple_returns(series)
    assert adjusted_returns[2] == Decimal("1") / Decimal("101")
    assert _raw_returns("SPLTY", as_of)[2] == (Decimal("102") - Decimal("404")) / Decimal("404")


def test_split_no_lookahead_before_announcement():
    # Before the split's first_available_at (2024-01-29 22:00Z) the only
    # available bar stays at its raw close.
    before_announcement = datetime(2024, 1, 26, 21, 30, tzinfo=UTC)
    series = _frame("SPLTY", before_announcement)
    assert [bar.close_adjusted for bar in series] == [Decimal("396")]
    assert series[0].adjustment_factor == Decimal(1)

    # After announcement but before the effective date, the announced split
    # may already restate pre-split bars; that is knowledge at the cutoff,
    # not lookahead.
    after_announcement = datetime(2024, 2, 2, 21, 30, tzinfo=UTC)
    series = _frame("SPLTY", after_announcement)
    assert [bar.close_adjusted for bar in series] == [
        Decimal("99"),
        Decimal("100"),
        Decimal("101"),
    ]


def test_frame_fails_closed_on_bar_unavailable_at_cutoff():
    with pytest.raises(PointInTimeViolation, match="unavailable"):
        pit_adjusted_series(_bars("SPLTY"), _actions("SPLTY"), as_of=datetime(2024, 2, 2, 21, 30, tzinfo=UTC))
    # The existing snapshot loader agrees: the full observation set cannot be
    # admitted at an early cutoff.
    with pytest.raises(PointInTimeViolation, match="unavailable"):
        SnapshotBuilder.build(
            as_of=datetime(2024, 1, 26, 21, 30, tzinfo=UTC),
            purpose="i5-splitdiv-leak-check",
            observations=_observations("SPLTY"),
        )
    snapshot = SnapshotBuilder.build(
        as_of=datetime(2024, 2, 6, 22, 0, tzinfo=UTC),
        purpose="i5-splitdiv-final",
        observations=_observations("SPLTY"),
    )
    assert len(snapshot.observation_ids) == 5


# --- Renamed / inactive leg ---------------------------------------------------


def test_renamed_and_inactive_symbols_resolve_by_validity_window():
    registry = InstrumentRegistry()
    for instrument in _instruments().values():
        registry.register(instrument)
    canonical = "NYSE:OLDCO:synthetic-fixture:equity"
    assert registry.resolve(canonical, datetime(2024, 2, 29, tzinfo=UTC)).venue_symbol == "OLDCO"
    # valid_to is exclusive: at the rename instant the new symbol resolves.
    assert registry.resolve(canonical, datetime(2024, 3, 1, tzinfo=UTC)).venue_symbol == "NEWCO"
    assert registry.resolve(canonical, datetime(2024, 3, 2, tzinfo=UTC)).venue_symbol == "NEWCO"

    delisted = "NYSE:DELCO:synthetic-fixture:equity"
    assert registry.resolve(delisted, datetime(2024, 1, 15, tzinfo=UTC)).venue_symbol == "DELCO"
    with pytest.raises(KeyError):
        registry.resolve(delisted, datetime(2024, 2, 1, tzinfo=UTC))
    with pytest.raises(KeyError):
        registry.resolve(delisted, datetime(2024, 2, 2, tzinfo=UTC))


# --- Fail-closed contract edges ----------------------------------------------


def test_fixture_actions_validate_through_existing_model():
    dividend, split = _load()["corporate_actions"]
    missing_cash = {**dividend, "cash_amount": None}
    with pytest.raises(ValidationError, match="dividends require a cash amount"):
        CorporateAction.model_validate(missing_cash)
    zero_ratio = {**split, "ratio": "0"}
    with pytest.raises(ValidationError, match="stock splits require a positive ratio"):
        CorporateAction.model_validate(zero_ratio)


def test_adjustment_rejects_mismatched_and_unsupported_actions():
    as_of = datetime(2024, 2, 6, 22, 0, tzinfo=UTC)
    # Dividend action fed against the split symbol's bars.
    with pytest.raises(ValueError, match="does not match"):
        pit_adjusted_series(_bars("SPLTY"), _actions("DIVCO"), as_of=as_of)
    # Merger has no price-factor semantics here.
    merger = _actions("SPLTY")[0].model_copy(
        update={"action_type": "merger", "ratio": None}
    )
    with pytest.raises(ValueError, match="unsupported corporate action type"):
        pit_adjusted_series(_bars("SPLTY"), (merger,), as_of=as_of)
    # Dividend at or above the prior close cannot produce a factor.
    oversized = _actions("DIVCO")[0].model_copy(update={"cash_amount": Decimal("100")})
    with pytest.raises(ValueError, match="below the prior close"):
        pit_adjusted_series(
            _bars("DIVCO"), (oversized,), as_of=datetime(2024, 1, 5, 22, 0, tzinfo=UTC)
        )
