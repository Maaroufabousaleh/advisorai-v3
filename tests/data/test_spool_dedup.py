"""Slice S5: spool write-path dedup + sealed-file dedup tool (synthetic trees only)."""

from __future__ import annotations

import json
import os
import sys
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

from advisorai.collectors.dedup import (
    ContentAddressedStore,
    DedupHashMismatch,
    apply_dedup,
    scan_duplicates,
    sha256_bytes,
    sha256_file,
)
from advisorai.collectors.sources import HttpResponse, RawHttpSpool

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
import dedup_spool  # noqa: E402

BODY = b'{"symbol":"BTCUSDT","price":"100"}\n' * 64
OTHER = b'{"symbol":"ETHUSDT","price":"200"}\n' * 64


def _tree(tmp_path: Path) -> tuple[Path, Path, Path, Path]:
    """Three identical sealed spools + one same-size different spool; canonical first."""
    a = tmp_path / "cycle1" / "raw-http.jsonl"
    b = tmp_path / "cycle2" / "raw-http.jsonl"
    c = tmp_path / "cycle3" / "raw-http.jsonl"
    diff = tmp_path / "cycle4" / "raw-http.jsonl"
    for path in (a, b, c):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(BODY)
    diff.parent.mkdir(parents=True, exist_ok=True)
    diff.write_bytes(OTHER)
    return sorted([a, b, c])[0], b, c, diff


def _snapshot(paths: list[Path]) -> dict[Path, tuple[int, int, int]]:
    return {p: (p.stat().st_ino, p.stat().st_mtime_ns, p.stat().st_size) for p in paths}


def test_scan_groups_identical_and_ignores_differing(tmp_path):
    canonical, b, c, diff = _tree(tmp_path)
    report = scan_duplicates([tmp_path])
    assert len(report.groups) == 1
    group = report.groups[0]
    assert group.sha256 == sha256_bytes(BODY)
    assert set(group.paths) == {canonical, b, c}
    assert group.canonical == canonical
    assert report.reclaimable_bytes == 2 * len(BODY)
    assert diff not in group.paths


def test_dry_run_makes_zero_changes(tmp_path):
    canonical, b, c, diff = _tree(tmp_path)
    before = _snapshot([canonical, b, c, diff])
    out = tmp_path / "report.json"
    assert dedup_spool.main([str(tmp_path), "--json-out", str(out)]) == 0
    payload = json.loads(out.read_text(encoding="utf-8"))
    assert payload["mode"] == "dry-run"
    assert payload["reclaimable_bytes"] == 2 * len(BODY)
    assert _snapshot([canonical, b, c, diff]) == before
    assert not (tmp_path / "dedup-manifest.jsonl").exists()


def test_apply_dedups_to_one_inode_and_never_touches_canonical_or_differing(tmp_path):
    canonical, b, c, diff = _tree(tmp_path)
    canon_before = _snapshot([canonical, diff])
    report = scan_duplicates([tmp_path])
    manifest = tmp_path / "manifest.jsonl"
    result = apply_dedup(report.groups, manifest_path=manifest)
    assert result.skipped == []
    assert len(result.replaced) == 2
    assert result.reclaimable_bytes == 2 * len(BODY)
    canon_ino = canonical.stat().st_ino
    for dup in (b, c):
        assert dup.stat().st_ino == canon_ino
        assert dup.read_bytes() == BODY
    assert _snapshot([canonical, diff]) == canon_before
    assert diff.read_bytes() == OTHER
    lines = [json.loads(line) for line in manifest.read_text(encoding="utf-8").splitlines()]
    assert len(lines) == 2
    for line in lines:
        assert line["action"] == "replaced"
        assert line["sha256"] == sha256_bytes(BODY)
        assert line["canonical_path"] == str(canonical)
        assert line["inode_after"] == canon_ino
        assert line["inode_before"] != canon_ino


def test_apply_skips_file_changed_during_run(tmp_path):
    canonical, b, c, _diff = _tree(tmp_path)
    canonical2 = canonical
    report = scan_duplicates([tmp_path])
    victim = b

    def racy_hash(path: Path) -> str:
        # Scan already happened; during apply the victim's content has changed.
        if Path(path) == victim:
            return sha256_bytes(b"changed-after-scan")
        return sha256_file(Path(path))

    manifest = tmp_path / "manifest.jsonl"
    result = apply_dedup(report.groups, manifest_path=manifest, hash_fn=racy_hash)
    reasons = {Path(s["path"]): s["reason"] for s in result.skipped}
    assert reasons[victim] == "hash_changed_during_run"
    assert victim.read_bytes() == BODY
    assert victim.stat().st_ino != canonical2.stat().st_ino
    assert c.stat().st_ino == canonical2.stat().st_ino


def test_apply_skips_cross_device_simulated(tmp_path):
    canonical, b, c, _diff = _tree(tmp_path)
    report = scan_duplicates([tmp_path])
    real_stat = os.stat

    def fake_stat(path):
        info = real_stat(path)
        if Path(path) == b:
            return SimpleNamespace(
                st_dev=info.st_dev + 999,
                st_ino=info.st_ino,
                st_size=info.st_size,
                st_mtime_ns=info.st_mtime_ns,
            )
        return info

    result = apply_dedup(report.groups, manifest_path=tmp_path / "m.jsonl", stat_fn=fake_stat)
    reasons = {Path(s["path"]): s["reason"] for s in result.skipped}
    assert reasons[b] == "cross_device"
    assert b.read_bytes() == BODY
    assert b.stat().st_ino != canonical.stat().st_ino


def test_store_put_bytes_dedups_and_records_refcount(tmp_path):
    store = ContentAddressedStore(tmp_path / "cas")
    first = store.put_bytes(BODY, ref="m1")
    second = store.put_bytes(BODY, ref="m2")
    other = store.put_bytes(OTHER, ref="m3")
    assert first.created is True
    assert second.created is False
    assert second.path == first.path
    assert second.refcount == 2
    assert store.refcount(first.sha256) == 2
    assert other.path != first.path
    objects = [p for p in (tmp_path / "cas" / "objects").rglob("*") if p.is_file()]
    assert len(objects) == 2
    lines = (tmp_path / "cas" / "manifest.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(lines) == 3


def test_store_put_file_and_hash_mismatch_fail_closed(tmp_path):
    store = ContentAddressedStore(tmp_path / "cas")
    src = tmp_path / "spool.jsonl"
    src.write_bytes(BODY)
    stored = store.put_file(src, ref="m1")
    assert stored.created is True
    # Corrupt the canonical object: the next identical write must fail closed.
    stored.path.write_bytes(b"corrupt")
    with pytest.raises(DedupHashMismatch):
        store.put_bytes(BODY, ref="m2")
    with pytest.raises(DedupHashMismatch):
        store.put_file(src, ref="m3")


def test_raw_http_spool_dedup_root_stores_blob_once_across_files(tmp_path):
    fetched = datetime(2026, 8, 5, 15, 0, tzinfo=UTC)
    cas_root = tmp_path / "cas"
    spool_a = RawHttpSpool(tmp_path / "a" / "raw-http.jsonl", dedup_root=cas_root)
    spool_b = RawHttpSpool(tmp_path / "b" / "raw-http.jsonl", dedup_root=cas_root)
    response = HttpResponse(
        status_code=200, body=BODY, fetched_at=fetched, url="https://example.test/x"
    )
    assert spool_a.append(response) is True
    # Same response identity (fetched_at excluded) in a second spool file.
    assert spool_b.append(response) is True
    store = ContentAddressedStore(cas_root)
    sha = sha256_bytes(BODY)
    assert store.refcount(sha) == 2
    objects = [p for p in (cas_root / "objects").rglob("*") if p.is_file()]
    assert len(objects) == 1
    assert objects[0].read_bytes() == BODY
    # Within one spool the existing idempotence is unchanged.
    assert spool_a.append(response) is False
    assert store.refcount(sha) == 2
