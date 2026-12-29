"""I5-AMEND SEC amendment-chain PIT: supersession, never silent overwrite.

Synthetic fixtures model the real MSFT 10-Q/A chain (original 10-Q value
readable before the amendment's acceptance, amended value only from that
acceptance onward), plus an offline pin test over the real hash-pinned
manifest in ``docs/evidence``. No network is used.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest

from advisorai.collectors.sec_amendment_pit import (
    acceptance_map_from_submissions_chunks,
    amendment_accessions_from_submissions_chunks,
    build_amendment_chains,
    coverage_report,
    normalize_concept_rows,
    resolve_as_of,
)

RETRIEVED_AT = datetime(2026, 12, 29, 15, 17, 8, tzinfo=UTC)
ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "fetch_sec_amendment_chain_snapshot.py"
IDENTITY = {
    "ticker": "MSFT",
    "cik": "0000789019",
    "taxonomy": "us-gaap",
    "concept": "DividendsCommonStockCash",
    "unit": "USD",
}


def _concept_payload() -> bytes:
    rows = [
        # Original 10-Q (filed 2011-10-20): quarter 2011-07-01..2011-09-30 = 1,682,000,000.
        {
            "start": "2011-07-01",
            "end": "2011-09-30",
            "val": 1682000000,
            "accn": "0001193125-11-276022",
            "fy": 2012,
            "fp": "Q1",
            "form": "10-Q",
            "filed": "2011-10-20",
        },
        # 10-Q/A (accepted 2012-01-27): same period amended to 1,683,000,000.
        {
            "start": "2011-07-01",
            "end": "2011-09-30",
            "val": 1683000000,
            "accn": "0001193125-12-026864",
            "fy": 2012,
            "fp": "Q2",
            "form": "10-Q/A",
            "filed": "2012-01-27",
        },
        # Later comparative repeats the amended value.
        {
            "start": "2011-07-01",
            "end": "2011-09-30",
            "val": 1683000000,
            "accn": "0001193125-12-170665",
            "fy": 2012,
            "fp": "Q3",
            "form": "10-Q",
            "filed": "2012-04-19",
        },
        # Duplicate (accn, start, end): skipped once.
        {
            "start": "2011-07-01",
            "end": "2011-09-30",
            "val": 1683000000,
            "accn": "0001193125-12-026864",
            "fy": 2012,
            "fp": "Q2",
            "form": "10-Q/A",
            "filed": "2012-01-27",
        },
        # Accession outside every submissions chunk: flagged fallback.
        {
            "start": "2010-07-01",
            "end": "2010-09-30",
            "val": 1363000000,
            "accn": "0001193125-99-000001",
            "fy": 2011,
            "fp": "Q1",
            "form": "10-Q",
            "filed": "2010-10-28",
        },
    ]
    return json.dumps(
        {
            "cik": 789019,
            "entityName": "MICROSOFT CORP",
            "taxonomy": "us-gaap",
            "tag": "DividendsCommonStockCash",
            "units": {"USD": rows},
        }
    ).encode()


def _recent_payload() -> bytes:
    # Recent window does not reach 2011 accessions (only the 2012 Q3 comparative).
    return json.dumps(
        {
            "tickers": ["MSFT"],
            "filings": {
                "recent": {
                    "accessionNumber": ["0001193125-12-170665"],
                    "form": ["10-Q"],
                    "acceptanceDateTime": ["2012-04-19T20:06:08.000Z"],
                },
                "files": [{"name": "CIK0000789019-submissions-001.json"}],
            },
        }
    ).encode()


def _archive_payload() -> bytes:
    # Bare-column archive chunk carrying the original and the amendment.
    return json.dumps(
        {
            "accessionNumber": ["0001193125-12-026864", "0001193125-11-276022"],
            "form": ["10-Q/A", "10-Q"],
            "acceptanceDateTime": [
                "2012-01-27T20:04:25.000Z",
                "2011-10-20T20:08:23.000Z",
            ],
        }
    ).encode()


def _chunks() -> list[tuple[str, bytes]]:
    return [
        ("recent", _recent_payload()),
        ("CIK0000789019-submissions-001.json", _archive_payload()),
    ]


def _rows_and_chains():
    chunk_bytes = [raw for _name, raw in _chunks()]
    rows, meta = normalize_concept_rows(
        _concept_payload(),
        ticker="MSFT",
        taxonomy="us-gaap",
        concept="DividendsCommonStockCash",
        unit="USD",
        acceptance_map=acceptance_map_from_submissions_chunks(chunk_bytes),
        amendment_accessions=amendment_accessions_from_submissions_chunks(chunk_bytes),
    )
    return rows, meta, build_amendment_chains(rows)


def _chain():
    _rows, _meta, chains = _rows_and_chains()
    assert list(chains) == [("DividendsCommonStockCash", "USD", "2011-07-01", "2011-09-30")]
    return next(iter(chains.values()))


def test_amendment_accessions_and_acceptance_joined_across_chunks() -> None:
    chunk_bytes = [raw for _name, raw in _chunks()]
    assert amendment_accessions_from_submissions_chunks(chunk_bytes) == {
        "0001193125-12-026864": "10-Q/A"
    }
    acceptance = acceptance_map_from_submissions_chunks(chunk_bytes)
    assert acceptance["0001193125-12-026864"] == datetime(2012, 1, 27, 20, 4, 25, tzinfo=UTC)
    assert acceptance["0001193125-11-276022"] == datetime(2011, 10, 20, 20, 8, 23, tzinfo=UTC)
    assert acceptance["0001193125-12-170665"] == datetime(2012, 4, 19, 20, 6, 8, tzinfo=UTC)


def test_chain_supersession_is_explicit_and_nothing_overwritten() -> None:
    chain = _chain()
    assert [entry["accession_number"] for entry in chain] == [
        "0001193125-11-276022",
        "0001193125-12-026864",
        "0001193125-12-170665",
    ]
    original, amendment, comparative = chain
    assert original["val"] == 1682000000
    assert amendment["val"] == 1683000000
    assert amendment["is_amendment"] is True
    assert amendment["supersedes_accession"] == "0001193125-11-276022"
    assert amendment["value_changed_from_predecessor"] is True
    assert original["superseded_by_accession"] == "0001193125-12-026864"
    assert original["value_changed_from_predecessor"] is None
    assert comparative["supersedes_accession"] == "0001193125-12-026864"
    assert comparative["value_changed_from_predecessor"] is False
    assert comparative["superseded_by_accession"] is None


def test_resolve_as_of_original_before_amendment_amended_from_acceptance() -> None:
    chain = _chain()
    # Before the original filing: nothing known.
    assert resolve_as_of(chain, datetime(2011, 10, 20, tzinfo=UTC)) is None
    # After original acceptance, before amendment: original value preserved.
    between = resolve_as_of(chain, datetime(2012, 1, 27, 20, 4, 24, tzinfo=UTC))
    assert between is not None
    assert between["accession_number"] == "0001193125-11-276022"
    assert between["val"] == 1682000000
    # Exactly at amendment acceptance: amended value becomes available.
    at = resolve_as_of(chain, datetime(2012, 1, 27, 20, 4, 25, tzinfo=UTC))
    assert at is not None
    assert at["accession_number"] == "0001193125-12-026864"
    assert at["val"] == 1683000000
    # After the later comparative: comparative vintage, amended value.
    later = resolve_as_of(chain, datetime(2012, 5, 1, tzinfo=UTC))
    assert later is not None
    assert later["accession_number"] == "0001193125-12-170665"
    assert later["val"] == 1683000000
    with pytest.raises(ValueError, match="timezone"):
        resolve_as_of(chain, datetime(2012, 1, 28))


def test_fallback_flagged_and_duplicate_counted() -> None:
    rows, meta, _chains = _rows_and_chains()
    fallback = [row for row in rows if row["acceptance_filing_date_fallback"]]
    assert [row["accession_number"] for row in fallback] == ["0001193125-99-000001"]
    # End of filed date 2010-10-28, never intraday-known on the filed date.
    assert fallback[0]["first_available_at"] == "2010-10-29T00:00:00+00:00"
    assert meta == {"duplicate_rows_skipped": 1, "unusable_rows_skipped": 0}


def test_coverage_report_hashes_chunks_and_fallbacks() -> None:
    rows, meta, chains = _rows_and_chains()
    normalized = {
        "chains": [
            {
                "concept": key[0],
                "unit": key[1],
                "period_start": key[2],
                "period_end": key[3],
                "amended_value_differs": True,
                "entries": list(entries),
            }
            for key, entries in chains.items()
        ]
    }
    report = coverage_report(
        **IDENTITY,
        source_url=(
            "https://data.sec.gov/api/xbrl/companyconcept/"
            "CIK0000789019/us-gaap/DividendsCommonStockCash.json"
        ),
        submissions_url="https://data.sec.gov/submissions/CIK0000789019.json",
        concept_raw=_concept_payload(),
        submissions_chunks=_chunks(),
        normalized_payload=normalized,
        chains=chains,
        meta=meta,
        rows=rows,
        retrieved_at=RETRIEVED_AT,
    )
    assert report["raw_sha256"] == hashlib.sha256(_concept_payload()).hexdigest()
    assert report["submissions_chunks"] == [
        {
            "name": name,
            "bytes": len(raw),
            "sha256": hashlib.sha256(raw).hexdigest(),
        }
        for name, raw in _chunks()
    ]
    assert report["normalized_sha256"] == hashlib.sha256(
        json.dumps(normalized, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    assert report["chain_count"] == 1
    assert report["chains_with_changed_amended_value"] == 1
    assert report["amendment_accessions_in_chains"] == ["0001193125-12-026864"]
    assert report["acceptance_fallback_count"] == 0
    assert report["acceptance_fallback_count_all_rows"] == 1
    assert report["duplicate_rows_skipped"] == 1


def _seed_stored_snapshot_amendment(out: Path) -> bytes:
    concept_raw = _concept_payload()
    (out / "raw_companyconcept.json").write_bytes(concept_raw)
    chunks_meta = []
    for name, raw in _chunks():
        (out / f"raw_submissions_{name}.json").write_bytes(raw)
        chunks_meta.append(
            {"name": name, "bytes": len(raw), "sha256": hashlib.sha256(raw).hexdigest()}
        )
    manifest_path = out / "manifest.json"
    manifest_path.write_text(
        json.dumps(
            {
                **IDENTITY,
                "raw_sha256": hashlib.sha256(concept_raw).hexdigest(),
                "submissions_chunks": chunks_meta,
                "retrieved_at": RETRIEVED_AT.isoformat(),
                "source_url": (
                    "https://data.sec.gov/api/xbrl/companyconcept/"
                    "CIK0000789019/us-gaap/DividendsCommonStockCash.json"
                ),
                "acceptance_source_url": (
                    "https://data.sec.gov/submissions/CIK0000789019.json"
                ),
            }
        )
        + "\n"
    )
    return manifest_path.read_bytes()


def _run_script_amendment(out: Path, **overrides: str) -> subprocess.CompletedProcess:
    args = {**IDENTITY, **overrides}
    return subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "--ticker",
            args["ticker"],
            "--cik",
            args["cik"],
            "--taxonomy",
            args["taxonomy"],
            "--concept",
            args["concept"],
            "--unit",
            args["unit"],
            "--user-agent",
            "AdvisorAI-V3 research contact@example.com",
            "--out",
            str(out),
        ],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )


def test_stored_snapshot_reuse_refuses_identity_mismatch(tmp_path: Path) -> None:
    prior = _seed_stored_snapshot_amendment(tmp_path)
    for overrides in (
        {"ticker": "AAPL"},
        {"cik": "0000320193"},
        {"taxonomy": "dei"},
        {"concept": "Assets"},
        {"unit": "shares"},
    ):
        result = _run_script_amendment(tmp_path, **overrides)
        assert result.returncode != 0, overrides
        assert "identity mismatch" in result.stderr
        assert (tmp_path / "manifest.json").read_bytes() == prior


def test_stored_snapshot_reuse_accepts_matching_identity(tmp_path: Path) -> None:
    _seed_stored_snapshot_amendment(tmp_path)
    result = _run_script_amendment(tmp_path, ticker="msft", cik="789019")
    assert result.returncode == 0, result.stderr
    manifest = json.loads((tmp_path / "manifest.json").read_text())
    assert manifest["ticker"] == "MSFT"
    assert manifest["chain_count"] == 1
    assert manifest["chains_with_changed_amended_value"] == 1


def test_real_manifest_pinned_chain_resolves_pre_and_post_amendment() -> None:
    manifest = json.loads(
        (ROOT / "docs" / "evidence" / "i5-sec-amendment-msft-dividends-manifest.json").read_text()
    )
    # Hash pin recomputes from the manifest's own chains field.
    assert manifest["normalized_sha256"] == hashlib.sha256(
        json.dumps({"chains": manifest["chains"]}, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    assert manifest["ticker"] == "MSFT"
    assert manifest["cik"] == "0000789019"
    assert manifest["concept"] == "DividendsCommonStockCash"
    assert manifest["acceptance_fallback_count"] == 0
    assert manifest["acceptance_fallback_count_all_rows"] == 0
    assert manifest["chains_with_changed_amended_value"] == 1
    assert manifest["amendment_accessions_in_chains"] == ["0001193125-12-026864"]

    differing = [chain for chain in manifest["chains"] if chain["amended_value_differs"]]
    assert len(differing) == 1
    chain = differing[0]
    assert (chain["period_start"], chain["period_end"]) == ("2011-07-01", "2011-09-30")
    entries = chain["entries"]
    assert len(entries) == 9
    assert all(entry["acceptance_filing_date_fallback"] is False for entry in entries)

    # Pre-amendment cutoff: original 10-Q value, by its own accession.
    before = resolve_as_of(entries, datetime(2012, 1, 27, 20, 4, 24, tzinfo=UTC))
    assert before is not None
    assert before["accession_number"] == "0001193125-11-276022"
    assert before["form"] == "10-Q"
    assert before["val"] == 1682000000
    assert before["superseded_by_accession"] == "0001193125-12-026864"
    # At/after amendment acceptance: amended value, by the 10-Q/A accession.
    after = resolve_as_of(entries, datetime(2012, 1, 27, 20, 4, 25, tzinfo=UTC))
    assert after is not None
    assert after["accession_number"] == "0001193125-12-026864"
    assert after["form"] == "10-Q/A"
    assert after["is_amendment"] is True
    assert after["val"] == 1683000000
    assert after["value_changed_from_predecessor"] is True
    # Every entry's availability equals its acceptance timestamp order and
    # nothing is available before its own first_available_at.
    for entry in entries:
        available = datetime.fromisoformat(entry["first_available_at"])
        resolved = resolve_as_of(entries, available)
        assert resolved is not None
        assert resolved["first_available_at"] <= entry["first_available_at"]
