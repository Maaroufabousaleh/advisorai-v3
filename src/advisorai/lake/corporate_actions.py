"""Point-in-time split/dividend adjustment of raw daily bars.

Vendor ``adj_close`` series are computed with hindsight: every historical bar
already embeds corporate actions that may not have been announced when the bar
printed. Feeding such a series to a decision at time ``t`` leaks future
information. This module instead derives the adjustment from the corporate
actions *known at the cutoff*:

- an action contributes only when ``first_available_at <= as_of`` and
  ``ingested_at <= as_of`` (the same gate ``SnapshotBuilder`` and
  ``EquityDailyCouncil`` apply); an action announced later is invisible, so
  the frame at ``t`` keeps pre-action prices unadjusted-as-known-then;
- a split with ratio ``r`` (quantity multiplier, matching the account
  ledger's ``apply_split`` convention) scales pre-effective bars by ``1/r``
  in price and ``r`` in volume;
- a cash dividend ``D`` with ex-date ``E`` scales pre-ex bars by
  ``(prior_close - D) / prior_close`` where ``prior_close`` is the raw close
  of the last bar before ``E``; volume is unchanged;
- factors from multiple known actions compound multiplicatively.

Fail-closed edges: bars unavailable at the cutoff, non-increasing bar dates,
non-positive closes, a dividend with no prior bar or ``D >= prior_close``,
mixed instruments, and unsupported action types all raise instead of silently
producing a frame. Actions for other action types (merger/spinoff) are
rejected: they have no price-factor semantics here.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import TYPE_CHECKING

from advisorai.contracts import InstrumentIdentity
from advisorai.lake.point_in_time import PointInTimeViolation

if TYPE_CHECKING:
    from advisorai.expansion.equity import CorporateAction


@dataclass(frozen=True, slots=True)
class RawBar:
    """One raw (as-printed) daily bar with its first-available timestamp."""

    instrument: InstrumentIdentity
    traded_on: date
    close: Decimal
    volume: Decimal
    available_at: datetime


@dataclass(frozen=True, slots=True)
class AdjustedBar:
    """A ``RawBar`` restated with only the actions known at the cutoff."""

    traded_on: date
    close_raw: Decimal
    close_adjusted: Decimal
    volume_raw: Decimal
    volume_adjusted: Decimal
    adjustment_factor: Decimal


def _aware(value: datetime, label: str) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{label} must include a timezone")
    return value.astimezone(UTC)


def pit_adjusted_series(
    bars: Iterable[RawBar],
    actions: Iterable[CorporateAction] = (),
    *,
    as_of: datetime,
) -> tuple[AdjustedBar, ...]:
    """Return bars adjusted using only corporate actions known at ``as_of``.

    Bars must belong to one instrument, be strictly increasing by
    ``traded_on``, and each be available at or before ``as_of``. Actions for a
    different instrument are rejected; actions not yet known at ``as_of`` are
    ignored by construction (they cannot change the as-known-then frame).
    """
    cutoff = _aware(as_of, "adjustment cutoff")
    rows = tuple(bars)
    if not rows:
        return ()
    instrument_ids = {bar.instrument.canonical_id for bar in rows}
    if len(instrument_ids) != 1:
        raise ValueError("pit adjustment requires bars for exactly one instrument")
    instrument_id = instrument_ids.pop()
    for previous, current in zip(rows, rows[1:], strict=False):
        if current.traded_on <= previous.traded_on:
            raise ValueError("bars must be strictly increasing by traded_on")
    for bar in rows:
        available = _aware(bar.available_at, "bar available_at")
        if available > cutoff:
            raise PointInTimeViolation(
                f"bar for {bar.traded_on.isoformat()} was unavailable at adjustment cutoff"
            )
        if not bar.close.is_finite() or bar.close <= 0:
            raise ValueError("bar close must be finite and positive")
        if not bar.volume.is_finite() or bar.volume < 0:
            raise ValueError("bar volume must be finite and non-negative")

    # (ex_date, price_factor_for_pre_bars, volume_factor_for_pre_bars)
    known: list[tuple[date, Decimal, Decimal]] = []
    for action in actions:
        if action.instrument.canonical_id != instrument_id:
            raise ValueError("corporate action instrument does not match the bars instrument")
        if action.first_available_at > cutoff or action.ingested_at > cutoff:
            continue
        ex_date = action.effective_at.date()
        action_kind = getattr(action.action_type, "value", action.action_type)
        if action_kind == "split":
            if action.ratio is None or action.ratio <= 0:
                raise ValueError("stock splits require a positive ratio")
            known.append((ex_date, Decimal(1) / action.ratio, action.ratio))
        elif action_kind == "dividend":
            if action.cash_amount is None:
                raise ValueError("dividends require a cash amount")
            prior = [bar for bar in rows if bar.traded_on < ex_date]
            if not prior:
                raise ValueError("dividend has no prior bar to derive its adjustment factor")
            prior_close = prior[-1].close
            if action.cash_amount >= prior_close:
                raise ValueError("dividend cash amount must be below the prior close")
            factor = (prior_close - action.cash_amount) / prior_close
            known.append((ex_date, factor, Decimal(1)))
        else:
            raise ValueError(f"unsupported corporate action type for price adjustment: {action_kind}")

    adjusted: list[AdjustedBar] = []
    for bar in rows:
        price_factor = Decimal(1)
        volume_factor = Decimal(1)
        for ex_date, split_price, split_volume in known:
            if bar.traded_on < ex_date:
                price_factor *= split_price
                volume_factor *= split_volume
        adjusted.append(
            AdjustedBar(
                traded_on=bar.traded_on,
                close_raw=bar.close,
                close_adjusted=bar.close * price_factor,
                volume_raw=bar.volume,
                volume_adjusted=bar.volume * volume_factor,
                adjustment_factor=price_factor,
            )
        )
    return tuple(adjusted)


def simple_returns(series: Sequence[AdjustedBar]) -> tuple[Decimal, ...]:
    """Consecutive close-to-close returns of an adjusted series."""
    return tuple(
        (current.close_adjusted - previous.close_adjusted) / previous.close_adjusted
        for previous, current in zip(series, series[1:], strict=False)
    )
