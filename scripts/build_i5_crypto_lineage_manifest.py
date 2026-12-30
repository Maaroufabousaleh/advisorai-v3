"""Build the I5-LINEAGE BTCUSDT/ETHUSDT crypto provenance manifest (offline).

Joins the committed snapshot/qualification evidence for the two qualified
Binance public spot archive snapshots into one hash-pinned lineage
manifest. No network and no snapshot bars bytes are needed: links only
recorded in docs or verified at fetch time stay labeled ``declared`` or
``not_retained`` rather than being upgraded to re-verified here.

Catalogue projections are validated through the existing
``advisorai.lake.catalogue.CatalogueEntry`` schema. They are projections,
not registrations: catalogue rows are rebuilt by scanning real files, and
the out-of-tree snapshot files are absent.

Usage:
    python scripts/build_i5_crypto_lineage_manifest.py [--out PATH]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from advisorai.lake.catalogue import (  # noqa: E402
    SCHEMA as CATALOGUE_SCHEMA,
)
from advisorai.lake.catalogue import CatalogueEntry  # noqa: E402
from advisorai.research.btc_spot import (  # noqa: E402
    ARCHIVE_BASE,
    CUTOFF_RULES,
    INTERVAL,
    INTERVAL_MS,
    SOURCE_ARCHIVE,
    TIMESTAMP_UNITS,
)

BASE_COMMIT = "e2b1782835b6749d7ebc2a777b13399357bd2296"
MANIFEST_DATE = "2026-12-29"
ARCHIVE_START = (2017, 8)
ARCHIVE_END = (2026, 9)
QUALIFIED_AS_OF_MS = 1790812800000  # 2026-10-01T00:00:00Z

HANDOFF = "docs/plans/btc-input-qualification-evidence.md"
CANDIDATE = "docs/plans/btcusdt-paper-v1-candidate.md"
ETH_EVIDENCE = "docs/evidence/i1-ethusdt-2026-12-29.json"
HARNESS = "scripts/run_i1_nautilus_backtest.py"
I1_TEST = "tests/native_delivery/test_i1_nautilus.py"


def _read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def _months() -> list[tuple[int, int]]:
    out: list[tuple[int, int]] = []
    year, month = ARCHIVE_START
    while (year, month) <= ARCHIVE_END:
        out.append((year, month))
        month += 1
        if month == 13:
            year, month = year + 1, 1
    return out


def _archive_pairs(symbol: str) -> list[dict[str, str]]:
    pairs: list[dict[str, str]] = []
    for year, month in _months():
        stem = f"{ARCHIVE_BASE}/{symbol}/{INTERVAL}/{symbol}-{INTERVAL}-{year}-{month:02d}"
        pairs.append({"zip_url": f"{stem}.zip", "checksum_url": f"{stem}.zip.CHECKSUM"})
    return pairs


def _url_set_sha256(pairs: list[dict[str, str]]) -> str:
    payload = json.dumps(pairs, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(payload).hexdigest()


def _single(pattern: str, text: str, label: str) -> str:
    match = re.search(pattern, text)
    if match is None:
        raise ValueError(f"could not extract {label}")
    return match.group(1)


def _btc_evidence() -> dict[str, Any]:
    handoff = _read(HANDOFF)
    candidate = _read(CANDIDATE)
    bars_sha = _single(r"bars_sha256=([0-9a-f]{64})", handoff, "BTC bars_sha256")
    if bars_sha not in candidate:
        raise ValueError("BTC bars_sha256 mismatch between handoff and candidate doc")
    harness_pin = _single(
        r'QUALIFIED_BARS_SHA256 = "([0-9a-f]{64})"', _read(HARNESS), "BTC harness pin"
    )
    test_pin = _single(r'QUALIFIED_SHA256 = "([0-9a-f]{64})"', _read(I1_TEST), "BTC test pin")
    if len({bars_sha, harness_pin, test_pin}) != 1:
        raise ValueError("BTC bars_sha256 disagrees with harness/test pins")
    span = re.search(
        r"(\d+) gapless UTC-day bars,? (\d{4}-\d{2}-\d{2})\.\.(\d{4}-\d{2}-\d{2})", handoff
    )
    if span is None:
        raise ValueError("could not extract BTC snapshot counts/span from handoff")
    rows, start, end = int(span.group(1)), span.group(2), span.group(3)
    if f"{rows} gapless UTC-day bars {start}..{end}" not in candidate:
        raise ValueError("BTC snapshot counts/span disagree with candidate doc")
    return {
        "symbol": "BTCUSDT",
        "bars_sha256": bars_sha,
        "rows": rows,
        "start_date": start,
        "end_date": end,
        "fetched_at": None,
        "fetched_at_status": "not_recorded_in_evidence",
        "acceptance_date": "2026-11-17",
        "qualified_as_of_basis": (
            "default of scripts/run_btc_input_qualification.py (manifest "
            "max_close_time_ms + 1); the 2026-11-17 handoff records QUALIFIED "
            "without an explicit --as-of-ms value"
        ),
        "qualified_as_of_status": "inferred_from_qualifier_default",
        "evidence_refs": [
            HANDOFF,
            CANDIDATE,
            "docs/plans/native-first-integration-roadmap.md",
            HARNESS,
            I1_TEST,
        ],
        "qualification_evidence": (
            "Owner accepted the handoff 2026-11-17 (no second-machine re-fetch); "
            "`scripts/run_btc_input_qualification.py` → QUALIFIED; hash pinned in "
            "handoff, candidate, roadmap, harness and test."
        ),
        "raw_checksum_status": (
            "not_retained: each monthly .zip sha256 was verified against its "
            ".zip.CHECKSUM in fetch_month() at fetch time; no per-file checksum "
            "values or archive bytes are stored in repo/evidence"
        ),
    }


def _eth_evidence() -> dict[str, Any]:
    payload = json.loads(_read(ETH_EVIDENCE))
    manifest = payload["snapshot_manifest"]
    qualification = manifest["qualification"]
    bars_sha = str(manifest["bars_sha256"])
    harness_pin = _single(
        r'QUALIFIED_ETH_BARS_SHA256 = "([0-9a-f]{64})"', _read(HARNESS), "ETH harness pin"
    )
    if bars_sha != harness_pin:
        raise ValueError("ETH bars_sha256 disagrees with harness pin")
    if int(qualification["qualified_as_of_ms"]) != QUALIFIED_AS_OF_MS:
        raise ValueError("ETH qualified_as_of_ms changed unexpectedly")
    if qualification["verdict"] != "QUALIFIED":
        raise ValueError("ETH snapshot is not QUALIFIED in committed evidence")
    return {
        "symbol": "ETHUSDT",
        "bars_sha256": bars_sha,
        "rows": int(manifest["rows"]),
        "start_date": str(manifest["start_date"]),
        "end_date": str(manifest["end_date"]),
        "fetched_at": str(manifest["fetched_at"]),
        "fetched_at_status": "evidence_backed",
        "acceptance_date": MANIFEST_DATE,
        "qualified_as_of_basis": (
            "explicit qualify_snapshot(..., as_of_ms=1790812800000, "
            "symbol='ETHUSDT') recorded in i1-ethusdt evidence"
        ),
        "qualified_as_of_status": "evidence_backed",
        "evidence_refs": [
            ETH_EVIDENCE,
            "docs/evidence/i1-ethusdt-2026-12-29.md",
            "docs/plans/native-first-integration-roadmap.md",
            HARNESS,
        ],
        "qualification_evidence": (
            "i1-ethusdt-2026-12-29.json snapshot_manifest.qualification: "
            "verdict QUALIFIED at 1790812800000; BTCUSDT-default qualifier "
            "rejects the ETH slice fail-closed"
        ),
        "raw_checksum_status": (
            "individual checksums not retained; snapshot manifest records "
            "per_file_checksum_verified=true (fetch_month checked each .zip "
            "against its .zip.CHECKSUM) and fetched_at"
        ),
    }


def _max_close_ms(end_date: str) -> int:
    end_open_ms = int(
        datetime.fromisoformat(end_date).replace(tzinfo=UTC).timestamp() * 1000
    )
    return end_open_ms + INTERVAL_MS - 1


def _catalogue_projection(symbol: str, bars_sha: str, start: str, end: str, refs: list[str]):
    entry = CatalogueEntry(
        dataset_id=f"i5-lineage-{symbol.lower()}-qualified-bars-v1",
        dataset_name=f"{SOURCE_ARCHIVE}-{symbol}-{INTERVAL}",
        sha256=bars_sha,
        version="v1",
        provider=SOURCE_ARCHIVE,
        source=SOURCE_ARCHIVE,
        tier="warm",
        tickers=(symbol,),
        date_start=start,
        date_end=end,
        artifact_type="crypto-bars-snapshot",
        provenance="; ".join(refs[:2]),
        source_path=None,
        irreplaceable=True,
    )
    return {
        "catalogue_schema": CATALOGUE_SCHEMA,
        "registration_status": "NOT_REGISTERED",
        "registration_note": (
            "Catalogue rows are rebuilt by scanning real files; the out-of-tree "
            "snapshot bars/manifest are absent here, so the hash-pinned row is "
            "projected from committed evidence and validated by CatalogueEntry, "
            "not registered in a catalogue database"
        ),
        "join_key": {"sha256": bars_sha, "version": "v1"},
        "entry": entry.to_dict(),
    }


def _symbol_record(facts: dict[str, Any]) -> dict[str, Any]:
    symbol = facts["symbol"]
    bars_sha = facts["bars_sha256"]
    start, end = facts["start_date"], facts["end_date"]
    rows = facts["rows"]
    pairs = _archive_pairs(symbol)
    max_close = _max_close_ms(end)
    if max_close + 1 != QUALIFIED_AS_OF_MS:
        raise ValueError(f"{symbol} max_close does not precede qualified_as_of by 1 ms")
    is_eth = facts["fetched_at_status"] == "evidence_backed"
    per_file_checksums_status = (
        "snapshot manifest records per_file_checksum_verified=true "
        "(individual checksums not retained)"
        if is_eth
        else "not_retained_verified_at_fetch_only"
    )
    report = {
        "source": SOURCE_ARCHIVE,
        "symbol": symbol,
        "interval": INTERVAL,
        "timestamp_units": TIMESTAMP_UNITS,
        "cutoff_rules": CUTOFF_RULES,
        "snapshot_hash": bars_sha,
        "rows": rows,
        "start_date": start,
        "end_date": end,
        "max_close_time_ms": max_close,
        "qualified_as_of_ms": QUALIFIED_AS_OF_MS,
        "verdict": "QUALIFIED",
    }
    links = [
        {
            "id": "archive_urls_to_bars",
            "from": f"binance-public-spot-archive:{symbol} ({len(pairs)} monthly zip files)",
            "to": f"{symbol} bars.json",
            "status": "declared_verified_at_fetch_not_reverified_here",
            "detail": (
                "fetch_month() downloads each monthly zip, checks its sha256 "
                "against the sibling .zip.CHECKSUM, then build_snapshot() writes "
                "gapless normalized bars; raw bytes and per-file checksum values "
                "are not retained in repo/evidence and bars.json is not on disk here"
            ),
        },
        {
            "id": "bars_to_manifest_hash",
            "from": f"{symbol} bars.json",
            "to": "snapshot manifest.json bars_sha256",
            "status": "evidence_backed",
            "detail": (
                "bars_sha256 is pinned in committed evidence/source and equals "
                "the qualifier report snapshot_hash; the bytes themselves are "
                "out of tree and were not re-hashed in this worktree"
            ),
        },
        {
            "id": "manifest_to_qualification",
            "from": "snapshot manifest.json",
            "to": "QualificationReport verdict QUALIFIED",
            "status": "evidence_backed",
            "detail": facts["qualification_evidence"],
        },
        {
            "id": "qualification_to_consumer",
            "from": "QualificationReport",
            "to": "I1 consumer hash pin and evidence",
            "status": "evidence_backed",
            "detail": (
                "scripts/run_i1_nautilus_backtest.py pins the hash per symbol and "
                "sets snapshot_is_qualified_pin from it; test and roadmap record "
                "the same pin"
            ),
        },
    ]
    field_provenance = {
        "publisher": (
            "evidence_backed (source id and archive base in "
            "src/advisorai/research/btc_spot.py)"
        ),
        "endpoint_templates": "code_backed (btc_spot._kline_urls / build_snapshot)",
        "archive_url_expansion": "declared_from_template (110 months expanded deterministically)",
        "per_file_archive_checksums": per_file_checksums_status,
        "bars_sha256": "evidence_backed",
        "rows_dates": "evidence_backed",
        "max_close_time_ms": (
            "evidence_backed (i1-ethusdt JSON)" if is_eth else "derived_from_end_date_utc"
        ),
        "snapshot_fetched_at": facts["fetched_at_status"],
        "qualified_as_of_ms": facts["qualified_as_of_status"],
        "qualification_verdict": "evidence_backed",
        "raw_archive_bytes_and_hash": "not_retained",
        "snapshot_manifest_file_bytes": "not_retained",
        "snapshot_bars_bytes_on_disk_here": "absent",
    }
    return {
        "symbol": symbol,
        "status": "EVIDENCE_BACKED_PIN_BYTES_OUT_OF_TREE",
        "publisher": "Binance",
        "source": {
            "source_id": SOURCE_ARCHIVE,
            "publisher_host": "data.binance.vision",
            "archive_base": ARCHIVE_BASE,
            "zip_url_template": (
                f"{ARCHIVE_BASE}/{symbol}/{INTERVAL}/"
                f"{symbol}-{INTERVAL}-{{year}}-{{month:02d}}.zip"
            ),
            "checksum_url_template": (
                f"{ARCHIVE_BASE}/{symbol}/{INTERVAL}/"
                f"{symbol}-{INTERVAL}-{{year}}-{{month:02d}}.zip.CHECKSUM"
            ),
            "archive_range": {
                "start_month": f"{ARCHIVE_START[0]:04d}-{ARCHIVE_START[1]:02d}",
                "end_month": f"{ARCHIVE_END[0]:04d}-{ARCHIVE_END[1]:02d}",
                "month_count": len(pairs),
                "expanded_url_pairs_sha256": _url_set_sha256(pairs),
                "first_pair": pairs[0],
                "last_pair": pairs[-1],
            },
            "feed_identity_note": (
                "monthly archive only; the public klines API is the separate "
                "forward-segment feed and was not used for this frozen snapshot"
            ),
        },
        "entitlement": {
            "access": "public_unauthenticated",
            "credential_required": False,
            "credentials_read": False,
            "evidence": (
                "fetch_month() uses stdlib urllib with no auth header; "
                "scripts/fetch_btcusdt_snapshot.py resolves no credentials"
            ),
            "rights": (
                "NOT_ASSESSED: public keyless archive access; no redistribution "
                "claim; bars bytes stay out of git and only hashes/aggregates commit"
            ),
        },
        "instrument": {
            "symbol": symbol,
            "base_asset": symbol.removesuffix("USDT"),
            "quote_asset": "USDT",
            "asset_class": "crypto_spot",
            "venue": "Binance Spot",
            "exchange_calendar": "24/7 UTC calendar days; no holidays",
            "interval": INTERVAL,
        },
        "adjustments_and_revisions": (
            "spot has no splits/dividends; adj_close equals venue close; monthly "
            "archive klines are checked per file and bars are gapless/unique; "
            "no revision or vintage chain exists in snapshot v1"
        ),
        "timestamps": {
            "bar_event_time_semantics": (
                "UTC day open_time at 00:00:00.000; bar is complete at "
                "close_time = open_time + 24h - 1 ms"
            ),
            "coverage_start": start,
            "coverage_end": end,
            "max_close_time_ms": max_close,
            "max_close_time_utc": "2026-09-30T23:59:59.999Z",
            "qualified_as_of_ms": QUALIFIED_AS_OF_MS,
            "qualified_as_of_utc": "2026-10-01T00:00:00Z",
            "snapshot_fetched_at": facts["fetched_at"],
            "snapshot_fetched_at_status": facts["fetched_at_status"],
            "owner_or_evidence_acceptance_date": facts["acceptance_date"],
            "per_bar_first_available_at": (
                "not stored per bar; derived as close_time < decision cutoff "
                "(see cutoff_rules)"
            ),
        },
        "hashes": {
            "normalized_bars_sha256": bars_sha,
            "snapshot_manifest_file_sha256": None,
            "snapshot_manifest_file_sha256_status": "not_retained_bytes_out_of_tree",
            "raw_archive_sha256": None,
            "raw_archive_sha256_status": facts["raw_checksum_status"],
            "per_file_checksums_status": per_file_checksums_status,
        },
        "qualification": {
            "verdict": "QUALIFIED",
            "qualifier": "advisorai.research.btc_spot.qualify_snapshot",
            "qualified_as_of_ms": QUALIFIED_AS_OF_MS,
            "qualified_as_of_status": facts["qualified_as_of_status"],
            "qualified_as_of_basis": facts["qualified_as_of_basis"],
            "report": report,
            "evidence": facts["qualification_evidence"],
        },
        "lineage_links": links,
        "field_provenance": field_provenance,
        "catalogue_projection": _catalogue_projection(
            symbol, bars_sha, start, end, facts["evidence_refs"]
        ),
        "evidence_refs": facts["evidence_refs"],
    }


def build_manifest() -> dict[str, Any]:
    btc = _symbol_record(_btc_evidence())
    eth = _symbol_record(_eth_evidence())
    return {
        "schema": "advisorai.i5-crypto-lineage.v1",
        "item": "I5-LINEAGE",
        "date": MANIFEST_DATE,
        "base_commit": BASE_COMMIT,
        "branch": "omp/i5-lineage",
        "scope": (
            "Hash-pinned BTCUSDT/ETHUSDT crypto source lineage manifest joining "
            "existing qualified snapshot/qualification evidence through the "
            "catalogue entry schema; offline (no network, no snapshot bytes read)"
        ),
        "offline": True,
        "network_used": False,
        "snapshot_bytes_on_disk_in_worktree": False,
        "local_availability_note": (
            "Out-of-tree snapshot bytes are absent here; only the private SPY/TLT "
            "ETF snapshot exists under ~/private-advisorai-data. Links are "
            "recorded from committed evidence and labeled evidence_backed vs "
            "declared/not_retained."
        ),
        "catalogue_schema": CATALOGUE_SCHEMA,
        "symbols": {"BTCUSDT": btc, "ETHUSDT": eth},
        "cross_symbol": {
            "same_publisher_feed": True,
            "same_schema_and_coverage_span": True,
            "independent_secondary_source": False,
            "note": (
                "BTCUSDT and ETHUSDT share one publisher/archive family; they are "
                "separate instruments, not independent feeds"
            ),
        },
        "gaps_vs_i5_demo": [
            {
                "id": "G1",
                "severity": "provenance",
                "gap": (
                    "Raw archive bytes and the 110 per-file .zip.CHECKSUM values per "
                    "symbol are not retained; only normalized bars_sha256 is pinned. "
                    "Re-verifying the archive->bars link requires a network re-fetch "
                    "that must reproduce bars_sha256."
                ),
                "remedy": (
                    "Optional future evidence run: re-fetch and record per-file zip "
                    "sha256 + checksum files (outside git if terms require), pinning "
                    "an archive-set digest."
                ),
            },
            {
                "id": "G2",
                "severity": "local_verification",
                "gap": (
                    "BTCUSDT/ETHUSDT bars.json and manifest.json are out-of-tree and "
                    "absent in this worktree, so their bytes were not re-hashed here; "
                    "hash values come from committed evidence docs/JSON."
                ),
                "remedy": (
                    "On a host holding the out-of-tree snapshot: run "
                    "`sha256sum bars.json` and `run_btc_input_qualification.py` "
                    "against it; both must match the pinned hashes."
                ),
            },
            {
                "id": "G3",
                "severity": "qualification",
                "gap": (
                    "No per-bar first_available/ingestion timestamp: bars carry UTC "
                    "day and cutoff_rules only; BTC snapshot fetched_at is not "
                    "recorded, ETH fetched_at is 2026-12-29T15:34:07Z."
                ),
                "remedy": (
                    "Successor snapshot schema stamping per-bar completion and "
                    "ingestion timestamps (I5 Tests require event/effective/"
                    "acceptance/first-available/ingestion)."
                ),
            },
            {
                "id": "G4",
                "severity": "qualification",
                "gap": (
                    "Single publisher/archive family; no independent secondary-feed "
                    "comparison for crypto bars."
                ),
                "remedy": (
                    "I5-SECONDARY: compare identical fields/cutoffs vs a second "
                    "qualified feed."
                ),
            },
            {
                "id": "G5",
                "severity": "rights",
                "gap": (
                    "Entitlement is public keyless access only; retention/"
                    "redistribution terms were not reviewed."
                ),
                "remedy": (
                    "Review archive terms before any redistribution; keep "
                    "hashes/aggregates only as now."
                ),
            },
            {
                "id": "G6",
                "severity": "catalogue",
                "gap": (
                    "Catalogue entries are schema-validated projections, not rows in "
                    "a catalogue DB, because the snapshot files are absent."
                ),
                "remedy": (
                    "Register via `scripts/storage_catalogue.py register` when "
                    "bars/manifest are on disk."
                ),
            },
        ],
        "not_claimed": [
            "I5 PASS or closing the whole I5 demo",
            "raw archive/checksum re-verification in this run",
            "per-bar PIT first_available/ingestion timestamps",
            "independent secondary-source comparison",
            "redistribution rights",
            "any network, credential, order, or venue action",
        ],
    }


def render(manifest: dict[str, Any]) -> str:
    return json.dumps(manifest, indent=1, sort_keys=True) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=None, help="Write JSON here.")
    args = parser.parse_args()
    text = render(build_manifest())
    if args.out is None:
        sys.stdout.write(text)
    else:
        args.out.write_text(text, encoding="utf-8")
        print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
