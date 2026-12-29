"""S7 placement-tier policy tests (synthetic DBs/entries only, no data moves)."""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from advisorai.lake.catalogue import CatalogueEntry, StorageCatalogue
from advisorai.lake.placement import PlacementConfig, plan_for_catalogue, plan_placement
from advisorai.resources.storage_budget import (
    DEFAULT_CATEGORY_BYTES,
    PressureLevel,
    StorageBudgetConfig,
)

NOW = datetime(2026, 12, 29, tzinfo=UTC)
GIB = 1024**3


def _sha(name: str) -> str:
    return hashlib.sha256(name.encode()).hexdigest()


def _entry(name: str, *, idle_days: float | None = 2.0, **kw) -> CatalogueEntry:
    defaults: dict = {
        "dataset_id": name,
        "dataset_name": name,
        "sha256": _sha(name),
        "tier": "warm",
        "artifact_type": "file",
        "size_bytes": 100,
        "registered_at": (
            None if idle_days is None else (NOW - timedelta(days=idle_days)).isoformat()
        ),
    }
    defaults.update(kw)
    return CatalogueEntry(**defaults)


def _config(**kw) -> PlacementConfig:
    defaults: dict = {
        "hot_within_days": 7,
        "warm_within_days": 30,
        "cold_after_days": 90,
        "hysteresis_days": 3,
        "min_age_in_tier_hours": 48,
        "large_bytes": GIB,
        "tier_budget_bytes": {"hot": 100 * GIB, "warm": 100 * GIB, "cold": 100 * GIB},
    }
    defaults.update(kw)
    return PlacementConfig(**defaults)


def _decision(plan, name: str):
    sha = _sha(name)
    (hit,) = [d for d in plan.decisions if d.sha256 == sha]
    return hit


def test_hard_cold_type_beats_recent_access():
    # 3 idle days: still "recent", but past the 48h min-dwell gate.
    entry = _entry("arch", idle_days=3, artifact_type="spool-archive")
    plan = plan_placement([entry], _config(), now=NOW)
    d = _decision(plan, "arch")
    assert (d.desired_tier, d.effective_tier, d.action) == ("cold", "cold", "move")
    assert d.rule_id == "hard_cold_artifact_type"


def test_hard_hot_ledger_beats_old_age():
    entry = _entry("ledger1", idle_days=200, artifact_type="ledger")
    plan = plan_placement([entry], _config(), now=NOW)
    d = _decision(plan, "ledger1")
    assert (d.desired_tier, d.action) == ("hot", "move")
    assert d.rule_id == "hard_hot_artifact_type"


def test_doc_name_is_cold_even_when_registered_as_file():
    entry = _entry("notes.md", idle_days=1)
    plan = plan_placement([entry], _config(), now=NOW)
    assert _decision(plan, "notes.md").desired_tier == "cold"


def test_large_recent_is_warm_cache_not_hot():
    entry = _entry("big.parquet", idle_days=2, processing_tier="gold", size_bytes=2 * GIB)
    plan = plan_placement([entry], _config(), now=NOW)
    d = _decision(plan, "big.parquet")
    assert (d.desired_tier, d.rule_id) == ("warm", "large_recent_warm_cache")


def test_recent_gold_is_hot_and_recent_silver_is_warm():
    gold = _entry("feat", idle_days=2, processing_tier="gold")
    silver = _entry("hist", idle_days=2, processing_tier="silver")
    plan = plan_placement([gold, silver], _config(), now=NOW)
    assert _decision(plan, "feat").desired_tier == "hot"
    assert _decision(plan, "hist").desired_tier == "warm"


def test_provider_snapshot_and_completed_experiment_go_cold_when_idle():
    snap = _entry("snap", idle_days=40, provider="prov", artifact_type="provider-snapshot")
    snap_recent = _entry(
        "snap2", idle_days=2, provider="prov", artifact_type="provider-snapshot"
    )
    exp_old = _entry(
        "expold", idle_days=40, experiment_ref="e1", artifact_type="experiment-result"
    )
    exp_new = _entry(
        "expnew", idle_days=2, experiment_ref="e1", artifact_type="experiment-result"
    )
    plan = plan_placement([snap, snap_recent, exp_old, exp_new], _config(), now=NOW)
    assert _decision(plan, "snap").desired_tier == "cold"
    assert _decision(plan, "snap2").desired_tier == "warm"
    assert _decision(plan, "expold").desired_tier == "cold"
    assert _decision(plan, "expnew").desired_tier == "warm"


def test_unknown_recency_keeps_current_tier():
    entry = _entry("mystery", idle_days=None, tier="cold")
    plan = plan_placement([entry], _config(), now=NOW)
    d = _decision(plan, "mystery")
    assert (d.action, d.effective_tier, d.rule_id) == ("keep", "cold", "unknown_recency_keep")


def test_hysteresis_blocks_borderline_demotion_then_allows_past_band():
    borderline = _entry("edge92", idle_days=92)  # cold_after 90 + band 3 not met
    past = _entry("edge95", idle_days=95)
    plan = plan_placement([borderline, past], _config(), now=NOW)
    assert _decision(plan, "edge92").action == "blocked_hysteresis"
    assert _decision(plan, "edge92").effective_tier == "warm"
    assert _decision(plan, "edge95").action == "move"
    assert _decision(plan, "edge95").effective_tier == "cold"


def test_hysteresis_blocks_borderline_promotion():
    entry = _entry("cold89", idle_days=89, tier="cold")  # desired warm, 89 > 90-3
    plan = plan_placement([entry], _config(), now=NOW)
    d = _decision(plan, "cold89")
    assert (d.desired_tier, d.action) == ("warm", "blocked_hysteresis")


def test_min_age_in_tier_blocks_even_hard_rules():
    entry = _entry("newarch", idle_days=1, artifact_type="spool-archive")
    blocked = plan_placement([entry], _config(), now=NOW)
    assert _decision(blocked, "newarch").action == "blocked_min_age"
    # Same entry with a long dwell in the current tier moves.
    key = (entry.sha256, entry.version)
    since = {key: (NOW - timedelta(days=10)).isoformat()}
    moved = plan_placement([entry], _config(), now=NOW, tier_since=since)
    assert _decision(moved, "newarch").action == "move"


def test_budget_projection_demotes_idlest_hot_entry():
    config = _config(tier_budget_bytes={"hot": 100, "warm": 10_000, "cold": 10_000})
    fresh = _entry("hotfresh", idle_days=1, processing_tier="gold", size_bytes=80, tier="hot")
    idler = _entry("hotidler", idle_days=6, processing_tier="gold", size_bytes=80, tier="hot")
    plan = plan_placement([fresh, idler], config, now=NOW)
    assert _decision(plan, "hotfresh").effective_tier == "hot"
    d = _decision(plan, "hotidler")
    assert (d.effective_tier, d.rule_id) == ("warm", "budget_hot_demotion")
    assert "budget_hot_over_budget" in d.reason_codes
    reports = {r.tier: r for r in plan.tier_reports}
    assert reports["hot"].projected_bytes == 80
    assert reports["hot"].over_budget_bytes == 0
    assert reports["warm"].projected_bytes == 80
    assert sum(r.projected_bytes for r in plan.tier_reports) == plan.total_bytes == 160


def test_pressure_sheds_boundary_entries_but_never_hard_hot():
    gold = _entry("g6", idle_days=6, processing_tier="gold")
    ledger = _entry("led", idle_days=6, artifact_type="ledger")
    calm = plan_placement([gold, ledger], _config(), now=NOW)
    assert _decision(calm, "g6").desired_tier == "hot"
    hot = plan_placement(
        [gold, ledger], _config(), now=NOW, pressure_level=PressureLevel.CRITICAL
    )
    assert _decision(hot, "g6").desired_tier == "warm"
    assert "pressure_shed" in _decision(hot, "g6").reason_codes
    assert _decision(hot, "led").desired_tier == "hot"


def test_access_hint_overrides_registered_at():
    entry = _entry("hinted", idle_days=200, processing_tier="gold")
    hints = {(entry.sha256, entry.version): (NOW - timedelta(days=1)).isoformat()}
    plan = plan_placement([entry], _config(), now=NOW, access_hints=hints)
    d = _decision(plan, "hinted")
    assert (d.desired_tier, d.idle_days) == ("hot", 1.0)


def test_tier_budgets_derive_from_s1_categories():
    config = PlacementConfig.for_categories(DEFAULT_CATEGORY_BYTES)
    assert config.tier_budget_bytes == {
        "hot": 32 * GIB,  # spool 30 + ledgers 2
        "warm": 40 * GIB,  # lake 25 + artifacts 15
        "cold": 28 * GIB,  # backups 10 + evidence 18
    }
    assert sum(config.tier_budget_bytes.values()) == StorageBudgetConfig().total_bytes


def test_real_storage_yaml_loads_both_s1_and_s7(tmp_path: Path):
    repo = Path(__file__).resolve().parents[2]
    path = repo / "configs" / "storage.yaml"
    budget = StorageBudgetConfig.from_yaml(path)
    assert budget.total_bytes == 100 * GIB
    placement = PlacementConfig.from_yaml(path)
    assert placement.tier_budget_bytes == {"hot": 32 * GIB, "warm": 40 * GIB, "cold": 28 * GIB}
    assert placement.cold_after_days == 90


@pytest.fixture()
def catalogue(tmp_path):
    return StorageCatalogue(tmp_path / "catalogue.sqlite3")


def _register_file(catalogue, tmp_path: Path, name: str, *, idle_days: float, **kw) -> CatalogueEntry:
    path = tmp_path / name
    path.write_bytes(f"payload-{name}".encode())
    entry, _ = catalogue.register_path(
        path,
        dataset_name=name,
        tier=kw.pop("tier", "warm"),
        **kw,
    )
    # Backdate registration so idle maths is deterministic.
    import sqlite3

    conn = sqlite3.connect(catalogue.database_path)
    conn.execute(
        "UPDATE catalogue_entries SET registered_at=? WHERE sha256=?",
        ((NOW - timedelta(days=idle_days)).isoformat(), entry.sha256),
    )
    conn.commit()
    conn.close()
    return entry


def test_dry_run_plan_does_not_write_catalogue(catalogue, tmp_path):
    _register_file(catalogue, tmp_path, "old.bin", idle_days=120)
    plan = plan_for_catalogue(catalogue, _config(), now=NOW)
    payload = plan.to_dict()
    assert payload["dry_run"] is True and payload["moves_files"] is False
    assert payload["move_count"] == 1
    assert {m["sha256"] for m in payload["moves"]} == {plan.decisions[0].sha256}
    assert catalogue.query()[0].tier == "warm"  # untouched by planning
    assert catalogue.list_placement_decisions() == []


def test_apply_updates_tier_logs_once_and_replan_does_not_flap(catalogue, tmp_path):
    path = tmp_path / "old.bin"
    entry = _register_file(catalogue, tmp_path, "old.bin", idle_days=120)
    before = path.read_bytes()

    plan = plan_for_catalogue(catalogue, _config(), now=NOW, plan_id="plan-1")
    result = catalogue.apply_placement_plan(plan)
    assert result["updated"] == 1
    assert catalogue.query()[0].tier == "cold"
    assert path.read_bytes() == before  # metadata only: file untouched

    again = catalogue.apply_placement_plan(plan)  # same plan: idempotent
    assert again["updated"] == 0 and again["already_logged"] == 1
    assert len(catalogue.list_placement_decisions()) == 1

    replan = plan_for_catalogue(catalogue, _config(), now=NOW, plan_id="plan-2")
    assert replan.moves == ()  # no flap: already cold, stays cold
    catalogue.apply_placement_plan(replan)
    assert catalogue.query()[0].tier == "cold"
    decisions = catalogue.list_placement_decisions()
    assert len(decisions) == 2
    assert decisions[0]["applied"] is True
    assert "idle_exceeds_cold_threshold" in decisions[0]["reason_codes"]
    assert entry.sha256 == decisions[0]["sha256"]


def test_record_access_persists_and_drives_catalogue_plan(catalogue, tmp_path):
    entry = _register_file(
        catalogue, tmp_path, "feat.bin", idle_days=200, processing_tier="gold"
    )
    assert catalogue.record_access(entry.sha256, entry.version, NOW.isoformat()) is True
    assert catalogue.record_access("0" * 64, "v1", NOW.isoformat()) is False
    stored = catalogue.query()[0]
    assert stored.last_accessed_at is not None
    plan = plan_for_catalogue(catalogue, _config(), now=NOW)
    assert plan.decisions[0].desired_tier == "hot"


def test_old_snapshot_without_last_accessed_still_imports(tmp_path):
    fresh = StorageCatalogue(tmp_path / "fresh.sqlite3")
    legacy = _entry("legacy", idle_days=2).to_dict()
    legacy.pop("last_accessed_at")
    import hashlib as _hashlib
    import json

    canonical = json.dumps([legacy], sort_keys=True, separators=(",", ":")).encode()
    digest = _hashlib.sha256(canonical).hexdigest()
    result = fresh.import_snapshot(entries=[legacy], expected_sha256=digest)
    assert result["created"] == 1
    assert fresh.query()[0].last_accessed_at is None
