"""Slice S6: sealed spool compaction (synthetic tmp trees only)."""

from __future__ import annotations

import hashlib
import json
import os
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from advisorai.collectors.compaction import (
    CompactionVerificationError,
    apply_compaction,
    compact_group,
    estimate_compression,
    scan_spool_files,
)
from advisorai.collectors.sources import HttpResponse, RawHttpSpool

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
import compact_spool  # noqa: E402

NOW = datetime(2026, 12, 29, 12, 0, tzinfo=UTC)
OLD_DAY = datetime(2026, 12, 26, 10, 0, tzinfo=UTC)


def _make_spool(path: Path, bodies: list[bytes]) -> list[bytes]:
    path.parent.mkdir(parents=True, exist_ok=True)
    spool = RawHttpSpool(path)
    for i, body in enumerate(bodies):
        assert spool.append(
            HttpResponse(
                status_code=200,
                body=body,
                fetched_at=datetime(2026, 12, 20, 1, i, tzinfo=UTC),
                url=f"https://example.test/{path.parent.name}/{i}",
            )
        )
    return [r.payload for r in RawHttpSpool(path).read()]


def _age(path: Path, when: datetime) -> None:
    ts = when.timestamp()
    os.utime(path, (ts, ts))


def _tree(tmp_path: Path) -> tuple[Path, Path, Path, list[bytes], list[bytes]]:
    body_a = [b'{"depth":"' + b"a" * 4000 + b'"}\n'] * 3
    body_b = [b'{"depth":"' + b"b" * 4000 + b'"}\n'] * 2
    c1 = tmp_path / "run" / "cycles" / "cycle-000001" / "binance" / "raw-http.jsonl"
    c2 = tmp_path / "run" / "cycles" / "cycle-000002" / "binance" / "raw-http.jsonl"
    young = tmp_path / "run" / "cycles" / "cycle-000001" / "deribit" / "raw-http.jsonl"
    payloads_a = _make_spool(c1, body_a)
    payloads_b = _make_spool(c2, [body_b[0], body_b[1], b'{"depth":"b2"}\n'])
    _make_spool(young, [b'{"young":true}\n'])
    _age(c1, OLD_DAY)
    _age(c2, OLD_DAY + timedelta(hours=2))
    _age(young, NOW - timedelta(hours=1))
    return c1, c2, young, payloads_a, payloads_b


def _scan(tmp_path: Path):
    return scan_spool_files([tmp_path], now=NOW)


def test_round_trip_reader_and_manifest_completeness(tmp_path):
    c1, c2, young, payloads_a, payloads_b = _tree(tmp_path)
    hashes_before = {p: hashlib.sha256(p.read_bytes()).hexdigest() for p in (c1, c2)}
    report = _scan(tmp_path)
    assert report.eligible_files == 2
    assert young not in [s.path for g in report.groups for s in g.sources]
    assert any(
        s["path"] == str(young) and s["reason"] == "too_young_sealed_age_guard"
        for s in report.skipped
    )
    outcomes = apply_compaction(report.groups, now=NOW)
    assert [o.status for o in outcomes] == ["compacted"]
    assert not c1.exists() and not c2.exists() and young.exists()
    outcome = outcomes[0]
    manifest = json.loads(Path(outcome.manifest_path).read_text(encoding="utf-8"))
    assert manifest["archive_sha256"] == hashlib.sha256(
        Path(outcome.archive_path).read_bytes()
    ).hexdigest()
    assert manifest["archive_bytes"] == Path(outcome.archive_path).stat().st_size
    assert manifest["compression"] == "gzip"
    assert manifest["compression_fallback_note"]
    assert manifest["removal_list"] == [str(c1), str(c2)]
    assert manifest["total_rows"] == 6
    assert manifest["total_source_bytes"] == report.groups[0].total_bytes
    for entry in manifest["sources"]:
        src = Path(entry["path"])
        assert entry["sha256"] == hashes_before[src]
        assert entry["size_bytes"] == src.stat().st_size if src.exists() else entry["size_bytes"]
        assert entry["rows"] in (2, 3)
        assert entry["first_line_sha256"] and entry["last_line_sha256"]
    # Existing reader path reads compacted spools back exactly.
    assert [r.payload for r in RawHttpSpool(c1).read()] == payloads_a
    assert [r.payload for r in RawHttpSpool(c2).read()] == payloads_b
    log_lines = [
        json.loads(line)
        for line in (tmp_path / "run" / "binance" / "compacted" / "compaction-log.jsonl")
        .read_text(encoding="utf-8")
        .splitlines()
    ]
    removed = [entry["path"] for entry in log_lines if entry["event"] == "source_removed"]
    assert removed == [str(c1), str(c2)]
    assert outcome.reclaimable_bytes == report.groups[0].total_bytes - outcome.archive_bytes
    assert outcome.reclaimable_bytes > 0


def test_append_after_compaction_reads_union_exactly_once(tmp_path):
    c1, c2, _young, payloads_a, _payloads_b = _tree(tmp_path)
    outcomes = apply_compaction(_scan(tmp_path).groups, now=NOW)
    assert outcomes[0].status == "compacted"
    assert not c1.exists()
    # Appending recreates the plain file with only new records; read() must
    # union archived + appended records by message_id, exactly once.
    spool = RawHttpSpool(c1)
    new_body = b'{"depth":"after-compaction"}\n'
    assert spool.append(
        HttpResponse(
            status_code=200,
            body=new_body,
            fetched_at=datetime(2026, 12, 20, 3, 0, tzinfo=UTC),
            url="https://example.test/after-compaction",
        )
    )
    assert c1.exists()
    # Re-appending an archived response (same url+body, later receipt) is
    # idempotent against the archive-loaded records.
    assert not spool.append(
        HttpResponse(
            status_code=200,
            body=payloads_a[0],
            fetched_at=datetime(2026, 12, 20, 4, 0, tzinfo=UTC),
            url=f"https://example.test/{c1.parent.name}/0",
        )
    )
    records = RawHttpSpool(c1).read()
    payloads = [r.payload for r in records]
    assert payloads == payloads_a + [new_body]
    assert len({r.message_id for r in records}) == len(records) == len(payloads_a) + 1


def test_dry_run_and_cli_default_make_zero_changes(tmp_path):
    c1, c2, young, _a, _b = _tree(tmp_path)

    def snapshot() -> dict[str, tuple[int, int]]:
        return {
            str(p.relative_to(tmp_path)): (p.stat().st_size, p.stat().st_mtime_ns)
            for p in sorted(tmp_path.rglob("*"))
            if p.is_file() and p.name != "report.json"
        }

    before = snapshot()
    out = tmp_path / "report.json"
    # CLI dry-run uses wall-clock now; files aged Dec 26 are sealed vs Dec 29+ real clock.
    rc = compact_spool.main([str(tmp_path), "--json-out", str(out), "--min-age-hours", "24"])
    assert rc == 0
    payload = json.loads(out.read_text(encoding="utf-8"))
    assert payload["mode"] == "dry-run"
    assert payload["estimate"]["sampled_files"] >= 1
    assert payload["estimate"]["compression_ratio"] < 1.0
    assert payload["projected_reclaimable_bytes"] > 0
    assert snapshot() == before
    assert not list(tmp_path.rglob("compacted"))


def test_sealed_age_guard_and_future_mtime(tmp_path):
    c1, c2, young, _a, _b = _tree(tmp_path)
    future = tmp_path / "run" / "cycles" / "cycle-000009" / "binance" / "raw-http.jsonl"
    _make_spool(future, [b'{"future":true}\n'] * 2)
    _age(future, NOW + timedelta(days=1))
    report = _scan(tmp_path)
    reasons = {s["path"]: s["reason"] for s in report.skipped}
    assert reasons[str(young.resolve())] == "too_young_sealed_age_guard"
    assert reasons[str(future.resolve())] == "future_mtime"
    grouped = [s.path for g in report.groups for s in g.sources]
    assert future.resolve() not in grouped and young.resolve() not in grouped


def test_verification_failure_keeps_sources_and_removes_archive(tmp_path):
    c1, c2, _young, _a, _b = _tree(tmp_path)
    report = _scan(tmp_path)

    def bad_verify(archive_path, manifest):  # noqa: ANN001 - test double
        raise CompactionVerificationError("simulated verification failure")

    outcome = compact_group(report.groups[0], now=NOW, verify_fn=bad_verify)
    assert outcome.status == "skipped"
    assert outcome.reason == "verification_failed_sources_intact"
    assert c1.exists() and c2.exists()
    compacted_dir = tmp_path / "run" / "binance" / "compacted"
    assert not list(compacted_dir.glob("*.tar.gz"))
    assert not list(compacted_dir.glob("*.manifest.json"))


def test_source_changed_since_scan_is_never_removed(tmp_path):
    c1, c2, _young, _a, _b = _tree(tmp_path)
    report = _scan(tmp_path)
    c1.write_bytes(c1.read_bytes() + b'{"late":true}\n')
    _age(c1, OLD_DAY)  # same mtime, different content/size -> hash check catches it
    outcomes = apply_compaction(report.groups, now=NOW)
    assert outcomes[0].status == "skipped"
    assert outcomes[0].reason == "source_changed"
    assert c1.exists() and c2.exists()


def test_estimate_uses_measured_ratio_on_largest_sample(tmp_path):
    _c1, _c2, _young, _a, _b = _tree(tmp_path)
    report = _scan(tmp_path)
    sources = [s for g in report.groups for s in g.sources]
    estimate = estimate_compression(sources, total_bytes=report.eligible_bytes, sample_files=1)
    assert estimate.sampled_files == 1
    assert estimate.sampled_bytes == max(s.size_bytes for s in sources)
    assert estimate.projected_reclaimable_bytes > 0
    assert estimate.to_dict()["compression"] == "gzip"
    with pytest.raises(CompactionVerificationError):
        from advisorai.collectors.compaction import verify_archive

        verify_archive(report.groups[0].sources[0].path, {"archive_sha256": "x", "archive_bytes": 0, "sources": []})
