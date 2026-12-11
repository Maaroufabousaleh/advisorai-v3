"""I9 stage 5: virtual-clock long session (synthetic, not a real 8h run).

Label: ``SYNTHETIC_VIRTUAL_CLOCK_NOT_REAL_DURATION``. The production
owner application (supervisor lock, scheduler, ``PaperRuntime``,
RiskKernel/OMS, local simulated paper venue) is driven by a
:class:`VirtualSessionClock`: 8 hourly cycles over a virtual 8-hour
window complete in seconds of wall time. This proves the
supervision/reconciliation cadence repeats across a long session; it is
not evidence for I9 test 1's pinned real-duration 5-8h owner session,
makes no venue writes, and uses only the deterministic local fixture
data lane. Stage 4 covered one interruption; this covers sustained
cadence plus a mid-session fault halt at virtual T+3h.
"""

from __future__ import annotations

import threading
import time
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest

from advisorai.api.dashboard import DashboardProjection
from advisorai.execution import AccountState
from advisorai.ledger import LedgerNamespace, SqliteLedgers
from advisorai.observability import TraceStore
from advisorai.session import VirtualSessionClock
from advisorai.session.application import (
    OwnerApplicationAdapters,
    OwnerApplicationConfig,
    PaperOwnerApplication,
)

LABEL = "SYNTHETIC_VIRTUAL_CLOCK_NOT_REAL_DURATION"
START = datetime(2026, 12, 11, 0, 0, tzinfo=UTC)
STEP = timedelta(hours=1)
DURATION_HOURS = 8
FAULT_AT = START + timedelta(hours=3)
WALL_LIMIT_SECONDS = 60.0


class _FaultAtDataAdapter:
    """Delegate data lane that raises at one virtual cutoff (fault leg)."""

    def __init__(self, delegate, fault_at: datetime) -> None:
        self.delegate = delegate
        self.fault_at = fault_at
        self.source = delegate.source
        self.dataset = delegate.dataset
        self.watermark_key = delegate.watermark_key

    def snapshot_at(self, cutoff: datetime):
        if cutoff == self.fault_at:
            raise RuntimeError(f"synthetic stage5 fault at {cutoff.isoformat()}")
        return self.delegate.snapshot_at(cutoff)

    def market_at(self, snapshot):
        return self.delegate.market_at(snapshot)

    def watermark_value(self, snapshot):
        return self.delegate.watermark_value(snapshot)

    def verify_current_watermarks(self, ledgers, watermarks):
        return self.delegate.verify_current_watermarks(ledgers, watermarks)

    def verify_current_pit(self, ledgers, verification):
        return self.delegate.verify_current_pit(ledgers, verification)

    def verify_gap_coverage(self, ledgers, gap, resolution):
        return self.delegate.verify_gap_coverage(ledgers, gap, resolution)


class _FailingTraceStore:
    """Trace sink whose every write raises (observability must not fault)."""

    def __init__(self) -> None:
        self.attempts: list = []

    def write(self, trace) -> None:
        self.attempts.append(trace)
        raise RuntimeError("synthetic trace sink failure")


def _owner(
    tmp_path: Path,
    ledgers: SqliteLedgers,
    *,
    name: str,
    adapters: OwnerApplicationAdapters | None = None,
    trace_store: TraceStore | None = None,
) -> tuple[PaperOwnerApplication, VirtualSessionClock]:
    clock = VirtualSessionClock(START, STEP)
    owner = PaperOwnerApplication(
        ledgers=ledgers,
        state_dir=tmp_path / name,
        lock_identity=name,
        code_hash="a" * 64,
        config_hash="b" * 64,
        config=OwnerApplicationConfig(
            scenario="qualification",
            interval_seconds=0.1,
            accelerated_clock=True,
            max_runtime_seconds=DURATION_HOURS * 3600,
        ),
        adapters=adapters,
        clock=clock,
        trace_store=trace_store,
    )
    return owner, clock


def _run_owner(
    owner: PaperOwnerApplication, clock: VirtualSessionClock
) -> tuple[int, float, list[tuple[datetime, bool]]]:
    """Run the threaded owner, counting per-cycle reconcile invocations."""
    reconciliations: list[tuple[datetime, bool]] = []
    original = owner.runtime.reconcile_once

    def counting_reconcile(venue_snapshot=None):
        result = original(venue_snapshot=venue_snapshot)
        reconciliations.append((clock.utcnow(), result.reconciled))
        return result

    owner.runtime.reconcile_once = counting_reconcile  # type: ignore[method-assign]
    result: dict[str, object] = {}

    def run() -> None:
        try:
            result["code"] = owner.run(reason=f"i9-stage5-{LABEL}")
        except BaseException as exc:  # surfaced by assertions below
            result["error"] = exc

    thread = threading.Thread(target=run, name="i9-stage5-owner")
    started = time.monotonic()
    thread.start()
    thread.join(timeout=WALL_LIMIT_SECONDS)
    wall = time.monotonic() - started
    assert not thread.is_alive(), f"virtual session exceeded {WALL_LIMIT_SECONDS}s wall"
    assert "error" not in result, repr(result.get("error"))
    assert wall < WALL_LIMIT_SECONDS
    return int(result["code"]), wall, reconciliations


def _checkpoints(ledgers: SqliteLedgers) -> list[dict]:
    return [
        event.payload["checkpoint"]
        for event in ledgers.events(LedgerNamespace.MISSION)
        if event.event_type == "session_checkpoint"
    ]


def _checkpoint_cutoffs(ledgers: SqliteLedgers) -> list[datetime]:
    key = "local-paper-fixture/BTC-USD-1h"
    return [datetime.fromisoformat(cp["watermarks"][key]) for cp in _checkpoints(ledgers)]


def _session_end(ledgers: SqliteLedgers) -> dict:
    ends = [
        event.payload["end"]
        for event in ledgers.events(LedgerNamespace.MISSION)
        if event.event_type == "session_ended"
    ]
    assert len(ends) == 1
    return ends[0]


@pytest.fixture
def no_resource_envelope(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        PaperOwnerApplication, "_apply_resource_envelope", staticmethod(lambda: None)
    )


def test_i9_stage5_virtual_8h_session_sustained_cadence_clean(
    tmp_path, no_resource_envelope
) -> None:
    """8 virtual hours: 8 cycles, per-cycle reconciliation, clean stop."""
    ledgers = SqliteLedgers(tmp_path / "stage5.sqlite3")
    owner, clock = _owner(tmp_path, ledgers, name="stage5-clean")

    code, _wall, reconciliations = _run_owner(owner, clock)

    assert code == 0, f"{LABEL} clean virtual session must stop clean"
    assert clock.utcnow() == START + timedelta(hours=DURATION_HOURS)
    assert clock.monotonic() == DURATION_HOURS * 3600

    expected = [START + i * STEP for i in range(DURATION_HOURS)]
    assert _checkpoint_cutoffs(ledgers) == expected
    checkpoints = _checkpoints(ledgers)
    assert len({cp["artifact_id"] for cp in checkpoints}) == DURATION_HOURS
    assert len({cp["checkpoint_hash"] for cp in checkpoints}) == DURATION_HOURS
    assert len({tuple(cp["artifact_ids"]) for cp in checkpoints}) == DURATION_HOURS

    # Trace persisted: one durable runtime cycle per virtual cutoff.
    cycles = [
        event.payload["cycle"]
        for event in ledgers.events(LedgerNamespace.MISSION)
        if event.event_type == "paper_runtime_cycle"
    ]
    cycle_cutoffs = {datetime.fromisoformat(c["cutoff"]) for c in cycles if c["stage"] != "started"}
    assert cycle_cutoffs == set(expected)

    # Reconciliation ran at every virtual cycle instant and stayed clean.
    reconciled_at = {stamp for stamp, ok in reconciliations if ok}
    assert set(expected) <= reconciled_at
    assert all(ok for _, ok in reconciliations)

    end = _session_end(ledgers)
    assert end["outcome"] == "clean"
    assert end["reconciliation_state"] == "reconciled"
    assert end["leases_released"] is True
    assert end["open_orders"] == []
    assert not owner.owner_record_path.exists()


def test_i9_stage5_virtual_session_fault_at_t3h_halts_operator_visible(
    tmp_path, no_resource_envelope
) -> None:
    """Fault at virtual T+3h: session halts UNCLEAN, no later cycles run."""
    ledgers = SqliteLedgers(tmp_path / "stage5-fault.sqlite3")
    fixture, _fixture_clock = _owner(tmp_path, ledgers, name="stage5-fixture")
    adapters = OwnerApplicationAdapters(
        data=_FaultAtDataAdapter(fixture.adapters.data, FAULT_AT),
        evidence_council=fixture.adapters.evidence_council,
        decision_model_factory=fixture.adapters.decision_model_factory,
        paper_venue=fixture.adapters.paper_venue,
        outcome_adapter=fixture.adapters.outcome_adapter,
        initial_account=AccountState(
            cash=Decimal("100000"),
            marks={"BTC": Decimal("50000")},
            as_of=datetime(1970, 1, 1, tzinfo=UTC),
        ),
    )
    owner, clock = _owner(tmp_path, ledgers, name="stage5-fault", adapters=adapters)

    code, _wall, reconciliations = _run_owner(owner, clock)

    assert code == 2, f"{LABEL} faulted virtual session must halt unclean"
    assert clock.utcnow() == FAULT_AT
    # Exactly the three pre-fault cycles checkpointed; nothing at/after T+3h.
    assert _checkpoint_cutoffs(ledgers) == [START, START + STEP, START + 2 * STEP]
    assert all(ok for _, ok in reconciliations)
    reconciled_at = {stamp for stamp, ok in reconciliations if ok}
    assert {START, START + STEP, START + 2 * STEP} <= reconciled_at

    # Operator-visible halt persisted in the session end record.
    end = _session_end(ledgers)
    assert end["outcome"] == "unclean"
    assert any(work.startswith("worker_error:") for work in end["unfinished_work"]), end[
        "unfinished_work"
    ]


def test_i9_stage5_virtual_clock_requires_bounded_accelerated_session(tmp_path) -> None:
    """Fail closed: a virtual clock cannot drive an unbounded/real session."""
    ledgers = SqliteLedgers(tmp_path / "stage5-guard.sqlite3")
    clock = VirtualSessionClock(START, STEP)
    with pytest.raises(ValueError, match="accelerated"):
        PaperOwnerApplication(
            ledgers=ledgers,
            state_dir=tmp_path / "guard-unbounded-cadence",
            lock_identity="guard-unbounded-cadence",
            code_hash="a" * 64,
            config_hash="b" * 64,
            config=OwnerApplicationConfig(
                scenario="quiet", interval_seconds=0.1, max_runtime_seconds=3600
            ),
            clock=clock,
        )
    with pytest.raises(ValueError, match="deadline"):
        PaperOwnerApplication(
            ledgers=ledgers,
            state_dir=tmp_path / "guard-unbounded-duration",
            lock_identity="guard-unbounded-duration",
            code_hash="a" * 64,
            config_hash="b" * 64,
            config=OwnerApplicationConfig(
                scenario="quiet", interval_seconds=0.1, accelerated_clock=True
            ),
            clock=clock,
        )


def test_i9_stage5_virtual_session_traces_project_to_dashboard(
    tmp_path, no_resource_envelope
) -> None:
    """Sink attached: per-cycle + end traces round-trip through #271 projection."""
    ledgers = SqliteLedgers(tmp_path / "stage5-traces.sqlite3")
    trace_path = tmp_path / "traces.sqlite3"
    store = TraceStore(trace_path)
    owner, clock = _owner(tmp_path, ledgers, name="stage5-traces", trace_store=store)

    code, _wall, _reconciliations = _run_owner(owner, clock)

    assert code == 0, f"{LABEL} clean virtual session must stop clean"
    assert len(store.recent(limit=100)) == DURATION_HOURS + 1

    expected = [START + i * STEP for i in range(DURATION_HOURS)]
    checkpoints = _checkpoints(ledgers)
    session_id = checkpoints[0]["session_id"]
    ledger_hashes = {cp["checkpoint_hash"] for cp in checkpoints}

    views = DashboardProjection(trace_path=trace_path).session_traces()
    assert len(views) == DURATION_HOURS + 1
    assert {view.session_id for view in views} == {session_id}
    assert all(view.component == "owner-session" for view in views)

    cycle_views = sorted(
        (view for view in views if view.event == "session_checkpoint"),
        key=lambda view: view.cycle_cutoffs[0],
    )
    assert [view.cycle_cutoffs for view in cycle_views] == [(cutoff,) for cutoff in expected]
    assert [view.checkpoint_hash for view in cycle_views] == [
        cp["checkpoint_hash"] for cp in checkpoints
    ]
    assert {view.outcome for view in cycle_views} == {"checkpoint"}

    end_views = [view for view in views if view.event == "session_ended"]
    assert len(end_views) == 1
    end_view = end_views[0]
    assert end_view.outcome == "clean"
    assert list(end_view.cycle_cutoffs) == expected
    assert end_view.checkpoint_hash == checkpoints[-1]["checkpoint_hash"]
    assert end_view.checkpoint_hash in ledger_hashes

    filtered = DashboardProjection(trace_path=trace_path).session_traces(session_id)
    assert len(filtered) == DURATION_HOURS + 1


def test_i9_stage5_trace_sink_defaults_off(tmp_path) -> None:
    """No sink injected: production behavior is unchanged (writer off)."""
    ledgers = SqliteLedgers(tmp_path / "stage5-no-traces.sqlite3")
    owner, _clock = _owner(tmp_path, ledgers, name="stage5-no-traces")
    assert owner.trace_store is None


def _only_end_view(trace_path: Path):
    views = DashboardProjection(trace_path=trace_path).session_traces()
    ends = [view for view in views if view.event == "session_ended"]
    assert len(ends) == 1
    return views, ends[0]


def test_i9_stage5_failing_trace_sink_never_faults_session(tmp_path, no_resource_envelope) -> None:
    """Every sink write raises: cycles and end still complete cleanly."""
    ledgers = SqliteLedgers(tmp_path / "stage5-failing-sink.sqlite3")
    sink = _FailingTraceStore()
    owner, clock = _owner(
        tmp_path,
        ledgers,
        name="stage5-failing-sink",
        trace_store=sink,  # type: ignore[arg-type]
    )

    code, _wall, _reconciliations = _run_owner(owner, clock)

    assert code == 0, f"{LABEL} trace failures must not fault the session"
    assert [trace.event for trace in sink.attempts] == (
        ["session_checkpoint"] * DURATION_HOURS + ["session_ended"]
    )
    expected = [START + i * STEP for i in range(DURATION_HOURS)]
    assert _checkpoint_cutoffs(ledgers) == expected
    assert _session_end(ledgers)["outcome"] == "clean"


def test_i9_stage5_end_trace_lookup_failure_falls_back_to_last_cycle_hash(
    tmp_path, no_resource_envelope, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Ledger read inside the end-trace lookup fails: fall back, never propagate."""
    ledgers = SqliteLedgers(tmp_path / "stage5-lookup-failure.sqlite3")
    trace_path = tmp_path / "traces-lookup-failure.sqlite3"
    owner, clock = _owner(
        tmp_path, ledgers, name="stage5-lookup-failure", trace_store=TraceStore(trace_path)
    )

    def broken_lookup(_session_id) -> str | None:
        raise RuntimeError("synthetic trace-path ledger read failure")

    monkeypatch.setattr(owner, "_latest_checkpoint_hash", broken_lookup)

    code, _wall, _reconciliations = _run_owner(owner, clock)

    assert code == 0, f"{LABEL} end-trace lookup failure must not fault the session"
    _views, end_view = _only_end_view(trace_path)
    assert end_view.outcome == "clean"
    assert end_view.checkpoint_hash == _checkpoints(ledgers)[-1]["checkpoint_hash"]


def test_i9_stage5_fault_session_end_trace_is_unclean(tmp_path, no_resource_envelope) -> None:
    """Fault halt: end trace records unclean with only the pre-fault cutoffs."""
    ledgers = SqliteLedgers(tmp_path / "stage5-fault-trace.sqlite3")
    trace_path = tmp_path / "traces-fault.sqlite3"
    fixture, _fixture_clock = _owner(tmp_path, ledgers, name="stage5-trace-fixture")
    adapters = OwnerApplicationAdapters(
        data=_FaultAtDataAdapter(fixture.adapters.data, FAULT_AT),
        evidence_council=fixture.adapters.evidence_council,
        decision_model_factory=fixture.adapters.decision_model_factory,
        paper_venue=fixture.adapters.paper_venue,
        outcome_adapter=fixture.adapters.outcome_adapter,
        initial_account=AccountState(
            cash=Decimal("100000"),
            marks={"BTC": Decimal("50000")},
            as_of=datetime(1970, 1, 1, tzinfo=UTC),
        ),
    )
    owner, clock = _owner(
        tmp_path,
        ledgers,
        name="stage5-fault-trace",
        adapters=adapters,
        trace_store=TraceStore(trace_path),
    )

    code, _wall, _reconciliations = _run_owner(owner, clock)

    assert code == 2, f"{LABEL} faulted virtual session must halt unclean"
    views, end_view = _only_end_view(trace_path)
    assert len(views) == 4
    end = _session_end(ledgers)
    assert end_view.outcome == "unclean"
    assert end_view.session_id == end["session_id"]
    assert list(end_view.cycle_cutoffs) == [START, START + STEP, START + 2 * STEP]
    assert end_view.checkpoint_hash == _checkpoints(ledgers)[-1]["checkpoint_hash"]


def test_i9_stage5_abstain_session_end_trace(
    tmp_path, no_resource_envelope, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Recovery abstain at start: one unclean end trace, no cycle traces."""
    ledgers = SqliteLedgers(tmp_path / "stage5-abstain-trace.sqlite3")
    trace_path = tmp_path / "traces-abstain.sqlite3"
    owner, _clock = _owner(
        tmp_path, ledgers, name="stage5-abstain", trace_store=TraceStore(trace_path)
    )
    monkeypatch.setattr(owner, "_prepare_current_state_result", lambda: False)

    assert owner.run() == 2

    views, end_view = _only_end_view(trace_path)
    assert len(views) == 1
    end = _session_end(ledgers)
    assert end["outcome"] == "unclean"
    assert end_view.outcome == "unclean"
    assert end_view.session_id == end["session_id"]
    assert end_view.cycle_cutoffs == ()
    assert end_view.checkpoint_hash == _checkpoints(ledgers)[-1]["checkpoint_hash"]


def test_i9_stage5_startup_error_end_trace_not_masked(
    tmp_path, no_resource_envelope, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Startup failure after recovery: original error surfaces, end trace emitted."""
    ledgers = SqliteLedgers(tmp_path / "stage5-startup-error-trace.sqlite3")
    trace_path = tmp_path / "traces-startup-error.sqlite3"
    owner, _clock = _owner(
        tmp_path, ledgers, name="stage5-startup-error", trace_store=TraceStore(trace_path)
    )
    original_prepare = owner._prepare_current_state
    prepare_calls: list[int] = []

    def fail_after_recovery() -> None:
        prepare_calls.append(1)
        if len(prepare_calls) == 1:
            original_prepare()
            return
        raise RuntimeError("synthetic startup failure")

    monkeypatch.setattr(owner, "_prepare_current_state", fail_after_recovery)

    with pytest.raises(RuntimeError, match="synthetic startup failure"):
        owner.run()

    views, end_view = _only_end_view(trace_path)
    assert len(views) == 1
    end = _session_end(ledgers)
    assert end["outcome"] == "unclean"
    assert end_view.outcome == "unclean"
    assert end_view.session_id == end["session_id"]
    assert end_view.cycle_cutoffs == ()
    assert end_view.checkpoint_hash == _checkpoints(ledgers)[-1]["checkpoint_hash"]
