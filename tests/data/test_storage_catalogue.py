import hashlib
import json
from datetime import UTC, date, datetime

import pytest

from advisorai.lake import DataLake, StorageCatalogue
from advisorai.lake.catalogue import CatalogueEntry, CatalogueError


def _entry(tmp_path, name="payload.bin", data=b"catalogue-payload", **kw):
    path = tmp_path / name
    path.write_bytes(data)
    defaults = dict(
        dataset_id=name,
        dataset_name=name,
        provider="test-provider",
        tickers=("AAPL",),
        date_start=date(2026, 1, 1),
        date_end=date(2026, 1, 31),
        experiment_ref="campaign-1",
    )
    defaults.update(kw)
    return path, defaults


@pytest.fixture()
def catalogue(tmp_path):
    return StorageCatalogue(tmp_path / "catalogue.sqlite3")


def test_register_and_query_by_fields(catalogue, tmp_path):
    path, kw = _entry(tmp_path)
    entry, created = catalogue.register_path(path, **kw)
    assert created
    assert entry.sha256 == hashlib.sha256(path.read_bytes()).hexdigest()
    assert entry.size_bytes == len(path.read_bytes())
    assert entry.tickers == ("AAPL",)

    assert catalogue.query(dataset_name="payload.bin") == [entry]
    assert catalogue.query(provider="test-provider") == [entry]
    assert catalogue.query(ticker="aapl") == [entry]
    assert catalogue.query(experiment_ref="campaign-1") == [entry]
    assert catalogue.query(provider="other") == []


def test_reregister_same_checksum_and_version_is_idempotent(catalogue, tmp_path):
    path, kw = _entry(tmp_path)
    first, created_first = catalogue.register_path(path, **kw)
    second, created_second = catalogue.register_path(path, **kw)
    assert created_first and not created_second
    assert second == first
    assert catalogue.count() == 1
    assert len(catalogue.query()) == 1


def test_same_checksum_different_version_coexists(catalogue, tmp_path):
    path, kw = _entry(tmp_path)
    v1, c1 = catalogue.register_path(path, **kw, version="v1")
    v2, c2 = catalogue.register_path(path, **kw, version="v2")
    assert c1 and c2
    assert v1.sha256 == v2.sha256
    assert catalogue.count() == 2
    assert {e.version for e in catalogue.query(sha256=v1.sha256)} == {"v1", "v2"}


def test_date_overlap_query(catalogue, tmp_path):
    path, kw = _entry(tmp_path)  # 2026-01-01 .. 2026-01-31
    catalogue.register_path(path, **kw)
    # overlapping window hits; disjoint window misses; open-ended hits
    assert len(catalogue.query(date_start="2026-01-15", date_end="2026-02-15")) == 1
    assert len(catalogue.query(date_start="2025-12-01", date_end="2026-01-01")) == 1
    assert catalogue.query(date_start="2026-02-01", date_end="2026-03-01") == []
    assert catalogue.query(date_start="2025-01-01", date_end="2025-12-31") == []
    assert len(catalogue.query(date_start="2026-01-31")) == 1


def test_checksum_prefix_query(catalogue, tmp_path):
    path, kw = _entry(tmp_path)
    entry, _ = catalogue.register_path(path, **kw)
    assert catalogue.query(checksum_prefix=entry.sha256[:8]) == [entry]
    assert catalogue.query(checksum_prefix=entry.sha256.upper()[:8]) == [entry]
    assert catalogue.query(checksum_prefix="00000000") == []
    with pytest.raises(ValueError, match="hex"):
        catalogue.query(checksum_prefix="not-hex!")


def test_bad_checksum_and_tier_rejected():
    with pytest.raises(ValueError, match="SHA-256"):
        CatalogueEntry(dataset_id="x", dataset_name="x", sha256="abc")
    with pytest.raises(ValueError, match="tier"):
        CatalogueEntry(dataset_id="x", dataset_name="x", sha256="a" * 64, tier="lukewarm")


def test_export_import_round_trip(catalogue, tmp_path):
    path, kw = _entry(tmp_path)
    entry, _ = catalogue.register_path(path, **kw)
    snapshot_path = tmp_path / "snapshot.json"
    snapshot = catalogue.export_snapshot(snapshot_path)
    assert snapshot["count"] == 1
    assert (
        snapshot["snapshot_sha256"]
        == hashlib.sha256(
            json.dumps([entry.to_dict()], sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
    )

    restored = StorageCatalogue(tmp_path / "restored.sqlite3")
    outcome = restored.import_snapshot(snapshot_path)
    assert outcome == {"created": 1, "existing": 0, "total": 1}
    assert restored.query() == [entry]

    # re-import into the source is a no-op, and tampering is refused
    assert catalogue.import_snapshot(snapshot_path) == {"created": 0, "existing": 1, "total": 1}
    payload = json.loads(snapshot_path.read_text())
    payload["entries"][0]["dataset_name"] = "tampered"
    snapshot_path.write_text(json.dumps(payload))
    with pytest.raises(CatalogueError, match="sha256 mismatch"):
        StorageCatalogue(tmp_path / "other.sqlite3").import_snapshot(snapshot_path)


def test_rebuild_scan_registers_manifests_and_files_idempotently(catalogue, tmp_path):
    lake = DataLake(tmp_path / "lake")
    manifest = lake.write_bronze(
        dataset="native_market_messages",
        payload=b'{"price":"1"}',
        source_family="native_venue",
        origin="approved-venue",
        first_available_at=datetime(2026, 8, 4, 12, 0, tzinfo=UTC),
        ingested_at=datetime(2026, 8, 4, 12, 0, 1, tzinfo=UTC),
        parser_version="native-v1",
    )
    loose = tmp_path / "lake" / "notes.txt"
    loose.write_text("synthetic evidence", encoding="utf-8")

    report = catalogue.rebuild_from_scan(tmp_path / "lake")
    assert report.manifest_entries == 1
    assert report.file_entries == 1  # notes.txt; parquet counted via manifest
    rows = catalogue.query(processing_tier="bronze")
    assert len(rows) == 1
    assert rows[0].sha256 == manifest.content_hash
    assert rows[0].artifact_type == "lake-parquet"
    assert rows[0].size_bytes == (tmp_path / "lake" / manifest.uri).stat().st_size

    again = catalogue.rebuild_from_scan(tmp_path / "lake")
    assert again.registered == 0
    assert again.already_present == 2
    assert catalogue.count() == 2
    # scan is read-only over the data tree
    assert (tmp_path / "lake" / manifest.uri).exists()
    assert loose.read_text(encoding="utf-8") == "synthetic evidence"


def test_register_manifest_and_rebuild_skip_symlink(catalogue, tmp_path):
    lake = DataLake(tmp_path / "lake")
    manifest = lake.write_bronze(
        dataset="symlink_ds",
        payload=b"payload-x",
        source_family="s",
        origin="o",
        first_available_at=datetime(2026, 8, 4, 12, 0, tzinfo=UTC),
        ingested_at=datetime(2026, 8, 4, 12, 0, 1, tzinfo=UTC),
        parser_version="v1",
    )
    entry, created = catalogue.register_manifest(tmp_path / "lake" / manifest.manifest_uri)
    assert created
    assert entry.sha256 == manifest.content_hash
    assert entry.processing_tier == "bronze"

    target = tmp_path / "lake" / "real.txt"
    target.write_text("real", encoding="utf-8")
    (tmp_path / "lake" / "link.txt").symlink_to(target)
    report = catalogue.rebuild_from_scan(tmp_path / "lake")
    reasons = {s["reason"] for s in report.skipped}
    assert "symlink" in reasons
