"""S2 storage pressure: disk probe + governor admission/shed semantics.

All disk figures are injected fakes or a tmp volume — never real pressure
on the host volume. Serial, CPU-only (see evidence file for env).
"""

from collections import namedtuple
from datetime import UTC, datetime
from pathlib import Path

import pytest

from advisorai.config import MissionMode, load_mode_configs
from advisorai.resources import (
    CRITICAL_WORKLOADS,
    STORAGE_WRITING_WORKLOADS,
    MeasuredResources,
    PressureLevel,
    PsutilMetricsProbe,
    ResourceGovernor,
    ResourceProfile,
    ResourceRequest,
    StorageBudgetConfig,
    WorkloadClass,
)
from advisorai.resources.storage_budget import GIB

FakeUsage = namedtuple("FakeUsage", ["total", "used", "free"])


class MutableProbe:
    def __init__(self, metrics: MeasuredResources) -> None:
        self.metrics = metrics

    def measure(self) -> MeasuredResources:
        return self.metrics


def _configs() -> dict:
    root = Path(__file__).parents[2]
    return load_mode_configs(root / "configs" / "modes")


def _measured(disk_free_bytes: int | None, disk_total_bytes: int | None = 100 * GIB):
    return MeasuredResources(
        memory_used_gib=4.0,
        memory_available_gib=7.0,
        gpu_free_mib=6000,
        gpu_total_mib=8192,
        observed_at=datetime.now(UTC),
        disk_free_bytes=disk_free_bytes,
        disk_total_bytes=disk_total_bytes,
    )


def _budget(enforcement: bool = True, reserve: int = 10 * GIB) -> StorageBudgetConfig:
    return StorageBudgetConfig(reserve_bytes=reserve, enforcement_enabled=enforcement)


def _governor(metrics: MeasuredResources, budget: StorageBudgetConfig | None = None):
    probe = MutableProbe(metrics)
    governor = ResourceGovernor(
        _configs(), probe, storage_budget=budget if budget is not None else _budget()
    )
    return governor, probe


# -- probe -------------------------------------------------------------------


def test_psutil_probe_populates_disk_from_injected_usage(tmp_path):
    probe = PsutilMetricsProbe(
        tmp_path,
        disk_usage_fn=lambda path: FakeUsage(total=200 * GIB, used=50 * GIB, free=150 * GIB),
    )
    measured = probe.measure()
    assert measured.disk_free_bytes == 150 * GIB
    assert measured.disk_total_bytes == 200 * GIB


def test_psutil_probe_populates_disk_from_real_tmp_volume(tmp_path):
    measured = PsutilMetricsProbe(tmp_path).measure()
    assert measured.disk_total_bytes is not None and measured.disk_total_bytes > 0
    assert measured.disk_free_bytes is not None
    assert 0 <= measured.disk_free_bytes <= measured.disk_total_bytes


def test_psutil_probe_unknown_on_disk_errors(tmp_path):
    def raising(path):
        raise OSError("no such volume")

    def impossible(path):  # free > total (max violation)
        return FakeUsage(total=10, used=0, free=11)

    def garbage(path):
        return ("not", "numbers")

    for fn in (raising, impossible, garbage):
        measured = PsutilMetricsProbe(tmp_path, disk_usage_fn=fn).measure()
        assert measured.disk_free_bytes is None
        assert measured.disk_total_bytes is None


def test_measured_resources_reject_impossible_disk_values():
    base = dict(
        memory_used_gib=1.0,
        memory_available_gib=1.0,
        gpu_free_mib=None,
        gpu_total_mib=None,
        observed_at=datetime.now(UTC),
    )
    with pytest.raises(ValueError):
        MeasuredResources(**base, disk_free_bytes=-1)
    with pytest.raises(ValueError):
        MeasuredResources(**base, disk_free_bytes=20, disk_total_bytes=10)
    with pytest.raises(ValueError):
        MeasuredResources(**base, disk_free_bytes=True)  # type: ignore[arg-type]


# -- admission under reserve ---------------------------------------------------


def test_admission_refuses_storage_writer_when_reserve_breached():
    governor, _ = _governor(_measured(disk_free_bytes=5 * GIB))
    decision = governor.admit(
        MissionMode.STANDARD, ResourceRequest(workload=WorkloadClass.ARCHIVE)
    )
    assert not decision.granted
    assert "reserve" in decision.reason

    collector = governor.admit(
        MissionMode.STANDARD,
        ResourceRequest(workload=WorkloadClass.NONCRITICAL_COLLECTORS, storage_bytes=GIB),
    )
    assert not collector.granted


def test_admission_projects_declared_write_against_reserve():
    # 11 GiB free is above the 10 GiB reserve, but a 2 GiB declared write
    # projects to 9 GiB free -> breached -> refused for a declaring workload.
    governor, _ = _governor(_measured(disk_free_bytes=11 * GIB))
    writing = governor.admit(
        MissionMode.STANDARD,
        ResourceRequest(workload=WorkloadClass.CPU_BOUND, storage_bytes=2 * GIB),
    )
    assert not writing.granted
    assert "reserve" in writing.reason

    compute_only = governor.admit(
        MissionMode.STANDARD, ResourceRequest(workload=WorkloadClass.CPU_BOUND)
    )
    assert compute_only.granted


def test_admission_allows_storage_writer_above_reserve():
    governor, _ = _governor(_measured(disk_free_bytes=50 * GIB))
    decision = governor.admit(
        MissionMode.STANDARD,
        ResourceRequest(workload=WorkloadClass.ARCHIVE, storage_bytes=GIB),
    )
    assert decision.granted


def test_essential_compute_not_refused_under_breached_reserve():
    # Non-storage, non-optional compute is never refused for disk pressure;
    # only storage writers and shed-list optional work are.
    governor, _ = _governor(_measured(disk_free_bytes=1 * GIB))
    decision = governor.admit(
        MissionMode.STANDARD, ResourceRequest(workload=WorkloadClass.CPU_BOUND)
    )
    assert decision.granted


def test_optional_work_shed_first_under_breached_reserve():
    # BROWSER is on the load-shedding list but not storage-writing by class:
    # under a breached reserve it is refused (shed first) while essential
    # compute (above) is admitted.
    governor, _ = _governor(_measured(disk_free_bytes=1 * GIB))
    decision = governor.admit_profile(
        ResourceProfile.BROWSER,
        ResourceRequest(
            workload=WorkloadClass.BROWSER, profile=ResourceProfile.BROWSER
        ),
    )
    assert not decision.granted
    assert "shedding optional" in decision.reason
    assert WorkloadClass.BROWSER in ResourceGovernor.load_shedding_candidates()


def test_unknown_disk_fails_closed_for_storage_writers_only():
    governor, _ = _governor(_measured(disk_free_bytes=None, disk_total_bytes=None))
    refused = governor.admit(
        MissionMode.STANDARD, ResourceRequest(workload=WorkloadClass.ARCHIVE)
    )
    assert not refused.granted
    assert "unavailable" in refused.reason

    compute = governor.admit(
        MissionMode.STANDARD, ResourceRequest(workload=WorkloadClass.CPU_BOUND)
    )
    assert compute.granted


def test_warn_only_budget_reports_but_does_not_refuse():
    # S1 semantics preserved at the seam: enforcement off (shipped default)
    # computes pressure levels without refusing admission.
    governor, _ = _governor(
        _measured(disk_free_bytes=5 * GIB), budget=_budget(enforcement=False)
    )
    report = governor.storage_pressure(_measured(disk_free_bytes=5 * GIB))
    assert report is not None
    assert report.level is PressureLevel.EXCEEDED
    assert report.reserve_breached
    decision = governor.admit(
        MissionMode.STANDARD, ResourceRequest(workload=WorkloadClass.ARCHIVE)
    )
    assert decision.granted


def test_no_budget_wired_disables_storage_admission():
    probe = MutableProbe(_measured(disk_free_bytes=0))
    governor = ResourceGovernor(_configs(), probe)
    assert governor.storage_pressure(probe.metrics) is None
    assert governor.storage_pressure_shed_candidates(probe.metrics) == ()
    decision = governor.admit(
        MissionMode.STANDARD, ResourceRequest(workload=WorkloadClass.ARCHIVE)
    )
    assert decision.granted


def test_pressure_levels_wire_through_from_disk_free():
    governor, _ = _governor(_measured(disk_free_bytes=50 * GIB))
    assert governor.storage_pressure(_measured(50 * GIB)).level is PressureLevel.OK
    # 14 GiB < 1.5 * 10 GiB reserve -> critical band, not yet breached.
    assert governor.storage_pressure(_measured(14 * GIB)).level is PressureLevel.CRITICAL
    assert governor.storage_pressure(_measured(9 * GIB)).level is PressureLevel.EXCEEDED
    # Projected write: 12 GiB free minus 3 GiB incoming breaches reserve.
    projected = governor.storage_pressure(_measured(12 * GIB), incoming_bytes=3 * GIB)
    assert projected.level is PressureLevel.EXCEEDED


# -- critical: never shed (ADR 0002) -------------------------------------------


def test_critical_workloads_never_refused_for_storage_pressure():
    governor, _ = _governor(_measured(disk_free_bytes=0))
    for workload in CRITICAL_WORKLOADS:
        decision = governor.admit(
            MissionMode.STANDARD,
            ResourceRequest(workload=workload, storage_bytes=50 * GIB),
        )
        assert decision.granted, f"{workload} must never be shed (ADR 0002)"


def test_critical_workloads_never_refused_when_disk_unknown():
    governor, _ = _governor(_measured(disk_free_bytes=None, disk_total_bytes=None))
    for workload in CRITICAL_WORKLOADS:
        decision = governor.admit(
            MissionMode.STANDARD, ResourceRequest(workload=workload)
        )
        assert decision.granted, f"{workload} must never be shed (ADR 0002)"


def test_critical_workload_classification_is_storage_writing_but_exempt():
    # Classification completeness: critical ledger/persistence writers do
    # write storage, yet CRITICAL_WORKLOADS ∩ shed-list is empty and the
    # exemption above governs them.
    assert CRITICAL_WORKLOADS <= STORAGE_WRITING_WORKLOADS
    assert not (CRITICAL_WORKLOADS & set(ResourceGovernor.load_shedding_candidates()))


def test_storage_shed_candidates_ordered_and_exclude_critical():
    governor, probe = _governor(_measured(disk_free_bytes=50 * GIB))
    admitted = {}
    for workload in (
        WorkloadClass.TRAINING_BACKTESTS,
        WorkloadClass.CRITICAL_RAW_MARKET_PERSISTENCE,
        WorkloadClass.ARCHIVE,
        WorkloadClass.ACCOUNT_ORDER_FILL_STATE,
    ):
        decision = governor.admit(
            MissionMode.STANDARD, ResourceRequest(workload=workload)
        )
        assert decision.granted, workload
        admitted[workload] = decision.lease

    # Below pressure: nothing to shed.
    assert governor.storage_pressure_shed_candidates(probe.metrics) == ()

    # Reserve breached: prescribed optional order (ARCHIVE before
    # TRAINING_BACKTESTS) regardless of admission order; critical leases
    # (raw persistence + account/order/fill ledger state) never appear.
    probe.metrics = _measured(disk_free_bytes=1 * GIB)
    candidates = governor.storage_pressure_shed_candidates()
    assert [lease.request.workload for lease in candidates] == [
        WorkloadClass.ARCHIVE,
        WorkloadClass.TRAINING_BACKTESTS,
    ]
    assert all(
        lease.request.workload not in CRITICAL_WORKLOADS for lease in candidates
    )
    # Identification only: shedding candidates are not auto-released.
    assert len(governor.active_leases()) == 4


def test_request_rejects_negative_or_bool_storage_bytes():
    with pytest.raises(ValueError):
        ResourceRequest(workload=WorkloadClass.CPU_BOUND, storage_bytes=-1)
    with pytest.raises(ValueError):
        ResourceRequest(workload=WorkloadClass.CPU_BOUND, storage_bytes=True)  # type: ignore[arg-type]
