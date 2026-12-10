"""Bounded SEC company-facts PIT slice (I5 follow-up).

The XBRL companyconcept API is public and keyless with a declared User-Agent.
One concept/unit series is normalized into the record shape
:class:`SecEdgarCollector` already parses. PIT availability is the SEC
acceptance timestamp for the filing accession, joined from the submissions
document; when an accession is outside that join window the fact falls back
to the end of its ``filed`` date (conservative: never intraday-known) and the
fallback is flagged and counted, never hidden. Bulk retrieval time is kept
as separate provenance and never backdated. Note: this module carries its
own ``available_at`` publisher filter, as does the sibling ``sec_edgar_pit``
module from the filings slice; deduplicate when both land.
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


def _fetch_json(
    url: str,
    *,
    user_agent: str,
    timeout_seconds: float,
    max_bytes: int,
    opener: Any,
) -> bytes:
    if not user_agent or not user_agent.strip():
        raise ValueError("SEC EDGAR requires a declared User-Agent (name/contact)")
    request = urllib.request.Request(
        url, headers={"User-Agent": user_agent.strip(), "Accept": "application/json"}
    )
    open_url = opener.open if opener is not None else urllib.request.urlopen
    with open_url(request, timeout=timeout_seconds) as response:
        raw = response.read(max_bytes + 1)
    if len(raw) > max_bytes:
        raise ValueError(f"EDGAR response exceeds bounded size cap ({max_bytes} bytes)")
    if raw[:2] == b"\x1f\x8b":
        raw = _bounded_decompress(raw, max_bytes)
    return raw


def _cik_digits(cik: str) -> str:
    digits = str(cik).strip().lstrip("0")
    if not digits.isdigit():
        raise ValueError(f"CIK must be numeric: {cik!r}")
    return digits


def fetch_companyconcept(
    cik: str,
    *,
    taxonomy: str,
    concept: str,
    user_agent: str,
    timeout_seconds: float = 30.0,
    max_bytes: int = MAX_RAW_BYTES,
    opener: Any = None,
) -> tuple[bytes, str]:
    """Fetch one companyconcept document; fail closed on any doubt."""
    url = (
        "https://data.sec.gov/api/xbrl/companyconcept/"
        f"CIK{_cik_digits(cik).zfill(10)}/{taxonomy}/{concept}.json"
    )
    return _fetch_json(url, user_agent=user_agent, timeout_seconds=timeout_seconds,
                       max_bytes=max_bytes, opener=opener), url


def fetch_submissions(cik: str, *, user_agent: str, timeout_seconds: float = 30.0,
                      max_bytes: int = MAX_RAW_BYTES, opener: Any = None) -> tuple[bytes, str]:
    """Fetch the submissions document used only for accession acceptance times."""
    url = f"https://data.sec.gov/submissions/CIK{_cik_digits(cik).zfill(10)}.json"
    return _fetch_json(url, user_agent=user_agent, timeout_seconds=timeout_seconds,
                       max_bytes=max_bytes, opener=opener), url


def _aware(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def acceptance_map_from_submissions(raw: bytes) -> dict[str, datetime]:
    """Map accession number -> SEC acceptance timestamp (recent window only)."""
    recent = json.loads(raw).get("filings", {}).get("recent", {})
    accessions = recent.get("accessionNumber", [])
    acceptances = recent.get("acceptanceDateTime", [])
    if len(accessions) != len(acceptances):
        raise ValueError("EDGAR submissions accession/acceptance columns differ in length")
    return {
        str(accession): _aware(str(accepted))
        for accession, accepted in zip(accessions, acceptances, strict=True)
        if accepted
    }


def normalize_companyconcept(
    raw: bytes,
    *,
    ticker: str,
    taxonomy: str,
    concept: str,
    unit: str,
    acceptance_map: dict[str, datetime],
    limit: int,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Select the ``limit`` most recently filed rows as PIT facts.

    Each row becomes available at its accession's acceptance timestamp, or --
    flagged -- at the end of its ``filed`` date when the accession is outside
    the submissions join window. Rows with neither are skipped and counted.
    """
    if limit <= 0:
        raise ValueError("limit must be positive")
    payload = json.loads(raw)
    series = payload.get("units", {}).get(unit)
    if not isinstance(series, list):
        raise ValueError(f"companyconcept has no series for unit {unit!r}")
    candidates: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    duplicates = 0
    unusable = 0
    for entry in series:
        if not isinstance(entry, dict):
            unusable += 1
            continue
        accession = str(entry.get("accn") or "")
        end = str(entry.get("end") or "")
        if (accession, end) in seen:
            duplicates += 1
            continue
        seen.add((accession, end))
        filed = str(entry.get("filed") or "")
        accepted = acceptance_map.get(accession)
        if accepted is not None:
            published = accepted
            fallback = False
        elif filed:
            published = _aware(f"{filed}T00:00:00+00:00") + timedelta(days=1)
            fallback = True
        else:
            unusable += 1
            continue
        candidates.append(
            {
                "accession_number": accession,
                "form": str(entry.get("form") or ""),
                "fy": entry.get("fy"),
                "fp": entry.get("fp"),
                "frame": entry.get("frame"),
                "val": entry.get("val"),
                "unit": unit,
                "concept": concept,
                "taxonomy": taxonomy,
                "ticker": ticker,
                "period_end": end or None,
                "published_at": published.isoformat(),
                "first_available_at": published.isoformat(),
                "effective_at": _aware(f"{end}T00:00:00+00:00").isoformat() if end else published.isoformat(),
                "vintage": accession,
                "acceptance_filing_date_fallback": fallback,
            }
        )
    candidates.sort(key=lambda row: (row["published_at"], row["period_end"] or ""))
    rows = candidates[-limit:]
    facts = [
        {key: row[key] for key in ("published_at", "effective_at", "first_available_at", "vintage")}
        | {key: row[key] for key in (
            "accession_number", "form", "fy", "fp", "frame", "val", "unit",
            "concept", "taxonomy", "ticker", "period_end",
            "acceptance_filing_date_fallback",
        )}
        for row in rows
    ]
    meta = {"rows": rows, "duplicate_rows_skipped": duplicates, "unusable_rows_skipped": unusable}
    return {"facts": facts}, meta


def _sha256(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def coverage_report(
    *,
    ticker: str,
    cik: str,
    taxonomy: str,
    concept: str,
    unit: str,
    source_url: str,
    submissions_url: str,
    concept_raw: bytes,
    submissions_raw: bytes,
    normalized_payload: dict[str, Any],
    meta: dict[str, Any],
    retrieved_at: datetime,
) -> dict[str, Any]:
    """Gap/coverage summary; counts and hashes only, no filing bodies."""
    if retrieved_at.tzinfo is None or retrieved_at.utcoffset() is None:
        raise ValueError("retrieved_at must include a timezone")
    rows = meta["rows"]
    published = [datetime.fromisoformat(row["published_at"]) for row in rows]
    gaps = [
        (later - earlier).total_seconds() / SECONDS_PER_DAY
        for earlier, later in zip(published, published[1:], strict=False)
    ]
    periods = [row["period_end"] for row in rows if row["period_end"]]
    restated_periods = [p for p, n in Counter(periods).items() if n > 1]
    max_gap_index = gaps.index(max(gaps)) if gaps else -1
    return {
        "ticker": ticker,
        "cik": cik,
        "taxonomy": taxonomy,
        "concept": concept,
        "unit": unit,
        "source": "sec_edgar_companyconcept",
        "source_url": source_url,
        "acceptance_source_url": submissions_url,
        "retrieved_at": retrieved_at.astimezone(UTC).isoformat(),
        "raw_bytes": len(concept_raw),
        "raw_sha256": _sha256(concept_raw),
        "submissions_raw_bytes": len(submissions_raw),
        "submissions_raw_sha256": _sha256(submissions_raw),
        "normalized_sha256": _sha256(
            json.dumps(normalized_payload, sort_keys=True, separators=(",", ":")).encode()
        ),
        "fact_count": len(rows),
        "forms": dict(sorted(Counter(row["form"] for row in rows).items())),
        "earliest_published_at": published[0].isoformat() if published else None,
        "latest_published_at": published[-1].isoformat() if published else None,
        "period_end_range": [min(periods), max(periods)] if periods else None,
        "restated_period_count": len(restated_periods),
        "restated_periods": sorted(restated_periods),
        "acceptance_fallback_count": sum(1 for row in rows if row["acceptance_filing_date_fallback"]),
        "duplicate_rows_skipped": meta["duplicate_rows_skipped"],
        "unusable_rows_skipped": meta["unusable_rows_skipped"],
        "max_gap_days": max(gaps) if gaps else None,
        "max_gap_between": (
            [rows[max_gap_index]["accession_number"], rows[max_gap_index + 1]["accession_number"]]
            if max_gap_index >= 0
            else None
        ),
        "coverage_note": (
            "most-recent rows of one concept/unit series; acceptance times joined "
            "from the submissions recent window, older accessions use the flagged "
            "end-of-filed-date fallback"
        ),
    }


def verify_stored_identity(
    prior: dict[str, Any],
    *,
    ticker: str,
    cik: str,
    taxonomy: str,
    concept: str,
    unit: str,
) -> None:
    """Fail closed unless a stored manifest is for exactly this identity.

    Ticker compares case-insensitively, CIK ignoring zero padding; taxonomy,
    concept and unit compare exactly. Missing keys are mismatches.
    """
    mismatches: list[str] = []
    if str(prior.get("ticker") or "").strip().upper() != ticker.strip().upper():
        mismatches.append(f"ticker stored={prior.get('ticker')!r} requested={ticker!r}")
    if (str(prior.get("cik") or "").strip().lstrip("0") or None) != (_cik_digits(cik) or None):
        mismatches.append(f"cik stored={prior.get('cik')!r} requested={cik!r}")
    for field, requested in (("taxonomy", taxonomy), ("concept", concept), ("unit", unit)):
        if prior.get(field) != requested:
            mismatches.append(f"{field} stored={prior.get(field)!r} requested={requested!r}")
    if mismatches:
        raise ValueError("stored snapshot identity mismatch: " + "; ".join(mismatches))


def available_at(
    observations: tuple[PointInTimeObservation, ...], as_of: datetime
) -> tuple[PointInTimeObservation, ...]:
    """Publisher-availability filter: known at a decision cutoff, or excluded."""
    if as_of.tzinfo is None or as_of.utcoffset() is None:
        raise ValueError("decision cutoff must include a timezone")
    cutoff = as_of.astimezone(UTC)
    return tuple(
        observation
        for observation in observations
        if observation.first_available_at <= cutoff
        and observation.source_published_at <= cutoff
    )
