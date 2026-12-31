"""Typed read and command boundary for the AdvisorAI operator console.

The projection is deliberately small and explicit.  It can be backed by the
existing ledgers/services in production, while the default projection provides
an honest synthetic paper snapshot so the UI can be developed and reviewed
before live transports exist.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import secrets
import uuid
from collections import Counter
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation
from enum import StrEnum
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator

from advisorai.api.security import (
    AuthConfiguration,
    LoginRateLimiter,
    PasswordService,
    Principal,
    SessionStore,
    TotpService,
    configured_password_hash,
    configured_totp_secret,
)
from advisorai.config.bundles import ConfigBundleStore
from advisorai.ledger import LedgerEvent, LedgerNamespace, SqliteLedgers
from advisorai.services import DEFAULT_SERVICES


class DashboardEnvironment(StrEnum):
    PAPER_TESTNET = "paper_testnet"
    LIVE_LOCKED = "live_locked"


class SystemTone(StrEnum):
    POSITIVE = "positive"
    INFO = "info"
    WARNING = "warning"
    CRITICAL = "critical"
    NEUTRAL = "neutral"


class DashboardStatus(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    environment: DashboardEnvironment
    operating_mode: str = Field(min_length=1)
    kill_switch: str = Field(min_length=1)
    reconciliation: str = Field(min_length=1)
    data_freshness_seconds: int = Field(ge=0)
    resource_headroom_gib: float = Field(ge=0)
    last_ledger_event_at: datetime
    api_state: str = Field(min_length=1)
    synthetic: bool = False

    @model_validator(mode="after")
    def require_aware_ledger_time(self) -> DashboardStatus:
        if (
            self.last_ledger_event_at.tzinfo is None
            or self.last_ledger_event_at.utcoffset() is None
        ):
            raise ValueError("dashboard ledger timestamps must include a timezone")
        return self


class DashboardMetric(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    key: str = Field(min_length=1)
    label: str = Field(min_length=1)
    value: str = Field(min_length=1)
    delta: str = Field(min_length=1)
    detail: str = Field(min_length=1)
    tone: SystemTone


class EquityPoint(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    at: datetime
    value: float


class ExposureRow(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    instrument: str = Field(min_length=1)
    asset_class: str = Field(min_length=1)
    side: str = Field(min_length=1)
    notional: str = Field(min_length=1)
    weight: str = Field(min_length=1)
    pnl: str = Field(min_length=1)
    tone: SystemTone
    mark: str = Field(min_length=1)


class PaperOrderView(BaseModel):
    """One paper order with its terminal lifecycle state from the ledger."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    order_id: str = Field(min_length=1)
    instrument: str = Field(min_length=1)
    side: str = Field(min_length=1)
    quantity: str = Field(min_length=1)
    state: str = Field(min_length=1)
    idempotency_key: str = Field(min_length=1)
    tone: SystemTone


class PaperFillView(BaseModel):
    """One paper fill linked to its order by exact ID."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    fill_id: str = Field(min_length=1)
    order_id: str = Field(min_length=1)
    quantity: str = Field(min_length=1)
    price: str = Field(min_length=1)
    tone: SystemTone


class StrategyComparisonView(BaseModel):
    """Baseline vs challenger on shared recorded slices. Read-only evidence."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    baseline_subject: str = Field(min_length=1)
    challenger_subject: str = Field(min_length=1)
    baseline_utility: str = Field(min_length=1)
    challenger_utility: str = Field(min_length=1)
    delta_utility: str = Field(min_length=1)
    shared_slices: int = Field(ge=0)
    verdict: str = Field(min_length=1)
    beats_no_trade: bool = False
    expiry_action: str = Field(default="none", min_length=1)
    tone: SystemTone


class TraceLinkView(BaseModel):
    """One source-to-decision-to-outcome chain link, joined by exact IDs."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    mission_id: str = Field(min_length=1)
    snapshot_id: str = Field(min_length=1)
    proposal_stance: str = Field(min_length=1)
    abstained: bool = False
    risk_outcome: str = Field(default="unknown", min_length=1)
    order_ids: tuple[str, ...] = ()
    fill_ids: tuple[str, ...] = ()
    reconciled: bool = False
    outcome_recorded: bool = False
    net_utility: str = Field(default="not recorded", min_length=1)
    tone: SystemTone


class PerformanceSliceView(BaseModel):
    """One paper performance slice with review flags. Read-only."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    asset: str = Field(min_length=1)
    regime: str = Field(min_length=1)
    horizon: str = Field(min_length=1)
    samples: int = Field(ge=0)
    total_utility: str = Field(min_length=1)
    mean_utility: str = Field(min_length=1)
    win_rate: str = Field(min_length=1)
    max_drawdown: str = Field(min_length=1)
    total_cost: str = Field(min_length=1)
    expiry_action: str = Field(default="none", min_length=1)
    tone: SystemTone


class RiskLimitView(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    key: str = Field(min_length=1)
    label: str = Field(min_length=1)
    used: str = Field(min_length=1)
    limit: str = Field(min_length=1)
    utilization_pct: int = Field(ge=0, le=100)
    state: str = Field(min_length=1)
    policy: str = Field(min_length=1)


class DataQualityView(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    dataset: str = Field(min_length=1)
    freshness: str = Field(min_length=1)
    observations: str = Field(min_length=1)
    source_families: str = Field(min_length=1)
    state: str = Field(min_length=1)
    tone: SystemTone
    finding: str = Field(min_length=1)


class SourceHealthView(BaseModel):
    """Read-only projection of the latest Phase-3 source-health snapshot."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    source_id: str = Field(min_length=1)
    symbol: str = Field(min_length=1)
    state: str = Field(min_length=1)
    last_event_age_seconds: float | None = Field(default=None, ge=0)
    freshness: str = Field(min_length=1)
    reconnect_count: int = Field(default=0, ge=0)
    sequence_gap_count: int = Field(default=0, ge=0)
    disagreement_state: str = Field(min_length=1)
    snapshot_recovery_state: str = Field(min_length=1)
    failure_classes: tuple[str, ...] = ()
    failure_layers: tuple[str, ...] = ()
    actual_provider_identity: str = Field(min_length=1)
    fail_closed: bool


class SecFactView(BaseModel):
    """One SEC company-fact row projected for operator inspection.

    ``first_available_at`` is the point-in-time availability timestamp (SEC
    acceptance time, or the flagged end-of-filed-date fallback). Filing body
    text stays link-only; only numeric facts and source links are displayed.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    ticker: str = Field(min_length=1)
    concept: str = Field(min_length=1)
    taxonomy: str = Field(min_length=1)
    unit: str = Field(min_length=1)
    value: str = Field(min_length=1)
    period_end: str = Field(min_length=1)
    effective_at: datetime
    published_at: datetime
    first_available_at: datetime
    accession_number: str = Field(min_length=1)
    form: str = Field(min_length=1)
    fiscal_year: int | None = None
    fiscal_period: str | None = None
    frame: str | None = None
    vintage: str = Field(min_length=1)
    acceptance_filing_date_fallback: bool
    restated_period: bool = False
    previous_accession_number: str | None = None
    value_changed_from_previous: bool | None = None
    source_url: str = Field(min_length=1)
    filing_index_url: str | None = None


class SecFactsView(BaseModel):
    """Hash-verified SEC company-facts snapshot projected for operators."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    ticker: str = Field(min_length=1)
    cik: str = Field(min_length=1)
    taxonomy: str = Field(min_length=1)
    concept: str = Field(min_length=1)
    unit: str = Field(min_length=1)
    source: str = Field(min_length=1)
    source_url: str = Field(min_length=1)
    acceptance_source_url: str = Field(min_length=1)
    retrieved_at: datetime
    normalized_sha256: str = Field(min_length=64, max_length=64)
    raw_sha256: str | None = None
    submissions_raw_sha256: str | None = None
    fact_count: int = Field(ge=0)
    rendered_fact_count: int = Field(ge=0)
    duplicate_rows_skipped: int = Field(ge=0)
    view_duplicate_rows_skipped: int = Field(ge=0)
    unusable_rows_skipped: int = Field(ge=0)
    acceptance_fallback_count: int = Field(ge=0)
    forms: dict[str, int] = Field(default_factory=dict)
    earliest_published_at: datetime | None = None
    latest_published_at: datetime | None = None
    period_end_range: tuple[str, str] | None = None
    restated_period_count: int = Field(ge=0)
    restated_periods: tuple[str, ...] = ()
    max_gap_days: float | None = None
    max_gap_between: tuple[str, str] | None = None
    coverage_note: str = Field(min_length=1)
    display_rights: str = Field(min_length=1)
    facts: tuple[SecFactView, ...]


class IncidentView(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    incident_id: str = Field(min_length=1)
    severity: str = Field(min_length=1)
    summary: str = Field(min_length=1)
    owner: str = Field(min_length=1)
    status: str = Field(min_length=1)
    opened: str = Field(min_length=1)
    tone: SystemTone


class MissionView(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    mission_id: str = Field(min_length=1)
    title: str = Field(min_length=1)
    mode: str = Field(min_length=1)
    state: str = Field(min_length=1)
    evidence: str = Field(min_length=1)
    confidence: str = Field(min_length=1)
    expires: str = Field(min_length=1)
    dissent: str = Field(min_length=1)
    tone: SystemTone


class SessionLifecycleView(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    session_id: str = Field(min_length=1)
    recovery_classification: str = Field(min_length=1)
    recovery_mode: str = Field(min_length=1)
    venue_profile: str = Field(default="unknown", min_length=1)
    scenario: str = Field(default="unknown", min_length=1)
    open_leases: int = Field(ge=0)
    checkpoints: int = Field(ge=0)
    data_gaps: int = Field(ge=0)
    backfilled_gaps: int = Field(ge=0)
    tone: SystemTone


class SessionTraceView(BaseModel):
    """One I9 session trace projected from the TraceStore (read-only).

    Session fields (session_id, cycle cutoffs, checkpoint hash, outcome)
    are read from the trace ``fields`` dict when the writer recorded them;
    absent fields project as None, never synthesized.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    trace_id: str = Field(min_length=1)
    at: datetime
    component: str = Field(min_length=1)
    event: str = Field(min_length=1)
    severity: str = Field(min_length=1)
    mission_id: str | None = None
    config_hash: str | None = None
    session_id: str | None = None
    cycle_cutoffs: tuple[datetime, ...] = ()
    checkpoint_hash: str | None = None
    outcome: str | None = None
    tone: SystemTone


class ResearchActivityView(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    decisions_recorded: int = Field(ge=0)
    outcomes_recorded: int = Field(ge=0)
    problems_open: int = Field(ge=0)
    replays_passed: int = Field(ge=0)
    proposals_recorded: int = Field(ge=0)
    proposals_abstained: int = Field(ge=0)
    tone: SystemTone


class ResearchRecordView(BaseModel):
    """One immutable research artifact projected for operator inspection."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    artifact_id: str = Field(min_length=1)
    record_type: str = Field(min_length=1)
    summary: str = Field(min_length=1)
    approved: bool | None = None
    payload: dict[str, Any] = Field(default_factory=dict)


class ServiceView(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    name: str = Field(min_length=1)
    kind: str = Field(min_length=1)
    state: str = Field(min_length=1)
    owns: str = Field(min_length=1)
    latency: str = Field(min_length=1)
    tone: SystemTone


class AuditEventView(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    event_id: str = Field(min_length=1)
    at: datetime
    actor: str = Field(min_length=1)
    event_type: str = Field(min_length=1)
    summary: str = Field(min_length=1)
    hash: str = Field(min_length=12)
    tone: SystemTone


class LedgerChainView(BaseModel):
    """Hash-chained tamper-evidence attestation over the ledgers."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    total_events: int = Field(ge=0)
    chain_hash: str = Field(min_length=64, max_length=64)
    chains: tuple[dict[str, str], ...] = ()
    tone: SystemTone


class LiveReadinessView(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    state: str = Field(min_length=1)
    passed_checks: int = Field(ge=0)
    total_checks: int = Field(ge=1)
    blockers: tuple[str, ...] = ()
    approval: str = Field(min_length=1)


class DashboardOverview(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_version: str = "dashboard.v1"
    as_of: datetime
    environment: DashboardEnvironment
    synthetic: bool
    status: DashboardStatus
    metrics: tuple[DashboardMetric, ...]
    equity_curve: tuple[EquityPoint, ...]
    exposures: tuple[ExposureRow, ...]
    risk_limits: tuple[RiskLimitView, ...]
    data_quality: tuple[DataQualityView, ...]
    incidents: tuple[IncidentView, ...]
    missions: tuple[MissionView, ...]
    services: tuple[ServiceView, ...]
    audit: tuple[AuditEventView, ...]
    live_readiness: LiveReadinessView
    source_health: tuple[SourceHealthView, ...] = ()
    sessions: tuple[SessionLifecycleView, ...] = ()
    research: ResearchActivityView | None = None

    @model_validator(mode="after")
    def require_aware_as_of(self) -> DashboardOverview:
        if self.as_of.tzinfo is None or self.as_of.utcoffset() is None:
            raise ValueError("dashboard as_of must include a timezone")
        return self


class CommandKind(StrEnum):
    HALT_PAPER = "halt_paper"
    RESUME_PAPER = "resume_paper"
    SET_MODE = "set_mode"
    PROPOSE_CONFIG = "propose_config"
    ROLLBACK_CONFIG = "rollback_config"
    REFRESH_DATA = "refresh_data"


class DashboardCommandRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    command: CommandKind
    idempotency_key: str = Field(min_length=12, max_length=128)
    reason: str = Field(min_length=3, max_length=500)
    confirmed: bool = False
    step_up_token: str | None = Field(default=None, min_length=8, max_length=256)
    requested_mode: str | None = Field(default=None, min_length=1, max_length=32)
    config_patch: dict[str, str] | None = None

    @model_validator(mode="after")
    def validate_command_scope(self) -> DashboardCommandRequest:
        if self.command is CommandKind.SET_MODE and self.requested_mode is None:
            raise ValueError("set_mode requires requested_mode")
        if self.command is CommandKind.PROPOSE_CONFIG and not self.config_patch:
            raise ValueError("propose_config requires a non-empty config_patch")
        if self.command is CommandKind.ROLLBACK_CONFIG and not (
            self.config_patch and self.config_patch.get("content_hash", "").strip()
        ):
            raise ValueError("rollback_config requires config_patch.content_hash")
        if (
            self.command
            in {
                CommandKind.HALT_PAPER,
                CommandKind.RESUME_PAPER,
                CommandKind.SET_MODE,
                CommandKind.PROPOSE_CONFIG,
                CommandKind.ROLLBACK_CONFIG,
            }
            and not self.confirmed
        ):
            raise ValueError("sensitive dashboard commands require explicit confirmation")
        if (
            self.command
            in {
                CommandKind.HALT_PAPER,
                CommandKind.RESUME_PAPER,
                CommandKind.SET_MODE,
                CommandKind.PROPOSE_CONFIG,
                CommandKind.ROLLBACK_CONFIG,
            }
            and not self.step_up_token
        ):
            raise ValueError("this command requires a recent step-up authentication token")
        return self

    @property
    def requires_step_up(self) -> bool:
        return self.command in {
            CommandKind.HALT_PAPER,
            CommandKind.RESUME_PAPER,
            CommandKind.SET_MODE,
            CommandKind.PROPOSE_CONFIG,
            CommandKind.ROLLBACK_CONFIG,
        }


class CommandReceipt(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    command_id: str = Field(min_length=1)
    command: CommandKind
    status: str = Field(min_length=1)
    message: str = Field(min_length=1)
    accepted_at: datetime
    safe_state: str = Field(min_length=1)
    audit_event_id: str = Field(min_length=1)
    requested_mode: str | None = None
    config_patch: dict[str, str] | None = None
    config_hash: str | None = None


def _hash_event(event_type: str, summary: str, at: datetime) -> str:
    return hashlib.sha256(f"{event_type}:{summary}:{at.isoformat()}".encode()).hexdigest()


def _event(
    *, event_id: str, at: datetime, actor: str, event_type: str, summary: str, tone: SystemTone
) -> AuditEventView:
    return AuditEventView(
        event_id=event_id,
        at=at,
        actor=actor,
        event_type=event_type,
        summary=summary,
        hash=_hash_event(event_type, summary, at),
        tone=tone,
    )


def build_demo_overview(now: datetime | None = None) -> DashboardOverview:
    """Return clearly-labelled synthetic state for local UI development."""

    current = now or datetime.now(UTC)
    curve_values = (100_000, 100_420, 100_180, 100_760, 101_120, 100_940, 101_360, 101_690)
    curve = tuple(
        EquityPoint(at=current - timedelta(hours=(len(curve_values) - index) * 3), value=value)
        for index, value in enumerate(curve_values)
    )

    audit = (
        _event(
            event_id="evt-9f3a",
            at=current - timedelta(seconds=14),
            actor="system",
            event_type="risk_snapshot",
            summary="Risk snapshot validated against risk-v3-core-v1",
            tone=SystemTone.POSITIVE,
        ),
        _event(
            event_id="evt-71c2",
            at=current - timedelta(minutes=3),
            actor="collector-node",
            event_type="quality_finding",
            summary="Macro vintage check pending; no trading impact",
            tone=SystemTone.WARNING,
        ),
        _event(
            event_id="evt-42bd",
            at=current - timedelta(minutes=9),
            actor="owner",
            event_type="mission_reviewed",
            summary="Standard mode council reviewed BTC/USDT state",
            tone=SystemTone.INFO,
        ),
    )
    return DashboardOverview(
        as_of=current,
        environment=DashboardEnvironment.PAPER_TESTNET,
        synthetic=True,
        status=DashboardStatus(
            environment=DashboardEnvironment.PAPER_TESTNET,
            operating_mode="standard",
            kill_switch="armed",
            reconciliation="clean",
            data_freshness_seconds=4,
            resource_headroom_gib=2.3,
            last_ledger_event_at=current - timedelta(seconds=14),
            api_state="healthy",
            synthetic=True,
        ),
        metrics=(
            DashboardMetric(
                key="nav",
                label="Net liquidation",
                value="$101,690.00",
                delta="+$1,690 / +1.69%",
                detail="Since paper baseline",
                tone=SystemTone.POSITIVE,
            ),
            DashboardMetric(
                key="pnl",
                label="Session P&L",
                value="+$428.16",
                delta="+0.42%",
                detail="Mark-to-market",
                tone=SystemTone.POSITIVE,
            ),
            DashboardMetric(
                key="gross",
                label="Gross exposure",
                value="$42,780",
                delta="42.1% of NAV",
                detail="Hard limit $100,000",
                tone=SystemTone.INFO,
            ),
            DashboardMetric(
                key="headroom",
                label="Risk headroom",
                value="57.9%",
                delta="All checks green",
                detail="Policy risk-v3-core-v1",
                tone=SystemTone.POSITIVE,
            ),
        ),
        equity_curve=curve,
        exposures=(
            ExposureRow(
                instrument="BTC/USDT",
                asset_class="crypto",
                side="LONG",
                notional="$18,460",
                weight="18.2%",
                pnl="+$286.42",
                tone=SystemTone.POSITIVE,
                mark="$67,420.00",
            ),
            ExposureRow(
                instrument="ETH/USDT",
                asset_class="crypto",
                side="LONG",
                notional="$11,980",
                weight="11.8%",
                pnl="+$98.12",
                tone=SystemTone.POSITIVE,
                mark="$3,482.10",
            ),
            ExposureRow(
                instrument="SPY",
                asset_class="equity",
                side="LONG",
                notional="$7,240",
                weight="7.1%",
                pnl="+$43.62",
                tone=SystemTone.INFO,
                mark="$524.18",
            ),
            ExposureRow(
                instrument="USD cash",
                asset_class="cash",
                side="FLAT",
                notional="$58,910",
                weight="58.0%",
                pnl="—",
                tone=SystemTone.NEUTRAL,
                mark="1.0000",
            ),
        ),
        risk_limits=(
            RiskLimitView(
                key="gross",
                label="Gross notional",
                used="$42,780",
                limit="$100,000",
                utilization_pct=43,
                state="within limit",
                policy="risk-v3-core-v1",
            ),
            RiskLimitView(
                key="order",
                label="Max order notional",
                used="$0",
                limit="$25,000",
                utilization_pct=0,
                state="awaiting order",
                policy="risk-v3-core-v1",
            ),
            RiskLimitView(
                key="turnover",
                label="Daily turnover",
                used="$18,420",
                limit="$50,000",
                utilization_pct=37,
                state="within limit",
                policy="risk-v3-core-v1",
            ),
            RiskLimitView(
                key="margin",
                label="Margin used",
                used="$0",
                limit="$50,000",
                utilization_pct=0,
                state="no margin",
                policy="risk-v3-core-v1",
            ),
        ),
        data_quality=(
            DataQualityView(
                dataset="market",
                freshness="4 sec",
                observations="18,240",
                source_families="venue · native",
                state="validated",
                tone=SystemTone.POSITIVE,
                finding="Execution-grade feed is current",
            ),
            DataQualityView(
                dataset="macro",
                freshness="18 min",
                observations="2,864",
                source_families="FRED · BLS",
                state="review",
                tone=SystemTone.WARNING,
                finding="One vintage availability check pending",
            ),
            DataQualityView(
                dataset="news",
                freshness="2 min",
                observations="1,192",
                source_families="RSS · GDELT",
                state="validated",
                tone=SystemTone.POSITIVE,
                finding="Origin and syndication fields complete",
            ),
        ),
        incidents=(
            IncidentView(
                incident_id="INC-014",
                severity="medium",
                summary="Macro vintage availability review",
                owner="data-writer",
                status="open",
                opened="09:41 UTC",
                tone=SystemTone.WARNING,
            ),
            IncidentView(
                incident_id="INC-011",
                severity="low",
                summary="Cold archive verification completed",
                owner="archive-worker",
                status="closed",
                opened="08:12 UTC",
                tone=SystemTone.POSITIVE,
            ),
        ),
        missions=(
            MissionView(
                mission_id="MSN-742",
                title="BTC/USDT regime review",
                mode="standard",
                state="risk approved",
                evidence="3 families / 6 artifacts",
                confidence="0.80",
                expires="in 52 min",
                dissent="1 skeptic note",
                tone=SystemTone.POSITIVE,
            ),
            MissionView(
                mission_id="MSN-739",
                title="Macro release impact scan",
                mode="deep",
                state="abstained",
                evidence="1 family / 2 artifacts",
                confidence="0.00",
                expires="expired",
                dissent="insufficient independence",
                tone=SystemTone.WARNING,
            ),
        ),
        services=(
            ServiceView(
                name="advisor-api",
                kind="always on",
                state="healthy",
                owns="mission routing · approval boundary",
                latency="18 ms",
                tone=SystemTone.POSITIVE,
            ),
            ServiceView(
                name="market-node",
                kind="always on",
                state="healthy",
                owns="events · RiskKernel · OMS",
                latency="6 ms",
                tone=SystemTone.POSITIVE,
            ),
            ServiceView(
                name="collector-node",
                kind="always on",
                state="degraded",
                owns="raw market · source health",
                latency="220 ms",
                tone=SystemTone.WARNING,
            ),
            ServiceView(
                name="resource-governor",
                kind="always on",
                state="healthy",
                owns="admission · load shedding",
                latency="4 ms",
                tone=SystemTone.POSITIVE,
            ),
        ),
        audit=audit,
        live_readiness=LiveReadinessView(
            state="paper only",
            passed_checks=3,
            total_checks=8,
            blockers=(
                "Phase 7 paper soak evidence not admitted",
                "Explicit human Phase 10 authorization missing",
                "Live venue credentials are disabled",
            ),
            approval="sealed by Phase 10 guard",
        ),
    )


def _redact_cycle_reason(reason: str) -> str:
    """Drop compared values from a cycle reason, keeping code + context.

    Reconciliation discrepancies carry exact compared amounts
    (``venue_cash_mismatch:9994.52...!=10000...``). The dashboard keeps
    balance state out of the rendered surface by default (same policy as
    the ``--print-baseline`` stdout gate): for reasons containing a
    ``!=`` comparison, strip the ``:<venue>!=<local>`` suffix so only
    the code and non-value context (e.g. instrument) render. Reasons
    without a comparison render whole.
    """
    head, separator, _compared = reason.partition("!=")
    if not separator:
        return reason
    return head.rsplit(":", 1)[0] if ":" in head else head


def build_ledger_overview(ledgers: SqliteLedgers, now: datetime | None = None) -> DashboardOverview:
    """Project local ledgers without inventing account or market values."""

    from advisorai.runtime import RuntimeCycle

    current = now or datetime.now(UTC)
    all_events = [event for namespace in LedgerNamespace for event in ledgers.events(namespace)]
    last_event = max((event.occurred_at for event in all_events), default=current)
    cycles = [
        RuntimeCycle.model_validate(event.payload["cycle"])
        for event in ledgers.events(LedgerNamespace.MISSION)
        if event.event_type == "paper_runtime_cycle"
        and isinstance(event.payload.get("cycle"), dict)
    ]
    latest_cycle = cycles[-1] if cycles else None
    mission_events = ledgers.events(LedgerNamespace.MISSION)
    order_events = ledgers.events(LedgerNamespace.ORDER)
    account_events = ledgers.events(LedgerNamespace.ACCOUNT)
    incidents_by_id: dict[str, IncidentView] = {}
    kill_switch = "armed"
    for event in ledgers.events(LedgerNamespace.INCIDENT):
        if event.event_type == "kill_switch_tripped":
            kill_switch = "engaged"
        elif event.event_type == "kill_switch_reset":
            kill_switch = "armed"
        elif event.event_type == "dashboard_command_recorded":
            receipt = event.payload.get("receipt")
            if isinstance(receipt, dict) and receipt.get("status") == "accepted":
                command = str(receipt.get("command", ""))
                if command == CommandKind.HALT_PAPER.value:
                    kill_switch = "engaged"
                elif command == CommandKind.RESUME_PAPER.value:
                    kill_switch = "armed"
        if event.event_type != "incident_recorded" or not isinstance(
            event.payload.get("incident"), dict
        ):
            continue
        incident = event.payload["incident"]
        incident_view = IncidentView(
            incident_id=str(incident.get("incident_id", "incident")),
            severity=str(incident.get("severity", "medium")),
            summary=str(incident.get("summary", "paper incident")),
            owner=str(incident.get("owner", "paper-runtime")),
            status="closed" if incident.get("closed_at") else "open",
            opened=str(incident.get("opened_at", "unknown")),
            tone=SystemTone.CRITICAL
            if str(incident.get("severity")) in {"high", "critical"}
            else SystemTone.WARNING,
        )
        incidents_by_id[incident_view.incident_id] = incident_view
    incidents = list(incidents_by_id.values())

    def audit_event(event: LedgerEvent) -> AuditEventView:
        event_type = event.event_type
        actor = "ledger"
        summary = f"{event.namespace.value} event recorded"
        if event.event_type == "dashboard_command_recorded":
            receipt = event.payload.get("receipt")
            if isinstance(receipt, dict):
                event_type = str(receipt.get("command", event_type))
                actor = str(event.payload.get("actor", actor))
                summary = str(event.payload.get("reason", summary))
        return _event(
            event_id=str(event.event_id),
            at=event.occurred_at,
            actor=actor,
            event_type=event_type,
            summary=summary,
            tone=SystemTone.WARNING if event.event_type.endswith("failed") else SystemTone.INFO,
        )

    audit = tuple(
        audit_event(event)
        for event in sorted(all_events, key=lambda item: item.occurred_at, reverse=True)[:12]
    )
    cycle_state = latest_cycle.stage.value if latest_cycle else "waiting"
    if latest_cycle is None:
        cycle_detail = "no paper cycle recorded"
    elif latest_cycle.reasons:
        redacted = tuple(_redact_cycle_reason(reason) for reason in latest_cycle.reasons)
        cycle_detail = f"latest cycle: {cycle_state} ({', '.join(redacted)})"
    else:
        cycle_detail = f"latest cycle: {cycle_state}"
    orders_count = sum(1 for event in order_events if event.event_type == "order_created")

    def decimal_value(value: object) -> Decimal | None:
        try:
            parsed = Decimal(str(value))
        except (InvalidOperation, TypeError, ValueError):
            return None
        return parsed if parsed.is_finite() else None

    # Account events contain enough information for a conservative position
    # projection.  We expose only quantities/notionals that are actually in the
    # ledger; P&L and portfolio weights remain explicitly unavailable without a
    # complete marked account snapshot.
    quantities: dict[str, Decimal] = {}
    last_prices: dict[str, Decimal] = {}
    for event in account_events:
        payload = event.payload
        if event.event_type == "fill_applied":
            instrument = str(payload.get("instrument_id", "")).strip()
            quantity = decimal_value(payload.get("quantity"))
            price = decimal_value(payload.get("price"))
            if instrument and quantity is not None and quantity > 0:
                side = str(payload.get("side", "")).lower()
                signed = (
                    quantity if side == "buy" else -quantity if side == "sell" else Decimal("0")
                )
                quantities[instrument] = quantities.get(instrument, Decimal("0")) + signed
                if price is not None and price > 0:
                    last_prices[instrument] = price
        elif event.event_type == "mark_applied":
            instrument = str(payload.get("instrument_id", "")).strip()
            price = decimal_value(payload.get("price"))
            if instrument and price is not None and price > 0:
                last_prices[instrument] = price
    exposures: list[ExposureRow] = []
    for instrument in sorted(quantities):
        quantity = quantities[instrument]
        if quantity == 0:
            continue
        mark = last_prices.get(instrument)
        notional = abs(quantity) * mark if mark is not None else None
        exposures.append(
            ExposureRow(
                instrument=instrument,
                asset_class="crypto",
                side="LONG" if quantity > 0 else "SHORT",
                notional=f"{notional:.8f}" if notional is not None else "not calculated",
                weight="not calculated",
                pnl="not calculated",
                tone=SystemTone.INFO,
                mark=f"{mark:.8f}" if mark is not None else "not available",
            )
        )

    # Mission and decision artifacts are immutable ledger records.  The view is
    # intentionally a read model: it never invents a recommendation when the
    # evidence gate or target artifact is absent.
    routed_by_mission: dict[str, tuple[dict[str, object], dict[str, object]]] = {}
    decisions_by_mission: dict[str, dict[str, object]] = {}
    for event in mission_events:
        if event.event_type == "mission_routed":
            request = event.payload.get("request")
            routed = event.payload.get("routed")
            if isinstance(request, dict) and isinstance(routed, dict):
                mission_id = str(routed.get("mission_id", request.get("mission_id", "")))
                if mission_id:
                    routed_by_mission[mission_id] = (request, routed)
        elif event.event_type == "decision_built":
            decision = event.payload.get("decision")
            if isinstance(decision, dict):
                mission_id = str(decision.get("mission_id", ""))
                if mission_id:
                    decisions_by_mission[mission_id] = decision
    missions: list[MissionView] = []
    for mission_id, (request, routed) in routed_by_mission.items():
        decision = decisions_by_mission.get(mission_id)
        evidence_count = len(decision.get("evidence_ids", ())) if decision else 0
        confidence = str(decision.get("confidence", "0")) if decision else "not available"
        abstained = bool(decision.get("abstained")) if decision else False
        state = "abstained" if abstained else "decision recorded" if decision else "routed"
        expires = str(decision.get("expires_at", "not available")) if decision else "not available"
        dissent = len(decision.get("strongest_dissent", ())) if decision else 0
        missions.append(
            MissionView(
                mission_id=mission_id,
                title=str(request.get("user_text", "mission")),
                mode=str(routed.get("mode", "standard")),
                state=state,
                evidence=(
                    f"{evidence_count} artifacts" if decision is not None else "awaiting evidence"
                ),
                confidence=confidence,
                expires=expires,
                dissent=(f"{dissent} dissent(s)" if dissent else "none recorded"),
                tone=SystemTone.WARNING if abstained else SystemTone.INFO,
            )
        )
    latest_route = next(reversed(tuple(routed_by_mission.values())), None)
    operating_mode = str(latest_route[1].get("mode", "standard")) if latest_route else "standard"

    reconciliation_state = "no run recorded"
    reconciliation_events = [
        event for event in order_events if event.event_type == "reconciliation_recorded"
    ]
    if reconciliation_events:
        artifact = reconciliation_events[-1].payload.get("artifact")
        if isinstance(artifact, dict):
            reconciliation_state = "clean" if artifact.get("reconciled") else "review required"
    services = tuple(
        ServiceView(
            name=descriptor.name,
            kind=descriptor.kind.value,
            state="registered",
            owns=" · ".join(descriptor.owns) or "no declared ownership",
            latency="not sampled",
            tone=SystemTone.INFO,
        )
        for descriptor in DEFAULT_SERVICES
    )
    open_incidents = sum(1 for item in incidents if item.status == "open")
    mission_events_by_type: dict[str, int] = {}
    proposals_abstained = 0
    for event in mission_events:
        mission_events_by_type[event.event_type] = (
            mission_events_by_type.get(event.event_type, 0) + 1
        )
        if event.event_type == "proposal_recorded":
            proposal = event.payload.get("proposal")
            if isinstance(proposal, dict) and proposal.get("abstained"):
                proposals_abstained += 1
    model_events = ledgers.events(LedgerNamespace.MODEL)
    outcomes_recorded = sum(
        1 for event in model_events if event.event_type == "paper_scorecard_recorded"
    )
    decisions_recorded = mission_events_by_type.get("paper_decision_chain", 0)
    problems_open = mission_events_by_type.get(
        "paper_learning_problem", 0
    ) - mission_events_by_type.get("paper_replay_recorded", 0)
    replays_passed = mission_events_by_type.get("paper_replay_recorded", 0)
    sessions = _project_sessions(mission_events)
    research = ResearchActivityView(
        decisions_recorded=decisions_recorded,
        outcomes_recorded=outcomes_recorded,
        problems_open=max(0, problems_open),
        replays_passed=replays_passed,
        proposals_recorded=mission_events_by_type.get("proposal_recorded", 0),
        proposals_abstained=proposals_abstained,
        tone=SystemTone.INFO,
    )
    return DashboardOverview(
        as_of=current,
        environment=DashboardEnvironment.PAPER_TESTNET,
        synthetic=False,
        status=DashboardStatus(
            environment=DashboardEnvironment.PAPER_TESTNET,
            operating_mode=operating_mode,
            kill_switch=kill_switch,
            reconciliation=("review required" if open_incidents else reconciliation_state),
            data_freshness_seconds=max(0, int((current - last_event).total_seconds())),
            resource_headroom_gib=0,
            last_ledger_event_at=last_event,
            api_state="ledger-backed",
            synthetic=False,
        ),
        metrics=(
            DashboardMetric(
                key="runtime",
                label="Paper runtime",
                value=cycle_state,
                delta="ledger-backed",
                detail=cycle_detail,
                tone=SystemTone.INFO,
            ),
            DashboardMetric(
                key="orders",
                label="Orders recorded",
                value=str(orders_count),
                delta="paper only",
                detail="Derived from the order ledger",
                tone=SystemTone.INFO,
            ),
            DashboardMetric(
                key="incidents",
                label="Open incidents",
                value=str(open_incidents),
                delta="fail closed",
                detail="Incident ledger projection",
                tone=SystemTone.WARNING if open_incidents else SystemTone.POSITIVE,
            ),
            DashboardMetric(
                key="pnl",
                label="P&L",
                value="not calculated",
                delta="awaiting account projection",
                detail="No synthetic performance is shown",
                tone=SystemTone.NEUTRAL,
            ),
        ),
        equity_curve=(),
        exposures=tuple(exposures),
        risk_limits=(),
        data_quality=(
            DataQualityView(
                dataset="paper-runtime",
                freshness=f"{max(0, int((current - last_event).total_seconds()))} sec",
                observations=str(len(cycles)),
                source_families="local ledgers",
                state="ledger-backed",
                tone=SystemTone.INFO,
                finding="Projections appear only after workers record authoritative artifacts",
            ),
        ),
        incidents=tuple(reversed(incidents[-20:])),
        missions=tuple(missions[-20:]),
        services=services,
        audit=audit,
        live_readiness=LiveReadinessView(
            state="paper only",
            passed_checks=0,
            total_checks=8,
            blockers=("Phase 7 paper soak evidence not admitted", "Live activation is disabled"),
            approval="sealed by paper-only boundary",
        ),
        sessions=sessions,
        research=research,
    )


_RECORD_TYPE_NAMES = {
    "PaperCard": "paper",
    "HypothesisCard": "hypothesis",
    "CandidateFactorArtifact": "factor",
    "ExperimentArtifact": "experiment",
    "ValidationReport": "validation",
    "PromotionDecision": "promotion",
}


def _record_type_name(record: object) -> str:
    """Map a research record instance to its registry record type."""
    return _RECORD_TYPE_NAMES.get(type(record).__name__, "unknown")


def _research_summary(record_type: str, payload: dict) -> str:
    """One-line operator summary per research artifact type."""
    get = payload.get if isinstance(payload, dict) else {}.get
    if record_type == "paper":
        return str(get("claimed_result", get("source_url", "paper")) or "paper")
    if record_type == "hypothesis":
        return str(get("economic_rationale", "hypothesis") or "hypothesis")
    if record_type == "factor":
        return str(get("dsl_source", get("universe", "factor")) or "factor")
    if record_type == "experiment":
        return str(get("metrics", "experiment") or "experiment")
    if record_type == "validation":
        verdict = "approved" if get("approved") else "rejected"
        return f"{verdict}: {get('rationale', '') or 'validation'}".strip()
    if record_type == "promotion":
        return f"scope={get('scope', '?')} policy={get('policy_version', '?')}"
    return record_type


def _project_sessions(mission_events) -> tuple[SessionLifecycleView, ...]:
    """Project per-session start/recovery/checkpoint/lease/gap state.

    Every count is scoped to its own session ID: checkpoint, lease, and
    data-gap events carry the session they belong to (leases via the lease
    payload, checkpoints and gaps via the most recent session_started event
    at or before them in ledger order). Global totals are never smeared
    across sessions.
    """
    starts: dict[str, dict] = {}
    recoveries: dict[str, dict] = {}
    profiles: dict[str, dict] = {}
    per_session_checkpoints: dict[str, int] = {}
    per_session_gaps: dict[str, int] = {}
    per_session_backfilled: dict[str, int] = {}
    lease_session: dict[str, str] = {}
    lease_acquired: set[str] = set()
    lease_released: set[str] = set()
    current_session: str | None = None
    for event in mission_events:
        payload = event.payload
        if event.event_type == "session_started" and isinstance(payload.get("start"), dict):
            start = payload["start"]
            session_id = str(start.get("session_id", ""))
            starts[session_id] = start
            current_session = session_id
        elif event.event_type == "recovery_recorded" and isinstance(payload.get("recovery"), dict):
            recovery = payload["recovery"]
            recoveries[str(recovery.get("session_id", ""))] = recovery
        elif event.event_type == "session_profile" and isinstance(payload.get("profile"), dict):
            profile = payload["profile"]
            profiles[str(profile.get("session_id", ""))] = profile
        elif event.event_type == "session_checkpoint":
            checkpoint = payload.get("checkpoint")
            owner = (
                str(checkpoint.get("session_id", ""))
                if isinstance(checkpoint, dict)
                else (current_session or "")
            )
            if owner:
                per_session_checkpoints[owner] = per_session_checkpoints.get(owner, 0) + 1
        elif event.event_type == "data_gap_recorded":
            owner = current_session or ""
            if owner:
                per_session_gaps[owner] = per_session_gaps.get(owner, 0) + 1
                gap = payload.get("gap")
                if isinstance(gap, dict) and gap.get("backfilled"):
                    per_session_backfilled[owner] = per_session_backfilled.get(owner, 0) + 1
        elif event.event_type == "lease_acquired" and isinstance(payload.get("lease"), dict):
            lease = payload["lease"]
            lease_id = str(lease.get("lease_id", ""))
            owner = str(lease.get("session_id", "")) or (current_session or "")
            lease_session[lease_id] = owner
            lease_acquired.add(lease_id)
        elif event.event_type == "lease_released" and isinstance(payload.get("lease"), dict):
            lease_released.add(str(payload["lease"].get("lease_id", "")))
    views: list[SessionLifecycleView] = []
    for session_id, start in starts.items():
        recovery = recoveries.get(session_id, {})
        mode = str(recovery.get("recovery_mode", "normal"))
        open_leases = sum(
            1
            for lease_id in lease_acquired - lease_released
            if lease_session.get(lease_id) == session_id
        )
        tone = SystemTone.WARNING if mode in {"recovery", "abstain"} else SystemTone.INFO
        views.append(
            SessionLifecycleView(
                session_id=session_id,
                recovery_classification=str(start.get("recovery_classification", "unknown")),
                recovery_mode=mode,
                venue_profile=str(profiles.get(session_id, {}).get("venue_profile", "unknown")),
                scenario=str(profiles.get(session_id, {}).get("scenario", "unknown")),
                open_leases=open_leases,
                checkpoints=per_session_checkpoints.get(session_id, 0),
                data_gaps=per_session_gaps.get(session_id, 0),
                backfilled_gaps=per_session_backfilled.get(session_id, 0),
                tone=tone,
            )
        )
    return tuple(views[-20:])


def _trace_field_str(fields: dict[str, Any], *keys: str) -> str | None:
    for key in keys:
        value = fields.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
        if value is not None and not isinstance(value, (dict, list)):
            return str(value)
    return None


def _trace_cutoffs(fields: dict[str, Any]) -> tuple[datetime, ...]:
    raw: Any = fields.get("cycle_cutoffs", fields.get("cycle_cutoff", fields.get("cutoff")))
    values = raw if isinstance(raw, list) else (() if raw is None else (raw,))
    cutoffs: list[datetime] = []
    for value in values:
        parsed: datetime | None = None
        if isinstance(value, datetime):
            parsed = value
        elif isinstance(value, str) and value.strip():
            try:
                parsed = datetime.fromisoformat(value.strip())
            except ValueError:
                parsed = None
        if parsed is not None:
            if parsed.tzinfo is None or parsed.utcoffset() is None:
                parsed = parsed.replace(tzinfo=UTC)
            cutoffs.append(parsed.astimezone(UTC))
    return tuple(cutoffs)


def _session_trace_view(trace: Any) -> SessionTraceView:
    fields = trace.fields if isinstance(trace.fields, dict) else {}
    severity = str(trace.severity)
    tone = (
        SystemTone.CRITICAL
        if severity.lower() in {"error", "critical"}
        else SystemTone.WARNING
        if severity.lower() == "warning"
        else SystemTone.INFO
    )
    return SessionTraceView(
        trace_id=str(trace.trace_id),
        at=trace.at,
        component=str(trace.component),
        event=str(trace.event),
        severity=severity,
        mission_id=str(trace.mission_id) if trace.mission_id else None,
        config_hash=trace.config_hash,
        session_id=_trace_field_str(fields, "session_id", "session"),
        cycle_cutoffs=_trace_cutoffs(fields),
        checkpoint_hash=_trace_field_str(fields, "checkpoint_hash", "checkpoint"),
        outcome=_trace_field_str(fields, "outcome", "status"),
        tone=tone,
    )


SEC_FACTS_DISPLAY_RIGHTS = (
    "SEC EDGAR XBRL company-facts public data: numeric values, timestamps and source links "
    "are displayed; filing body text stays link-only and is never reproduced."
)


def _aware_timestamp(value: Any) -> datetime:
    parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("SEC snapshot timestamp must include a timezone")
    return parsed.astimezone(UTC)


def _sec_value_text(value: Any) -> str:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"SEC fact value must be numeric, got {type(value).__name__}")
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError("SEC fact value must be finite")
    return json.dumps(value)


def _sec_filing_index_url(cik: str, accession: str) -> str | None:
    cik_digits = str(cik).strip().lstrip("0")
    accession = str(accession).strip()
    parts = accession.split("-")
    if (
        not cik_digits.isdigit()
        or [len(part) for part in parts] != [10, 2, 6]
        or not all(part.isdigit() for part in parts)
    ):
        return None
    return (
        f"https://www.sec.gov/Archives/edgar/data/{cik_digits}/{''.join(parts)}/"
        f"{accession}-index.htm"
    )


def _project_sec_facts(payload: dict[str, Any], manifest: dict[str, Any]) -> SecFactsView:
    """Build the operator view from a hash-verified SEC facts snapshot.

    Rows are deduplicated on the collector's ``(accession_number, period_end)``
    key; later vintages of the same period are chained as correction history,
    not dropped. Any malformed row or manifest field raises and fails closed.
    """
    from advisorai.features.sec_pit import parse_facts

    rows = payload["facts"]
    parsed = parse_facts(payload)
    ticker = str(manifest["ticker"])
    concept = str(manifest["concept"])
    taxonomy = str(manifest["taxonomy"])
    unit = str(manifest["unit"])
    cik = str(manifest["cik"])
    source_url = str(manifest["source_url"])

    seen: set[tuple[str, str]] = set()
    kept: list[tuple[dict[str, Any], Any]] = []
    view_duplicates = 0
    for row, fact in zip(rows, parsed, strict=True):
        key = (fact.accession_number, fact.period_end)
        if key in seen:
            view_duplicates += 1
            continue
        seen.add(key)
        kept.append((row, fact))

    by_period: dict[str, list[Any]] = {}
    for _, fact in kept:
        by_period.setdefault(fact.period_end, []).append(fact)
    previous_by_key: dict[tuple[str, str], Any] = {}
    for period_facts in by_period.values():
        ordered = sorted(
            period_facts, key=lambda item: (item.first_available_at, item.accession_number)
        )
        for earlier, later in zip(ordered, ordered[1:], strict=False):
            previous_by_key[(later.accession_number, later.period_end)] = earlier

    views: list[SecFactView] = []
    for row, fact in kept:
        previous = previous_by_key.get((fact.accession_number, fact.period_end))
        fiscal_year = row.get("fy")
        fiscal_period = row.get("fp")
        frame = row.get("frame")
        views.append(
            SecFactView(
                ticker=ticker,
                concept=concept,
                taxonomy=taxonomy,
                unit=unit,
                value=_sec_value_text(row["val"]),
                period_end=fact.period_end,
                effective_at=fact.effective_at,
                published_at=_aware_timestamp(row["published_at"]),
                first_available_at=fact.first_available_at,
                accession_number=fact.accession_number,
                form=fact.form,
                fiscal_year=int(fiscal_year) if fiscal_year is not None else None,
                fiscal_period=str(fiscal_period) if fiscal_period is not None else None,
                frame=str(frame) if frame is not None else None,
                vintage=fact.vintage,
                acceptance_filing_date_fallback=bool(row["acceptance_filing_date_fallback"]),
                restated_period=len(by_period[fact.period_end]) > 1,
                previous_accession_number=(
                    previous.accession_number if previous is not None else None
                ),
                value_changed_from_previous=(
                    fact.val != previous.val if previous is not None else None
                ),
                source_url=source_url,
                filing_index_url=_sec_filing_index_url(cik, fact.accession_number),
            )
        )

    ordered_views = sorted(views, key=lambda view: (view.published_at, view.period_end))
    published = [view.published_at for view in ordered_views]
    gaps = [
        (later - earlier).total_seconds() / 86_400
        for earlier, later in zip(published, published[1:], strict=False)
    ]
    max_gap_index = max(range(len(gaps)), key=gaps.__getitem__) if gaps else -1
    periods = [view.period_end for view in views]
    restated_periods = tuple(
        sorted(period for period, count in Counter(periods).items() if count > 1)
    )
    return SecFactsView(
        ticker=ticker,
        cik=cik,
        taxonomy=taxonomy,
        concept=concept,
        unit=unit,
        source=str(manifest["source"]),
        source_url=source_url,
        acceptance_source_url=str(manifest["acceptance_source_url"]),
        retrieved_at=_aware_timestamp(manifest["retrieved_at"]),
        normalized_sha256=str(manifest["normalized_sha256"]),
        raw_sha256=str(manifest["raw_sha256"]) if manifest.get("raw_sha256") is not None else None,
        submissions_raw_sha256=(
            str(manifest["submissions_raw_sha256"])
            if manifest.get("submissions_raw_sha256") is not None
            else None
        ),
        fact_count=int(manifest["fact_count"]),
        rendered_fact_count=len(views),
        duplicate_rows_skipped=int(manifest["duplicate_rows_skipped"]),
        view_duplicate_rows_skipped=view_duplicates,
        unusable_rows_skipped=int(manifest["unusable_rows_skipped"]),
        acceptance_fallback_count=sum(
            1 for view in views if view.acceptance_filing_date_fallback
        ),
        forms=dict(sorted(Counter(view.form for view in views).items())),
        earliest_published_at=min(published) if published else None,
        latest_published_at=max(published) if published else None,
        period_end_range=(min(periods), max(periods)) if periods else None,
        restated_period_count=len(restated_periods),
        restated_periods=restated_periods,
        max_gap_days=max(gaps) if gaps else None,
        max_gap_between=(
            (
                ordered_views[max_gap_index].accession_number,
                ordered_views[max_gap_index + 1].accession_number,
            )
            if max_gap_index >= 0
            else None
        ),
        coverage_note=str(manifest["coverage_note"]),
        display_rights=SEC_FACTS_DISPLAY_RIGHTS,
        facts=tuple(views),
    )


class DashboardProjection:
    """Mutable projection and command receipt store for one API process."""
    _allowed_modes = {"trade_fast", "standard", "deep", "builder", "recovery"}

    def __init__(
        self,
        overview: DashboardOverview | None = None,
        *,
        ledgers: SqliteLedgers | None = None,
        runtime: Any | None = None,
        config_store: ConfigBundleStore | None = None,
        source_health_path: Path | None = None,
        research_registry_path: Path | None = None,
        trace_store: Any | None = None,
        trace_path: Path | None = None,
        sec_facts_snapshot_dir: Path | None = None,
    ) -> None:
        self._ledgers = ledgers
        self._runtime = runtime
        self._config_store = config_store
        self._source_health_path = source_health_path or (
            Path(os.environ["ADVISORAI_PHASE3_HEALTH_SNAPSHOT"])
            if os.getenv("ADVISORAI_PHASE3_HEALTH_SNAPSHOT")
            else None
        )
        self._research_registry_path = research_registry_path or (
            Path(os.environ["ADVISORAI_RESEARCH_REGISTRY_PATH"])
            if os.getenv("ADVISORAI_RESEARCH_REGISTRY_PATH")
            else None
        )
        self._configured_trace_store = trace_store
        self._trace_path = trace_path or (
            Path(os.environ["ADVISORAI_TRACE_PATH"]) if os.getenv("ADVISORAI_TRACE_PATH") else None
        )
        self._sec_facts_snapshot_dir = sec_facts_snapshot_dir or (
            Path(os.environ["ADVISORAI_SEC_FACTS_SNAPSHOT_DIR"])
            if os.getenv("ADVISORAI_SEC_FACTS_SNAPSHOT_DIR")
            else None
        )
        self._overview = (
            build_ledger_overview(ledgers)
            if ledgers is not None
            else overview or build_demo_overview()
        )
        self._staged_configs: dict[str, str] = {}
        self._receipts: dict[str, CommandReceipt] = {}
        self._hydrate_commands()

    def _hydrate_commands(self) -> None:
        if self._ledgers is None:
            return
        for event in self._ledgers.events(LedgerNamespace.INCIDENT):
            if event.event_type != "dashboard_command_recorded":
                continue
            payload = event.payload
            receipt_payload = payload.get("receipt")
            idempotency_key = payload.get("idempotency_key")
            if not isinstance(receipt_payload, dict) or not isinstance(idempotency_key, str):
                continue
            receipt = CommandReceipt.model_validate(receipt_payload)
            self._receipts[idempotency_key] = receipt
            if receipt.config_hash is not None and receipt.command is CommandKind.PROPOSE_CONFIG:
                self._staged_configs[idempotency_key] = receipt.config_hash
        # Ledger-backed projections are rebuilt on every read, so status and
        # audit state come from the same authoritative event stream as orders,
        # fills, incidents, and runtime cycles.

    def overview(self) -> DashboardOverview:
        if self._ledgers is not None:
            self._overview = build_ledger_overview(self._ledgers)
        current = datetime.now(UTC)
        status = self._overview.status.model_copy(
            update={
                "data_freshness_seconds": max(
                    0, int((current - self._overview.status.last_ledger_event_at).total_seconds())
                )
            }
        )
        return self._overview.model_copy(
            update={
                "as_of": current,
                "status": status,
                "source_health": self.source_health(),
            }
        )

    def source_health(self) -> tuple[SourceHealthView, ...]:
        """Load only the sanitized operator-facing health projection.

        The dashboard never reads raw public spools and never receives a
        transport or command callback from this path.
        """

        if self._source_health_path is None or not self._source_health_path.exists():
            return ()
        try:
            payload = json.loads(self._source_health_path.read_text(encoding="utf-8"))
            records = payload.get("sources") if isinstance(payload, dict) else None
            if not isinstance(records, list):
                return ()
            views: list[SourceHealthView] = []
            for record in records:
                if not isinstance(record, dict):
                    continue
                views.append(
                    SourceHealthView(
                        source_id=str(record["source_id"]),
                        symbol=str(record["symbol"]),
                        state=str(record["state"]),
                        last_event_age_seconds=record.get("last_event_age_seconds"),
                        freshness=str(record.get("freshness", "unmeasured")),
                        reconnect_count=int(record.get("reconnect_count", 0)),
                        sequence_gap_count=int(record.get("sequence_gap_count", 0)),
                        disagreement_state=str(record.get("disagreement_state", "unmeasured")),
                        snapshot_recovery_state=str(
                            record.get("snapshot_recovery_state", "unmeasured")
                        ),
                        failure_classes=tuple(
                            value
                            for value in record.get("failure_classes", ())
                            if isinstance(value, str)
                        ),
                        failure_layers=tuple(
                            value
                            for value in record.get("failure_layers", ())
                            if isinstance(value, str)
                        ),
                        actual_provider_identity=str(record["actual_provider_identity"]),
                        fail_closed=bool(record["fail_closed"]),
                    )
                )
            return tuple(sorted(views, key=lambda item: (item.source_id, item.symbol)))
        except (OSError, KeyError, TypeError, ValueError, json.JSONDecodeError):
            return ()

    def sec_facts(self) -> SecFactsView | None:
        """Project a hash-verified SEC company-facts snapshot for operators.

        Read-only projection over ``normalized_facts.json`` + ``manifest.json``
        through the existing fail-closed snapshot verifier. Returns None when
        no snapshot directory is configured or present; an integrity failure
        raises SnapshotIntegrityError instead of projecting unverified rows.
        """
        snapshot_dir = self._sec_facts_snapshot_dir
        if snapshot_dir is None or not snapshot_dir.exists():
            return None
        from advisorai.features.sec_pit import SnapshotIntegrityError, verify_snapshot

        try:
            payload, manifest = verify_snapshot(snapshot_dir)
            return _project_sec_facts(payload, manifest)
        except SnapshotIntegrityError:
            raise
        except (KeyError, TypeError, ValueError) as exc:
            raise SnapshotIntegrityError(
                f"SEC facts snapshot cannot be projected: {exc}"
            ) from exc

    def receipt_for(self, idempotency_key: str) -> CommandReceipt | None:
        return self._receipts.get(idempotency_key)

    def paper_cycles(self) -> tuple[Any, ...]:
        if self._ledgers is None:
            return ()
        from advisorai.runtime import RuntimeCycle

        return tuple(
            RuntimeCycle.model_validate(event.payload["cycle"])
            for event in self._ledgers.events(LedgerNamespace.MISSION)
            if event.event_type == "paper_runtime_cycle"
            and isinstance(event.payload.get("cycle"), dict)
        )

    def research_records(self, record_type: str | None = None) -> tuple[ResearchRecordView, ...]:
        """Project immutable research artifacts for operator inspection.

        Read-only projection over the ResearchRegistry; empty when no
        registry is configured. Never mutates, promotes, or executes.
        """
        if self._research_registry_path is None or not self._research_registry_path.exists():
            return ()
        import sqlite3

        with sqlite3.connect(self._research_registry_path) as connection:
            connection.row_factory = sqlite3.Row
            if record_type is None:
                rows = connection.execute(
                    "SELECT artifact_id, record_type, payload_json FROM research_records"
                    " ORDER BY rowid DESC LIMIT 100"
                ).fetchall()
            else:
                rows = connection.execute(
                    "SELECT artifact_id, record_type, payload_json FROM research_records"
                    " WHERE record_type = ? ORDER BY rowid DESC LIMIT 100",
                    (record_type,),
                ).fetchall()
        import json as _json

        views: list[ResearchRecordView] = []
        for row in rows:
            try:
                payload = _json.loads(row["payload_json"])
            except Exception:
                continue
            views.append(
                ResearchRecordView(
                    artifact_id=row["artifact_id"],
                    record_type=row["record_type"],
                    summary=_research_summary(row["record_type"], payload),
                    approved=payload.get("approved")
                    if isinstance(payload.get("approved"), bool)
                    else None,
                    payload=payload if isinstance(payload, dict) else {},
                )
            )
        return tuple(views)

    def research_lineage(self, artifact_id: str) -> tuple[ResearchRecordView, ...]:
        """Project the full lineage neighborhood for one research artifact."""
        if self._research_registry_path is None or not self._research_registry_path.exists():
            return ()
        from advisorai.research.registry import ResearchRegistry

        registry = ResearchRegistry(self._research_registry_path)
        try:
            target = registry.get(uuid.UUID(artifact_id))
        except Exception:
            return ()
        if target is None:
            return ()
        seen: set[str] = set()
        ordered: list[str] = [str(target.artifact_id)]
        stack = [str(target.artifact_id)]
        while stack:
            current = stack.pop()
            if current in seen:
                continue
            seen.add(current)
            try:
                edges = registry.lineage(uuid.UUID(current))
            except Exception:
                continue
            for from_id, to_id, _relation in edges:
                for member in (from_id, to_id):
                    if member not in seen and member not in ordered:
                        ordered.append(member)
                    if member not in seen:
                        stack.append(member)
        views: list[ResearchRecordView] = []
        for member in ordered:
            try:
                record = registry.get(uuid.UUID(member))
            except Exception:
                continue
            if record is None:
                continue
            payload = record.model_dump(mode="json", round_trip=True)
            rtype = _record_type_name(record)
            approved = payload.get("approved")
            views.append(
                ResearchRecordView(
                    artifact_id=member,
                    record_type=rtype,
                    summary=_research_summary(rtype, payload),
                    approved=approved if isinstance(approved, bool) else None,
                    payload=payload,
                )
            )
        return tuple(views)

    def _resolved_trace_store(self) -> Any | None:
        if self._configured_trace_store is not None:
            return self._configured_trace_store
        if self._trace_path is None or not self._trace_path.exists():
            return None
        from advisorai.observability.traces import TraceStore

        return TraceStore(self._trace_path)

    def session_traces(
        self, session_id: str | None = None, *, limit: int = 100
    ) -> tuple[SessionTraceView, ...]:
        """Project I9 session traces from the TraceStore. Read-only.

        Identical in demo and live modes: when no trace store is
        configured (or the file is absent) this returns (), never
        synthetic rows.
        """
        store = self._resolved_trace_store()
        if store is None:
            return ()
        import sqlite3

        try:
            traces = store.recent(limit=limit)
        except (OSError, ValueError, sqlite3.Error):
            return ()
        views = tuple(_session_trace_view(trace) for trace in traces)
        if session_id is not None:
            views = tuple(view for view in views if view.session_id == session_id)
        return views

    def session_trace(self, trace_id: str) -> SessionTraceView | None:
        """Fetch one session trace by exact trace ID, or None."""
        store = self._resolved_trace_store()
        if store is None:
            return None
        import sqlite3

        try:
            parsed = uuid.UUID(trace_id)
            trace = store.get(parsed)
        except (OSError, ValueError, sqlite3.Error):
            return None
        return _session_trace_view(trace) if trace is not None else None

    def paper_orders(self) -> tuple[PaperOrderView, ...]:
        """Project paper orders with lifecycle states. Empty when no ledgers."""
        if self._ledgers is None:
            return ()
        latest: dict[str, dict] = {}
        for event in self._ledgers.events(LedgerNamespace.ORDER):
            artifact = event.payload.get("artifact")
            if not isinstance(artifact, dict):
                continue
            if event.event_type.startswith("order_") or event.event_type in {
                "order_created",
                "order_ack_ambiguous",
            }:
                order_id = str(artifact.get("artifact_id", ""))
                if order_id:
                    latest[order_id] = artifact
        views: list[PaperOrderView] = []
        for order_id, artifact in latest.items():
            instrument = artifact.get("instrument", {})
            state = str(artifact.get("state", "unknown"))
            views.append(
                PaperOrderView(
                    order_id=order_id,
                    instrument=str(
                        instrument.get("canonical_id", instrument)
                        if isinstance(instrument, dict)
                        else instrument
                    ),
                    side=str(artifact.get("side", "?")),
                    quantity=str(artifact.get("quantity", "?")),
                    state=state,
                    idempotency_key=str(artifact.get("idempotency_key", "")),
                    tone=SystemTone.POSITIVE if state == "reconciled" else SystemTone.INFO,
                )
            )
        return tuple(views)

    def paper_fills(self) -> tuple[PaperFillView, ...]:
        """Project paper fills linked to orders by exact ID."""
        if self._ledgers is None:
            return ()
        views: list[PaperFillView] = []
        for event in self._ledgers.events(LedgerNamespace.ORDER):
            if event.event_type != "fill_recorded":
                continue
            artifact = event.payload.get("artifact")
            if not isinstance(artifact, dict):
                continue
            views.append(
                PaperFillView(
                    fill_id=str(artifact.get("artifact_id", "")),
                    order_id=str(artifact.get("order_id", "")),
                    quantity=str(artifact.get("quantity", "?")),
                    price=str(artifact.get("price", "?")),
                    tone=SystemTone.INFO,
                )
            )
        return tuple(views)

    def ledger_chain(self) -> LedgerChainView:
        """Attest the current ledger hash chain. Read-only, no mutation."""
        from advisorai.ledger.audit import audit as audit_ledger

        if self._ledgers is None:
            return LedgerChainView(
                total_events=0,
                chain_hash="0" * 64,
                chains=(),
                tone=SystemTone.NEUTRAL,
            )
        report = audit_ledger(self._ledgers)
        return LedgerChainView(
            total_events=report.total_events,
            chain_hash=report.chain_hash,
            chains=tuple(
                {
                    "namespace": chain.namespace.value,
                    "events": str(chain.events),
                    "head_hash": chain.head_hash,
                }
                for chain in report.chains
            ),
            tone=SystemTone.POSITIVE if report.total_events else SystemTone.NEUTRAL,
        )

    def performance(self) -> tuple[PerformanceSliceView, ...]:
        """Project paper performance slices with expiry review flags.

        A slice is marked review_for_retirement when every subject that
        contributed to it is flagged with negative trailing utility.
        """
        if self._ledgers is None:
            return ()
        from advisorai.learning.monitor import expiry_flags, load_scorecards, summarize

        scorecards = load_scorecards(self._ledgers)
        flagged_subjects = {
            (flag.subject, flag.subject_version) for flag in expiry_flags(scorecards)
        }
        contributors: dict[tuple[str, str, str], set[tuple[str, str]]] = {}
        for card in scorecards:
            contributors.setdefault((card.asset, card.regime, card.horizon), set()).add(
                (card.subject, card.subject_version)
            )
        views: list[PerformanceSliceView] = []
        for entry in summarize(scorecards):
            members = contributors.get((entry.asset, entry.regime, entry.horizon), set())
            under_review = bool(members) and members <= flagged_subjects
            views.append(
                PerformanceSliceView(
                    asset=entry.asset,
                    regime=entry.regime,
                    horizon=entry.horizon,
                    samples=entry.samples,
                    total_utility=str(entry.total_utility),
                    mean_utility=str(entry.mean_utility),
                    win_rate=str(entry.win_rate),
                    max_drawdown=str(entry.max_drawdown),
                    total_cost=str(entry.total_cost),
                    expiry_action="review_for_retirement" if under_review else "none",
                    tone=(
                        SystemTone.WARNING
                        if under_review
                        else SystemTone.POSITIVE
                        if entry.total_utility > 0
                        else SystemTone.NEUTRAL
                    ),
                )
            )
        return tuple(views)

    def strategy_comparison(self) -> tuple[StrategyComparisonView, ...]:
        """Compare the baseline subject against recorded challengers.

        Baseline identity is the most-sampled non-no-trade subject; every
        comparison uses shared slices only. Evidence for human review, never
        admission.
        """
        if self._ledgers is None:
            return ()
        from advisorai.learning.monitor import compare_strategies, load_scorecards

        scorecards = load_scorecards(self._ledgers)
        present = sorted({card.subject for card in scorecards} - {"no-trade"})
        if not present:
            return ()
        baseline = max(
            present, key=lambda subject: sum(1 for card in scorecards if card.subject == subject)
        )
        views: list[StrategyComparisonView] = []
        for item in compare_strategies(scorecards, baseline_subject=baseline):
            if item.challenger_subject == baseline:
                continue
            views.append(
                StrategyComparisonView(
                    baseline_subject=item.baseline_subject,
                    challenger_subject=item.challenger_subject,
                    baseline_utility=str(item.baseline_utility),
                    challenger_utility=str(item.challenger_utility),
                    delta_utility=str(item.delta_utility),
                    shared_slices=item.shared_slices,
                    verdict=item.verdict,
                    beats_no_trade=item.beats_no_trade,
                    expiry_action=item.expiry_action,
                    tone=(
                        SystemTone.WARNING
                        if item.expiry_action != "none"
                        else SystemTone.POSITIVE
                        if item.delta_utility > 0
                        else SystemTone.NEUTRAL
                    ),
                )
            )
        return tuple(views)

    def traceability(self) -> tuple[TraceLinkView, ...]:
        """Project source-to-decision-to-outcome chains joined by exact IDs.

        Joins mission decisions + proposals (MISSION) with paper decision
        records (MISSION paper_decision_chain), orders/fills/reconciliation
        (ORDER), and scorecards/outcomes (MODEL). Missing links are reported
        as absent, never invented.
        """
        if self._ledgers is None:
            return ()
        proposals: dict[str, dict] = {}
        for event in self._ledgers.events(LedgerNamespace.MISSION):
            payload = event.payload
            if event.event_type == "proposal_recorded" and isinstance(
                payload.get("proposal"), dict
            ):
                proposal = payload["proposal"]
                proposals[str(proposal.get("mission_id", ""))] = proposal
            elif event.event_type == "decision_built" and isinstance(payload.get("decision"), dict):
                decision = payload["decision"]
                proposals.setdefault(
                    str(decision.get("mission_id", "")),
                    {"__decision_only__": True, "snapshot_id": decision.get("snapshot_id", "")},
                )
        chains: dict[str, dict] = {}
        for event in self._ledgers.events(LedgerNamespace.MISSION):
            if event.event_type != "paper_decision_chain":
                continue
            record = event.payload.get("decision")
            if not isinstance(record, dict):
                continue
            mission_id = str(record.get("mission_id", ""))
            if mission_id:
                chains[mission_id] = record
        fills_by_order: dict[str, str] = {}
        for event in self._ledgers.events(LedgerNamespace.ORDER):
            if event.event_type != "fill_recorded":
                continue
            artifact = event.payload.get("artifact")
            if isinstance(artifact, dict):
                fills_by_order[
                    str(artifact.get("venue_fill_id", artifact.get("artifact_id", "")))
                ] = str(artifact.get("order_id", ""))
        reconciled_orders: set[str] = set()
        for event in self._ledgers.events(LedgerNamespace.ORDER):
            if event.event_type == "order_reconciled":
                artifact = event.payload.get("artifact")
                if isinstance(artifact, dict):
                    reconciled_orders.add(str(artifact.get("artifact_id", "")))
            elif event.event_type == "reconciliation_recorded":
                artifact = event.payload.get("artifact")
                if isinstance(artifact, dict) and artifact.get("reconciled"):
                    for order_id in artifact.get("order_ids", []) or []:
                        reconciled_orders.add(str(order_id))
        outcomes: dict[str, dict] = {}
        for event in self._ledgers.events(LedgerNamespace.MODEL):
            if event.event_type != "paper_scorecard_recorded":
                continue
            decision_id = event.payload.get("decision_id")
            scorecard = event.payload.get("scorecard")
            outcome = event.payload.get("outcome")
            if isinstance(decision_id, str):
                outcomes[decision_id] = {
                    "scorecard": scorecard if isinstance(scorecard, dict) else {},
                    "outcome": outcome if isinstance(outcome, dict) else {},
                }
        views: list[TraceLinkView] = []
        for mission_id in sorted(set(proposals) | set(chains)):
            proposal = proposals.get(mission_id, {})
            chain = chains.get(mission_id, {})
            order_ids = tuple(str(item) for item in chain.get("order_ids", []) or [])
            fill_ids = tuple(str(item) for item in chain.get("fill_ids", []) or [])
            risk_id = str(chain.get("risk_decision_id", "") or "")
            risk_outcome = "evaluated" if risk_id else "none"
            decision_id = str(chain.get("decision_id", "") or "")
            outcome = outcomes.get(decision_id, {})
            outcome_payload = outcome.get("outcome", {})
            net_utility = str(outcome_payload.get("net_utility", "not recorded"))
            views.append(
                TraceLinkView(
                    mission_id=mission_id,
                    snapshot_id=str(
                        proposal.get("snapshot_id", chain.get("snapshot_id", "")) or ""
                    ),
                    proposal_stance=str(proposal.get("stance", "unknown") or "unknown"),
                    abstained=bool(proposal.get("abstained", False)),
                    risk_outcome=risk_outcome,
                    order_ids=order_ids,
                    fill_ids=fill_ids,
                    reconciled=bool(order_ids)
                    and all(item in reconciled_orders for item in order_ids),
                    outcome_recorded=bool(outcome),
                    net_utility=net_utility,
                    tone=SystemTone.INFO if order_ids else SystemTone.NEUTRAL,
                )
            )
        return tuple(views[-20:])

    def execute(self, command: DashboardCommandRequest, *, actor: str) -> CommandReceipt:
        prior = self._receipts.get(command.idempotency_key)
        if prior is not None:
            return prior
        now = datetime.now(UTC)
        command_id = f"cmd-{secrets.token_hex(6)}"
        status = self.overview().status
        message = "Command accepted and recorded in the local control projection."
        result_status = "accepted"
        config_hash: str | None = None
        if command.command is CommandKind.HALT_PAPER:
            if self._runtime is not None:
                self._runtime.halt(command.reason)
            status = status.model_copy(update={"kill_switch": "engaged"})
            message = "Paper activity halted; resume requires step-up authentication."
        elif command.command is CommandKind.RESUME_PAPER:
            if status.reconciliation != "clean":
                result_status = "rejected"
                message = "Resume rejected until reconciliation is clean."
            else:
                if self._runtime is not None:
                    try:
                        self._runtime.resume(approved_by=actor)
                    except Exception:
                        result_status = "rejected"
                        message = "Resume rejected until the runtime kill switch can be reset."
                        return self._record_rejected(command, actor=actor, message=message, now=now)
                status = status.model_copy(update={"kill_switch": "armed"})
                message = "Paper activity resumed after the reconciliation guard."
        elif command.command is CommandKind.SET_MODE:
            assert command.requested_mode is not None
            if command.requested_mode not in self._allowed_modes:
                result_status = "rejected"
                message = f"Mode {command.requested_mode!r} is not admitted by the mode registry."
            else:
                status = status.model_copy(update={"operating_mode": command.requested_mode})
                message = f"Operating mode changed to {command.requested_mode}."
        elif command.command is CommandKind.PROPOSE_CONFIG:
            if self._config_store is None:
                message = "Configuration revision recorded for review; no policy is applied by this receipt."
            else:
                active = self._config_store.active()
                content = dict(active.content) if active is not None else {}
                content.update(command.config_patch or {})
                bundle = self._config_store.create(content)
                config_hash = bundle.content_hash
                self._staged_configs[command.idempotency_key] = config_hash
                message = (
                    "Configuration revision staged for review; no policy is applied "
                    f"(bundle {config_hash[:12]})."
                )
        elif command.command is CommandKind.ROLLBACK_CONFIG:
            if self._config_store is None:
                result_status = "rejected"
                message = "Configuration rollback rejected because no bundle store is bound."
            else:
                config_hash = (command.config_patch or {}).get("content_hash")
                try:
                    self._config_store.rollback(
                        config_hash or "", actor=actor, reason=command.reason
                    )
                except (OSError, ValueError, RuntimeError, KeyError):
                    result_status = "rejected"
                    message = "Configuration rollback rejected because the bundle is invalid."
                else:
                    message = f"Configuration bundle {config_hash[:12]} rolled back and activated."
        elif command.command is CommandKind.REFRESH_DATA:
            message = "Refresh request recorded; source workers retain acquisition authority."
        event_id = f"evt-{secrets.token_hex(4)}"
        receipt = CommandReceipt(
            command_id=command_id,
            command=command.command,
            status=result_status,
            message=message,
            accepted_at=now,
            safe_state="paper_only",
            audit_event_id=event_id,
            requested_mode=command.requested_mode,
            config_patch=command.config_patch,
            config_hash=config_hash,
        )
        self._receipts[command.idempotency_key] = receipt
        if self._ledgers is not None:
            self._ledgers.append(
                LedgerEvent(
                    namespace=LedgerNamespace.INCIDENT,
                    event_type="dashboard_command_recorded",
                    idempotency_key=f"dashboard-command:{command.idempotency_key}",
                    occurred_at=now,
                    payload={
                        "actor": actor,
                        "idempotency_key": command.idempotency_key,
                        "reason": command.reason,
                        "requested_mode": command.requested_mode,
                        "config_patch": command.config_patch,
                        "receipt": receipt.model_dump(mode="json", round_trip=True),
                    },
                )
            )
        if result_status == "accepted":
            if self._ledgers is not None:
                self._overview = build_ledger_overview(self._ledgers, now=now)
            else:
                self._overview = self._overview.model_copy(
                    update={
                        "as_of": now,
                        "status": status,
                        "audit": (
                            _event(
                                event_id=event_id,
                                at=now,
                                actor=actor,
                                event_type=command.command.value,
                                summary=command.reason,
                                tone=SystemTone.CRITICAL
                                if command.command is CommandKind.HALT_PAPER
                                else SystemTone.INFO,
                            ),
                            *self._overview.audit,
                        )[:12],
                    }
                )
        return receipt

    def _record_rejected(
        self,
        command: DashboardCommandRequest,
        *,
        actor: str,
        message: str,
        now: datetime,
    ) -> CommandReceipt:
        """Persist a rejected control request without changing runtime state."""

        receipt = CommandReceipt(
            command_id=f"cmd-{secrets.token_hex(6)}",
            command=command.command,
            status="rejected",
            message=message,
            accepted_at=now,
            safe_state="paper_only",
            audit_event_id=f"evt-{secrets.token_hex(4)}",
            requested_mode=command.requested_mode,
            config_patch=command.config_patch,
            config_hash=None,
        )
        self._receipts[command.idempotency_key] = receipt
        if self._ledgers is not None:
            self._ledgers.append(
                LedgerEvent(
                    namespace=LedgerNamespace.INCIDENT,
                    event_type="dashboard_command_recorded",
                    idempotency_key=f"dashboard-command:{command.idempotency_key}",
                    occurred_at=now,
                    payload={
                        "actor": actor,
                        "idempotency_key": command.idempotency_key,
                        "reason": command.reason,
                        "receipt": receipt.model_dump(mode="json", round_trip=True),
                    },
                )
            )
        return receipt


def create_dashboard_app(
    *, projection: DashboardProjection | None = None, config: AuthConfiguration | None = None
) -> Any:
    """Create the optional FastAPI app without making FastAPI a core dependency."""

    try:
        from fastapi import Depends, FastAPI, HTTPException, Request, Response, status
    except ImportError as exc:  # pragma: no cover - depends on installation extra
        raise RuntimeError(
            "fastapi is required to run the dashboard API; install the dashboard extra"
        ) from exc

    # The core package keeps FastAPI optional and uses postponed annotations.
    # Publish lazily imported framework classes in module globals so FastAPI can
    # resolve nested route annotations while registering decorators.
    globals()["Request"] = Request
    globals()["Response"] = Response
    from advisorai.runtime import RuntimeCycle

    globals()["RuntimeCycle"] = RuntimeCycle

    auth_config = config or AuthConfiguration.from_environment()
    sessions = SessionStore(auth_config)
    ledger_path = os.getenv("ADVISORAI_DASHBOARD_LEDGER_PATH")
    ledger = SqliteLedgers(Path(ledger_path)) if ledger_path else None
    config_root = os.getenv("ADVISORAI_CONFIG_BUNDLE_PATH")
    bundle_store = ConfigBundleStore(Path(config_root)) if config_root else None
    research_registry_path = os.getenv("ADVISORAI_RESEARCH_REGISTRY_PATH")
    trace_path = os.getenv("ADVISORAI_TRACE_PATH")
    store = projection or DashboardProjection(
        ledgers=ledger,
        config_store=bundle_store,
        source_health_path=(
            Path(os.environ["ADVISORAI_PHASE3_HEALTH_SNAPSHOT"])
            if os.getenv("ADVISORAI_PHASE3_HEALTH_SNAPSHOT")
            else None
        ),
        research_registry_path=Path(research_registry_path) if research_registry_path else None,
        trace_path=Path(trace_path) if trace_path else None,
        sec_facts_snapshot_dir=(
            Path(os.environ["ADVISORAI_SEC_FACTS_SNAPSHOT_DIR"])
            if os.getenv("ADVISORAI_SEC_FACTS_SNAPSHOT_DIR")
            else None
        ),
    )
    login_limiter = LoginRateLimiter()
    password_hash = configured_password_hash()
    totp_secret = configured_totp_secret()
    app = FastAPI(title="AdvisorAI V3 Dashboard API", version="1.0.0", docs_url=None)
    if auth_config.allowed_origins:
        from fastapi.middleware.cors import CORSMiddleware

        app.add_middleware(
            CORSMiddleware,
            allow_origins=list(auth_config.allowed_origins),
            allow_credentials=True,
            allow_methods=["GET", "POST"],
            allow_headers=["Accept", "Content-Type", "X-CSRF-Token"],
        )

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
        response.headers["Content-Security-Policy"] = "default-src 'none'; frame-ancestors 'none'"
        return response

    def principal_for(request: Request) -> Principal:
        if not auth_config.auth_required:
            return Principal(subject="local-development", authenticated_at=datetime.now(UTC))
        session = sessions.get(request.cookies.get("advisorai_session"))
        if session is None:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="login required")
        return session.principal

    def require_csrf(request: Request) -> Principal:
        principal = principal_for(request)
        if auth_config.auth_required and not sessions.csrf_matches(
            request.cookies.get("advisorai_session"), request.headers.get("X-CSRF-Token")
        ):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="CSRF check failed")
        return principal

    # FastAPI resolves dependency annotations after the function is created.
    # These names are imported lazily to keep the core package optional-web
    # dependency free, so publish the runtime classes explicitly.
    principal_for.__annotations__["request"] = Request
    require_csrf.__annotations__["request"] = Request

    class LoginRequest(BaseModel):
        model_config = ConfigDict(extra="forbid")

        password: str = Field(min_length=1, max_length=256)
        totp_code: str = Field(min_length=6, max_length=8)

    globals()["LoginRequest"] = LoginRequest

    @app.get("/api/v1/health")
    async def health() -> dict[str, str]:
        return {"status": "ok", "environment": store.overview().environment.value}

    @app.get("/api/v1/auth/status")
    async def auth_status(request: Request) -> dict[str, bool | str]:
        principal = None
        if not auth_config.auth_required:
            principal = "local-development"
        else:
            session = sessions.get(request.cookies.get("advisorai_session"))
            principal = session.principal.subject if session else None
        return {
            "auth_required": auth_config.auth_required,
            "configured": bool(password_hash and totp_secret),
            "authenticated": principal is not None,
            "subject": principal or "",
        }

    auth_status.__annotations__["request"] = Request

    def client_key(request: Request) -> str:
        return request.client.host if request.client is not None else "unknown"

    def enforce_login_limit(request: Request) -> str:
        key = client_key(request)
        if not login_limiter.allowed(key):
            retry_after = login_limiter.retry_after(key)
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="too many authentication attempts; try again later",
                headers={"Retry-After": str(retry_after)},
            )
        return key

    @app.post("/api/v1/auth/login")
    async def login(payload: LoginRequest, request: Request, response: Response) -> dict[str, str]:
        if not password_hash or not totp_secret:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="dashboard authentication is not configured",
            )
        limiter_key = enforce_login_limit(request)
        if not PasswordService().verify(password_hash, payload.password) or not TotpService.verify(
            totp_secret, payload.totp_code
        ):
            login_limiter.record_failure(limiter_key)
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED, detail="invalid credentials"
            )
        login_limiter.reset(limiter_key)
        session_id, csrf_token = sessions.create(os.getenv("ADVISORAI_DASHBOARD_SUBJECT", "owner"))
        secure_cookie = os.getenv("ADVISORAI_DASHBOARD_COOKIE_SECURE", "1") == "1"
        response.set_cookie(
            "advisorai_session",
            session_id,
            max_age=auth_config.session_ttl_seconds,
            httponly=True,
            secure=secure_cookie,
            samesite="strict",
            path="/",
        )
        return {
            "csrf_token": csrf_token,
            "subject": os.getenv("ADVISORAI_DASHBOARD_SUBJECT", "owner"),
        }

    login.__annotations__["payload"] = LoginRequest
    login.__annotations__["request"] = Request
    login.__annotations__["response"] = Response

    @app.post("/api/v1/auth/step-up")
    async def step_up(
        payload: LoginRequest,
        request: Request,
        _: Principal = Depends(require_csrf),  # noqa: B008
    ) -> dict[str, str]:
        if not auth_config.auth_required:
            expires_at = datetime.now(UTC) + timedelta(seconds=auth_config.step_up_ttl_seconds)
            return {
                "step_up_token": "local-development-stepup",
                "expires_at": expires_at.isoformat(),
            }
        if not password_hash or not totp_secret:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="dashboard authentication is not configured",
            )
        limiter_key = enforce_login_limit(request)
        if not PasswordService().verify(password_hash, payload.password) or not TotpService.verify(
            totp_secret, payload.totp_code
        ):
            login_limiter.record_failure(limiter_key)
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED, detail="invalid step-up credentials"
            )
        login_limiter.reset(limiter_key)
        issued = sessions.issue_step_up(request.cookies.get("advisorai_session"))
        if issued is None:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="login required")
        token, expires_at = issued
        return {"step_up_token": token, "expires_at": expires_at.isoformat()}

    step_up.__annotations__["payload"] = LoginRequest
    step_up.__annotations__["request"] = Request

    @app.post("/api/v1/auth/logout")
    async def logout(request: Request, response: Response) -> dict[str, str]:
        sessions.revoke(request.cookies.get("advisorai_session"))
        response.delete_cookie("advisorai_session", path="/")
        return {"status": "signed_out"}

    logout.__annotations__["request"] = Request
    logout.__annotations__["response"] = Response

    @app.get("/api/v1/dashboard/overview", response_model=DashboardOverview)
    async def overview(_: Principal = Depends(principal_for)) -> DashboardOverview:  # noqa: B008
        return store.overview()

    @app.get("/api/v1/dashboard/services", response_model=tuple[ServiceView, ...])
    async def services(_: Principal = Depends(principal_for)) -> tuple[ServiceView, ...]:  # noqa: B008
        return store.overview().services

    @app.get("/api/v1/dashboard/audit", response_model=tuple[AuditEventView, ...])
    async def audit(_: Principal = Depends(principal_for)) -> tuple[AuditEventView, ...]:  # noqa: B008
        return store.overview().audit

    @app.get("/api/v1/dashboard/paper-cycles", response_model=tuple[RuntimeCycle, ...])
    async def paper_cycles(_: Principal = Depends(principal_for)) -> tuple[RuntimeCycle, ...]:  # noqa: B008
        return store.paper_cycles()

    @app.get("/api/v1/paper/orders", response_model=tuple[PaperOrderView, ...])
    async def paper_orders(_: Principal = Depends(principal_for)) -> tuple[PaperOrderView, ...]:  # noqa: B008
        return store.paper_orders()

    @app.get("/api/v1/paper/fills", response_model=tuple[PaperFillView, ...])
    async def paper_fills(_: Principal = Depends(principal_for)) -> tuple[PaperFillView, ...]:  # noqa: B008
        return store.paper_fills()

    @app.get("/api/v1/performance", response_model=tuple[PerformanceSliceView, ...])
    async def performance(
        _: Principal = Depends(principal_for),  # noqa: B008
    ) -> tuple[PerformanceSliceView, ...]:
        return store.performance()

    @app.get("/api/v1/strategies/comparison", response_model=tuple[StrategyComparisonView, ...])
    async def strategy_comparison(
        _: Principal = Depends(principal_for),  # noqa: B008
    ) -> tuple[StrategyComparisonView, ...]:
        return store.strategy_comparison()

    @app.get("/api/v1/traceability", response_model=tuple[TraceLinkView, ...])
    async def traceability(_: Principal = Depends(principal_for)) -> tuple[TraceLinkView, ...]:  # noqa: B008
        return store.traceability()

    @app.get("/api/v1/audit/chain", response_model=LedgerChainView)
    async def ledger_chain(_: Principal = Depends(principal_for)) -> LedgerChainView:  # noqa: B008
        return store.ledger_chain()

    @app.get("/api/v1/dashboard/source-health", response_model=tuple[SourceHealthView, ...])
    async def source_health(_: Principal = Depends(principal_for)) -> tuple[SourceHealthView, ...]:  # noqa: B008
        return store.source_health()

    @app.get("/api/v1/dashboard/sec-facts", response_model=SecFactsView)
    async def sec_facts(_: Principal = Depends(principal_for)) -> SecFactsView:  # noqa: B008
        from advisorai.features.sec_pit import SnapshotIntegrityError

        try:
            view = store.sec_facts()
        except SnapshotIntegrityError as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="SEC facts snapshot failed integrity verification",
            ) from exc
        if view is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="SEC facts snapshot is not configured",
            )
        return view

    @app.get("/api/v1/dashboard/session-traces", response_model=tuple[SessionTraceView, ...])
    async def session_traces(
        _: Principal = Depends(principal_for),  # noqa: B008
        session_id: str | None = None,
    ) -> tuple[SessionTraceView, ...]:
        return store.session_traces(session_id)

    @app.get("/api/v1/dashboard/session-traces/{trace_id}", response_model=SessionTraceView)
    async def session_trace(
        trace_id: str,
        _: Principal = Depends(principal_for),  # noqa: B008
    ) -> SessionTraceView:
        view = store.session_trace(trace_id)
        if view is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="session trace not found"
            )
        return view

    @app.get("/api/v1/research/records", response_model=tuple[ResearchRecordView, ...])
    async def research_records(
        _: Principal = Depends(principal_for),  # noqa: B008
        record_type: str | None = None,
    ) -> tuple[ResearchRecordView, ...]:
        return store.research_records(record_type)

    @app.get(
        "/api/v1/research/lineage/{artifact_id}", response_model=tuple[ResearchRecordView, ...]
    )
    async def research_lineage(
        artifact_id: str,
        _: Principal = Depends(principal_for),  # noqa: B008
    ) -> tuple[ResearchRecordView, ...]:
        return store.research_lineage(artifact_id)

    @app.post("/api/v1/control/command", response_model=CommandReceipt)
    async def command(
        payload: DashboardCommandRequest,
        request: Request,
        principal: Principal = Depends(require_csrf),  # noqa: B008
    ) -> CommandReceipt:
        prior = store.receipt_for(payload.idempotency_key)
        if prior is not None:
            return prior
        if auth_config.auth_required and payload.requires_step_up:
            if not sessions.consume_step_up(
                request.cookies.get("advisorai_session"), payload.step_up_token
            ):
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="a fresh step-up authentication token is required",
                )
        return store.execute(payload, actor=principal.subject)

    command.__annotations__["request"] = Request

    return app


__all__ = [
    "AuditEventView",
    "CommandKind",
    "CommandReceipt",
    "DashboardCommandRequest",
    "DashboardEnvironment",
    "DashboardOverview",
    "DashboardProjection",
    "DashboardStatus",
    "LiveReadinessView",
    "SecFactView",
    "SecFactsView",
    "SourceHealthView",
    "SessionTraceView",
    "build_demo_overview",
    "build_ledger_overview",
    "create_dashboard_app",
]
