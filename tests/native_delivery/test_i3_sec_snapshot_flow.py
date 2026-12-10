"""I3 wave-7: native Hamilton graph + Prefect flow over the REAL SEC PIT snapshot.

Input (read-only, offline): the PR #245 SEC company-facts snapshot
(AAPL `us-gaap/Assets`, USD) at
`/tmp/omp-i5b-facts/artifacts/i5_sec_facts_aapl_assets/` (override with
`I3_SEC_SNAPSHOT_DIR`).  Its manifest hashes are verified fail-closed
before any use, against both the manifest and the pinned
`normalized_sha256` below (the producer's canonical-JSON definition).

Fixture-vs-real: the snapshot is real SEC EDGAR data captured by PR #245;
the engines are the installed Prefect 3.8.1 / Hamilton 1.90.  No network.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
from datetime import datetime
from pathlib import Path

import pytest

from advisorai.features.sec_pit import (
    SnapshotIntegrityError,
    asof_frozen_bars,
    parse_facts,
    resolve_asof_facts,
    verify_snapshot,
)
from advisorai.orchestration.native import compute_pit_features, research_flow

SNAPSHOT_DIR = Path(
    os.environ.get(
        "I3_SEC_SNAPSHOT_DIR",
        "/tmp/omp-i5b-facts/artifacts/i5_sec_facts_aapl_assets",
    )
)
# Offline pin: manifest normalized_sha256 at capture time (canonical JSON).
PINNED_NORMALIZED_SHA256 = (
    "f54d21861643814b9db52c571f64b3d2bbcab710e533162181189eed50b82b46"
)
EXPECTED_RAW_SHA256 = "72602d245bc4962e457a31e1f739aaefe19839dc51883700d9940595e4a39957"

_T_EARLY = datetime.fromisoformat("2025-09-01T00:00:00+00:00")
_T_MID = datetime.fromisoformat("2025-06-01T00:00:00+00:00")
_T_LATE = datetime.fromisoformat("2026-12-01T00:00:00+00:00")


@pytest.fixture(scope="module")
def sec_facts():
    required = [
        SNAPSHOT_DIR / "normalized_facts.json",
        SNAPSHOT_DIR / "manifest.json",
        SNAPSHOT_DIR / "raw_companyconcept.json",
        SNAPSHOT_DIR / "raw_submissions.json",
    ]
    missing = [str(p) for p in required if not p.exists()]
    if missing:
        pytest.skip(
            f"SEC snapshot artifacts absent (missing: {missing}); set "
            f"I3_SEC_SNAPSHOT_DIR to the PR #245 artifacts dir to run offline"
        )
    payload, manifest = verify_snapshot(
        SNAPSHOT_DIR, expected_normalized_sha256=PINNED_NORMALIZED_SHA256
    )
    return parse_facts(payload), manifest


def test_snapshot_manifest_hashes_verified_and_fail_closed(
    sec_facts, tmp_path: Path
) -> None:
    facts, manifest = sec_facts
    assert manifest["ticker"] == "AAPL"
    assert manifest["concept"] == "Assets"
    assert manifest["normalized_sha256"] == PINNED_NORMALIZED_SHA256
    assert manifest["raw_sha256"] == EXPECTED_RAW_SHA256
    assert len(facts) == manifest["fact_count"] == 16
    raw = SNAPSHOT_DIR / "raw_companyconcept.json"
    assert hashlib.sha256(raw.read_bytes()).hexdigest() == EXPECTED_RAW_SHA256

    # Tampered normalized payload -> fail closed.
    tampered = tmp_path / "tampered"
    shutil.copytree(SNAPSHOT_DIR, tampered)
    payload = json.loads((tampered / "normalized_facts.json").read_text())
    payload["facts"][0]["val"] += 1
    (tampered / "normalized_facts.json").write_text(json.dumps(payload))
    with pytest.raises(SnapshotIntegrityError, match="normalized_sha256 mismatch"):
        verify_snapshot(tampered, expected_normalized_sha256=PINNED_NORMALIZED_SHA256)

    # Wrong caller pin -> fail closed even on the genuine snapshot.
    with pytest.raises(SnapshotIntegrityError, match="caller pin"):
        verify_snapshot(SNAPSHOT_DIR, expected_normalized_sha256="0" * 64)

    # Missing raw file -> fail closed.
    incomplete = tmp_path / "incomplete"
    shutil.copytree(SNAPSHOT_DIR, incomplete)
    (incomplete / "raw_companyconcept.json").unlink()
    with pytest.raises(SnapshotIntegrityError, match="raw snapshot file missing"):
        verify_snapshot(incomplete, expected_normalized_sha256=PINNED_NORMALIZED_SHA256)


def test_asof_vintage_resolution_and_leakage(sec_facts) -> None:
    facts, _manifest = sec_facts

    # At the mid cutoff the 2024-09-28 period resolves to the vintage
    # accepted 2025-05-02 (…000057); the later re-filings (2025-08-01,
    # 2025-10-31) are invisible then.
    mid = {f.period_end: f for f in resolve_asof_facts(facts, _T_MID)}
    assert mid["2024-09-28"].accession_number.endswith("000057")
    assert mid["2024-09-28"].first_available_at.isoformat().startswith("2025-05-02")
    assert "2025-09-27" not in mid  # first accepted 2025-10-31: absent at _T_MID

    # Hamilton features at the early cutoff use only facts available then.
    early_bars = asof_frozen_bars(facts, _T_EARLY)
    early = compute_pit_features(early_bars, _T_EARLY)
    assert early["bar_count"] == 4
    assert early["last_close"] == 331_495_000_000.0  # 2025-06-28 period
    assert early["lagged_close"] == 331_233_000_000.0  # 2025-03-29 period
    assert early["return_1"] == pytest.approx(331495000000 / 331233000000 - 1.0)
    assert early["momentum_3"] == pytest.approx(331495000000 / 364980000000 - 1.0)

    # Leakage invariance: deleting every fact accepted after _T_EARLY
    # (later restatements included) cannot change features at _T_EARLY.
    known_then = tuple(f for f in facts if f.first_available_at <= _T_EARLY)
    assert compute_pit_features(asof_frozen_bars(known_then, _T_EARLY), _T_EARLY) == early

    # At the late cutoff all 9 periods resolve to their latest vintages.
    late = compute_pit_features(asof_frozen_bars(facts, _T_LATE), _T_LATE)
    assert late["bar_count"] == 9
    assert late["last_close"] == 404_548_000_000.0  # 2026-09-26 period
    assert late != early


@pytest.fixture(scope="module")
def prefect_harness():
    os.environ.setdefault("PREFECT_TELEMETRY_ENABLED", "false")
    from prefect.testing.utilities import prefect_test_harness

    with prefect_test_harness(server_startup_timeout=180):
        yield


def test_prefect_flow_consumes_sec_pit_features(
    sec_facts, tmp_path: Path, prefect_harness
) -> None:
    facts, _manifest = sec_facts
    bars = asof_frozen_bars(facts, _T_EARLY)
    expected = compute_pit_features(bars, _T_EARLY)
    rows = tuple(
        (b.close_time.isoformat(), b.close, b.available_at.isoformat()) for b in bars
    )

    result = research_flow(
        job_id="i3-sec-assets",
        bar_rows=rows,
        as_of_iso=_T_EARLY.isoformat(),
        output_dir=str(tmp_path),
        fail_first_attempts=1,
    )

    # Existing bounded-retry pattern: failed once, recovered on retry.
    assert result["attempt"] == 2
    assert result["prefect_run_count"] == 2
    assert result["flow_run_id"] and result["task_run_id"]
    assert str(result["prefect_version"]).startswith("3.")
    assert str(result["hamilton_version"]).startswith("1.")

    # The flow's Hamilton features are exactly the direct graph's features
    # over the vintage-resolved SEC series at the cutoff.
    assert result["features"] == expected
    artifact = tmp_path / "i3-sec-assets.json"
    assert hashlib.sha256(artifact.read_bytes()).hexdigest() == result["artifact_sha256"]
    assert json.loads(artifact.read_text())["features"] == expected
    assert [p.name for p in tmp_path.glob("*.json")] == ["i3-sec-assets.json"]
