"""Fetch one bounded SEC company-facts PIT snapshot (owner-run, network).

Public endpoint only: no API key is read or sent; the declared User-Agent is
passed explicitly. Two bounded downloads (companyconcept + submissions for
acceptance timestamps) land in the out-of-tree snapshot directory
(gitignored); only the manifest hash travels in evidence. Re-running reuses
the stored raws only when both hashes verify AND the stored manifest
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

from advisorai.collectors.sec_facts_pit import (  # noqa: E402
    acceptance_map_from_submissions,
    coverage_report,
    fetch_companyconcept,
    fetch_submissions,
    normalize_companyconcept,
    verify_stored_identity,
)


def _sha256(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ticker", required=True, help="Anchor ticker, e.g. AAPL.")
    parser.add_argument("--cik", required=True, help="SEC CIK (zero-padded or plain).")
    parser.add_argument("--taxonomy", default="us-gaap", help="XBRL taxonomy.")
    parser.add_argument("--concept", default="Assets", help="XBRL concept tag.")
    parser.add_argument("--unit", default="USD", help="Unit series to keep.")
    parser.add_argument("--user-agent", required=True, help="Declared EDGAR User-Agent.")
    parser.add_argument("--limit", type=int, default=16, help="Most-recent rows to keep.")
    parser.add_argument("--out", required=True, help="Snapshot directory (out of tree).")
    args = parser.parse_args()

    out = Path(args.out).expanduser()
    out.mkdir(parents=True, exist_ok=True)
    concept_path = out / "raw_companyconcept.json"
    submissions_path = out / "raw_submissions.json"
    manifest_path = out / "manifest.json"
    identity = {
        "ticker": args.ticker.strip().upper(),
        "cik": args.cik,
        "taxonomy": args.taxonomy,
        "concept": args.concept,
        "unit": args.unit,
    }
    retrieved_at = datetime.now(UTC)
    if concept_path.exists() and submissions_path.exists() and manifest_path.exists():
        concept_raw = concept_path.read_bytes()
        submissions_raw = submissions_path.read_bytes()
        prior = json.loads(manifest_path.read_text())
        if prior.get("raw_sha256") != _sha256(concept_raw):
            raise SystemExit("stored companyconcept hash mismatch; refusing to overwrite")
        if prior.get("submissions_raw_sha256") != _sha256(submissions_raw):
            raise SystemExit("stored submissions hash mismatch; refusing to overwrite")
        try:
            verify_stored_identity(prior, **identity)
        except ValueError as exc:
            raise SystemExit(f"stored snapshot refused: {exc}") from exc
        retrieved_at = datetime.fromisoformat(prior["retrieved_at"])
        source_url = prior["source_url"]
        submissions_url = prior["acceptance_source_url"]
        print(f"reusing stored snapshot: {concept_path} ({len(concept_raw)} bytes)")
    else:
        concept_raw, source_url = fetch_companyconcept(
            args.cik, taxonomy=args.taxonomy, concept=args.concept,
            user_agent=args.user_agent,
        )
        concept_payload = json.loads(concept_raw)
        if int(concept_payload.get("cik") or -1) != int(args.cik.strip().lstrip("0") or -1):
            raise SystemExit(f"concept payload CIK does not match requested CIK {args.cik}; refusing")
        submissions_raw, submissions_url = fetch_submissions(
            args.cik, user_agent=args.user_agent
        )
        submissions_payload = json.loads(submissions_raw)
        if args.ticker.upper() not in [str(t).upper() for t in submissions_payload.get("tickers", [])]:
            raise SystemExit(f"CIK {args.cik} is not filed under ticker {args.ticker}; refusing")
        concept_path.write_bytes(concept_raw)
        submissions_path.write_bytes(submissions_raw)
        print(f"downloaded {source_url}: {len(concept_raw)} bytes")
        print(f"downloaded {submissions_url}: {len(submissions_raw)} bytes")

    normalized, meta = normalize_companyconcept(
        concept_raw,
        ticker=identity["ticker"],
        taxonomy=args.taxonomy,
        concept=args.concept,
        unit=args.unit,
        acceptance_map=acceptance_map_from_submissions(submissions_raw),
        limit=args.limit,
    )
    manifest = coverage_report(
        ticker=identity["ticker"],
        cik=args.cik,
        taxonomy=args.taxonomy,
        concept=args.concept,
        unit=args.unit,
        source_url=source_url,
        submissions_url=submissions_url,
        concept_raw=concept_raw,
        submissions_raw=submissions_raw,
        normalized_payload=normalized,
        meta=meta,
        retrieved_at=retrieved_at,
    )
    (out / "normalized_facts.json").write_text(
        json.dumps(normalized, indent=2, sort_keys=True) + "\n"
    )
    manifest_path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")
    print(
        f"snapshot: {out} facts={manifest['fact_count']} forms={manifest['forms']} "
        f"{manifest['earliest_published_at']}..{manifest['latest_published_at']}"
    )
    print(f"raw_sha256: {manifest['raw_sha256']}")
    print(f"normalized_sha256: {manifest['normalized_sha256']}")


if __name__ == "__main__":
    main()
