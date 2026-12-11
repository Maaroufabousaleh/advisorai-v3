"""Native Hamilton feature graph over frozen bars (cutoff-safe at ``as_of``).

Hamilton resolves each function below by parameter name.  The single entry
point is :func:`eligible_bars`: only bars that *closed strictly before*
``as_of`` and were *available at or before* ``as_of`` enter every downstream
feature, so a later/mutated future bar cannot change features at ``as_of``.
"""

from __future__ import annotations

import math
import statistics
from dataclasses import dataclass
from datetime import datetime

from advisorai.lake.point_in_time import PointInTimeViolation

FEATURE_NAMES: tuple[str, ...] = (
    "bar_count",
    "last_close",
    "lagged_close",
    "return_1",
    "rolling_mean_3",
    "momentum_3",
    "rolling_volatility_3",
)

@dataclass(frozen=True, slots=True)
class FrozenBar:
    """One frozen bar: close time, close price, first-availability time."""

    close_time: datetime
    close: float
    available_at: datetime

    def __post_init__(self) -> None:
        for name, value in (("close_time", self.close_time), ("available_at", self.available_at)):
            if value.tzinfo is None or value.utcoffset() is None:
                raise ValueError(f"FrozenBar.{name} must include a timezone")
        if not math.isfinite(self.close) or self.close <= 0:
            raise ValueError("FrozenBar.close must be finite and positive")


def _require_as_of(as_of: datetime) -> datetime:
    if as_of.tzinfo is None or as_of.utcoffset() is None:
        raise ValueError("as_of cutoff must include a timezone")
    return as_of


def eligible_bars(bars: tuple, as_of: datetime) -> tuple:
    """Bars closed < ``as_of`` and available <= ``as_of``, sorted by close."""
    cutoff = _require_as_of(as_of)
    eligible = tuple(
        sorted(
            (b for b in bars if b.close_time < cutoff and b.available_at <= cutoff),
            key=lambda b: b.close_time,
        )
    )
    if len({b.close_time for b in eligible}) != len(eligible):
        raise PointInTimeViolation("duplicate bar close_time in frozen bars")
    return eligible


def eligible_closes(eligible_bars: tuple) -> tuple:
    return tuple(bar.close for bar in eligible_bars)


def bar_count(eligible_bars: tuple) -> int:
    return len(eligible_bars)


def _require(count: int, closes: tuple) -> None:
    if len(closes) < count:
        raise PointInTimeViolation(
            f"insufficient eligible bars at cutoff: need {count}, have {len(closes)}"
        )


def last_close(eligible_closes: tuple) -> float:
    _require(1, eligible_closes)
    return eligible_closes[-1]


def lagged_close(eligible_closes: tuple) -> float:
    """Close of the bar immediately before the last eligible bar."""
    _require(2, eligible_closes)
    return eligible_closes[-2]


def returns_1(eligible_closes: tuple) -> tuple:
    _require(2, eligible_closes)
    return tuple(
        eligible_closes[i] / eligible_closes[i - 1] - 1.0
        for i in range(1, len(eligible_closes))
    )


def return_1(last_close: float, lagged_close: float) -> float:
    return last_close / lagged_close - 1.0


def rolling_mean_3(eligible_closes: tuple) -> float:
    _require(3, eligible_closes)
    return statistics.fmean(eligible_closes[-3:])


def momentum_3(eligible_closes: tuple) -> float:
    _require(4, eligible_closes)
    return eligible_closes[-1] / eligible_closes[-4] - 1.0


def rolling_volatility_3(returns_1: tuple) -> float:
    _require(3, returns_1)
    return statistics.pstdev(returns_1[-3:])
