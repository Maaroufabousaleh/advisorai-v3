"""S12 storage usage metrics: recorder idempotency, forecast math, alert dedup.

Synthetic only: tmp ledgers/roots, fake notification channel. No real
state root is walked here (bounded tmp fixtures instead).
"""

from datetime import UTC, datetime, timedelta

import pytest

from advisorai.governance.notifications import (
    NotificationRequest,
    TransportKind,
    TransportReceipt,
)
from advisorai.ledger import IdempotencyConflict, SqliteLedgers
from advisorai.resources import StorageBudgetConfig
from advisorai.resources.storage_budget import GIB
from advisorai.resources.storage_usage import (
    StorageAlertConfig,
    StorageAlertManager,
    UsageSample,
    forecast_usage,
    load_usage_history,
    record_from_state_root,
    record_usage_samples,
)

DAY0 = datetime(2026, 12, 20, tzinfo=UTC)


def _sample(day_offset: int, category: str, gib: float, **kw) -> UsageSample:
    return UsageSample(
        category=category,
        captured_at=DAY0 + timedelta(days=day_offset),
        bytes=int(gib * GIB),
        **kw,
    )


class FakeTransport:
    """Fake notification channel recording deliveries via the real router."""

    kind = TransportKind.DASHBOARD

    def __init__(self) -> None:
        self.notifications: list[NotificationRequest] = []

    def send_notification(self, notification: NotificationRequest) -> TransportReceipt:
        self.notifications.append(notification)
        return TransportReceipt(
            transport=self.kind,
            accepted=True,
            delivered=True,
            recorded_at=datetime.now(UTC),
            notification_id=notification.notification_id,
        )


# ------------------------------------------------------------------ recorder


def test_record_idempotent_per_day_category(tmp_path):
    ledgers = SqliteLedgers(tmp_path / "ledgers.sqlite3")
    samples = [_sample(0, "spool", 10), _sample(0, "lake", 5)]
    first = record_usage_samples(ledgers, samples)
    again = record_usage_samples(ledgers, samples)
    assert [e.event_id for e in again] == [e.event_id for e in first]
    history = load_usage_history(ledgers)
    assert len(history["spool"]) == 1
    assert history["spool"][0].bytes == 10 * GIB
    # Next day is a new event, not a conflict.
    record_usage_samples(ledgers, [_sample(1, "spool", 12)])
    assert len(load_usage_history(ledgers)["spool"]) == 2
    # Different bytes for an already-recorded day conflict, never overwrite.
    with pytest.raises(IdempotencyConflict):
        record_usage_samples(ledgers, [_sample(0, "spool", 99)])


def test_record_from_state_root_emits_all_s1_categories(tmp_path):
    root = tmp_path / "state"
    (root / "lake").mkdir(parents=True)
    (root / "lake" / "a.parquet").write_bytes(b"x" * 2048)
    (root / "spool").mkdir()
    (root / "spool" / "raw-http.jsonl").write_bytes(b"y" * 1024)
    ledgers = SqliteLedgers(tmp_path / "ledgers.sqlite3")
    record_from_state_root(ledgers, root, captured_at=DAY0)
    history = load_usage_history(ledgers)
    assert history["lake"][0].bytes == 2048
    assert history["spool"][0].bytes == 1024
    assert history["ledgers"][0].bytes == 0  # absent category: explicit zero


# ------------------------------------------------------------------ forecast


def test_forecast_exact_days_for_linear_series():
    samples = [
        _sample(0, "spool", 10, disk_free_bytes=90 * GIB),
        _sample(2, "spool", 20, disk_free_bytes=50 * GIB),
    ]
    forecast = forecast_usage(
        samples, budget_bytes=100 * GIB, reserve_bytes=10 * GIB
    )
    assert forecast.status == "projected"
    assert forecast.rate_bytes_per_day == 5 * GIB
    assert forecast.days_to_budget == 16.0  # (100-20)/5
    assert forecast.days_to_reserve == 8.0  # (50-10)/5


def test_forecast_one_sample_is_explicit_unknown():
    forecast = forecast_usage([_sample(0, "spool", 10)], budget_bytes=100 * GIB)
    assert forecast.status == "unknown"
    assert forecast.known is False
    assert forecast.rate_bytes_per_day is None
    assert forecast.days_to_budget is None
    assert "insufficient_history" in forecast.reason


def test_forecast_no_samples_and_flat_series():
    empty = forecast_usage([], budget_bytes=100 * GIB)
    assert empty.status == "unknown" and empty.current_bytes is None
    flat = forecast_usage(
        [_sample(0, "spool", 10), _sample(3, "spool", 10)], budget_bytes=100 * GIB
    )
    assert flat.status == "not_growing"
    assert flat.days_to_budget is None


def test_forecast_over_budget_is_zero_days_not_forecast():
    forecast = forecast_usage(
        [_sample(0, "spool", 90), _sample(1, "spool", 110)], budget_bytes=100 * GIB
    )
    assert forecast.status == "already_exceeded"
    assert forecast.days_to_budget == 0.0


# --------------------------------------------------------------------- alerts


def _forecast(days_offset_span=(0, 2), start_gib=10, end_gib=20, budget_gib=100):
    samples = [
        _sample(0, "spool", start_gib),
        _sample(days_offset_span[1], "spool", end_gib),
    ]
    return forecast_usage(samples, budget_bytes=budget_gib * GIB)


def test_alert_delivered_once_then_suppressed_within_window():
    fake = FakeTransport()
    manager = StorageAlertManager(
        [fake],
        config=StorageAlertConfig(
            warn_days=30, critical_days=7, dedup_window=timedelta(days=7)
        ),
    )
    # rate 5 GiB/day, 20 GiB used of 100 -> 16 days: warning crossing.
    forecast = _forecast()
    first = manager.evaluate([forecast], now=DAY0)
    assert first[0].delivered is True and first[0].level == "warning"
    assert len(fake.notifications) == 1

    second = manager.evaluate([forecast], now=DAY0 + timedelta(days=1))
    assert second[0].delivered is False
    assert second[0].suppressed_reason == "within_dedup_window"
    assert len(fake.notifications) == 1  # fake channel saw exactly one


def test_alert_refires_after_window_and_escalation_is_immediate():
    fake = FakeTransport()
    manager = StorageAlertManager(
        [fake],
        config=StorageAlertConfig(
            warn_days=30, critical_days=7, dedup_window=timedelta(days=7)
        ),
    )
    warning = _forecast()  # 16 days -> warning
    manager.evaluate([warning], now=DAY0)
    # Escalation to critical fires immediately, window notwithstanding.
    critical = forecast_usage(
        [_sample(0, "spool", 10), _sample(2, "spool", 80)], budget_bytes=100 * GIB
    )
    assert critical.days_to_budget == 20 / 35
    esc = manager.evaluate([critical], now=DAY0 + timedelta(days=1))
    assert esc[0].level == "critical" and esc[0].delivered is True
    # After the window, the renewed warning crossing alerts again.
    renewed = manager.evaluate([warning], now=DAY0 + timedelta(days=8))
    assert renewed[0].delivered is True
    assert len(fake.notifications) == 3
    # Router delivery records exist for the delivered alerts.
    assert manager.router.delivery_records


def test_no_alert_when_projection_beyond_thresholds():
    fake = FakeTransport()
    manager = StorageAlertManager([fake], config=StorageAlertConfig())
    calm = forecast_usage(
        [_sample(0, "lake", 1), _sample(10, "lake", 2)], budget_bytes=100 * GIB
    )  # 98/0.1 = 980 days
    outcomes = manager.evaluate([calm], now=DAY0)
    assert outcomes[0].level is None and outcomes[0].delivered is False
    assert fake.notifications == []


def test_budget_config_totals_from_recorded_history(tmp_path):
    ledgers = SqliteLedgers(tmp_path / "ledgers.sqlite3")
    record_usage_samples(ledgers, [_sample(0, "spool", 10), _sample(0, "lake", 40)])
    record_usage_samples(ledgers, [_sample(2, "spool", 20), _sample(2, "lake", 60)])
    from advisorai.resources.storage_usage import forecast_all

    forecasts = forecast_all(load_usage_history(ledgers), StorageBudgetConfig())
    # total: 50 -> 80 GiB over 2 days = 15 GiB/day; (100-80)/15 days.
    assert forecasts["total"].rate_bytes_per_day == 15 * GIB
    assert forecasts["total"].days_to_budget == pytest.approx(20 / 15)
