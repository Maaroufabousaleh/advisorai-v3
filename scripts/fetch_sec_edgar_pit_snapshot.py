"""Fetch one bounded SEC EDGAR PIT snapshot (owner-run, network).

Public endpoint only: no API key is read or sent; the declared User-Agent is
passed explicitly. Raw bytes, normalized facts and the manifest are written
to the out-of-tree snapshot directory (gitignored); only the manifest hash
travels in evidence. Re-running with an identical snapshot reuses the stored
raw file instead of downloading again.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from advisorai.collectors.sec_edgar_pit import (  # noqa: E402
    coverage_report,
    fetch_submissions,
    normalize_submissions,
)

FORMS = ("10-K", "10-Q", "10-K/A", "10-Q/A")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ticker", required=True, help="Anchor ticker, e.g. AAPL.")
    parser.add_argument("--cik", required=True, help="SEC CIK (zero-padded or plain).")
    parser.add_argument("--user-agent", required=True, help="Declared EDGAR User-Agent.")
    parser.add_argument("--limit", type=int, default=12, help="Most-recent filings to keep.")
    parser.add_argument("--out", required=True, help="Snapshot directory (out of tree).")
    args = parser.parse_args()

    out = Path(args.out).expanduser()
    out.mkdir(parents=True, exist_ok=True)
    raw_path = out / "raw_submissions.json"
    manifest_path = out / "manifest.json"
    retrieved_at = datetime.now(UTC)
    if raw_path.exists() and manifest_path.exists():
        raw = raw_path.read_bytes()
        prior = json.loads(manifest_path.read_text())
        if prior["raw_sha256"] != hashlib.sha256(raw).hexdigest():
            raise SystemExit("stored raw snapshot hash mismatch; refusing to overwrite")
        stored_cik = str(prior.get("cik") or "").strip().lstrip("0") or None
        requested_cik = args.cik.strip().lstrip("0") or None
        if str(prior.get("ticker") or "").strip().upper() != args.ticker.strip().upper() or stored_cik != requested_cik:
            raise SystemExit(
                f"stored snapshot is for ticker={prior.get('ticker')!r} cik={prior.get('cik')!r}, "
                f"not requested ticker={args.ticker!r} cik={args.cik!r}; refusing to reuse"
            )
        retrieved_at = datetime.fromisoformat(prior["retrieved_at"])
        source_url = prior["source_url"]
        print(f"reusing stored snapshot: {raw_path} ({len(raw)} bytes)")
    else:
        raw, source_url = fetch_submissions(args.cik, user_agent=args.user_agent)
        payload = json.loads(raw)
        if args.ticker.upper() not in [str(t).upper() for t in payload.get("tickers", [])]:
            raise SystemExit(f"CIK {args.cik} is not filed under ticker {args.ticker}; refusing")
        raw_path.write_bytes(raw)
        print(f"downloaded {source_url}: {len(raw)} bytes")

    normalized, meta = normalize_submissions(
        raw, ticker=args.ticker.upper(), forms=FORMS, limit=args.limit
    )
    manifest = coverage_report(
        ticker=args.ticker.upper(),
        cik=args.cik,
        source_url=source_url,
        raw=raw_path.read_bytes(),
        normalized_payload=normalized,
        meta=meta,
        retrieved_at=retrieved_at,
    )
    (out / "normalized_facts.json").write_text(
        json.dumps(normalized, indent=2, sort_keys=True) + "\n"
    )
    manifest_path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")
    print(
        f"snapshot: {out} filings={manifest['filing_count']} forms={manifest['forms']} "
        f"{manifest['earliest_accepted_at']}..{manifest['latest_accepted_at']}"
    )
    print(f"raw_sha256: {manifest['raw_sha256']}")
    print(f"normalized_sha256: {manifest['normalized_sha256']}")


if __name__ == "__main__":
    main()
