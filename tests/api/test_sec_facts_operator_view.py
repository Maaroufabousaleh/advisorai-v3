"""I5-OPVIEW: hash-verified SEC company-facts snapshot through the operator view.

The snapshot fixture mirrors the producer format (``normalized_facts.json`` +
``manifest.json`` + raw files) from ``scripts/fetch_sec_facts_pit_snapshot.py``;
the amendment row is synthetic so correction-history fields are exercised.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from advisorai.api.dashboard import DashboardProjection, create_dashboard_app
from advisorai.api.security import AuthConfiguration
from advisorai.features.sec_pit import (
    SnapshotIntegrityError,
    canonical_normalized_sha256,
)

SOURCE_URL = "https://data.sec.gov/api/xbrl/companyconcept/CIK0000320193/us-gaap/Assets.json"
ACCEPTANCE_URL = "https://data.sec.gov/submissions/CIK0000320193.json"
RAW_CONCEPT = b'{"fixture":"raw-companyconcept"}'
RAW_SUBMISSIONS = b'{"fixture":"raw-submissions"}'


def _sha256(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def _fact(**overrides: object) -> dict:
    row = {
        "ticker": "AAPL",
        "concept": "Assets",
        "taxonomy": "us-gaap",
        "unit": "USD",
        "val": 364980000000,
        "period_end": "2024-09-28",
        "effective_at": "2024-09-28T00:00:00+00:00",
        "published_at": "2025-01-31T11:01:27+00:00",
        "first_available_at": "2025-01-31T11:01:27+00:00",
        "accession_number": "0000320193-25-000008",
        "form": "10-Q",
        "fy": 2025,
        "fp": "Q1",
        "frame": None,
        "vintage": "0000320193-25-000008",
        "acceptance_filing_date_fallback": False,
    }
    row.update(overrides)
    return row


def _facts() -> list[dict]:
    return [
        _fact(),
        _fact(
            accession_number="0000320193-25-000057",
            published_at="2025-05-02T10:00:46+00:00",
            first_available_at="2025-05-02T10:00:46+00:00",
            vintage="0000320193-25-000057",
            fp="Q2",
        ),
        _fact(
            period_end="2025-12-27",
            effective_at="2025-12-27T00:00:00+00:00",
            accession_number="0000320193-26-000006",
            published_at="2026-01-30T11:01:32+00:00",
            first_available_at="2026-01-30T11:01:32+00:00",
            vintage="0000320193-26-000006",
            val=379297000000,
            fp="Q1",
            fy=2026,
        ),
        # Synthetic amendment: restates 2024-09-28 with a changed value.
        _fact(
            accession_number="0000320193-26-000099",
            form="10-K/A",
            published_at="2026-03-01T12:00:00+00:00",
            first_available_at="2026-03-01T12:00:00+00:00",
            vintage="0000320193-26-000099",
            val=365000000000,
            fy=2026,
            fp="FY",
        ),
        _fact(
            period_end="2026-09-26",
            effective_at="2026-09-26T00:00:00+00:00",
            accession_number="0000320193-26-000026",
            form="10-K",
            published_at="2026-11-03T13:05:15+00:00",
            first_available_at="2026-11-03T13:05:15+00:00",
            vintage="0000320193-26-000026",
            val=404548000000,
            fy=2026,
            fp="FY",
            acceptance_filing_date_fallback=True,
        ),
    ]


def _seed_snapshot(
    root: Path,
    facts: list[dict],
    *,
    duplicate_rows_skipped: int = 0,
) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    payload = {"facts": facts}
    (root / "normalized_facts.json").write_text(json.dumps(payload, sort_keys=True))
    (root / "raw_companyconcept.json").write_bytes(RAW_CONCEPT)
    (root / "raw_submissions.json").write_bytes(RAW_SUBMISSIONS)
    manifest = {
        "ticker": "AAPL",
        "cik": "0000320193",
        "taxonomy": "us-gaap",
        "concept": "Assets",
        "unit": "USD",
        "source": "sec_edgar_companyconcept",
        "source_url": SOURCE_URL,
        "acceptance_source_url": ACCEPTANCE_URL,
        "retrieved_at": "2026-12-30T20:00:00+00:00",
        "raw_sha256": _sha256(RAW_CONCEPT),
        "submissions_raw_sha256": _sha256(RAW_SUBMISSIONS),
        "normalized_sha256": canonical_normalized_sha256(payload),
        "fact_count": len(facts),
        "duplicate_rows_skipped": duplicate_rows_skipped,
        "unusable_rows_skipped": 0,
        "coverage_note": "bounded fixture slice",
    }
    (root / "manifest.json").write_text(json.dumps(manifest, sort_keys=True))
    return root


def _routes(app: object) -> dict:
    return {
        route.path: route
        for route in app.routes  # type: ignore[attr-defined]
        if getattr(route, "path", None)
    }


def test_sec_facts_projection_populates_fields_and_correction_history(tmp_path: Path) -> None:
    snapshot = _seed_snapshot(tmp_path / "aapl", _facts())
    view = DashboardProjection(sec_facts_snapshot_dir=snapshot).sec_facts()
    assert view is not None
    assert view.ticker == "AAPL"
    assert view.cik == "0000320193"
    assert view.concept == "Assets"
    assert view.taxonomy == "us-gaap"
    assert view.unit == "USD"
    assert view.source == "sec_edgar_companyconcept"
    assert view.source_url == SOURCE_URL
    assert view.acceptance_source_url == ACCEPTANCE_URL
    assert view.fact_count == 5
    assert view.rendered_fact_count == 5
    assert view.duplicate_rows_skipped == 0
    assert view.view_duplicate_rows_skipped == 0
    assert view.acceptance_fallback_count == 1
    assert view.forms == {"10-K": 1, "10-K/A": 1, "10-Q": 3}
    assert view.period_end_range == ("2024-09-28", "2026-09-26")
    assert view.earliest_published_at == datetime(2025, 1, 31, 11, 1, 27, tzinfo=UTC)
    assert view.latest_published_at == datetime(2026, 11, 3, 13, 5, 15, tzinfo=UTC)
    assert view.restated_periods == ("2024-09-28",)
    assert view.restated_period_count == 1
    assert view.max_gap_between == ("0000320193-25-000057", "0000320193-26-000006")
    assert "link-only" in view.display_rights
    assert view.retrieved_at == datetime(2026, 12, 30, 20, 0, tzinfo=UTC)

    facts = view.facts
    assert len(facts) == 5
    assert len({(fact.accession_number, fact.period_end) for fact in facts}) == len(facts)
    first = facts[0]
    assert first.ticker == "AAPL"
    assert first.concept == "Assets"
    assert first.value == "364980000000"
    assert first.period_end == "2024-09-28"
    assert first.published_at == datetime(2025, 1, 31, 11, 1, 27, tzinfo=UTC)
    assert first.first_available_at == datetime(2025, 1, 31, 11, 1, 27, tzinfo=UTC)
    assert first.form == "10-Q"
    assert first.accession_number == "0000320193-25-000008"
    assert first.fiscal_year == 2025 and first.fiscal_period == "Q1"
    assert first.source_url == SOURCE_URL
    assert (
        first.filing_index_url
        == "https://www.sec.gov/Archives/edgar/data/320193/000032019325000008/"
        "0000320193-25-000008-index.htm"
    )
    assert first.restated_period is True
    assert first.previous_accession_number is None
    assert first.value_changed_from_previous is None

    same_value = facts[1]
    assert same_value.restated_period is True
    assert same_value.previous_accession_number == "0000320193-25-000008"
    assert same_value.value_changed_from_previous is False

    amended = facts[3]
    assert amended.form == "10-K/A"
    assert amended.restated_period is True
    assert amended.previous_accession_number == "0000320193-25-000057"
    assert amended.value_changed_from_previous is True

    unamended = facts[2]
    assert unamended.restated_period is False
    assert unamended.previous_accession_number is None
    assert facts[4].acceptance_filing_date_fallback is True


def test_sec_facts_projection_deduplicates_repeated_rows(tmp_path: Path) -> None:
    repeated = _facts() + [_fact()]
    snapshot = _seed_snapshot(tmp_path / "aapl", repeated, duplicate_rows_skipped=3)
    view = DashboardProjection(sec_facts_snapshot_dir=snapshot).sec_facts()
    assert view is not None
    assert view.fact_count == 6
    assert view.rendered_fact_count == 5
    assert view.view_duplicate_rows_skipped == 1
    assert view.duplicate_rows_skipped == 3
    keys = [(fact.accession_number, fact.period_end) for fact in view.facts]
    assert keys == [
        ("0000320193-25-000008", "2024-09-28"),
        ("0000320193-25-000057", "2024-09-28"),
        ("0000320193-26-000006", "2025-12-27"),
        ("0000320193-26-000099", "2024-09-28"),
        ("0000320193-26-000026", "2026-09-26"),
    ]
    assert len(set(keys)) == len(keys)


def test_sec_facts_absent_snapshot_is_none_and_endpoint_404(tmp_path: Path) -> None:
    assert DashboardProjection().sec_facts() is None
    missing = DashboardProjection(sec_facts_snapshot_dir=tmp_path / "missing")
    assert missing.sec_facts() is None

    pytest.importorskip("fastapi")
    from fastapi import HTTPException

    app = create_dashboard_app(
        projection=missing, config=AuthConfiguration(auth_required=False)
    )
    routes = _routes(app)
    assert "/api/v1/dashboard/sec-facts" in routes
    with pytest.raises(HTTPException) as excinfo:
        asyncio.run(routes["/api/v1/dashboard/sec-facts"].endpoint(object()))
    assert excinfo.value.status_code == 404


def test_sec_facts_tampered_snapshot_fails_closed(tmp_path: Path) -> None:
    snapshot = _seed_snapshot(tmp_path / "aapl", _facts())
    payload = json.loads((snapshot / "normalized_facts.json").read_text())
    payload["facts"][0]["val"] = 1
    (snapshot / "normalized_facts.json").write_text(json.dumps(payload, sort_keys=True))

    with pytest.raises(SnapshotIntegrityError):
        DashboardProjection(sec_facts_snapshot_dir=snapshot).sec_facts()

    pytest.importorskip("fastapi")
    from fastapi import HTTPException

    app = create_dashboard_app(
        projection=DashboardProjection(sec_facts_snapshot_dir=snapshot),
        config=AuthConfiguration(auth_required=False),
    )
    routes = _routes(app)
    with pytest.raises(HTTPException) as excinfo:
        asyncio.run(routes["/api/v1/dashboard/sec-facts"].endpoint(object()))
    assert excinfo.value.status_code == 503
    assert "integrity" in excinfo.value.detail


def test_sec_facts_endpoint_and_environment_configuration(tmp_path: Path, monkeypatch) -> None:
    snapshot = _seed_snapshot(tmp_path / "aapl", _facts())
    monkeypatch.setenv("ADVISORAI_SEC_FACTS_SNAPSHOT_DIR", str(snapshot))
    projected = DashboardProjection().sec_facts()
    assert projected is not None and projected.rendered_fact_count == 5

    pytest.importorskip("fastapi")
    app = create_dashboard_app(
        projection=DashboardProjection(), config=AuthConfiguration(auth_required=False)
    )
    routes = _routes(app)
    view = asyncio.run(routes["/api/v1/dashboard/sec-facts"].endpoint(object()))
    assert view.ticker == "AAPL"
    assert view.rendered_fact_count == 5
    assert len(view.facts) == 5
