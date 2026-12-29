"""S11 periodic integrity drill tests (synthetic sources + local FS only).

The drill is verify-only: a counting backend proves zero puts (and the
exact get count) in every scenario. Corruption/missing objects, lake
manifest drift, seeded sampling reproducibility, the qualification
gate, dry-run, and the catalogue ledger are all exercised against a
synthetic catalogue + ``LocalFilesystemBackend`` (the S9 drill backend).
No real provider is touched.
"""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

import pytest

from advisorai.archive.local import LocalFilesystemBackend
from advisorai.lake import DataLake, StorageCatalogue, run_integrity_drill
from advisorai.lake.archival import archive_key_for_sha256
from advisorai.lake.catalogue import CatalogueEntry
from advisorai.lake.integrity_drills import IntegrityDrillConfig, IntegrityDrillError


def _sha(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


class _CountingBackend:
    """Wraps a real backend, counting puts/gets per key."""

    def __init__(self, inner) -> None:
        self._inner = inner
        self.name = inner.name
        self.put_counts: Counter[str] = Counter()
        self.get_counts: Counter[str] = Counter()

    def reset(self) -> None:
        self.put_counts.clear()
        self.get_counts.clear()

    def put(self, key, payload):
        self.put_counts[key] += 1
        return self._inner.put(key, payload)

    def get(self, key):
        self.get_counts[key] += 1
        return self._inner.get(key)

    def verify(self, obj):
        return self._inner.verify(obj)


class _World:
    """Catalogue entries archived (put + verified event) on local_a."""

    def __init__(self, tmp_path: Path, names: tuple[str, ...]) -> None:
        self.tmp = tmp_path
        self.catalogue = StorageCatalogue(tmp_path / "catalogue.sqlite3")
        self.backend = _CountingBackend(
            LocalFilesystemBackend(tmp_path / "archive-a", name="local_a")
        )
        self.entries: list[CatalogueEntry] = []
        self.payloads: dict[str, bytes] = {}
        for name in names:
            payload = f"payload-{name}".encode()
            entry = CatalogueEntry(
                dataset_id=name,
                dataset_name=name,
                sha256=_sha(payload),
                tier="cold",
                size_bytes=len(payload),
                irreplaceable=True,
            )
            self.catalogue.register(entry)
            key = archive_key_for_sha256(entry.sha256)
            self.backend.put(key, payload)
            assert self.catalogue.record_archive_event(
                entry.sha256,
                entry.version,
                provider="local_a",
                archived_sha256=entry.sha256,
                archive_key=key,
            )
            self.entries.append(entry)
            self.payloads[name] = payload
        self.backend.reset()

    def drill(self, **kw):
        kw.setdefault("config", IntegrityDrillConfig(qualified_providers=("local_a",)))
        kw.setdefault("backends", {"local_a": self.backend})
        kw.setdefault("drill_id", "drill-test")
        return run_integrity_drill(self.catalogue, **kw)

    def object_path(self, entry: CatalogueEntry) -> Path:
        return self.backend._inner.path_for(archive_key_for_sha256(entry.sha256))


def _lake_world(tmp_path: Path):
    """Catalogue + DataLake with two bronze manifests registered (S3 scan)."""
    catalogue = StorageCatalogue(tmp_path / "catalogue.sqlite3")
    lake_root = tmp_path / "lake"
    lake = DataLake(lake_root)
    manifests = []
    for i in (1, 2):
        manifests.append(
            lake.write_bronze(
                dataset=f"ds_{i}",
                payload=f'{{"price":"{i}"}}'.encode(),
                source_family="native_venue",
                origin="approved-venue",
                first_available_at=datetime(2026, 8, 4, 12, 0, tzinfo=UTC),
                ingested_at=datetime(2026, 8, 4, 12, 0, 1, tzinfo=UTC),
                parser_version="native-v1",
            )
        )
    catalogue.rebuild_from_scan(lake_root)
    return catalogue, lake_root, manifests


# -- happy path / verify-only -------------------------------------------------


def test_ok_path_all_entries_verified_put_count_zero(tmp_path):
    world = _World(tmp_path, ("a", "b", "c"))
    report = world.drill()
    assert report.verdict == "PASS"
    assert report.population_count == 3
    assert report.sampled_count == 3
    assert report.outcome_counts == {"ok": 3}
    assert report.backend_gets == 3
    assert report.to_dict()["backend_puts"] == 0
    assert world.backend.put_counts == Counter()
    assert sum(world.backend.get_counts.values()) == 3
    # Ledger: one ok row per entry under this drill id.
    events = world.catalogue.list_integrity_drill_events(drill_id="drill-test")
    assert len(events) == 3
    assert {e["outcome"] for e in events} == {"ok"}
    assert {e["sha256"] for e in events} == {e.sha256 for e in world.entries}


def test_corrupted_object_detected_and_named(tmp_path):
    world = _World(tmp_path, ("a", "b", "c"))
    bad = world.entries[1]
    world.object_path(bad).write_bytes(b"tampered-bytes")
    report = world.drill()
    assert report.verdict == "FAIL"
    assert report.outcome_counts == {"ok": 2, "mismatch": 1}
    by_sha = {r["sha256"]: r for r in report.results}
    assert by_sha[bad.sha256]["outcome"] == "mismatch"
    assert by_sha[bad.sha256]["observed_sha256"] == _sha(b"tampered-bytes")
    assert any("mismatch" in d and bad.sha256[:16] in d and "local_a" in d for d in report.diffs)
    events = world.catalogue.list_integrity_drill_events(drill_id="drill-test", outcome="mismatch")
    assert [e["sha256"] for e in events] == [bad.sha256]
    assert world.backend.put_counts == Counter()


def test_missing_object_detected_and_named(tmp_path):
    world = _World(tmp_path, ("a", "b"))
    gone = world.entries[0]
    world.object_path(gone).unlink()
    report = world.drill()
    assert report.verdict == "FAIL"
    by_sha = {r["sha256"]: r for r in report.results}
    assert by_sha[gone.sha256]["outcome"] == "missing"
    assert by_sha[gone.sha256]["observed_sha256"] is None
    assert any("missing" in d and gone.sha256[:16] in d for d in report.diffs)
    assert world.backend.put_counts == Counter()


def test_no_backend_for_provider_is_named_error(tmp_path):
    world = _World(tmp_path, ("a",))
    report = world.drill(backends={})
    assert report.verdict == "FAIL"
    assert report.results[0]["outcome"] == "error"
    assert "no_backend_for_provider:local_a" in report.results[0]["detail"]


# -- seeded sampling ------------------------------------------------------------


def test_seeded_sample_reproducible_and_recorded(tmp_path):
    world = _World(tmp_path, tuple(f"n{i}" for i in range(8)))
    first = world.drill(seed=7, sample_size=3, drill_id="drill-s1")
    second = world.drill(seed=7, sample_size=3, drill_id="drill-s2")
    assert first.verdict == second.verdict == "PASS"
    assert first.sampled_keys == second.sampled_keys
    assert len(first.sampled_keys) == 3
    assert first.population_count == 8
    sampled_shas = {k["sha256"] for k in first.sampled_keys}
    assert {r["sha256"] for r in first.results} == sampled_shas
    assert sum(world.backend.get_counts.values()) == 6  # 3 per run
    assert world.backend.put_counts == Counter()


def test_sample_size_validation(tmp_path):
    world = _World(tmp_path, ("a",))
    for bad in (0, -1, True, "3"):
        with pytest.raises(IntegrityDrillError):
            world.drill(sample_size=bad)  # type: ignore[arg-type]
    with pytest.raises(IntegrityDrillError):
        world.drill(seed="x")  # type: ignore[arg-type]
    assert world.backend.get_counts == Counter()


# -- qualification gate / dry run -----------------------------------------------


def test_unqualified_provider_refused_before_any_call(tmp_path):
    world = _World(tmp_path, ("a", "b"))
    with pytest.raises(IntegrityDrillError, match="unqualified"):
        world.drill(config=IntegrityDrillConfig())
    assert world.backend.get_counts == Counter()
    assert world.catalogue.list_integrity_drill_events(drill_id="drill-test") == []


def test_unqualified_override_proceeds_and_is_recorded(tmp_path):
    world = _World(tmp_path, ("a",))
    report = world.drill(config=IntegrityDrillConfig(allow_unqualified_override=True))
    assert report.verdict == "PASS"
    assert report.override_used is True


def test_dry_run_makes_no_calls_and_records_nothing(tmp_path):
    world = _World(tmp_path, ("a", "b", "c"))
    report = world.drill(dry_run=True, seed=3, sample_size=2)
    assert report.verdict == "DRY_RUN"
    assert report.sampled_count == 2
    assert report.results == ()
    assert report.recorded_events == 0
    assert world.backend.get_counts == Counter()
    assert world.backend.put_counts == Counter()
    assert world.catalogue.list_integrity_drill_events() == []


def test_empty_population_fails_loudly(tmp_path):
    catalogue = StorageCatalogue(tmp_path / "catalogue.sqlite3")
    report = run_integrity_drill(
        catalogue,
        {},
        drill_id="drill-empty",
        config=IntegrityDrillConfig(qualified_providers=("local_a",)),
    )
    assert report.verdict == "FAIL"
    assert any("nothing_to_verify" in d for d in report.diffs)


# -- lake manifests ---------------------------------------------------------------


def test_lake_manifests_reverified_against_catalogue_and_bytes(tmp_path):
    catalogue, lake_root, manifests = _lake_world(tmp_path)
    report = run_integrity_drill(
        catalogue,
        {},
        lake_root=lake_root,
        drill_id="drill-lake",
        config=IntegrityDrillConfig(qualified_providers=("local_a",)),
    )
    assert report.verdict == "PASS"
    assert report.lake_manifest_count == 2
    assert report.lake_checked_count == 2
    assert {r["sha256"] for r in report.results} == {m.content_hash for m in manifests}
    assert all(r["provider"] == "lake" for r in report.results)
    events = catalogue.list_integrity_drill_events(drill_id="drill-lake")
    assert len(events) == 2
    assert {e["outcome"] for e in events} == {"ok"}


def test_lake_manifest_hash_tamper_detected(tmp_path):
    catalogue, lake_root, manifests = _lake_world(tmp_path)
    victim = manifests[0]
    manifest_path = lake_root / victim.manifest_uri
    payload = json.loads(manifest_path.read_text(encoding="utf-8"))
    payload["content_hash"] = _sha(b"not-the-catalogued-bytes")
    manifest_path.write_text(json.dumps(payload), encoding="utf-8")
    report = run_integrity_drill(
        catalogue,
        {},
        lake_root=lake_root,
        drill_id="drill-lake-tamper",
        config=IntegrityDrillConfig(qualified_providers=("local_a",)),
    )
    assert report.verdict == "FAIL"
    tampered = [r for r in report.results if r["outcome"] != "ok"]
    assert tampered and all(
        r["sha256"][:16] in d or "mismatch" in d
        for r in tampered
        for d in [next(d for d in report.diffs if r["sha256"][:16] in d)]
    )
    assert any("not in catalogue" in str(r["detail"]) for r in tampered)


def test_lake_artifact_corruption_detected(tmp_path):
    catalogue, lake_root, manifests = _lake_world(tmp_path)
    with (lake_root / manifests[1].uri).open("ab") as handle:
        handle.write(b"corrupted-tail")
    report = run_integrity_drill(
        catalogue,
        {},
        lake_root=lake_root,
        drill_id="drill-lake-corrupt",
        config=IntegrityDrillConfig(qualified_providers=("local_a",)),
    )
    assert report.verdict == "FAIL"
    bad = [r for r in report.results if r["sha256"] == manifests[1].content_hash]
    assert bad[0]["outcome"] == "mismatch"
    assert "artifact size mismatch" in str(bad[0]["detail"])


def test_lake_catalogue_entry_without_manifest_named(tmp_path):
    catalogue, lake_root, manifests = _lake_world(tmp_path)
    (lake_root / manifests[0].manifest_uri).unlink()
    report = run_integrity_drill(
        catalogue,
        {},
        lake_root=lake_root,
        drill_id="drill-lake-gone",
        config=IntegrityDrillConfig(qualified_providers=("local_a",)),
    )
    assert report.verdict == "FAIL"
    assert any(
        r["sha256"] == manifests[0].content_hash and "without manifest" in str(r["detail"])
        for r in report.results
    )


# -- catalogue ledger --------------------------------------------------------------


def test_drill_event_recording_idempotent_per_drill_id(tmp_path):
    catalogue = StorageCatalogue(tmp_path / "catalogue.sqlite3")
    sha = _sha(b"x")
    kwargs = dict(
        drill_id="d1",
        sha256=sha,
        version="v1",
        outcome="ok",
        provider="local_a",
        archive_key="entries/ab/x",
    )
    assert catalogue.record_integrity_drill_event(**kwargs) is True
    assert catalogue.record_integrity_drill_event(**kwargs) is False
    assert len(catalogue.list_integrity_drill_events(drill_id="d1")) == 1
    with pytest.raises(ValueError):
        catalogue.record_integrity_drill_event(**{**kwargs, "outcome": "bogus"})
