"""I5 SEC company-facts PIT slice: leakage, provenance, identity tests.

The companyconcept-shaped payload is a constructed fixture modeled on the
real AAPL ``us-gaap/Assets`` USD series (10-K restatement of a comparative
period included). No network is used: fetch behavior runs through an
injected opener, and the stored-snapshot reuse tests drive the fetch script
as a subprocess against a seeded out-of-tree directory.
"""

from __future__ import annotations

import gzip
import hashlib
import io
import json
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from advisorai.collectors import SecEdgarCollector
from advisorai.collectors.sec_facts_pit import (
    acceptance_map_from_submissions,
    available_at,
    coverage_report,
    fetch_companyconcept,
    normalize_companyconcept,
    verify_stored_identity,
)
from advisorai.contracts import AssetClass, InstrumentIdentity
from advisorai.lake.point_in_time import PointInTimeViolation, SnapshotBuilder

RETRIEVED_AT = datetime(2026, 12, 10, 21, 57, 46, tzinfo=UTC)
IDENTITY = {
    "ticker": "AAPL",
    "cik": "0000320193",
    "taxonomy": "us-gaap",
    "concept": "Assets",
    "unit": "USD",
}
SCRIPT = (
    Path(__file__).resolve().parents[2] / "scripts" / "fetch_sec_facts_pit_snapshot.py"
)


def _aapl() -> InstrumentIdentity:
    return InstrumentIdentity(
        canonical_id="equity:AAPL:NASDAQ",
        asset_class=AssetClass.EQUITY,
        venue="NASDAQ",
        venue_symbol="AAPL",
        base_asset="AAPL",
    )


def _concept_payload() -> bytes:
    rows = [
        # Original 10-K comparative column (period 2024-09-28), filed 2025-10-31.
        {"end": "2024-09-28", "val": 364980000000, "accn": "0000320193-25-000079",
         "fy": 2025, "fp": "FY", "form": "10-K", "filed": "2025-10-31"},
        # The 10-K itself (period 2025-09-27).
        {"end": "2025-09-27", "val": 359241000000, "accn": "0000320193-25-000079",
         "fy": 2025, "fp": "FY", "form": "10-K", "filed": "2025-10-31"},
        # Synthetic-labeled restatement of 2024-09-28 via a later 10-K/A.
        {"end": "2024-09-28", "val": 365000000000, "accn": "0000320193-25-000080",
         "fy": 2025, "fp": "FY", "form": "10-K/A", "filed": "2025-11-15"},
        # Earlier 10-Q.
        {"end": "2025-03-29", "val": 331233000000, "accn": "0000320193-25-000057",
         "fy": 2025, "fp": "Q2", "form": "10-Q", "filed": "2025-05-02"},
        # Duplicate (accn, end): skipped once.
        {"end": "2025-03-29", "val": 331233000000, "accn": "0000320193-25-000057",
         "fy": 2025, "fp": "Q2", "form": "10-Q", "filed": "2025-05-02"},
        # Accession outside the acceptance join window: conservative fallback.
        {"end": "2023-12-30", "val": 353514000000, "accn": "0000320193-24-000006",
         "fy": 2024, "fp": "Q1", "form": "10-Q", "filed": "2024-02-02"},
    ]
    return json.dumps(
        {"cik": 320193, "entityName": "Apple Inc.", "taxonomy": "us-gaap",
         "tag": "Assets", "units": {"USD": rows}}
    ).encode()


def _submissions_payload() -> bytes:
    recent = {
        "accessionNumber": [
            "0000320193-25-000080", "0000320193-25-000079", "0000320193-25-000057",
        ],
        "acceptanceDateTime": [
            "2025-11-15T22:10:00.000Z", "2025-10-31T20:05:00.000Z", "2025-05-02T20:30:00.000Z",
        ],
    }
    return json.dumps({"tickers": ["AAPL"], "filings": {"recent": recent}}).encode()


def _normalized() -> tuple[dict, dict]:
    return normalize_companyconcept(
        _concept_payload(),
        ticker="AAPL",
        taxonomy="us-gaap",
        concept="Assets",
        unit="USD",
        acceptance_map=acceptance_map_from_submissions(_submissions_payload()),
        limit=16,
    )


def _observations() -> tuple:
    normalized, _meta = _normalized()
    return SecEdgarCollector().parse(
        json.dumps(normalized).encode(), instrument=_aapl(), ingested_at=RETRIEVED_AT
    )


def _values(observations: tuple) -> list[dict]:
    return [json.loads(obs.value) for obs in observations]


def test_fact_with_later_acceptance_invisible_at_earlier_cutoff() -> None:
    observations = _observations()
    facts = _values(observations)
    assert [f["period_end"] for f in facts] == [
        "2023-12-30", "2025-03-29", "2024-09-28", "2025-09-27", "2024-09-28",
    ]
    # Day before the 10-K acceptance: neither 10-K period nor restatement known.
    before = datetime(2025, 10, 30, tzinfo=UTC)
    assert [f["period_end"] for f in _values(available_at(observations, before))] == [
        "2023-12-30", "2025-03-29",
    ]
    # After original 10-K, before the 10-K/A restatement: original value only.
    between = datetime(2025, 11, 1, tzinfo=UTC)
    known = _values(available_at(observations, between))
    comparative = [f for f in known if f["period_end"] == "2024-09-28"]
    assert [f["val"] for f in comparative] == [364980000000]
    # After the restatement acceptance: both vintages visible, restated included.
    after = datetime(2025, 11, 16, tzinfo=UTC)
    known_after = _values(available_at(observations, after))
    assert [f["val"] for f in known_after if f["period_end"] == "2024-09-28"] == [
        364980000000, 365000000000,
    ]


def test_snapshot_builder_rejects_cutoff_before_acceptance() -> None:
    normalized, _meta = _normalized()
    fact = [f for f in normalized["facts"] if f["form"] == "10-K"][0]
    accepted = datetime.fromisoformat(fact["published_at"])
    assert fact["acceptance_filing_date_fallback"] is False
    observations = SecEdgarCollector().parse(
        json.dumps({"facts": [fact]}).encode(),
        instrument=_aapl(),
        ingested_at=accepted + timedelta(minutes=1),
    )
    with pytest.raises(PointInTimeViolation):
        SnapshotBuilder.build(
            as_of=accepted - timedelta(seconds=1),
            purpose="historical_decision",
            observations=observations,
        )
    snapshot = SnapshotBuilder.build(
        as_of=accepted + timedelta(minutes=1),
        purpose="historical_decision",
        observations=observations,
    )
    assert snapshot.observation_ids == (observations[0].artifact_id,)


def test_acceptance_fallback_is_end_of_filed_date_and_flagged() -> None:
    observations = _observations()
    fallback = [f for f in _values(observations) if f["acceptance_filing_date_fallback"]]
    assert len(fallback) == 1
    assert fallback[0]["accession_number"] == "0000320193-24-000006"
    # Filed 2024-02-02: not known during that day, known from 2024-02-03.
    assert available_at(observations, datetime(2024, 2, 2, 23, 59, tzinfo=UTC)) == ()
    known = _values(available_at(observations, datetime(2024, 2, 3, tzinfo=UTC)))
    assert [f["period_end"] for f in known] == ["2023-12-30"]


def test_coverage_report_hashes_restatements_and_gaps() -> None:
    normalized, meta = _normalized()
    report = coverage_report(
        **IDENTITY,
        source_url="https://data.sec.gov/api/xbrl/companyconcept/CIK0000320193/us-gaap/Assets.json",
        submissions_url="https://data.sec.gov/submissions/CIK0000320193.json",
        concept_raw=_concept_payload(),
        submissions_raw=_submissions_payload(),
        normalized_payload=normalized,
        meta=meta,
        retrieved_at=RETRIEVED_AT,
    )
    assert report["raw_sha256"] == hashlib.sha256(_concept_payload()).hexdigest()
    assert report["submissions_raw_sha256"] == hashlib.sha256(
        _submissions_payload()
    ).hexdigest()
    assert report["normalized_sha256"] == hashlib.sha256(
        json.dumps(normalized, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    assert report["fact_count"] == 5
    assert report["forms"] == {"10-K": 2, "10-K/A": 1, "10-Q": 2}
    assert report["acceptance_fallback_count"] == 1
    assert report["duplicate_rows_skipped"] == 1
    assert report["restated_periods"] == ["2024-09-28"]
    assert report["period_end_range"] == ["2023-12-30", "2025-09-27"]
    assert report["earliest_published_at"] == "2024-02-03T00:00:00+00:00"
    assert report["latest_published_at"] == "2025-11-15T22:10:00+00:00"
    assert all(obs.ingested_at == RETRIEVED_AT for obs in _observations())


def test_verify_stored_identity_fails_closed_on_any_mismatch() -> None:
    verify_stored_identity({**IDENTITY, "cik": "320193", "ticker": "aapl"}, **IDENTITY)
    for mutated in (
        {**IDENTITY, "ticker": "MSFT"},
        {**IDENTITY, "cik": "0000789019"},
        {**IDENTITY, "taxonomy": "dei"},
        {**IDENTITY, "concept": "Liabilities"},
        {**IDENTITY, "unit": "shares"},
        {k: v for k, v in IDENTITY.items() if k != "concept"},
    ):
        with pytest.raises(ValueError, match="identity mismatch"):
            verify_stored_identity(mutated, **IDENTITY)


class _FakeResponse(io.BytesIO):
    def __enter__(self):  # noqa: D105
        return self

    def __exit__(self, *args: object) -> None:
        self.close()


class _FakeOpener:
    def __init__(self, body: bytes) -> None:
        self.body = body
        self.requests: list = []

    def open(self, request, timeout=None):  # noqa: ANN001, ANN202
        self.requests.append(request)
        return _FakeResponse(self.body)


def test_fetch_sends_declared_user_agent_only_and_decompresses() -> None:
    raw = _concept_payload()
    opener = _FakeOpener(gzip.compress(raw))
    fetched, url = fetch_companyconcept(
        "0000320193",
        taxonomy="us-gaap",
        concept="Assets",
        user_agent="AdvisorAI-V3 research contact@example.com",
        opener=opener,
    )
    assert fetched == raw
    assert url.endswith("/CIK0000320193/us-gaap/Assets.json")
    headers = {k.lower(): v for k, v in opener.requests[0].header_items()}
    assert headers["user-agent"].startswith("AdvisorAI-V3")
    assert not any("key" in name or "authorization" in name for name in headers)


def test_fetch_fails_closed_without_user_agent_or_on_oversize() -> None:
    opener = _FakeOpener(b"{}")
    with pytest.raises(ValueError, match="User-Agent"):
        fetch_companyconcept(
            "0000320193", taxonomy="us-gaap", concept="Assets", user_agent="  ", opener=opener
        )
    assert opener.requests == []
    with pytest.raises(ValueError, match="size cap"):
        fetch_companyconcept(
            "0000320193",
            taxonomy="us-gaap",
            concept="Assets",
            user_agent="AdvisorAI-V3 research contact@example.com",
            max_bytes=4,
            opener=_FakeOpener(b"12345"),
        )
    # Gzip bomb: compressed size is under the cap, decompressed is not.
    with pytest.raises(ValueError, match="decompressed EDGAR response exceeds"):
        fetch_companyconcept(
            "0000320193",
            taxonomy="us-gaap",
            concept="Assets",
            user_agent="AdvisorAI-V3 research contact@example.com",
            max_bytes=1000,
            opener=_FakeOpener(gzip.compress(b"x" * 100_000)),
        )


def _seed_stored_snapshot(out: Path) -> bytes:
    concept_raw = _concept_payload()
    submissions_raw = _submissions_payload()
    (out / "raw_companyconcept.json").write_bytes(concept_raw)
    (out / "raw_submissions.json").write_bytes(submissions_raw)
    manifest_path = out / "manifest.json"
    manifest_path.write_text(
        json.dumps(
            {
                **IDENTITY,
                "raw_sha256": hashlib.sha256(concept_raw).hexdigest(),
                "submissions_raw_sha256": hashlib.sha256(submissions_raw).hexdigest(),
                "retrieved_at": RETRIEVED_AT.isoformat(),
                "source_url": (
                    "https://data.sec.gov/api/xbrl/companyconcept/"
                    "CIK0000320193/us-gaap/Assets.json"
                ),
                "acceptance_source_url": (
                    "https://data.sec.gov/submissions/CIK0000320193.json"
                ),
            }
        )
        + "\n"
    )
    return manifest_path.read_bytes()


def _run_fetch_script(out: Path, **overrides: str) -> subprocess.CompletedProcess:
    args = {**IDENTITY, **overrides}
    return subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "--ticker", args["ticker"],
            "--cik", args["cik"],
            "--taxonomy", args["taxonomy"],
            "--concept", args["concept"],
            "--unit", args["unit"],
            "--user-agent", "AdvisorAI-V3 research contact@example.com",
            "--out", str(out),
        ],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )


def test_stored_snapshot_reuse_refuses_identity_mismatch(tmp_path: Path) -> None:
    prior_manifest = _seed_stored_snapshot(tmp_path)
    for overrides in (
        {"ticker": "MSFT", "cik": "0000789019"},
        {"ticker": "AAPL", "cik": "0000789019"},
        {"ticker": "MSFT"},
        {"concept": "Liabilities"},
        {"unit": "shares"},
        {"taxonomy": "dei"},
    ):
        result = _run_fetch_script(tmp_path, **overrides)
        assert result.returncode != 0, overrides
        assert "identity mismatch" in result.stderr
        assert (tmp_path / "manifest.json").read_bytes() == prior_manifest


def test_stored_snapshot_reuse_accepts_matching_identity(tmp_path: Path) -> None:
    _seed_stored_snapshot(tmp_path)
    result = _run_fetch_script(tmp_path, ticker="aapl", cik="320193")
    assert result.returncode == 0, result.stderr
    manifest = json.loads((tmp_path / "manifest.json").read_text())
    assert manifest["ticker"] == "AAPL"
    assert manifest["fact_count"] == 5
    assert manifest["raw_sha256"] == hashlib.sha256(_concept_payload()).hexdigest()
