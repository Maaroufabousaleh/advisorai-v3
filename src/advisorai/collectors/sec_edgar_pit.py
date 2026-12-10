"""Bounded SEC EDGAR submissions snapshot with point-in-time semantics (I5).

EDGAR's submissions API is public and keyless when requests carry a declared
User-Agent. This module normalizes one bounded slice (selected forms, capped
count) into the record shape :class:`SecEdgarCollector` already parses, so
``first_available_at`` is the SEC acceptance timestamp -- the moment the filing
became public -- never the later bulk-retrieval time. Retrieval time is kept
separately as provenance (``retrieved_at`` / ``ingested_at``) and is never
backdated: a historical decision cutoff filters on publisher availability,
while the lake ingest timestamp honestly records when AdvisorAI fetched it.
"""

from __future__ import annotations

import gzip
import hashlib
import io
import json
import urllib.request
from collections import Counter
from datetime import UTC, datetime, timedelta
from typing import Any

from advisorai.contracts import PointInTimeObservation

SECONDS_PER_DAY = 86_400
MAX_RAW_BYTES = 5 * 1024 * 1024


def _bounded_decompress(raw: bytes, max_bytes: int) -> bytes:
    """Stream-decompress gzip under a hard cap; fail closed past it."""
    chunks: list[bytes] = []
    total = 0
    with gzip.GzipFile(fileobj=io.BytesIO(raw)) as stream:
        while chunk := stream.read(64 * 1024):
            total += len(chunk)
            if total > max_bytes:
                raise ValueError(f"decompressed EDGAR response exceeds bounded size cap ({max_bytes} bytes)")
            chunks.append(chunk)
    return b"".join(chunks)


def fetch_submissions(
    cik: str,
    *,
    user_agent: str,
    timeout_seconds: float = 30.0,
    max_bytes: int = MAX_RAW_BYTES,
    opener: Any = None,
) -> tuple[bytes, str]:
    """Fetch one company's submissions document; fail closed on any doubt.

    Returns ``(raw_bytes, source_url)`` with gzip already removed. No secret
    is read or sent: the declared User-Agent is the only header beyond Accept.
    """
    if not user_agent or not user_agent.strip():
        raise ValueError("SEC EDGAR requires a declared User-Agent (name/contact)")
    cik_digits = cik.strip().lstrip("0")
    if not cik_digits.isdigit():
        raise ValueError(f"CIK must be numeric: {cik!r}")
    url = f"https://data.sec.gov/submissions/CIK{cik_digits.zfill(10)}.json"
    request = urllib.request.Request(
        url,
        headers={"User-Agent": user_agent.strip(), "Accept": "application/json"},
    )
    open_url = opener.open if opener is not None else urllib.request.urlopen
    with open_url(request, timeout=timeout_seconds) as response:
        raw = response.read(max_bytes + 1)
    if len(raw) > max_bytes:
        raise ValueError(f"EDGAR response exceeds bounded size cap ({max_bytes} bytes)")
    if raw[:2] == b"\x1f\x8b":
        raw = _bounded_decompress(raw, max_bytes)
    return raw, url


def _aware(value: str, field: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def normalize_submissions(
    raw: bytes,
    *,
    ticker: str,
    forms: tuple[str, ...],
    limit: int,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Select the most recent ``limit`` filings among ``forms`` as PIT facts.

    Returns ``(normalized_payload, filing_rows)`` where the payload matches
    ``SecEdgarCollector.parse`` input and each row carries the EDGAR fields
    needed for provenance. Rows with neither an acceptance timestamp nor a
    filing date are dropped and counted, never guessed.
    """
    if limit <= 0:
        raise ValueError("limit must be positive")
    payload = json.loads(raw)
    recent = payload.get("filings", {}).get("recent", {})
    columns = ("accessionNumber", "form", "filingDate", "reportDate", "acceptanceDateTime", "primaryDocument")
    lengths = {len(recent.get(column, [])) for column in columns}
    if len(lengths) != 1:
        raise ValueError(f"EDGAR recent columns have inconsistent lengths: {sorted(lengths)}")
    rows: list[dict[str, Any]] = []
    seen_accessions: set[str] = set()
    duplicates = 0
    unusable = 0
    for index in range(len(recent["form"])):
        form = str(recent["form"][index])
        if form not in forms:
            continue
        accession = str(recent["accessionNumber"][index])
        if accession in seen_accessions:
            duplicates += 1
            continue
        seen_accessions.add(accession)
        acceptance = str(recent["acceptanceDateTime"][index] or "")
        filing_date = str(recent["filingDate"][index] or "")
        if acceptance:
            published = _aware(acceptance, "acceptanceDateTime")
            fallback = False
        elif filing_date:
            # Conservative end-of-filed-date: an untimestamped filing is never
            # known intraday on its filing date (same semantics as sec_facts_pit).
            published = _aware(f"{filing_date}T00:00:00+00:00", "filingDate") + timedelta(days=1)
            fallback = True
        else:
            unusable += 1
            continue
        report_date = str(recent["reportDate"][index] or "")
        rows.append(
            {
                "accession_number": accession,
                "form": form,
                "published_at": published.isoformat(),
                "first_available_at": published.isoformat(),
                "effective_at": _aware(f"{report_date}T00:00:00+00:00", "effective_at").isoformat()
                if report_date
                else published.isoformat(),
                "vintage": accession,
                "report_date": report_date or None,
                "primary_document": str(recent["primaryDocument"][index] or ""),
                "acceptance_filing_date_fallback": fallback,
                "ticker": ticker,
            }
        )
        if len(rows) >= limit:
            break
    rows.sort(key=lambda row: row["published_at"])
    facts = [
        {key: row[key] for key in ("published_at", "effective_at", "first_available_at", "vintage")}
        | {
            "form": row["form"],
            "accession_number": row["accession_number"],
            "report_date": row["report_date"],
            "primary_document": row["primary_document"],
            "acceptance_filing_date_fallback": row["acceptance_filing_date_fallback"],
            "ticker": row["ticker"],
        }
        for row in rows
    ]
    meta = {"duplicate_accessions_skipped": duplicates, "unusable_rows_skipped": unusable}
    return {"facts": facts}, meta | {"rows": rows}


def coverage_report(
    *,
    ticker: str,
    cik: str,
    source_url: str,
    raw: bytes,
    normalized_payload: dict[str, Any],
    meta: dict[str, Any],
    retrieved_at: datetime,
) -> dict[str, Any]:
    """Gap/coverage summary for one snapshot; counts only, no filing bodies."""
    if retrieved_at.tzinfo is None or retrieved_at.utcoffset() is None:
        raise ValueError("retrieved_at must include a timezone")
    rows = meta["rows"]
    facts = normalized_payload["facts"]
    accepted = [datetime.fromisoformat(row["published_at"]) for row in rows]
    gaps = [
        (later - earlier).total_seconds() / SECONDS_PER_DAY
        for earlier, later in zip(accepted, accepted[1:], strict=False)
    ]
    max_gap_index = gaps.index(max(gaps)) if gaps else -1
    report_dates = [row["report_date"] for row in rows if row["report_date"]]
    return {
        "ticker": ticker,
        "cik": cik,
        "source": "sec_edgar_submissions",
        "source_url": source_url,
        "retrieved_at": retrieved_at.astimezone(UTC).isoformat(),
        "raw_bytes": len(raw),
        "raw_sha256": hashlib.sha256(raw).hexdigest(),
        "normalized_sha256": hashlib.sha256(
            json.dumps(normalized_payload, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest(),
        "filing_count": len(rows),
        "forms": dict(sorted(Counter(row["form"] for row in rows).items())),
        "earliest_accepted_at": accepted[0].isoformat() if accepted else None,
        "latest_accepted_at": accepted[-1].isoformat() if accepted else None,
        "report_date_range": [min(report_dates), max(report_dates)] if report_dates else None,
        "missing_report_date_count": sum(1 for row in rows if not row["report_date"]),
        "acceptance_fallback_count": sum(1 for row in rows if row["acceptance_filing_date_fallback"]),
        "duplicate_accessions_skipped": meta["duplicate_accessions_skipped"],
        "unusable_rows_skipped": meta["unusable_rows_skipped"],
        "max_gap_days": max(gaps) if gaps else None,
        "max_gap_between": (
            [rows[max_gap_index]["accession_number"], rows[max_gap_index + 1]["accession_number"]]
            if max_gap_index >= 0
            else None
        ),
        "fact_count": len(facts),
        "coverage_note": (
            "recent-filings window only; older EDGAR citation archives not fetched"
        ),
    }


def available_at(
    observations: tuple[PointInTimeObservation, ...], as_of: datetime
) -> tuple[PointInTimeObservation, ...]:
    """Publisher-availability filter: known at a decision cutoff, or excluded.

    Uses ``first_available_at``/``source_published_at`` (SEC acceptance), so a
    filing accepted after ``as_of`` cannot leak into a historical decision
    even though AdvisorAI retrieved this bulk snapshot later.
    """
    if as_of.tzinfo is None or as_of.utcoffset() is None:
        raise ValueError("decision cutoff must include a timezone")
    cutoff = as_of.astimezone(UTC)
    return tuple(
        observation
        for observation in observations
        if observation.first_available_at <= cutoff
        and observation.source_published_at <= cutoff
    )
