"""EdgarTools vs AdvisorAI SEC pipeline diff on the pinned AAPL snapshot (I5).

Bounded evaluation only (inventory item I5-EDGARTOOLS): exactly three SEC GETs
-- submissions, companyconcept ``us-gaap/Assets``, and companyfacts (the
EdgarTools facts source) -- under a declared User-Agent, no key read or sent.
Stored raws in ``--out`` are reused on re-runs (same pattern as the fetch
scripts), so a re-run after a complete first pass performs zero GETs.
Everything downstream is offline parsing of those bytes/dicts: our
``sec_edgar_pit``/``sec_facts_pit`` normalizers vs EdgarTools 6.8.0
``EntityFactsParser.parse_company_facts`` and
``parse_entity_submissions``. Writes the diff JSON to ``--out/result.json``;
raws stay out of tree (gitignored snapshot dir), as with the fetch scripts.

Run with the isolated sidecar venv python (``edgartools`` is never added to
the main lock), e.g.::

    /tmp/omp-edgartools-venv/bin/python scripts/evaluate_edgartools_aapl.py \
        --user-agent "AdvisorAI research research@example.invalid" \
        --out /tmp/omp-i5-edgartools-snapshot
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import UTC, datetime, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from advisorai.collectors.sec_edgar_pit import (  # noqa: E402
    coverage_report as filings_coverage,
)
from advisorai.collectors.sec_edgar_pit import (
    fetch_submissions as fetch_sub_v1,
)
from advisorai.collectors.sec_edgar_pit import (
    normalize_submissions,
)
from advisorai.collectors.sec_facts_pit import (  # noqa: E402
    acceptance_map_from_submissions,
    fetch_companyconcept,
    normalize_companyconcept,
)
from advisorai.collectors.sec_facts_pit import (
    coverage_report as facts_coverage,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
PINNED_FACTS = REPO_ROOT / "docs/evidence/i5-sec-facts-aapl-assets-manifest.json"
PINNED_FILINGS = REPO_ROOT / "docs/evidence/i5-sec-edgar-aapl-manifest.json"
SUB_URL = "https://data.sec.gov/submissions/CIK0000320193.json"
CC_URL = "https://data.sec.gov/api/xbrl/companyconcept/CIK0000320193/us-gaap/Assets.json"
CF_URL = "https://data.sec.gov/api/xbrl/companyfacts/CIK0000320193.json"
FORMS = ("10-K", "10-Q", "10-K/A", "10-Q/A")


def _sha(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--user-agent", required=True, help="Declared EDGAR User-Agent.")
    parser.add_argument("--out", required=True, help="Out-of-tree snapshot/result directory.")
    args = parser.parse_args()
    if not args.user_agent.strip():
        raise SystemExit("EDGAR requires a declared User-Agent (name/contact)")

    import importlib.metadata as md

    import edgar
    from edgar.entity.data import parse_entity_submissions
    from edgar.entity.entity_facts import download_company_facts_from_sec
    from edgar.entity.parser import EntityFactsParser

    out = Path(args.out).expanduser()
    out.mkdir(parents=True, exist_ok=True)
    get_log: list[dict] = []

    def _load_or_fetch(path: Path, url: str, fetch, via: str) -> bytes:
        if path.exists():
            raw = path.read_bytes()
            get_log.append({"url": url, "bytes": len(raw), "sha256": _sha(raw),
                            "via": f"reused stored raw {path.name} (no new GET)"})
            return raw
        raw, fetched_url = fetch()
        assert fetched_url == url, (fetched_url, url)
        path.write_bytes(raw)
        get_log.append({"url": url, "bytes": len(raw), "sha256": _sha(raw), "via": via})
        return raw

    # GET 1 (or reuse): submissions -- acceptance join + filings leg.
    sub_raw = _load_or_fetch(
        out / "raw_submissions.json", SUB_URL,
        lambda: fetch_sub_v1("0000320193", user_agent=args.user_agent),
        "advisorai fetch_submissions",
    )
    # GET 2 (or reuse): companyconcept Assets -- our facts leg (pinned bytes).
    cc_raw = _load_or_fetch(
        out / "raw_companyconcept.json", CC_URL,
        lambda: fetch_companyconcept(
            "0000320193", taxonomy="us-gaap", concept="Assets",
            user_agent=args.user_agent),
        "advisorai fetch_companyconcept",
    )
    # GET 3 (or reuse): companyfacts -- EdgarTools' own download path.
    # EdgarTools returns a parsed dict, not wire bytes: no raw-byte provenance.
    edgar.set_identity(args.user_agent)
    cf_path = out / "companyfacts_dict.json"
    if cf_path.exists():
        cf_raw = cf_path.read_bytes()
        cf_json = json.loads(cf_raw)
        get_log.append({"url": CF_URL, "bytes": len(cf_raw), "sha256": _sha(cf_raw),
                        "via": "reused stored companyfacts dict (no new GET)",
                        "note": "sha over canonical re-serialization, not wire bytes"})
    else:
        cf_json = download_company_facts_from_sec(320193)
        cf_raw = json.dumps(cf_json, sort_keys=True, separators=(",", ":")).encode()
        cf_path.write_text(json.dumps(cf_json))
        get_log.append({"url": CF_URL, "bytes": len(cf_raw), "sha256": _sha(cf_raw),
                        "via": "edgartools download_company_facts_from_sec",
                        "note": "sha over canonical re-serialization, not wire bytes"})

    # --- our pipeline on GET1+GET2 (same call shapes as the fetch scripts) ---
    facts_norm, facts_meta = normalize_companyconcept(
        cc_raw, ticker="AAPL", taxonomy="us-gaap", concept="Assets", unit="USD",
        acceptance_map=acceptance_map_from_submissions(sub_raw), limit=16,
    )
    facts_manifest = facts_coverage(
        ticker="AAPL", cik="0000320193", taxonomy="us-gaap", concept="Assets",
        unit="USD", source_url=CC_URL, submissions_url=SUB_URL,
        concept_raw=cc_raw, submissions_raw=sub_raw,
        normalized_payload=facts_norm, meta=facts_meta,
        retrieved_at=datetime.now(UTC),
    )
    fil_norm, fil_meta = normalize_submissions(
        sub_raw, ticker="AAPL", forms=FORMS, limit=12)
    fil_manifest = filings_coverage(
        ticker="AAPL", cik="0000320193", source_url=SUB_URL, raw=sub_raw,
        normalized_payload=fil_norm, meta=fil_meta,
        retrieved_at=datetime.now(UTC),
    )

    # --- EdgarTools offline parses ---
    ef = EntityFactsParser.parse_company_facts(cf_json)
    if ef is None:
        raise SystemExit("EdgarTools parse_company_facts returned None")
    et_assets = [f for f in ef.get_all_facts()
                 if f.concept == "us-gaap:Assets" and f.unit == "USD"]
    et_by_key = {(f.accession, f.period_end.isoformat() if f.period_end else None): f
                 for f in et_assets}
    ent_data = parse_entity_submissions(json.loads(sub_raw))
    et_fil_rows = ent_data.filings.data.to_pylist()
    et_fil_by_acc = {str(r["accession_number"]): r for r in et_fil_rows}

    def _iso(v: object) -> str | None:
        if v is None:
            return None
        if isinstance(v, datetime):
            dt = v if v.tzinfo else v.replace(tzinfo=UTC)
            return dt.astimezone(UTC).isoformat()
        return str(v)

    facts_diff = []
    for row in facts_meta["rows"]:
        f = et_by_key.get((row["accession_number"], row["period_end"]))
        filed_iso = f.filing_date.isoformat() if f and f.filing_date else None
        hours_early = None
        if f and f.filing_date:
            delta = datetime.fromisoformat(row["published_at"]) - datetime.combine(
                f.filing_date, time.min, tzinfo=UTC)
            hours_early = round(delta.total_seconds() / 3600.0, 4)
        facts_diff.append({
            "accession_number": row["accession_number"],
            "period_end": row["period_end"],
            "form_ours": row["form"],
            "form_edgartools": f.form_type if f else None,
            "form_agree": (f.form_type == row["form"]) if f else False,
            "fy_ours": row["fy"], "fy_edgartools": f.fiscal_year if f else None,
            "fy_agree": (str(row["fy"]) == str(f.fiscal_year)) if f else False,
            "fp_ours": row["fp"], "fp_edgartools": f.fiscal_period if f else None,
            "fp_agree": (row["fp"] == f.fiscal_period) if f else False,
            "frame_ours": row.get("frame"), "frame_edgartools": None,
            "val_ours": row["val"], "val_edgartools": f.value if f else None,
            "val_agree": (row["val"] == f.value) if f else False,
            "unit_ours": row["unit"], "unit_edgartools": f.unit if f else None,
            "unit_agree": (row["unit"] == f.unit) if f else False,
            "period_start_edgartools":
                f.period_start.isoformat() if f and f.period_start else None,
            "period_type_edgartools": f.period_type if f else None,
            "published_at_ours_acceptance": row["published_at"],
            "acceptance_fallback_ours": row["acceptance_filing_date_fallback"],
            "filing_date_edgartools": filed_iso,
            "hours_acceptance_after_filingdate_midnight": hours_early,
            "pit_cutoff_1s_before_acceptance": {
                "ours_includes": False,
                "edgartools_date_granular_includes": bool(
                    filed_iso and filed_iso <= row["published_at"][:10]),
                "note": "FinancialFact carries filing_date (date) only; a "
                        "date-level filed_by filter admits it before acceptance",
            },
        })

    filings_diff = []
    for row in fil_meta["rows"]:
        r = et_fil_by_acc.get(row["accession_number"])
        et_acc = _iso(r["acceptanceDateTime"]) if r else None
        filings_diff.append({
            "accession_number": row["accession_number"],
            "form_ours": row["form"], "form_edgartools": r["form"] if r else None,
            "form_agree": (r["form"] == row["form"]) if r else False,
            "report_date_ours": row["report_date"],
            "report_date_edgartools":
                str(r["reportDate"]) if r and r.get("reportDate") else None,
            "report_date_agree":
                (str(row["report_date"]) == str(r["reportDate"]))
                if r and row["report_date"] else None,
            "primary_document_ours": row["primary_document"],
            "primary_document_edgartools": r["primaryDocument"] if r else None,
            "primary_document_agree":
                (row["primary_document"] == r["primaryDocument"]) if r else False,
            "accepted_at_ours": row["published_at"],
            "acceptance_edgartools": et_acc,
            "acceptance_agree": (row["published_at"] == et_acc) if r else False,
            "filing_date_edgartools":
                r["filing_date"].isoformat() if r and r.get("filing_date") else None,
            "acceptance_fallback_ours": row["acceptance_filing_date_fallback"],
        })

    pinned_facts = json.loads(PINNED_FACTS.read_text())
    pinned_fil = json.loads(PINNED_FILINGS.read_text())
    result = {
        "generated_at": datetime.now(UTC).isoformat(),
        "edgartools_version": md.version("edgartools"),
        "edgartools_license_expression": md.metadata("edgartools").get("License-Expression"),
        "python_version": sys.version.split()[0],
        "user_agent": args.user_agent,
        "get_log": get_log,
        "get_count": len(get_log),
        "pinned_facts_manifest": {
            "raw_sha256_pinned": pinned_facts["raw_sha256"],
            "raw_sha256_refetch": _sha(cc_raw),
            "raw_identical_to_pinned": _sha(cc_raw) == pinned_facts["raw_sha256"],
            "submissions_raw_sha256_pinned": pinned_facts["submissions_raw_sha256"],
            "submissions_raw_sha256_refetch": _sha(sub_raw),
            "submissions_identical_to_pinned":
                _sha(sub_raw) == pinned_facts["submissions_raw_sha256"],
            "normalized_sha256_pinned": pinned_facts["normalized_sha256"],
            "normalized_sha256_refetch": facts_manifest["normalized_sha256"],
            "normalized_identical_to_pinned":
                facts_manifest["normalized_sha256"] == pinned_facts["normalized_sha256"],
        },
        "pinned_filings_manifest": {
            "raw_sha256_pinned": pinned_fil["raw_sha256"],
            "raw_sha256_refetch": _sha(sub_raw),
            "raw_identical_to_pinned": _sha(sub_raw) == pinned_fil["raw_sha256"],
            "normalized_sha256_pinned": pinned_fil["normalized_sha256"],
            "normalized_sha256_refetch": fil_manifest["normalized_sha256"],
            "normalized_identical_to_pinned":
                fil_manifest["normalized_sha256"] == pinned_fil["normalized_sha256"],
        },
        "ours_facts_manifest": facts_manifest,
        "ours_filings_manifest": fil_manifest,
        "edgartools_facts": {
            "total_facts_all_concepts": len(ef.get_all_facts()),
            "assets_usd_facts_total_history": len(et_assets),
            "matched_our_16": sum(1 for d in facts_diff if d["val_agree"]),
            "unmatched_our_16": [d["accession_number"] for d in facts_diff
                                 if not d["val_agree"]],
            "units_for_assets": sorted({f.unit for f in et_assets}),
            "forms_for_assets": sorted({f.form_type for f in et_assets}),
            "has_acceptance_timestamp_field": False,
            "has_frame_field": False,
            "filing_date_type": "datetime.date (from companyfacts 'filed')",
        },
        "edgartools_filings": {
            "recent_window_rows_parsed": len(et_fil_rows),
            "matched_our_12": sum(1 for d in filings_diff if d["acceptance_agree"]),
        },
        "facts_diff": facts_diff,
        "filings_diff": filings_diff,
    }
    (out / "result.json").write_text(
        json.dumps(result, indent=2, sort_keys=True, default=str) + "\n")
    print(f"wrote {out / 'result.json'}")
    print(f"GETs/reuses={len(get_log)} edgartools={md.version('edgartools')}")
    print(f"facts pinned raw identical={result['pinned_facts_manifest']['raw_identical_to_pinned']} "
          f"normalized identical={result['pinned_facts_manifest']['normalized_identical_to_pinned']}")
    print(f"filings pinned raw identical={result['pinned_filings_manifest']['raw_identical_to_pinned']} "
          f"normalized identical={result['pinned_filings_manifest']['normalized_identical_to_pinned']}")
    print(f"ET assets total={len(et_assets)} matched16={result['edgartools_facts']['matched_our_16']} "
          f"filings matched12={result['edgartools_filings']['matched_our_12']}")


if __name__ == "__main__":
    main()
