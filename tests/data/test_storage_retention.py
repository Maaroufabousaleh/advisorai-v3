"""S14 retention planner tests (synthetic entries/DBs/files only).

Zero deletions: the planner is pure, so tests assert tmp files' bytes are
unchanged after planning and that every entry stays in the catalogue.
Eligibility matrix entries are built fully synthetic; the catalogue-backed
test uses a tmp StorageCatalogue.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from advisorai.lake.archival import archive_key_for_sha256
from advisorai.lake.catalogue import CatalogueEntry, StorageCatalogue
from advisorai.lake.retention import (
    RetentionConfig,
    RetentionError,
    RetentionRule,
    plan_retention,
    plan_retention_for_catalogue,
)

NOW = datetime(2026, 12, 29, 12, 0, 0, tzinfo=UTC)
REPO_ROOT = Path(__file__).resolve().parents[2]
DAY = timedelta(days=1)


def _sha(name: str) -> str:
    return hashlib.sha256(name.encode()).hexdigest()


def _entry(
    name: str, *, age_days: float = 40, size: int = 100, tmp: Path | None = None, **kw
) -> CatalogueEntry:
    """A spool-classified entry by default (path under a ``spool`` dir)."""
    defaults: dict = {
        "dataset_id": name,
        "dataset_name": name,
        "sha256": _sha(name),
        "version": "v1",
        "tier": "hot",
        "artifact_type": "file",
        "size_bytes": size,
        "source_path": f"/synthetic/spool/{name}.jsonl",
        "registered_at": (NOW - age_days * DAY).isoformat(),
    }
    if tmp is not None:
        defaults["source_path"] = str(tmp)
    defaults.update(kw)
    return CatalogueEntry(**defaults)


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


def _both(entry: CatalogueEntry) -> list[dict]:
    return [_event(entry, "provider_a"), _event(entry, "provider_b")]


def _decision(plan, name: str):
    (hit,) = [e for e in plan.entries if e.dataset_id == name]
    return hit


def _spool_config(**rule_kw) -> RetentionConfig:
    rule = {"older_than_days": 30, "require_verified_archive": True}
    rule.update(rule_kw)
    return RetentionConfig(categories={"spool": RetentionRule(**rule)})


# -- eligibility matrix -------------------------------------------------------


def test_sealed_archived_twice_old_spool_is_planned_with_full_proof():
    entry = _entry("old-spool")
    plan = plan_retention(
        [entry],
        archive_events=_both(entry),
        config=_spool_config(),
        sealed=[(entry.sha256, entry.version)],
        now=NOW,
    )
    decision = _decision(plan, "old-spool")
    assert decision.action == "plan_delete"
    assert decision.category == "spool"
    assert decision.verified_archive_providers == ("provider_a", "provider_b")
    (candidate,) = plan.candidates
    assert candidate.path == entry.source_path
    assert candidate.sha256 == entry.sha256
    assert candidate.bytes == 100
    assert candidate.rule_hits == ("older_than_days:30",)
    assert [p["provider"] for p in candidate.archive_proof] == ["provider_a", "provider_b"]
    assert all(
        p["archive_key"] == archive_key_for_sha256(entry.sha256) for p in candidate.archive_proof
    )
    record = candidate.ledger_record()
    assert record["hash_before_unlink_sha256"] == entry.sha256
    assert record["bytes"] == 100
    assert record["executor_authorized"] is False
    assert record["idempotency_key"] == (f"storage-retention:{plan.plan_id}:{entry.sha256}:v1")
    assert plan.ledger_records() == (record,)
    payload = plan.to_dict()
    assert payload["candidates"][0]["path"] == entry.source_path
    assert payload["candidates"][0]["sha256"] == entry.sha256
    assert payload["candidates"][0]["bytes"] == 100
    json.dumps(payload)  # JSON output must serialize cleanly


def test_pinned_entry_is_excluded_even_when_otherwise_eligible():
    entry = _entry("pinned-one")
    plan = plan_retention(
        [entry],
        archive_events=_both(entry),
        config=_spool_config(),
        sealed=[entry.sha256],  # sha-only attestation matches any version
        pinned=[entry.sha256],
        now=NOW,
    )
    decision = _decision(plan, "pinned-one")
    assert decision.action == "exclude"
    assert "pinned_in_use" in decision.reason_codes
    assert plan.candidates == ()


def test_unsealed_entry_is_excluded():
    entry = _entry("open-spool")
    plan = plan_retention(
        [entry],
        archive_events=_both(entry),
        config=_spool_config(),
        now=NOW,  # no sealed attestation at all
    )
    decision = _decision(plan, "open-spool")
    assert decision.action == "exclude"
    assert "not_sealed" in decision.reason_codes
    assert plan.candidates == ()


def test_irreplaceable_with_one_verified_archive_is_excluded():
    entry = _entry("one-copy")  # irreplaceable by catalogue default
    assert entry.irreplaceable is True
    plan = plan_retention(
        [entry],
        archive_events=[_event(entry, "provider_a")],
        config=_spool_config(),
        sealed=[entry.sha256],
        now=NOW,
    )
    decision = _decision(plan, "one-copy")
    assert decision.action == "exclude"
    assert "irreplaceable_insufficient_verified_archives" in decision.reason_codes
    assert decision.required_verified_archives == 2
    assert plan.candidates == ()


def test_irreplaceable_floor_overrides_rule_archive_waiver():
    # require_verified_archive=False must not weaken the 2-provider floor.
    entry = _entry("floor-one", irreplaceable=True)
    config = _spool_config(require_verified_archive=False)
    plan = plan_retention(
        [entry],
        archive_events=[_event(entry, "provider_a")],
        config=config,
        sealed=[entry.sha256],
        now=NOW,
    )
    assert (
        "irreplaceable_insufficient_verified_archives" in _decision(plan, "floor-one").reason_codes
    )
    assert plan.candidates == ()


def test_replaceable_archive_requirement_follows_rule():
    unarchived = _entry("repl-unarchived", irreplaceable=False)
    one_copy = _entry("repl-one", irreplaceable=False)
    plan = plan_retention(
        [unarchived, one_copy],
        archive_events=[_event(one_copy, "provider_a")],
        config=_spool_config(),  # require_verified_archive=True
        sealed=[unarchived.sha256, one_copy.sha256],
        now=NOW,
    )
    assert "unarchived_required" in _decision(plan, "repl-unarchived").reason_codes
    assert _decision(plan, "repl-one").action == "plan_delete"

    waived = plan_retention(
        [unarchived],
        archive_events=[],
        config=_spool_config(require_verified_archive=False),
        sealed=[unarchived.sha256],
        now=NOW,
    )
    decision = _decision(waived, "repl-unarchived")
    assert decision.action == "plan_delete"
    assert decision.verified_archive_providers == ()


def test_unverified_wrong_key_and_changed_events_never_count_as_proof():
    entry = _entry("bad-proofs")
    events = [
        _event(entry, "provider_a", verified=False),
        _event(entry, "provider_b", archive_key="entries/wrong/key"),
        _event(entry, "provider_c", archived_sha256=_sha("somebody-else")),
    ]
    plan = plan_retention(
        [entry],
        archive_events=events,
        config=_spool_config(),
        sealed=[entry.sha256],
        now=NOW,
    )
    decision = _decision(plan, "bad-proofs")
    assert decision.verified_archive_providers == ()
    assert "irreplaceable_insufficient_verified_archives" in decision.reason_codes


def test_unknown_placement_is_excluded():
    # Path classifies to no known category ("other") and no hint is given.
    entry = _entry("mystery", source_path="/synthetic/nowhere/mystery.bin")
    plan = plan_retention(
        [entry],
        archive_events=_both(entry),
        config=_spool_config(),
        sealed=[entry.sha256],
        now=NOW,
    )
    decision = _decision(plan, "mystery")
    assert decision.category is None
    assert "unknown_placement" in decision.reason_codes
    assert plan.candidates == ()


def test_no_rule_category_is_refused_fail_closed():
    # Config declares only spool; a lake entry has no rule -> excluded.
    entry = _entry(
        "lake-file",
        source_path="/synthetic/lake/part.parquet",
        tier="warm",
    )
    plan = plan_retention(
        [entry],
        archive_events=_both(entry),
        config=_spool_config(),
        sealed=[entry.sha256],
        now=NOW,
    )
    decision = _decision(plan, "lake-file")
    assert decision.category == "lake"
    assert decision.action == "exclude"
    assert "no_retention_rule" in decision.reason_codes


def test_retain_indefinitely_category_is_excluded():
    entry = _entry(
        "evidence-file",
        source_path="/synthetic/evidence/report.md",
        tier="cold",
    )
    plan = plan_retention(
        [entry],
        archive_events=_both(entry),
        sealed=[entry.sha256],
        now=NOW,
    )  # default config: evidence retains indefinitely
    assert "retain_indefinitely" in _decision(plan, "evidence-file").reason_codes
    assert plan.candidates == ()


def test_missing_source_path_is_excluded():
    entry = _entry("pathless", source_path=None)
    plan = plan_retention(
        [entry],
        archive_events=_both(entry),
        config=_spool_config(),
        sealed=[entry.sha256],
        categories={(entry.sha256, entry.version): "spool"},
        now=NOW,
    )
    assert "missing_source_path" in _decision(plan, "pathless").reason_codes


def test_explicit_category_hint_wins_over_path_derivation():
    entry = _entry("hinted", source_path="/synthetic/nowhere/hinted.bin")
    plan = plan_retention(
        [entry],
        archive_events=_both(entry),
        config=_spool_config(),
        sealed=[entry.sha256],
        categories={(entry.sha256, entry.version): "spool"},
        now=NOW,
    )
    decision = _decision(plan, "hinted")
    assert decision.category == "spool"
    assert decision.action == "plan_delete"


# -- age/size boundaries ------------------------------------------------------


def test_age_boundary_is_strictly_older_than_threshold():
    exactly = _entry("exactly-30d", age_days=30)
    one_second_past = _entry(
        "30d-plus-1s",
        registered_at=(NOW - 30 * DAY - timedelta(seconds=1)).isoformat(),
    )
    plan = plan_retention(
        [exactly, one_second_past],
        archive_events=_both(exactly) + _both(one_second_past),
        config=_spool_config(),
        sealed=[exactly.sha256, one_second_past.sha256],
        now=NOW,
    )
    assert "age_not_exceeded" in _decision(plan, "exactly-30d").reason_codes
    assert _decision(plan, "30d-plus-1s").action == "plan_delete"
    assert [c.dataset_id for c in plan.candidates] == ["30d-plus-1s"]


def test_size_boundary_and_combined_age_size_rule():
    config = RetentionConfig(
        categories={
            "spool": RetentionRule(
                older_than_days=30, min_size_bytes=100, require_verified_archive=True
            )
        }
    )
    at_min = _entry("at-min-size", size=100)
    below_min = _entry("below-min-size", size=99)
    plan = plan_retention(
        [at_min, below_min],
        archive_events=_both(at_min) + _both(below_min),
        config=config,
        sealed=[at_min.sha256, below_min.sha256],
        now=NOW,
    )
    assert _decision(plan, "at-min-size").action == "plan_delete"
    assert _decision(plan, "at-min-size").rule_hits == (
        "older_than_days:30",
        "min_size_bytes:100",
    )
    assert "size_below_minimum" in _decision(plan, "below-min-size").reason_codes


def test_unknown_age_excludes_when_age_rule_declared():
    entry = _entry(
        "timeless",
        registered_at=None,
        created_at=None,
        date_end=None,
    )
    plan = plan_retention(
        [entry],
        archive_events=_both(entry),
        config=_spool_config(),
        sealed=[entry.sha256],
        now=NOW,
    )
    decision = _decision(plan, "timeless")
    assert decision.age_seconds is None
    assert "unknown_age" in decision.reason_codes


# -- determinism, fail-closed inputs, executor gate ---------------------------


def test_plan_is_deterministic_regardless_of_input_order():
    a = _entry("det-a", age_days=50)
    b = _entry("det-b", age_days=40)
    c = _entry("det-c", age_days=10)  # too young: excluded either way
    events = _both(a) + _both(b) + _both(c)
    sealed = [a.sha256, b.sha256, c.sha256]
    first = plan_retention(
        [a, b, c], archive_events=events, config=_spool_config(), sealed=sealed, now=NOW
    )
    second = plan_retention(
        [c, a, b],
        archive_events=list(reversed(events)),
        config=_spool_config(),
        sealed=list(reversed(sealed)),
        now=NOW,
    )
    assert first.manifest_sha256 == second.manifest_sha256
    assert first.plan_id == second.plan_id
    assert first.to_dict() == second.to_dict()
    # Oldest candidate first.
    assert [cand.dataset_id for cand in first.candidates] == ["det-a", "det-b"]


def test_duplicate_identity_and_malformed_inputs_fail_closed():
    entry = _entry("dup")
    with pytest.raises(RetentionError, match="duplicate catalogue identity"):
        plan_retention([entry, entry], config=_spool_config(), now=NOW)
    with pytest.raises(RetentionError, match="missing required keys"):
        plan_retention([entry], archive_events=[{"sha256": entry.sha256}], now=NOW)
    with pytest.raises(RetentionError, match="malformed sealed identity"):
        plan_retention([entry], sealed=["not-a-sha"], now=NOW)
    with pytest.raises(RetentionError, match="malformed pinned identity"):
        plan_retention([entry], pinned=[42], now=NOW)


def test_executor_is_explicitly_gated():
    entry = _entry("gated")
    plan = plan_retention(
        [entry],
        archive_events=_both(entry),
        config=_spool_config(),
        sealed=[entry.sha256],
        now=NOW,
    )
    payload = plan.to_dict()
    assert payload["dry_run"] is True
    assert payload["deletions_executed"] is False
    assert payload["executor"]["authorized"] is False
    assert "owner authorization" in payload["executor"]["reason"]
    assert payload["executor"]["hash_before_unlink_required"] is True
    # No caller can flip the gate on through plan construction.
    with pytest.raises(RetentionError, match="not authorized"):
        replace(plan, executor_authorized=True)
    with pytest.raises(RetentionError, match="always dry-run"):
        replace(plan, dry_run=False)
    with pytest.raises(RetentionError, match="executes no deletions"):
        replace(plan, deletions_executed=True)


def test_config_validation_is_fail_closed():
    with pytest.raises(RetentionError, match="cannot combine"):
        RetentionRule(retain_indefinitely=True, older_than_days=30)
    with pytest.raises(RetentionError, match="needs older_than_days"):
        RetentionRule()
    with pytest.raises(RetentionError, match="unknown retention category"):
        RetentionConfig(categories={"moon": RetentionRule(older_than_days=1)})
    with pytest.raises(RetentionError, match="at least 2"):
        RetentionConfig(required_providers_irreplaceable=1)
    with pytest.raises(RetentionError, match="unknown retention keys"):
        RetentionConfig.from_mapping({"retention": {"nonsense": 1}})
    with pytest.raises(RetentionError, match="unknown retention rule keys"):
        RetentionRule.from_mapping({"older_than_months": 1})


def test_shipped_yaml_defaults_are_extremely_conservative():
    config = RetentionConfig.from_yaml(REPO_ROOT / "configs" / "storage.yaml")
    spool = config.rule_for("spool")
    assert spool is not None
    assert spool.older_than_days == 30.0
    assert spool.require_verified_archive is True
    assert spool.retain_indefinitely is False
    for name in ("lake", "evidence", "ledgers", "backups", "artifacts"):
        rule = config.rule_for(name)
        assert rule is not None and rule.retain_indefinitely is True
    assert config.required_providers_irreplaceable == 2
    # Code defaults match the shipped YAML (no drift between the two).
    assert RetentionConfig().categories.keys() == config.categories.keys()


# -- catalogue integration + zero-deletion proof ------------------------------


def test_catalogue_plan_and_zero_deletions(tmp_path: Path):
    spool_dir = tmp_path / "spool"
    spool_dir.mkdir()
    payload_path = spool_dir / "raw-http.jsonl"
    payload = b'{"synthetic": true}\n'
    payload_path.write_bytes(payload)
    sha = hashlib.sha256(payload).hexdigest()

    catalogue = StorageCatalogue(tmp_path / "catalogue.sqlite3")
    entry = CatalogueEntry(
        dataset_id="real-spool",
        dataset_name="raw-http",
        sha256=sha,
        tier="hot",
        artifact_type="file",
        size_bytes=len(payload),
        source_path=str(payload_path),
        registered_at=(NOW - 60 * DAY).isoformat(),
    )
    catalogue.register(entry)
    for provider in ("provider_a", "provider_b"):
        assert catalogue.record_archive_event(
            sha,
            "v1",
            provider=provider,
            archived_sha256=sha,
            archive_key=archive_key_for_sha256(sha),
            archived_at=NOW.isoformat(),
            verified=True,
        )

    plan = plan_retention_for_catalogue(
        catalogue,
        _spool_config(),
        sealed=[sha],
        now=NOW,
    )
    (candidate,) = plan.candidates
    assert candidate.path == str(payload_path)
    assert candidate.bytes == len(payload)
    # Zero deletions: bytes untouched, catalogue row intact.
    assert payload_path.read_bytes() == payload
    assert [e.dataset_id for e in catalogue.query()] == ["real-spool"]

    # Without sealed attestation the same catalogue plans nothing.
    unattested = plan_retention_for_catalogue(catalogue, _spool_config(), now=NOW)
    assert unattested.candidates == ()
    assert "not_sealed" in unattested.entries[0].reason_codes
    assert payload_path.read_bytes() == payload
