# I5-AMEND evidence — SEC 10-Q/A amendment chain, PIT supersession (2026-12-29)

Maps to inventory item **I5-AMEND** (`docs/evidence/roadmap-gaps-inventory-2026-12-29.md`,
ranked CPU queue #3): *"One SEC 10-K/10-Q amendment chain read as-of cutoff
(submissions chains delivered; no amendment chain yet)."* One slice only: it
does not close the I5 demo (real bars and the vintage macro observation
remain) and makes no PAPER-ADMITTED claim.

## Issuer selection (data-driven, recorded)

The submissions recent window (~1,000 rows) of every candidate — AAPL, MSFT,
AMZN, NVDA, META — contains **zero** `10-K/A`/`10-Q/A` filings; mega-cap
amendments are rare and old. Scanning each issuer's full submissions history
(recent window + listed archive chunks, 2026-12-29) found:

| Issuer | 10-K/A + 10-Q/A in full history | Most recent amendment |
|---|---|---|
| AAPL | 4 | 10-K/A `0001193125-10-012091`, accepted 2010-01-25 |
| MSFT | 6 | 10-Q/A `0001193125-12-026864`, accepted 2012-01-27T20:04:25Z |
| AMZN | 2 | 10-K/A `0001193125-11-050136`, accepted 2011-02-28 |
| NVDA | 4 | 10-Q/A `0001193125-06-243226`, accepted 2006-11-29 |
| META | 2 | 10-K/A `0001326801-16-000063`, accepted 2016-04-27 |

MSFT was chosen because its most recent amendment carries XBRL facts: a
companyfacts scan of accession `0001193125-12-026864` found exactly one
amended value that differs from its predecessor — META's and AMZN's latest
amendments carry no XBRL facts in the sampled concepts (Part III only), and
AMZN's `Liabilities`/`Revenues` concepts 404. NVDA's and AAPL's latest
amendments predate usable XBRL coverage.

## Snapshot (real, hash-pinned)

`scripts/fetch_sec_amendment_chain_snapshot.py` fetched MSFT (CIK
0000789019) `us-gaap/DividendsCommonStockCash` USD once on 2026-12-29
(companyconcept + submissions recent + 2 archive chunks, sequential public
EDGAR requests, declared User-Agent only, no key read or sent). Manifest:
`docs/evidence/i5-sec-amendment-msft-dividends-manifest.json` —
`raw_sha256=016c65d3…ae82ae` (55,821 B), `normalized_sha256=dbe71a0e…ce3f67`,
376 rows, 4 amendment chains, **0 acceptance fallbacks** (all accessions
joined to SEC acceptance timestamps across recent + archive chunks).
Raw/normalized bytes stay outside git.

## PIT supersession proof

Chain for period 2011-07-01 → 2011-09-30 (9 entries):

| Accepted | Form | Accession | Value (USD) | Supersedes |
|---|---|---|---|---|
| 2011-10-20T20:08:23Z | 10-Q | `0001193125-11-276022` | 1,682,000,000 | — |
| 2012-01-27T20:04:25Z | 10-Q/A | `0001193125-12-026864` | **1,683,000,000** | `0001193125-11-276022` |
| 2012-04-19 → 2013-11-26 | 10-Q/10-K/8-K comparatives | … | 1,683,000,000 | each prior |

`resolve_as_of` at 2012-01-27T20:04:24Z returns the original 1,682,000,000;
at the amendment acceptance timestamp it returns the amended
1,683,000,000. Supersession is explicit entry-to-entry
(`supersedes_accession` / `superseded_by_accession` /
`value_changed_from_predecessor`); no entry is overwritten or dropped.
The 2010-07-01→2010-09-30 chain shows the equal-value case (amendment
re-files the same value, `value_changed_from_predecessor=false`).

## Code and tests

- `src/advisorai/collectors/sec_amendment_pit.py`: submissions-chunk fetch
  (archive filenames validated), acceptance/amendment joins across recent +
  archives, row normalization, `build_amendment_chains`, `resolve_as_of`,
  hash-pinned `coverage_report`. Reuses `sec_facts_pit` fetchers.
- `scripts/fetch_sec_amendment_chain_snapshot.py`: fail-closed stored-snapshot
  reuse (identity + per-chunk hashes), same pattern as the facts script.
- `tests/native_delivery/test_i5_sec_amendment.py` (8 tests): chunk joins,
  explicit supersession with nothing overwritten, pre/post-amendment PIT
  resolution at the exact acceptance second, flagged fallback, manifest
  hashes, stored-reuse identity refusal, and the real-manifest pin above.

## Verification (CPU-serial, targeted)

```
CUDA_VISIBLE_DEVICES="" OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 \
  nice -n 15 python -m pytest tests/native_delivery/test_i5_sec_amendment.py -q
# 8 passed
```

I5 remains OPEN.
