"""As-of (point-in-time) resolution of SEC company-facts snapshots.

Input is the real SEC companyconcept snapshot produced by PR #245
(`AAPL` `us-gaap/Assets`, USD): `normalized_facts.json` + `manifest.json`
from an artifacts directory.  Loading FAILS CLOSED unless every manifest
hash verifies:

- `normalized_sha256` == SHA-256 of the canonical compact JSON of the
  parsed normalized payload (the producer's definition in
  `collectors/sec_facts_pit.py`),
- `raw_sha256` / `submissions_raw_sha256` == SHA-256 of the sibling raw
  files, when present,
- `fact_count` == number of fact rows, and an optional caller-pinned
  `expected_normalized_sha256` matches (offline pin used by tests).

Vintage resolution (`asof_frozen_bars`): for each `period_end`, the fact
visible at cutoff ``T`` is the one with the latest `first_available_at`
<= ``T``.  Later-accepted restatements/re-filings of the same period are
therefore invisible at earlier cutoffs.  The resolved series is returned
as `FrozenBar`s (close_time = effective_at, available_at =
first_available_at) for the native Hamilton bar graph.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from advisorai.features.hamilton_graph import FrozenBar


class SnapshotIntegrityError(ValueError):
    """Raised when a snapshot/manifest hash fails verification."""


@dataclass(frozen=True, slots=True)
class SecFact:
    period_end: str
    effective_at: datetime
    first_available_at: datetime
    val: float
    accession_number: str
    form: str
    vintage: str


def _sha256(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def canonical_normalized_sha256(payload: dict) -> str:
    """Producer definition: SHA-256 of compact, key-sorted JSON."""
    return _sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    )


def verify_snapshot(
    snapshot_dir: Path,
    *,
    expected_normalized_sha256: str | None = None,
    require_raw_files: bool = True,
) -> tuple[dict, dict]:
    """Load and hash-verify `normalized_facts.json` against its manifest.

    Returns ``(normalized_payload, manifest)``; raises
    :class:`SnapshotIntegrityError` on any mismatch (fail closed).
    """
    facts_path = snapshot_dir / "normalized_facts.json"
    manifest_path = snapshot_dir / "manifest.json"
    if not facts_path.exists() or not manifest_path.exists():
        raise SnapshotIntegrityError(
            f"snapshot incomplete: {facts_path} / {manifest_path} missing"
        )
    try:
        payload = json.loads(facts_path.read_text())
        manifest = json.loads(manifest_path.read_text())
    except (OSError, json.JSONDecodeError) as exc:
        raise SnapshotIntegrityError(f"unreadable snapshot: {exc}") from exc

    facts = payload.get("facts")
    if not isinstance(facts, list) or not facts:
        raise SnapshotIntegrityError("normalized payload has no facts list")

    actual_normalized = canonical_normalized_sha256(payload)
    if actual_normalized != manifest.get("normalized_sha256"):
        raise SnapshotIntegrityError(
            "normalized_sha256 mismatch: manifest="
            f"{manifest.get('normalized_sha256')} actual={actual_normalized}"
        )
    if (
        expected_normalized_sha256 is not None
        and actual_normalized != expected_normalized_sha256
    ):
        raise SnapshotIntegrityError(
            "normalized_sha256 does not match caller pin: "
            f"pin={expected_normalized_sha256} actual={actual_normalized}"
        )
    if manifest.get("fact_count") != len(facts):
        raise SnapshotIntegrityError(
            f"fact_count mismatch: manifest={manifest.get('fact_count')} "
            f"rows={len(facts)}"
        )

    for hash_key, filename in (
        ("raw_sha256", "raw_companyconcept.json"),
        ("submissions_raw_sha256", "raw_submissions.json"),
    ):
        raw_path = snapshot_dir / filename
        if not raw_path.exists():
            if require_raw_files:
                raise SnapshotIntegrityError(f"raw snapshot file missing: {raw_path}")
            continue
        actual = _sha256(raw_path.read_bytes())
        if actual != manifest.get(hash_key):
            raise SnapshotIntegrityError(
                f"{hash_key} mismatch for {filename}: "
                f"manifest={manifest.get(hash_key)} actual={actual}"
            )
    return payload, manifest


def parse_facts(payload: dict) -> tuple[SecFact, ...]:
    facts: list[SecFact] = []
    for row in payload["facts"]:
        effective_at = datetime.fromisoformat(row["effective_at"])
        first_available_at = datetime.fromisoformat(row["first_available_at"])
        for name, value in (
            ("effective_at", effective_at),
            ("first_available_at", first_available_at),
        ):
            if value.tzinfo is None or value.utcoffset() is None:
                raise SnapshotIntegrityError(f"fact {name} must include a timezone")
        facts.append(
            SecFact(
                period_end=str(row["period_end"]),
                effective_at=effective_at,
                first_available_at=first_available_at,
                val=float(row["val"]),
                accession_number=str(row["accession_number"]),
                form=str(row["form"]),
                vintage=str(row.get("vintage") or row["accession_number"]),
            )
        )
    return tuple(facts)


def resolve_asof_facts(facts: tuple[SecFact, ...], as_of: datetime) -> tuple[SecFact, ...]:
    """Latest vintage per period visible at ``as_of``, ordered by period end."""
    if as_of.tzinfo is None or as_of.utcoffset() is None:
        raise ValueError("as_of cutoff must include a timezone")
    best: dict[str, SecFact] = {}
    for fact in facts:
        if fact.first_available_at > as_of:
            continue  # not yet accepted/available at the cutoff: invisible
        current = best.get(fact.period_end)
        key = (fact.first_available_at, fact.accession_number)
        if current is None or key > (current.first_available_at, current.accession_number):
            best[fact.period_end] = fact
    return tuple(best[period] for period in sorted(best))


def asof_frozen_bars(facts: tuple[SecFact, ...], as_of: datetime) -> tuple[FrozenBar, ...]:
    """Vintage-resolved series at ``as_of`` as Hamilton-ready frozen bars."""
    return tuple(
        FrozenBar(
            close_time=fact.effective_at,
            close=fact.val,
            available_at=fact.first_available_at,
        )
        for fact in resolve_asof_facts(facts, as_of)
    )
