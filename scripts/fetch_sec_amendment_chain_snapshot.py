"""Fetch one bounded SEC amendment-chain PIT snapshot (owner-run, network).

Public endpoints only: no API key is read or sent; the declared User-Agent
is passed explicitly. Downloads land in the out-of-tree snapshot directory
(gitignored); only the manifest hash travels in evidence. Re-running reuses
the stored raws only when every hash verifies AND the stored manifest
identity (ticker/CIK/taxonomy/concept/unit) matches the request exactly --
any mismatch fails closed instead of emitting false provenance.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from advisorai.collectors.sec_amendment_pit import (  # noqa: E402
    acceptance_map_from_submissions_chunks,
    amendment_accessions_from_submissions_chunks,
    build_amendment_chains,
    coverage_report,
    fetch_companyconcept,
    fetch_submissions_chunks,
    normalize_concept_rows,
)
from advisorai.collectors.sec_facts_pit import verify_stored_identity  # noqa: E402


def _sha256(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def _chunk_path(out: Path, name: str) -> Path:
    return out / f"raw_submissions_{name}.json"


def _serialize_chains(chains: dict) -> list[dict]:
    serialized = []
    for (concept, unit, start, end), entries in sorted(
        chains.items(), key=lambda item: (item[0][3] or "", item[0][2] or "")
    ):
        serialized.append(
            {
                "concept": concept,
                "unit": unit,
                "period_start": start,
                "period_end": end,
                "amended_value_differs": any(
                    entry["is_amendment"] and entry["value_changed_from_predecessor"]
                    for entry in entries
                ),
                "entries": list(entries),
            }
        )
    return serialized


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ticker", required=True, help="Anchor ticker, e.g. MSFT.")
    parser.add_argument("--cik", required=True, help="SEC CIK (zero-padded or plain).")
    parser.add_argument("--taxonomy", default="us-gaap", help="XBRL taxonomy.")
    parser.add_argument("--concept", required=True, help="XBRL concept tag.")
    parser.add_argument("--unit", default="USD", help="Unit series to keep.")
    parser.add_argument("--user-agent", required=True, help="Declared EDGAR User-Agent.")
    parser.add_argument("--out", required=True, help="Snapshot directory (out of tree).")
    args = parser.parse_args()

    out = Path(args.out).expanduser()
    out.mkdir(parents=True, exist_ok=True)
    concept_path = out / "raw_companyconcept.json"
    manifest_path = out / "manifest.json"
    retrieved_at = datetime.now(UTC)
    if concept_path.exists() and manifest_path.exists():
        prior = json.loads(manifest_path.read_text())
        verify_stored_identity(
            prior,
            ticker=args.ticker.upper(),
            cik=args.cik,
            taxonomy=args.taxonomy,
            concept=args.concept,
            unit=args.unit,
        )
        concept_raw = concept_path.read_bytes()
        if prior.get("raw_sha256") != _sha256(concept_raw):
            raise SystemExit("stored companyconcept hash mismatch; refusing to reuse")
        chunks: list[tuple[str, bytes]] = []
        for chunk in prior.get("submissions_chunks", []):
            raw = _chunk_path(out, chunk["name"]).read_bytes()
            if chunk["sha256"] != _sha256(raw):
                raise SystemExit(
                    f"stored submissions chunk {chunk['name']} hash mismatch; refusing to reuse"
                )
            chunks.append((chunk["name"], raw))
        if not chunks:
            raise SystemExit("stored manifest lists no submissions chunks; refusing to reuse")
        retrieved_at = datetime.fromisoformat(prior["retrieved_at"])
        source_url = prior["source_url"]
        submissions_url = prior["acceptance_source_url"]
        print(f"reusing stored snapshot: {concept_path} ({len(concept_raw)} bytes)")
    else:
        concept_raw, source_url = fetch_companyconcept(
            args.cik,
            taxonomy=args.taxonomy,
            concept=args.concept,
            user_agent=args.user_agent,
        )
        chunks, submissions_url = fetch_submissions_chunks(args.cik, user_agent=args.user_agent)
        concept_path.write_bytes(concept_raw)
        for name, raw in chunks:
            _chunk_path(out, name).write_bytes(raw)
        print(f"downloaded {source_url}: {len(concept_raw)} bytes")
        print(f"downloaded {len(chunks)} submissions chunk(s) from {submissions_url}")

    chunk_bytes = [raw for _name, raw in chunks]
    rows, meta = normalize_concept_rows(
        concept_raw,
        ticker=args.ticker.upper(),
        taxonomy=args.taxonomy,
        concept=args.concept,
        unit=args.unit,
        acceptance_map=acceptance_map_from_submissions_chunks(chunk_bytes),
        amendment_accessions=amendment_accessions_from_submissions_chunks(chunk_bytes),
    )
    chains = build_amendment_chains(rows)
    normalized = {"chains": _serialize_chains(chains)}
    manifest = coverage_report(
        ticker=args.ticker.upper(),
        cik=args.cik,
        taxonomy=args.taxonomy,
        concept=args.concept,
        unit=args.unit,
        source_url=source_url,
        submissions_url=submissions_url,
        concept_raw=concept_raw,
        submissions_chunks=chunks,
        normalized_payload=normalized,
        chains=chains,
        meta=meta,
        rows=rows,
        retrieved_at=retrieved_at,
    )
    (out / "normalized_chains.json").write_text(
        json.dumps(normalized, indent=2, sort_keys=True) + "\n"
    )
    manifest_path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")
    print(
        f"snapshot: {out} rows={manifest['row_count']} chains={manifest['chain_count']} "
        f"changed_amended={manifest['chains_with_changed_amended_value']} "
        f"fallbacks={manifest['acceptance_fallback_count']}"
    )
    print(f"raw_sha256: {manifest['raw_sha256']}")
    print(f"normalized_sha256: {manifest['normalized_sha256']}")


if __name__ == "__main__":
    main()
