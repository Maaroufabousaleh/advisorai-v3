"""S8 incremental archival planner tests (synthetic DBs/entries only).

Zero transfers: fake ArchiveBackends raise if any transfer method is
called, the planner is fed synthetic entries/events, and catalogue-backed
tests use tmp files whose bytes are asserted unchanged.
"""

from __future__ import annotations

import copy
import hashlib
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from advisorai.lake.archival import (
    ArchivalConfig,
    ArchivalError,
    archive_key_for_sha256,
    plan_archival_for_catalogue,
    plan_archival_transfers,
)
from advisorai.lake.catalogue import CatalogueEntry, StorageCatalogue

NOW = datetime(2026, 12, 29, tzinfo=UTC)
GIB = 1024**3
REPO_ROOT = Path(__file__).resolve().parents[2]


def _sha(name: str) -> str:
    return hashlib.sha256(name.encode()).hexdigest()


def _entry(name: str, *, tier: str = "cold", size: int = 100, **kw) -> CatalogueEntry:
    defaults: dict = {
        "dataset_id": name,
        "dataset_name": name,
        "sha256": _sha(name),
        "tier": tier,
        "artifact_type": "file",
        "size_bytes": size,
        "source_path": f"/synthetic/{name}",
        "registered_at": (NOW - timedelta(days=30)).isoformat(),
    }
    defaults.update(kw)
    return CatalogueEntry(**defaults)


def _config(**kw) -> ArchivalConfig:
    defaults: dict = {
        "eligible_tiers": ("cold", "warm"),
        "max_job_bytes": 250,
        "max_entries_per_job": 2,
        "required_providers_irreplaceable": 2,
        "providers": ("provider_a", "provider_b"),
    }
    defaults.update(kw)
    return ArchivalConfig(**defaults)


def _decision(plan, name: str):
    (hit,) = [e for e in plan.entries if e.dataset_id == name]
    return hit


def _event(entry: CatalogueEntry, provider: str, **kw) -> dict:
    row = {
        "sha256": entry.sha256,
        "version": entry.version,
        "provider": provider,
        "archived_sha256": entry.sha256,
        "archive_key": archive_key_for_sha256(entry.sha256),
        "archived_at": NOW.isoformat(),
        "verified": True,
    }
    row.update(kw)
    return row


class _ExplodingBackend:
    """ArchiveBackend-shaped double: any transfer call fails the test."""

    def __init__(self, name: str) -> None:
        self.name = name

    def put(self, key: str, payload: bytes):  # pragma: no cover - must never run
        raise AssertionError("planner must not invoke put")

    def get(self, key: str):  # pragma: no cover - must never run
        raise AssertionError("planner must not invoke get")

    def verify(self, obj: object):  # pragma: no cover - must never run
        raise AssertionError("planner must not invoke verify")


# -- delta semantics ---------------------------------------------------------


def test_new_entries_queue_to_both_providers_cold_first_hot_skipped():
    cold = _entry("cold1", tier="cold")
    warm = _entry("warm1", tier="warm")
    hot = _entry("hot1", tier="hot")
    # Warm listed first on purpose: job fill order must still be cold-first.
    plan = plan_archival_transfers(
        [warm, hot, cold],
        config=_config(max_job_bytes=10 * GIB, max_entries_per_job=100),
        providers=[_ExplodingBackend("provider_a"), _ExplodingBackend("provider_b")],
        now=NOW,
    )
    assert _decision(plan, "cold1").action == "queue"
    assert _decision(plan, "cold1").providers_needed == ("provider_a", "provider_b")
    assert _decision(plan, "warm1").action == "queue"
    assert _decision(plan, "hot1").action == "skip_ineligible_tier"
    assert {j.provider for j in plan.jobs} == {"provider_a", "provider_b"}
    for job in plan.jobs:
        assert [i.dataset_id for i in job.entries] == ["cold1", "warm1"]
        assert all(i.archive_key == archive_key_for_sha256(i.sha256) for i in job.entries)
    payload = plan.to_dict()
    assert payload["dry_run"] is True
    assert payload["transfers_executed"] is False and payload["moves_files"] is False


def test_unchanged_entry_archived_on_both_providers_is_up_to_date():
    entry = _entry("done")
    events = [_event(entry, "provider_a"), _event(entry, "provider_b")]
    plan = plan_archival_transfers([entry], archive_events=events, config=_config(), now=NOW)
    d = _decision(plan, "done")
    assert d.action == "up_to_date"
    assert d.reason_codes == ("already_archived_current",)
    assert d.providers_already_archived == ("provider_a", "provider_b")
    assert plan.jobs == ()


def test_partially_archived_entry_queues_only_to_missing_provider():
    entry = _entry("half")
    plan = plan_archival_transfers(
        [entry], archive_events=[_event(entry, "provider_a")], config=_config(), now=NOW
    )
    d = _decision(plan, "half")
    assert d.action == "queue"
    assert d.providers_needed == ("provider_b",)
    assert [j.provider for j in plan.jobs] == ["provider_b"]


def test_changed_since_archive_requeues_with_reason():
    entry = _entry("changed")
    stale = _sha("previous-content")
    events = [
        _event(entry, "provider_a", archived_sha256=stale),
        _event(entry, "provider_b", archived_sha256=stale),
    ]
    plan = plan_archival_transfers([entry], archive_events=events, config=_config(), now=NOW)
    d = _decision(plan, "changed")
    assert d.action == "queue"
    assert "changed_since_archive" in d.reason_codes
    assert {j.provider for j in plan.jobs} == {"provider_a", "provider_b"}


def test_unverified_and_wrong_key_events_do_not_satisfy():
    unverified = _entry("unverified")
    wrong_key = _entry("wrongkey")
    events = [
        _event(unverified, "provider_a", verified=False),
        _event(unverified, "provider_b", verified=False),
        _event(wrong_key, "provider_a", archive_key="entries/xx/not-the-key"),
        _event(wrong_key, "provider_b", archive_key="entries/xx/not-the-key"),
    ]
    plan = plan_archival_transfers([unverified, wrong_key], archive_events=events, config=_config(), now=NOW)
    du = _decision(plan, "unverified")
    assert du.action == "queue" and "archive_event_unverified" in du.reason_codes
    dw = _decision(plan, "wrongkey")
    assert dw.action == "queue" and "archive_event_key_mismatch" in dw.reason_codes
    assert len(plan.jobs) == 2  # one batched job per provider, both entries in each
    assert all(len(j.entries) == 2 for j in plan.jobs)


def test_archive_event_for_other_version_does_not_satisfy():
    v1 = _entry("versioned", version="v1")
    v2 = _entry("versioned", version="v2")  # same sha/dataset, new version row
    plan = plan_archival_transfers(
        [v2], archive_events=[_event(v1, "provider_a"), _event(v1, "provider_b")], config=_config(), now=NOW
    )
    assert plan.entries[0].action == "queue"
    assert plan.entries[0].providers_needed == ("provider_a", "provider_b")


# -- batching ------------------------------------------------------------------


def test_byte_cap_splits_jobs_per_provider():
    entries = [_entry(f"b{i}", size=100) for i in range(3)]
    plan = plan_archival_transfers(
        entries, config=_config(max_job_bytes=250, max_entries_per_job=100), now=NOW
    )
    for provider in ("provider_a", "provider_b"):
        jobs = [j for j in plan.jobs if j.provider == provider]
        assert [len(j.entries) for j in jobs] == [2, 1]
        assert all(j.total_bytes <= 250 for j in jobs)
    # No entry dropped or duplicated per provider.
    for provider in ("provider_a", "provider_b"):
        seen = [i.sha256 for j in plan.jobs if j.provider == provider for i in j.entries]
        assert sorted(seen) == sorted(e.sha256 for e in entries)


def test_entry_cap_splits_jobs_per_provider():
    entries = [_entry(f"c{i}", size=1) for i in range(5)]
    plan = plan_archival_transfers(
        entries, config=_config(max_job_bytes=10 * GIB, max_entries_per_job=2), now=NOW
    )
    for provider in ("provider_a", "provider_b"):
        jobs = [j for j in plan.jobs if j.provider == provider]
        assert [len(j.entries) for j in jobs] == [2, 2, 1]


def test_oversize_entry_is_flagged_singleton_not_dropped():
    big = _entry("big", size=10_000)
    small = _entry("small", size=10)
    plan = plan_archival_transfers([small, big], config=_config(max_job_bytes=250, max_entries_per_job=100), now=NOW)
    d = _decision(plan, "big")
    assert d.action == "queue" and d.flagged is True
    assert "oversize_singleton" in d.reason_codes
    for provider in ("provider_a", "provider_b"):
        jobs = [j for j in plan.jobs if j.provider == provider]
        singletons = [j for j in jobs if j.oversize_singleton]
        assert len(singletons) == 1
        assert [i.dataset_id for i in singletons[0].entries] == ["big"]
        assert singletons[0].total_bytes == 10_000


# -- two-provider rule ---------------------------------------------------------


def test_irreplaceable_with_one_provider_is_flagged_and_not_queued():
    entry = _entry("precious")  # irreplaceable by fail-closed default
    assert entry.irreplaceable is True
    plan = plan_archival_transfers([entry], config=_config(), providers=["provider_a"], now=NOW)
    d = _decision(plan, "precious")
    assert d.action == "blocked" and d.flagged is True
    assert "irreplaceable_needs_two_providers" in d.reason_codes
    assert plan.jobs == ()  # never silently single-copied


def test_irreplaceable_missing_second_provider_with_one_qualified_still_not_queued():
    entry = _entry("precious2")
    events = [_event(entry, "provider_a")]  # archived on the only qualified provider
    plan = plan_archival_transfers(
        [entry], archive_events=events, config=_config(), providers=["provider_a"], now=NOW
    )
    d = _decision(plan, "precious2")
    # One copy exists but the two-provider requirement is unmet: surface it.
    assert d.action == "blocked" and d.flagged is True
    assert plan.jobs == ()


def test_replaceable_entry_queues_to_single_provider():
    entry = _entry("disposable", irreplaceable=False)
    plan = plan_archival_transfers([entry], config=_config(), providers=["provider_a"], now=NOW)
    d = _decision(plan, "disposable")
    assert d.action == "queue" and not d.flagged
    assert [j.provider for j in plan.jobs] == ["provider_a"]


def test_no_qualified_providers_blocks_everything_eligible():
    entries = [_entry("a"), _entry("b", irreplaceable=False)]
    plan = plan_archival_transfers(entries, config=_config(), providers=[], now=NOW)
    assert plan.jobs == ()
    assert all(e.action == "blocked" and e.flagged for e in plan.entries)
    assert _decision(plan, "a").providers_needed == ()
    assert "insufficient_providers" in _decision(plan, "b").reason_codes


def test_missing_source_path_is_blocked_not_queued():
    entry = _entry("orphan", source_path=None)
    plan = plan_archival_transfers([entry], config=_config(), now=NOW)
    d = _decision(plan, "orphan")
    assert d.action == "blocked" and "missing_source_path" in d.reason_codes
    assert plan.jobs == ()


def test_duplicate_provider_names_rejected():
    with pytest.raises(ArchivalError, match="distinct"):
        plan_archival_transfers(
            [_entry("x")],
            config=_config(),
            providers=[_ExplodingBackend("provider_a"), _ExplodingBackend("Provider_A ")],
            now=NOW,
        )
    with pytest.raises(ArchivalError, match="at least 2"):
        _config(required_providers_irreplaceable=1)


# -- idempotence / purity --------------------------------------------------------


def test_replan_same_manifest_hash_at_later_instant_and_shuffled_input():
    entries = [_entry("one"), _entry("two", tier="warm"), _entry("three", tier="hot")]
    events = [_event(entries[0], "provider_a")]
    first = plan_archival_transfers(entries, archive_events=events, config=_config(), now=NOW)
    second = plan_archival_transfers(
        list(reversed(entries)),
        archive_events=list(reversed(events)),
        config=_config(),
        now=NOW + timedelta(days=7),
    )
    assert first.manifest_sha256 == second.manifest_sha256
    assert first.plan_id == second.plan_id
    assert [j.job_id for j in first.jobs] == [j.job_id for j in second.jobs]
    p1, p2 = first.to_dict(), second.to_dict()
    p1.pop("generated_at")
    p2.pop("generated_at")
    assert p1 == p2


def test_planner_does_not_mutate_inputs():
    entries = [_entry("pure")]
    events = [_event(entries[0], "provider_a", verified=False)]
    entries_before = copy.deepcopy(entries)
    events_before = copy.deepcopy(events)
    plan_archival_transfers(entries, archive_events=events, config=_config(), now=NOW)
    assert entries == entries_before
    assert events == events_before


# -- catalogue integration -------------------------------------------------------


@pytest.fixture()
def catalogue(tmp_path):
    return StorageCatalogue(tmp_path / "catalogue.sqlite3")


def test_catalogue_archive_events_record_list_and_idempotence(catalogue, tmp_path):
    path = tmp_path / "asset.bin"
    path.write_bytes(b"s8-payload")
    entry, _ = catalogue.register_path(path, tier="cold", irreplaceable=False)
    assert entry.irreplaceable is False
    key = archive_key_for_sha256(entry.sha256)

    assert catalogue.record_archive_event(
        entry.sha256, entry.version, provider="Provider_A",
        archived_sha256=entry.sha256, archive_key=key, archived_at=NOW.isoformat(),
    ) is True
    # Identical re-record is a no-op.
    assert catalogue.record_archive_event(
        entry.sha256, entry.version, provider="provider_a",
        archived_sha256=entry.sha256, archive_key=key, archived_at=NOW.isoformat(),
    ) is False
    # Unknown entry records nothing.
    assert catalogue.record_archive_event(
        "0" * 64, "v1", provider="provider_a",
        archived_sha256=entry.sha256, archive_key=key,
    ) is False
    rows = catalogue.list_archive_events()
    assert len(rows) == 1 and rows[0]["provider"] == "provider_a" and rows[0]["verified"] is True
    assert catalogue.list_archive_events(provider="provider_b") == []

    with pytest.raises(ValueError, match="archived_sha256"):
        catalogue.record_archive_event(
            entry.sha256, entry.version, provider="provider_a",
            archived_sha256="nope", archive_key=key,
        )
    with pytest.raises(ValueError, match="archive_key"):
        catalogue.record_archive_event(
            entry.sha256, entry.version, provider="provider_a",
            archived_sha256=entry.sha256, archive_key="../escape",
        )


def test_unverified_event_then_verified_retry_both_recorded(catalogue, tmp_path):
    path = tmp_path / "retry.bin"
    path.write_bytes(b"retry-payload")
    entry, _ = catalogue.register_path(path, tier="warm")
    key = archive_key_for_sha256(entry.sha256)
    kw = dict(provider="provider_a", archived_sha256=entry.sha256, archive_key=key)
    assert catalogue.record_archive_event(entry.sha256, entry.version, verified=False, **kw) is True
    assert catalogue.record_archive_event(entry.sha256, entry.version, verified=True, **kw) is True
    rows = catalogue.list_archive_events()
    assert [r["verified"] for r in rows] == [False, True]
    assert len(catalogue.list_archive_events(verified_only=True)) == 1


def test_catalogue_plan_dry_run_purity_and_delta(catalogue, tmp_path):
    cold_path = tmp_path / "cold.bin"
    cold_path.write_bytes(b"cold-bytes")
    warm_path = tmp_path / "warm.bin"
    warm_path.write_bytes(b"warm-bytes")
    cold, _ = catalogue.register_path(cold_path, tier="cold")
    warm, _ = catalogue.register_path(warm_path, tier="warm", irreplaceable=False)
    # Cold is recorded archived on provider_a only -> needs provider_b.
    catalogue.record_archive_event(
        cold.sha256, cold.version, provider="provider_a",
        archived_sha256=cold.sha256, archive_key=archive_key_for_sha256(cold.sha256),
    )
    before = (cold_path.read_bytes(), warm_path.read_bytes())
    events_before = catalogue.list_archive_events()

    plan = plan_archival_for_catalogue(catalogue, _config(), now=NOW)
    payload = plan.to_dict()
    assert payload["dry_run"] is True and payload["transfers_executed"] is False
    dc = _decision(plan, "cold")  # dataset_id defaults to the path stem
    assert dc.action == "queue" and dc.providers_needed == ("provider_b",)
    dw = _decision(plan, "warm")
    assert dw.action == "queue" and dw.providers_needed == ("provider_a",)
    # Planning wrote nothing: files, rows, and events unchanged.
    assert (cold_path.read_bytes(), warm_path.read_bytes()) == before
    assert catalogue.count() == 2
    assert catalogue.list_archive_events() == events_before
    assert all(r["tier"] in {"cold", "warm"} for r in payload["entries"])


def test_pre_s8_catalogue_migrates_with_irreplaceable_default(tmp_path):
    legacy = tmp_path / "legacy.sqlite3"
    conn = sqlite3.connect(legacy)
    conn.execute(
        """
        CREATE TABLE catalogue_entries (
            row_id INTEGER PRIMARY KEY AUTOINCREMENT,
            dataset_id TEXT NOT NULL, dataset_name TEXT NOT NULL,
            provider TEXT, source TEXT, tier TEXT NOT NULL,
            processing_tier TEXT, date_start TEXT, date_end TEXT,
            experiment_ref TEXT, artifact_type TEXT NOT NULL,
            sha256 TEXT NOT NULL, size_bytes INTEGER NOT NULL DEFAULT 0,
            provenance TEXT, source_path TEXT, version TEXT NOT NULL,
            created_at TEXT, registered_at TEXT NOT NULL,
            UNIQUE (sha256, version))
        """
    )
    conn.execute(
        "INSERT INTO catalogue_entries (dataset_id,dataset_name,tier,artifact_type,"
        "sha256,size_bytes,version,registered_at,source_path) VALUES (?,?,?,?,?,?,?,?,?)",
        ("legacy", "legacy", "cold", "file", _sha("legacy"), 3, "v1",
         NOW.isoformat(), "/synthetic/legacy"),
    )
    conn.commit()
    conn.close()
    migrated = StorageCatalogue(legacy)
    (entry,) = migrated.query()
    assert entry.irreplaceable is True  # fail-closed for pre-S8 rows
    assert entry.last_accessed_at is None
    plan = plan_archival_for_catalogue(migrated, _config(), providers=["provider_a"], now=NOW)
    assert plan.entries[0].action == "blocked"  # single provider cannot take it


def test_legacy_snapshot_without_irreplaceable_imports_fail_closed(tmp_path):
    fresh = StorageCatalogue(tmp_path / "fresh.sqlite3")
    legacy = _entry("legacy-snap").to_dict()
    legacy.pop("irreplaceable")
    import hashlib as _hashlib
    import json

    canonical = json.dumps([legacy], sort_keys=True, separators=(",", ":")).encode()
    digest = _hashlib.sha256(canonical).hexdigest()
    result = fresh.import_snapshot(entries=[legacy], expected_sha256=digest)
    assert result["created"] == 1
    assert fresh.query()[0].irreplaceable is True


# -- config ------------------------------------------------------------------------


def test_real_storage_yaml_archival_block_loads():
    config = ArchivalConfig.from_yaml(REPO_ROOT / "configs" / "storage.yaml")
    assert config.eligible_tiers == ("cold", "warm")
    assert config.max_job_bytes == GIB
    assert config.max_entries_per_job == 100
    assert config.required_providers_irreplaceable == 2
    assert config.providers == ("provider_a", "provider_b")


def test_archival_config_rejects_unknown_keys_and_tiers():
    with pytest.raises(ArchivalError, match="unknown archival keys"):
        ArchivalConfig.from_mapping({"archival": {"bogus": 1}})
    with pytest.raises(ArchivalError, match="unknown eligible tiers"):
        _config(eligible_tiers=("tepid",))
