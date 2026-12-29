"""Storage usage metrics, forecast, and alerts (slice S12).

Recorder: one ``storage_usage_daily`` ledger event per (UTC day, S1
category), appended to the existing ``SqliteLedgers`` under the additive
``storage`` namespace. Byte figures come from the S0 state-root walk
(``walk_storage`` / ``classify_storage_category`` in ``state_root.py``);
the recorder itself performs no walk unless ``record_from_state_root``
is used, and hashing of file contents is never needed for byte totals.

Forecast: a pure function over a recorded sample series. The growth
rate is the endpoint (first-to-last) linear rate — exact for a linear
series, which is the planning model of inventory section 2. With fewer
than two samples at distinct times the forecast is explicitly
``unknown``: no rate and no days are ever fabricated. Observed facts
(already over budget / reserve already breached) are reported as
0 days even with one sample, because those are measurements, not
projections.

Alerts: threshold crossings of the projected days-to-budget /
days-to-reserve are routed through the existing governance
notification machinery (``NotificationRouter`` +
``NotificationDeduplicator``). The router's deduplicator suppresses a
repeat of the same identity indefinitely, so this module owns the
time dimension: an alert identity re-fires at most once per
``dedup_window`` while the condition persists (the deduplicator entry
is cleared when the window lapses), and a severity escalation
(warning -> critical) always fires immediately.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from advisorai.governance.hashing import canonical_sha256
from advisorai.governance.notifications import (
    NotificationClass,
    NotificationDeduplicator,
    NotificationPriority,
    NotificationRequest,
    NotificationRouter,
    NotificationTransport,
)
from advisorai.ledger.sqlite import LedgerEvent, LedgerNamespace, SqliteLedgers
from advisorai.resources.state_root import StateRootResolution, walk_storage
from advisorai.resources.storage_budget import STORAGE_CATEGORIES, StorageBudgetConfig

USAGE_EVENT_TYPE = "storage_usage_daily"
SECONDS_PER_DAY = 86_400.0
POLICY_ID = "storage-usage-metrics"
POLICY_VERSION = "v1"


class StorageUsageError(RuntimeError):
    """A recorded usage event is malformed; history cannot be trusted."""


def _aware(value: datetime, field_name: str) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field_name} must include a timezone")
    return value.astimezone(UTC)


@dataclass(frozen=True, slots=True)
class UsageSample:
    """One measured per-category byte total at one instant."""

    category: str
    captured_at: datetime
    bytes: int
    files: int | None = None
    disk_total_bytes: int | None = None
    disk_free_bytes: int | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "captured_at", _aware(self.captured_at, "captured_at"))
        if not self.category.strip():
            raise ValueError("category must not be blank")
        for name in ("bytes", "files", "disk_total_bytes", "disk_free_bytes"):
            value = getattr(self, name)
            if value is not None and (
                isinstance(value, bool) or not isinstance(value, int) or value < 0
            ):
                raise ValueError(f"{name} must be a non-negative int or None")


# ---------------------------------------------------------------- recorder


def record_usage_samples(
    ledgers: SqliteLedgers,
    samples: Sequence[UsageSample],
    *,
    day: date | None = None,
) -> tuple[LedgerEvent, ...]:
    """Append one daily usage event per sample, idempotent per day/category.

    Idempotency key is ``storage-usage:<UTC day>:<category>``. Re-recording
    the identical snapshot returns the prior event; recording *different*
    bytes for an already-recorded day raises the ledger's
    ``IdempotencyConflict`` rather than silently overwriting history —
    a daily snapshot, once taken, is immutable.
    """
    events: list[LedgerEvent] = []
    seen: set[str] = set()
    for sample in samples:
        sample_day = day or sample.captured_at.date()
        if sample.category in seen:
            raise ValueError(f"duplicate category in one snapshot: {sample.category!r}")
        seen.add(sample.category)
        payload: dict[str, object] = {
            "category": sample.category,
            "day": sample_day.isoformat(),
            "bytes": sample.bytes,
            "files": sample.files,
            "disk_total_bytes": sample.disk_total_bytes,
            "disk_free_bytes": sample.disk_free_bytes,
            "source": "state_root_walk",
        }
        events.append(
            ledgers.append(
                LedgerEvent(
                    namespace=LedgerNamespace.STORAGE,
                    event_type=USAGE_EVENT_TYPE,
                    idempotency_key=f"storage-usage:{sample_day.isoformat()}:{sample.category}",
                    occurred_at=sample.captured_at,
                    payload=payload,
                )
            )
        )
    return tuple(events)


def samples_from_walk(
    root: Path,
    *,
    resolution: StateRootResolution | None = None,
    captured_at: datetime | None = None,
    hash_duplicates: bool = False,
) -> tuple[UsageSample, ...]:
    """Measure ``root`` read-only (S0 walker) and return per-category samples.

    Emits a zero sample for every S1 category absent from the walk so the
    daily series is continuous, plus any non-S1 category the walker found
    (e.g. ``other``). Hashing is off by default: byte totals do not need it.
    """
    report = walk_storage(
        Path(root), resolution=resolution, hash_duplicates=hash_duplicates
    )
    captured = _aware(captured_at or datetime.now(UTC), "captured_at")
    samples: list[UsageSample] = []
    for category in STORAGE_CATEGORIES:
        bucket = report.categories.get(category, {"bytes": 0, "files": 0})
        samples.append(
            UsageSample(
                category=category,
                captured_at=captured,
                bytes=int(bucket["bytes"]),
                files=int(bucket["files"]),
                disk_total_bytes=report.disk_total_bytes,
                disk_free_bytes=report.disk_free_bytes,
            )
        )
    for category in sorted(set(report.categories) - set(STORAGE_CATEGORIES)):
        bucket = report.categories[category]
        samples.append(
            UsageSample(
                category=category,
                captured_at=captured,
                bytes=int(bucket["bytes"]),
                files=int(bucket["files"]),
                disk_total_bytes=report.disk_total_bytes,
                disk_free_bytes=report.disk_free_bytes,
            )
        )
    return tuple(samples)


def record_from_state_root(
    ledgers: SqliteLedgers,
    root: Path,
    *,
    resolution: StateRootResolution | None = None,
    captured_at: datetime | None = None,
    hash_duplicates: bool = False,
) -> tuple[LedgerEvent, ...]:
    """Walk ``root`` read-only and append today's per-category usage events."""
    samples = samples_from_walk(
        root,
        resolution=resolution,
        captured_at=captured_at,
        hash_duplicates=hash_duplicates,
    )
    return record_usage_samples(ledgers, samples)


def load_usage_history(
    ledgers: SqliteLedgers,
) -> dict[str, tuple[UsageSample, ...]]:
    """Rebuild per-category sample series (oldest first) from ledger events."""
    by_category: dict[str, list[UsageSample]] = {}
    for event in ledgers.events(LedgerNamespace.STORAGE):
        if event.event_type != USAGE_EVENT_TYPE:
            continue
        payload = event.payload
        try:
            category = str(payload["category"])
            day = date.fromisoformat(str(payload["day"]))
            sample_bytes = payload["bytes"]
            files = payload.get("files")
            disk_total = payload.get("disk_total_bytes")
            disk_free = payload.get("disk_free_bytes")
            if isinstance(sample_bytes, bool) or not isinstance(sample_bytes, int):
                raise TypeError("bytes must be an int")
            for optional in (files, disk_total, disk_free):
                if optional is not None and (
                    isinstance(optional, bool) or not isinstance(optional, int)
                ):
                    raise TypeError("optional byte fields must be int or null")
        except (KeyError, TypeError, ValueError) as exc:
            raise StorageUsageError(
                f"malformed {USAGE_EVENT_TYPE} event {event.idempotency_key!r}: {exc}"
            ) from exc
        by_category.setdefault(category, []).append(
            UsageSample(
                category=category,
                captured_at=datetime(day.year, day.month, day.day, tzinfo=UTC),
                bytes=sample_bytes,
                files=files,
                disk_total_bytes=disk_total,
                disk_free_bytes=disk_free,
            )
        )
    return {
        category: tuple(sorted(samples, key=lambda s: s.captured_at))
        for category, samples in sorted(by_category.items())
    }


def total_series(
    history: Mapping[str, Sequence[UsageSample]],
) -> tuple[UsageSample, ...]:
    """Sum per-category series into one total-bytes series, by capture day."""
    by_day: dict[datetime, int] = {}
    free_by_day: dict[datetime, int | None] = {}
    for samples in history.values():
        for sample in samples:
            by_day[sample.captured_at] = by_day.get(sample.captured_at, 0) + sample.bytes
            if free_by_day.get(sample.captured_at) is None:
                free_by_day[sample.captured_at] = sample.disk_free_bytes
    return tuple(
        UsageSample(
            category="total",
            captured_at=stamp,
            bytes=by_day[stamp],
            disk_free_bytes=free_by_day[stamp],
        )
        for stamp in sorted(by_day)
    )


# ----------------------------------------------------------------- forecast


@dataclass(frozen=True, slots=True)
class StorageForecast:
    """Pure projection result; ``unknown`` never carries fabricated days."""

    category: str
    status: str  # unknown | projected | already_exceeded | not_growing
    samples_used: int
    current_bytes: int | None
    budget_bytes: int
    rate_bytes_per_day: float | None
    days_to_budget: float | None
    days_to_reserve: float | None
    reserve_bytes: int | None
    disk_free_bytes: int | None
    reason: str

    @property
    def known(self) -> bool:
        return self.status != "unknown"

    @property
    def horizon_days(self) -> float | None:
        """Earliest projected horizon (budget or reserve), if any."""
        candidates = [
            d for d in (self.days_to_budget, self.days_to_reserve) if d is not None
        ]
        return min(candidates) if candidates else None

    def to_dict(self) -> dict[str, object]:
        return {
            "category": self.category,
            "status": self.status,
            "samples_used": self.samples_used,
            "current_bytes": self.current_bytes,
            "budget_bytes": self.budget_bytes,
            "rate_bytes_per_day": self.rate_bytes_per_day,
            "days_to_budget": self.days_to_budget,
            "days_to_reserve": self.days_to_reserve,
            "reserve_bytes": self.reserve_bytes,
            "disk_free_bytes": self.disk_free_bytes,
            "reason": self.reason,
        }


def forecast_usage(
    samples: Sequence[UsageSample],
    *,
    budget_bytes: int,
    reserve_bytes: int | None = None,
    disk_free_bytes: int | None = None,
) -> StorageForecast:
    """Project days-to-budget / days-to-reserve at the observed linear rate.

    Rate = (last - first bytes) / elapsed days over the series. Fewer
    than two samples, or samples sharing one instant, yield
    ``status="unknown"`` with no rate/days — except observed breaches
    (current >= budget, or free <= reserve), which report 0 days.
    """
    if isinstance(budget_bytes, bool) or budget_bytes <= 0:
        raise ValueError("budget_bytes must be a positive int")
    ordered = sorted(samples, key=lambda s: s.captured_at)
    if disk_free_bytes is None and ordered:
        disk_free_bytes = ordered[-1].disk_free_bytes
    if not ordered:
        return StorageForecast(
            category="unknown",
            status="unknown",
            samples_used=0,
            current_bytes=None,
            budget_bytes=budget_bytes,
            rate_bytes_per_day=None,
            days_to_budget=None,
            days_to_reserve=None,
            reserve_bytes=reserve_bytes,
            disk_free_bytes=disk_free_bytes,
            reason="insufficient_history:no_samples",
        )
    category = ordered[-1].category
    current = ordered[-1].bytes
    over_budget = current >= budget_bytes
    reserve_breached = (
        reserve_bytes is not None
        and disk_free_bytes is not None
        and disk_free_bytes <= reserve_bytes
    )
    rate: float | None = None
    reason = ""
    if len(ordered) < 2:
        reason = "insufficient_history:one_sample"
    else:
        elapsed_days = (ordered[-1].captured_at - ordered[0].captured_at).total_seconds() / SECONDS_PER_DAY
        if elapsed_days <= 0:
            reason = "insufficient_history:no_elapsed_time"
        else:
            rate = (ordered[-1].bytes - ordered[0].bytes) / elapsed_days

    days_to_budget: float | None = None
    days_to_reserve: float | None = None
    if over_budget:
        days_to_budget = 0.0
    elif rate is not None and rate > 0:
        days_to_budget = (budget_bytes - current) / rate
    if reserve_bytes is not None and disk_free_bytes is not None:
        if reserve_breached:
            days_to_reserve = 0.0
        elif rate is not None and rate > 0:
            days_to_reserve = (disk_free_bytes - reserve_bytes) / rate

    breached = over_budget or reserve_breached
    if breached:
        status = "already_exceeded"
        if not reason:
            reason = "already_exceeded"
    elif rate is None:
        status = "unknown"
    elif rate <= 0:
        status = "not_growing"
        reason = "not_growing_at_current_rate"
    else:
        status = "projected"
        reason = "linear_rate_first_to_last_sample"
    return StorageForecast(
        category=category,
        status=status,
        samples_used=len(ordered),
        current_bytes=current,
        budget_bytes=budget_bytes,
        rate_bytes_per_day=rate,
        days_to_budget=days_to_budget,
        days_to_reserve=days_to_reserve,
        reserve_bytes=reserve_bytes,
        disk_free_bytes=disk_free_bytes,
        reason=reason,
    )


def forecast_all(
    history: Mapping[str, Sequence[UsageSample]],
    config: StorageBudgetConfig,
) -> dict[str, StorageForecast]:
    """Forecast every recorded category against its S1 cap, plus ``total``."""
    forecasts: dict[str, StorageForecast] = {}
    for category, samples in sorted(history.items()):
        forecasts[category] = forecast_usage(
            samples,
            budget_bytes=config.category_bytes.get(category, config.total_bytes),
            reserve_bytes=config.reserve_bytes,
        )
    forecasts["total"] = forecast_usage(
        total_series(history),
        budget_bytes=config.total_bytes,
        reserve_bytes=config.reserve_bytes,
    )
    return forecasts


# ------------------------------------------------------------------- alerts


@dataclass(frozen=True)
class StorageAlertConfig:
    """Thresholds (projected days) and the re-alert dedup window."""

    warn_days: float = 30.0
    critical_days: float = 7.0
    dedup_window: timedelta = timedelta(days=7)

    def __post_init__(self) -> None:
        if not (math.isfinite(self.warn_days) and math.isfinite(self.critical_days)):
            raise ValueError("warn/critical days must be finite")
        if not (0 <= self.critical_days < self.warn_days):
            raise ValueError("require 0 <= critical_days < warn_days")
        if self.dedup_window < timedelta(0):
            raise ValueError("dedup_window must not be negative")

    @classmethod
    def from_mapping(cls, payload: Mapping[str, object]) -> StorageAlertConfig:
        document: Mapping[str, object] = payload
        block = payload.get("usage_metrics")
        if isinstance(block, Mapping):
            document = block
        allowed = {"warn_days", "critical_days", "dedup_window_hours", "dedup_window_days"}
        unknown = set(document) - allowed
        if unknown:
            raise ValueError(f"unknown usage_metrics keys: {sorted(unknown)}")
        kwargs: dict[str, object] = {}
        if "warn_days" in document:
            kwargs["warn_days"] = float(document["warn_days"])  # type: ignore[arg-type]
        if "critical_days" in document:
            kwargs["critical_days"] = float(document["critical_days"])  # type: ignore[arg-type]
        if "dedup_window_hours" in document:
            kwargs["dedup_window"] = timedelta(
                hours=float(document["dedup_window_hours"])  # type: ignore[arg-type]
            )
        elif "dedup_window_days" in document:
            kwargs["dedup_window"] = timedelta(
                days=float(document["dedup_window_days"])  # type: ignore[arg-type]
            )
        return cls(**kwargs)  # type: ignore[arg-type]

    @classmethod
    def from_yaml(cls, path: Path) -> StorageAlertConfig:
        import yaml

        payload = yaml.safe_load(path.read_text(encoding="utf-8"))
        if not isinstance(payload, Mapping):
            raise ValueError(f"storage config {path} is not a mapping")
        return cls.from_mapping(payload)


def alert_level_for(
    forecast: StorageForecast, config: StorageAlertConfig
) -> str | None:
    """``critical`` / ``warning`` / None from the earliest projected horizon."""
    horizon = forecast.horizon_days
    if horizon is None:
        return None
    if horizon <= config.critical_days:
        return "critical"
    if horizon <= config.warn_days:
        return "warning"
    return None


@dataclass(frozen=True, slots=True)
class AlertOutcome:
    category: str
    level: str | None
    delivered: bool
    suppressed_reason: str | None
    notification_id: str | None
    horizon_days: float | None


@dataclass(frozen=True, slots=True)
class _FiredAlert:
    level: str
    fired_at: datetime
    dedup_key: str


class StorageAlertManager:
    """Routes forecast crossings through the governance router, window-deduped.

    Owns a ``NotificationDeduplicator`` + ``NotificationRouter`` pair (the
    existing machinery). Within ``dedup_window`` of the last alert for a
    (category, level) the repeat is suppressed by this manager; after the
    window the deduplicator entry is cleared so the router delivers the
    renewed crossing. Escalation warning -> critical uses a distinct
    identity and therefore fires immediately.
    """

    def __init__(
        self,
        transports: Iterable[NotificationTransport] = (),
        *,
        config: StorageAlertConfig | None = None,
        deduplicator: NotificationDeduplicator | None = None,
    ) -> None:
        # The manager owns router+deduplicator as a pair: a caller-supplied
        # router without access to its deduplicator could never be
        # window-cleared, so it is deliberately not accepted.
        self.config = config or StorageAlertConfig()
        self._deduplicator = deduplicator or NotificationDeduplicator()
        self._transports = tuple(transports)
        self.router = NotificationRouter(
            self._transports, deduplicator=self._deduplicator
        )
        self._fired: dict[tuple[str, str], _FiredAlert] = {}

    def _notification(
        self, forecast: StorageForecast, level: str, now: datetime
    ) -> NotificationRequest:
        critical = level == "critical"
        horizon = forecast.horizon_days
        body = (
            f"Storage category {forecast.category} projected to exhaust its "
            f"budget/reserve in {horizon:.1f} days at the current growth rate. "
            f"Current bytes: {forecast.current_bytes}; budget bytes: "
            f"{forecast.budget_bytes}; rate bytes/day: "
            f"{forecast.rate_bytes_per_day}."
        )
        return NotificationRequest(
            created_at=now,
            notification_class=(
                NotificationClass.CRITICAL_INCIDENT
                if critical
                else NotificationClass.RISK_WARNING
            ),
            priority=NotificationPriority.CRITICAL if critical else NotificationPriority.HIGH,
            # Stable identity per (category, level): variable figures live
            # in body only, so the governance dedup key stays constant.
            subject=f"Storage forecast {level}: {forecast.category}",
            body=body,
            reason_code=f"STORAGE_FORECAST_{level.upper()}",
            governed_action="STORAGE_WRITE_ADMISSION",
            policy_id=POLICY_ID,
            policy_version=POLICY_VERSION,
            policy_hash=canonical_sha256(
                {
                    "policy_id": POLICY_ID,
                    "policy_version": POLICY_VERSION,
                    "warn_days": self.config.warn_days,
                    "critical_days": self.config.critical_days,
                }
            ),
            input_snapshot_hash=canonical_sha256(forecast.to_dict()),
            evidence_refs=(f"storage-forecast:{forecast.category}:{level}",),
        )

    def evaluate(
        self,
        forecasts: Iterable[StorageForecast],
        *,
        now: datetime | None = None,
    ) -> tuple[AlertOutcome, ...]:
        """Alert on warn/critical crossings; one outcome per forecast."""
        at = _aware(now or datetime.now(UTC), "now")
        outcomes: list[AlertOutcome] = []
        routes = tuple(dict.fromkeys(t.kind for t in self._transports)) or None
        for forecast in forecasts:
            level = alert_level_for(forecast, self.config)
            if level is None:
                outcomes.append(
                    AlertOutcome(forecast.category, None, False, None, None, forecast.horizon_days)
                )
                continue
            key = (forecast.category, level)
            previous = self._fired.get(key)
            if previous is not None and at - previous.fired_at < self.config.dedup_window:
                outcomes.append(
                    AlertOutcome(
                        forecast.category,
                        level,
                        False,
                        "within_dedup_window",
                        None,
                        forecast.horizon_days,
                    )
                )
                continue
            notification = self._notification(forecast, level, at)
            if previous is not None:
                # Window lapsed: clear so the router's deduplicator lets
                # the renewed crossing through instead of suppressing it.
                self._deduplicator.clear(notification.dedup_key)
            receipts = self.router.publish(notification, routes=routes)
            self._fired[key] = _FiredAlert(level, at, notification.dedup_key)
            outcomes.append(
                AlertOutcome(
                    forecast.category,
                    level,
                    bool(receipts),
                    None if receipts else "no_receipt_from_transports",
                    str(notification.notification_id),
                    forecast.horizon_days,
                )
            )
        return tuple(outcomes)


__all__ = [
    "POLICY_ID",
    "POLICY_VERSION",
    "STORAGE_CATEGORIES",
    "USAGE_EVENT_TYPE",
    "AlertOutcome",
    "StorageAlertConfig",
    "StorageAlertManager",
    "StorageForecast",
    "StorageUsageError",
    "UsageSample",
    "alert_level_for",
    "forecast_all",
    "forecast_usage",
    "load_usage_history",
    "record_from_state_root",
    "record_usage_samples",
    "samples_from_walk",
    "total_series",
]
