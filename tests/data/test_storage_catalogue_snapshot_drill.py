"""S4 catalogue snapshot drill tests (synthetic DBs only, tmp paths)."""

import hashlib
import json
import subprocess
import sys
from pathlib import Path

import pytest

from advisorai.lake import StorageCatalogue
from advisorai.lake.catalogue import CatalogueError, run_snapshot_drill


def _canonical(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode()


@pytest.fixture()
def catalogue(tmp_path):
    return StorageCatalogue(tmp_path / "catalogue.sqlite3")


def _seed(catalogue: StorageCatalogue, tmp_path) -> list:
    entries = []
    for name, data, kw in (
        ("a.bin", b"alpha", {"tickers": ("AAPL", "MSFT"), "tier": "hot"}),
        ("b.bin", b"beta", {"tickers": ("TSLA",), "version": "v2"}),
        ("c.bin", b"gamma", {}),
    ):
        path = tmp_path / name
        path.write_bytes(data)
        entry, created = catalogue.register_path(
            path, dataset_name=name, provider="synthetic", **kw
        )
        assert created
        entries.append(entry)
    return entries


def test_export_snapshot_refuses_to_overwrite_existing(catalogue, tmp_path):
    _seed(catalogue, tmp_path)
    destination = tmp_path / "snapshot.json"
    catalogue.export_snapshot(destination)
    original = destination.read_bytes()
    with pytest.raises(CatalogueError, match="immutable snapshot already exists"):
        catalogue.export_snapshot(destination)
    assert destination.read_bytes() == original


def test_drill_pass_on_synthetic_catalogue(catalogue, tmp_path):
    seeded = _seed(catalogue, tmp_path)
    report = run_snapshot_drill(catalogue, tmp_path / "snapshot.json", tmp_path / "rebuilt.sqlite3")
    assert report.verdict == "PASS"
    assert report.mode == "export_then_rebuild"
    assert report.diffs == ()
    assert report.source_count == report.rebuilt_count == 3
    assert report.import_outcome == {"created": 3, "existing": 0, "total": 3}
    # tickers child rows rebuilt and compared (2 + 1 + 0)
    assert report.source_ticker_rows == report.rebuilt_ticker_rows == 3
    by_name = {s["name"]: s for s in report.spot_checks}
    assert set(by_name) == {
        "by_sha256",
        "by_checksum_prefix",
        "by_dataset_name",
        "by_ticker",
    }
    assert all(s["ok"] for s in report.spot_checks)
    assert report.coverage["catalogue_tickers"].startswith("compared")
    assert report.uncovered == {"placement_decisions": 0, "archive_events": 0}

    rebuilt = StorageCatalogue(tmp_path / "rebuilt.sqlite3")
    assert rebuilt.query() == catalogue.query() == seeded


def test_drill_fail_names_tampered_rehashed_row(catalogue, tmp_path):
    _seed(catalogue, tmp_path)
    snapshot_path = tmp_path / "snapshot.json"
    catalogue.export_snapshot(snapshot_path)
    payload = json.loads(snapshot_path.read_text())
    payload["entries"][0]["dataset_name"] = "tampered"
    payload["snapshot_sha256"] = hashlib.sha256(_canonical(payload["entries"])).hexdigest()
    snapshot_path.write_text(json.dumps(payload, sort_keys=True))

    report = run_snapshot_drill(catalogue, snapshot_path, tmp_path / "rebuilt.sqlite3")
    assert report.verdict == "FAIL"
    assert report.mode == "verify_existing_snapshot"
    named = [d for d in report.diffs if "entry_mismatch" in d and "dataset_name" in d]
    assert named, report.diffs


def test_drill_fail_on_tampered_snapshot_sha(catalogue, tmp_path):
    seeded = _seed(catalogue, tmp_path)
    snapshot_path = tmp_path / "snapshot.json"
    catalogue.export_snapshot(snapshot_path)
    payload = json.loads(snapshot_path.read_text())
    payload["entries"][0]["dataset_name"] = "tampered"  # hash left stale
    snapshot_path.write_text(json.dumps(payload, sort_keys=True))

    report = run_snapshot_drill(catalogue, snapshot_path, tmp_path / "rebuilt.sqlite3")
    assert report.verdict == "FAIL"
    assert any("snapshot_sha256_mismatch" in d for d in report.diffs)
    assert report.rebuilt_count is None  # refused before any rebuild
    assert not (tmp_path / "rebuilt.sqlite3").exists()
    assert seeded  # source untouched


def test_drill_refuses_existing_rebuilt_db(catalogue, tmp_path):
    _seed(catalogue, tmp_path)
    rebuilt_path = tmp_path / "rebuilt.sqlite3"
    StorageCatalogue(rebuilt_path)  # pre-existing file must never be wiped
    report = run_snapshot_drill(catalogue, tmp_path / "snapshot.json", rebuilt_path)
    assert report.verdict == "FAIL"
    assert any("rebuilt_db_already_exists" in d for d in report.diffs)
    assert StorageCatalogue(rebuilt_path).count() == 0


def test_drill_reports_uncovered_archive_events_honestly(catalogue, tmp_path):
    seeded = _seed(catalogue, tmp_path)
    assert catalogue.record_archive_event(
        seeded[0].sha256,
        seeded[0].version,
        provider="provider-a",
        archived_sha256=seeded[0].sha256,
        archive_key="catalogue/a.bin",
    )
    report = run_snapshot_drill(
        tmp_path / "catalogue.sqlite3",
        tmp_path / "snapshot.json",
        tmp_path / "rebuilt.sqlite3",
    )
    # Entries scope passes; archive events are explicitly uncovered,
    # never silently claimed as rebuilt.
    assert report.verdict == "PASS"
    assert report.uncovered["archive_events"] == 1
    assert "not_rebuilt" in report.coverage["archive_events"]
    assert "not_rebuilt" in report.coverage["placement_decisions"]


def _rehashed_missing_field_snapshot(catalogue, tmp_path) -> Path:
    _seed(catalogue, tmp_path)
    snapshot_path = tmp_path / "snapshot.json"
    catalogue.export_snapshot(snapshot_path)
    payload = json.loads(snapshot_path.read_text())
    del payload["entries"][0]["dataset_name"]
    payload["snapshot_sha256"] = hashlib.sha256(_canonical(payload["entries"])).hexdigest()
    snapshot_path.write_text(json.dumps(payload, sort_keys=True))
    return snapshot_path


def test_import_refuses_rehashed_payload_missing_required_field(catalogue, tmp_path):
    snapshot_path = _rehashed_missing_field_snapshot(catalogue, tmp_path)
    with pytest.raises(
        CatalogueError,
        match=r"malformed catalogue snapshot entry 0: missing required field\(s\) \['dataset_name'\]",
    ):
        StorageCatalogue(tmp_path / "other.sqlite3").import_snapshot(snapshot_path)


def test_drill_fail_named_on_rehashed_missing_field(catalogue, tmp_path):
    snapshot_path = _rehashed_missing_field_snapshot(catalogue, tmp_path)
    report = run_snapshot_drill(catalogue, snapshot_path, tmp_path / "rebuilt.sqlite3")
    assert report.verdict == "FAIL"
    named = [
        d
        for d in report.diffs
        if "snapshot_import_refused" in d
        and "malformed catalogue snapshot entry 0" in d
        and "dataset_name" in d
    ]
    assert named, report.diffs


def test_drill_script_fail_json_no_traceback_on_missing_field(catalogue, tmp_path):
    snapshot_path = _rehashed_missing_field_snapshot(catalogue, tmp_path)
    script = Path(__file__).resolve().parents[2] / "scripts" / "storage_catalogue_snapshot_drill.py"
    result = subprocess.run(
        [
            sys.executable,
            str(script),
            "--db",
            str(tmp_path / "catalogue.sqlite3"),
            "--snapshot",
            str(snapshot_path),
            "--rebuilt-db",
            str(tmp_path / "rebuilt.sqlite3"),
        ],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert result.returncode == 1
    assert "Traceback" not in result.stderr
    payload = json.loads(result.stdout)
    assert payload["verdict"] == "FAIL"
    assert any(
        "malformed catalogue snapshot entry 0" in d and "dataset_name" in d
        for d in payload["diffs"]
    )
