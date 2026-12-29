"""Bounded SEC EDGAR amendment-chain PIT snapshot (I5-AMEND).

Extends the sibling submissions/companyconcept slices with explicit
amendment supersession: rows for one ``(concept, unit, period_start,
period_end)`` key form a chain ordered by SEC acceptance timestamp, each
entry names the predecessor it supersedes, and nothing is overwritten --
the original value stays readable at cutoffs before the amendment was
accepted, and the amended value becomes readable only from the amendment
filing's acceptance timestamp onward. Acceptance times are joined from the
submissions recent window plus its archive chunks (older accessions live
there); accessions outside every chunk fall back, flagged and counted, to
the end of their ``filed`` date, matching the sibling modules. Retrieval
time is provenance only and is never backdated into availability.

Public EDGAR endpoints only, declared User-Agent required, no key read
or sent. Archive chunk filenames come from the submissions document, so
they are validated against the expected ``CIK<10 digits>-submissions-NNN``
shape before any fetch.
"""

from __future__ import annotations

import gzip
import hashlib
import io
import json
import re
import urllib.request
from collections import Counter
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from typing import Any

from advisorai.collectors.sec_facts_pit import fetch_companyconcept, fetch_submissions

MAX_RAW_BYTES = 5 * 1024 * 1024
AMENDMENT_FORMS = ("10-K/A", "10-Q/A")
_ARCHIVE_NAME = re.compile(r"^CIK\d{10}-submissions-\d{3}\.json$")


def _bounded_decompress(raw: bytes, max_bytes: int) -> bytes:
    """Stream-decompress gzip under a hard cap; fail closed past it."""
    chunks: list[bytes] = []
    total = 0
    with gzip.GzipFile(fileobj=io.BytesIO(raw)) as stream:
        while chunk := stream.read(64 * 1024):
            total += len(chunk)
            if total > max_bytes:
                raise ValueError(
                    f"decompressed EDGAR response exceeds bounded size cap ({max_bytes} bytes)"
                )
            chunks.append(chunk)
    return b"".join(chunks)


def _fetch_archive_json(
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


def fetch_submissions_chunks(
    cik: str,
    *,
    user_agent: str,
    timeout_seconds: float = 30.0,
    max_bytes: int = MAX_RAW_BYTES,
    opener: Any = None,
) -> tuple[list[tuple[str, bytes]], str]:
    """Fetch submissions recent window plus every listed archive chunk.

    Returns ``([(name, raw_bytes), ...], recent_source_url)`` with the
    recent window first under the name ``"recent"``. Archive filenames are
    taken from the document's ``filings.files`` list and validated before
    fetching; anything unexpected fails closed.
    """
    recent_raw, recent_url = fetch_submissions(
        cik,
        user_agent=user_agent,
        timeout_seconds=timeout_seconds,
        max_bytes=max_bytes,
        opener=opener,
    )
    chunks: list[tuple[str, bytes]] = [("recent", recent_raw)]
    payload = json.loads(recent_raw)
    for entry in payload.get("filings", {}).get("files", []):
        name = str(entry.get("name") or "")
        if not _ARCHIVE_NAME.match(name):
            raise ValueError(f"unexpected EDGAR submissions archive name: {name!r}")
        url = f"https://data.sec.gov/submissions/{name}"
        chunks.append(
            (
                name,
                _fetch_archive_json(
                    url,
                    user_agent=user_agent,
                    timeout_seconds=timeout_seconds,
                    max_bytes=max_bytes,
                    opener=opener,
                ),
            )
        )
    return chunks, recent_url


def _columns(payload: dict[str, Any]) -> dict[str, Any]:
    """Column dict for either the recent window or a bare archive chunk."""
    filings = payload.get("filings")
    if isinstance(filings, dict) and isinstance(filings.get("recent"), dict):
        return filings["recent"]
    return payload


def _aware(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def acceptance_map_from_submissions_chunks(
    chunks: Sequence[bytes],
) -> dict[str, datetime]:
    """Map accession -> acceptance timestamp across recent + archive chunks."""
    result: dict[str, datetime] = {}
    for raw in chunks:
        columns = _columns(json.loads(raw))
        accessions = columns.get("accessionNumber", [])
        acceptances = columns.get("acceptanceDateTime", [])
        if len(accessions) != len(acceptances):
            raise ValueError("EDGAR submissions accession/acceptance columns differ in length")
        for accession, accepted in zip(accessions, acceptances, strict=True):
            if accepted:
                result[str(accession)] = _aware(str(accepted))
    return result


def amendment_accessions_from_submissions_chunks(
    chunks: Sequence[bytes],
) -> dict[str, str]:
    """Map amendment accession -> form (``10-K/A``/``10-Q/A``) across chunks."""
    result: dict[str, str] = {}
    for raw in chunks:
        columns = _columns(json.loads(raw))
        accessions = columns.get("accessionNumber", [])
        forms = columns.get("form", [])
        if len(accessions) != len(forms):
            raise ValueError("EDGAR submissions accession/form columns differ in length")
        for accession, form in zip(accessions, forms, strict=True):
            if str(form) in AMENDMENT_FORMS:
                result[str(accession)] = str(form)
    return result


def _is_amendment_form(form: str) -> bool:
    return form.endswith("/A") and form[:-2] in {"10-K", "10-Q"}


def normalize_concept_rows(
    raw: bytes,
    *,
    ticker: str,
    taxonomy: str,
    concept: str,
    unit: str,
    acceptance_map: dict[str, datetime],
    amendment_accessions: dict[str, str] | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Normalize one companyconcept unit series into PIT rows (all vintages).

    Every row keeps its period start/end and value; availability is the
    accession's SEC acceptance timestamp joined from the submissions
    chunks, or -- flagged -- the end of its ``filed`` date when the
    accession is outside the join. The row's form prefers the submissions
    form for its accession (authoritative for amendments) and falls back
    to the XBRL entry's form. ``is_amendment`` marks rows filed on a
    ``10-K/A``/``10-Q/A`` accession.
    """
    amendment_accessions = amendment_accessions or {}
    payload = json.loads(raw)
    series = payload.get("units", {}).get(unit)
    if not isinstance(series, list):
        raise ValueError(f"companyconcept has no series for unit {unit!r}")
    rows: list[dict[str, Any]] = []
    seen: set[tuple[str, str, str]] = set()
    duplicates = 0
    unusable = 0
    for entry in series:
        if not isinstance(entry, dict):
            unusable += 1
            continue
        accession = str(entry.get("accn") or "")
        start = str(entry.get("start") or "")
        end = str(entry.get("end") or "")
        if (accession, start, end) in seen:
            duplicates += 1
            continue
        seen.add((accession, start, end))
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
        form = amendment_accessions.get(accession) or str(entry.get("form") or "")
        rows.append(
            {
                "accession_number": accession,
                "form": form,
                "is_amendment": _is_amendment_form(form),
                "fy": entry.get("fy"),
                "fp": entry.get("fp"),
                "frame": entry.get("frame"),
                "val": entry.get("val"),
                "unit": unit,
                "concept": concept,
                "taxonomy": taxonomy,
                "ticker": ticker,
                "period_start": start or None,
                "period_end": end or None,
                "published_at": published.isoformat(),
                "first_available_at": published.isoformat(),
                "effective_at": _aware(f"{end}T00:00:00+00:00").isoformat()
                if end
                else published.isoformat(),
                "vintage": accession,
                "acceptance_filing_date_fallback": fallback,
            }
        )
    rows.sort(
        key=lambda row: (
            row["published_at"],
            row["period_end"] or "",
            row["period_start"] or "",
            row["accession_number"],
        )
    )
    meta = {"duplicate_rows_skipped": duplicates, "unusable_rows_skipped": unusable}
    return rows, meta


def build_amendment_chains(
    rows: Sequence[dict[str, Any]],
) -> dict[tuple[str, str, str | None, str | None], tuple[dict[str, Any], ...]]:
    """Group rows into supersession chains keyed by fact identity.

    Only chains containing at least one amendment row are returned. Every
    entry gains explicit ``supersedes_accession`` /
    ``superseded_by_accession`` links and ``value_changed_from_predecessor``
    (``None`` on the first entry); entries are copied, never mutated or
    dropped, so superseded values remain readable.
    """
    grouped: dict[tuple[str, str, str | None, str | None], list[dict[str, Any]]] = {}
    for row in rows:
        key = (str(row["concept"]), str(row["unit"]), row["period_start"], row["period_end"])
        grouped.setdefault(key, []).append(row)
    chains: dict[tuple[str, str, str | None, str | None], tuple[dict[str, Any], ...]] = {}
    for key, entries in grouped.items():
        if not any(entry["is_amendment"] for entry in entries):
            continue
        ordered = sorted(
            entries,
            key=lambda row: (row["published_at"], row["accession_number"]),
        )
        linked: list[dict[str, Any]] = []
        for index, entry in enumerate(ordered):
            copy = dict(entry)
            previous = ordered[index - 1] if index > 0 else None
            following = ordered[index + 1] if index + 1 < len(ordered) else None
            copy["supersedes_accession"] = previous["accession_number"] if previous else None
            copy["superseded_by_accession"] = (
                following["accession_number"] if following else None
            )
            copy["value_changed_from_predecessor"] = (
                entry["val"] != previous["val"] if previous else None
            )
            linked.append(copy)
        chains[key] = tuple(linked)
    return chains


def resolve_as_of(
    chain: Sequence[dict[str, Any]], as_of: datetime
) -> dict[str, Any] | None:
    """Latest chain entry available at ``as_of``; ``None`` before the first.

    Availability is publisher acceptance (``first_available_at``), so an
    amended value is visible only from its amendment's acceptance onward
    and the original value resolves at cutoffs before that.
    """
    if as_of.tzinfo is None or as_of.utcoffset() is None:
        raise ValueError("decision cutoff must include a timezone")
    cutoff = as_of.astimezone(UTC)
    resolved: dict[str, Any] | None = None
    for entry in chain:
        if datetime.fromisoformat(entry["first_available_at"]) <= cutoff:
            resolved = entry
    return resolved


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
    submissions_chunks: Sequence[tuple[str, bytes]],
    normalized_payload: dict[str, Any],
    chains: dict[tuple[str, str, str | None, str | None], tuple[dict[str, Any], ...]],
    meta: dict[str, Any],
    rows: Sequence[dict[str, Any]],
    retrieved_at: datetime,
) -> dict[str, Any]:
    """Hash-pinned manifest for one amendment-chain snapshot.

    ``normalized_payload`` is ``{"chains": [...]}`` as serialized here, so
    the pinned ``normalized_sha256`` recomputes from the manifest's own
    ``chains`` field. No filing bodies are included.
    """
    if retrieved_at.tzinfo is None or retrieved_at.utcoffset() is None:
        raise ValueError("retrieved_at must include a timezone")
    chain_rows = [entry for chain in chains.values() for entry in chain]
    return {
        "ticker": ticker,
        "cik": cik,
        "taxonomy": taxonomy,
        "concept": concept,
        "unit": unit,
        "source": "sec_edgar_amendment_chain",
        "source_url": source_url,
        "acceptance_source_url": submissions_url,
        "retrieved_at": retrieved_at.astimezone(UTC).isoformat(),
        "raw_bytes": len(concept_raw),
        "raw_sha256": _sha256(concept_raw),
        "submissions_chunks": [
            {"name": name, "bytes": len(raw), "sha256": _sha256(raw)}
            for name, raw in submissions_chunks
        ],
        "normalized_sha256": _sha256(
            json.dumps(normalized_payload, sort_keys=True, separators=(",", ":")).encode()
        ),
        "row_count": len(rows),
        "chain_count": len(chains),
        "chains": normalized_payload["chains"],
        "amendment_accessions_in_chains": sorted(
            {entry["accession_number"] for entry in chain_rows if entry["is_amendment"]}
        ),
        "chains_with_changed_amended_value": sum(
            1
            for chain in chains.values()
            if any(
                entry["is_amendment"] and entry["value_changed_from_predecessor"]
                for entry in chain
            )
        ),
        "forms": dict(sorted(Counter(row["form"] for row in rows).items())),
        "acceptance_fallback_count": sum(
            1 for row in chain_rows if row["acceptance_filing_date_fallback"]
        ),
        "acceptance_fallback_count_all_rows": sum(
            1 for row in rows if row["acceptance_filing_date_fallback"]
        ),
        "duplicate_rows_skipped": meta["duplicate_rows_skipped"],
        "unusable_rows_skipped": meta["unusable_rows_skipped"],
        "coverage_note": (
            "one concept/unit series; chains keyed by (period_start, period_end) "
            "containing a 10-K/A or 10-Q/A vintage; acceptance timestamps joined "
            "from the submissions recent window plus archive chunks, unjoined "
            "accessions use the flagged end-of-filed-date fallback"
        ),
    }


__all__ = [
    "AMENDMENT_FORMS",
    "build_amendment_chains",
    "coverage_report",
    "fetch_companyconcept",
    "fetch_submissions_chunks",
    "amendment_accessions_from_submissions_chunks",
    "acceptance_map_from_submissions_chunks",
    "normalize_concept_rows",
    "resolve_as_of",
]
