# I5-BARS — AAPL/SPY/TLT bars manifest from existing snapshots (2026-12-29)

Machine-readable manifest: `i5-bars-aapl-spy-tlt-manifest-2026-12-29.json` (same directory).
Existing snapshots only; **no fetch performed** — the I5 demo text requires qualified
dated bars but sanctions no bounded bars fetch for this task, so the no-fetch default applies.

## What exists on disk

Private frozen snapshot `~/private-advisorai-data/etf-daily-2015-2025-v1/`
(Yahoo Finance chart v8, `1d`, `events=div,split`, frozen `2026-11-14T00:54:40Z`),
re-hashed 2026-12-29 by streaming sha256 (CPU-only serial env):

| file | bytes | sha256 |
|---|---|---|
| `bars.json` | 830,299 | `86183246194fb71274114b5ef98fe713963ffd98825ceb0592ac06a3af1231e3` |
| `SPY.raw.json` | 305,046 | `3b5ce12539bdb9897f2374635345352cf4a57bff87ae709bd1d11a04fad17e80` |
| `TLT.raw.json` | 310,964 | `32f6e305c4a67032900c649b5a1a5aee3cebb6d020caae0f47f8a9760fff2962` |
| `manifest.json` | 729 | `b2b5d3388324265a6103fe0f01a9ed59aea58b928b51144155126d312891bb22` |

`bars_sha256` matches the snapshot's own manifest, the roadmap's recorded pin, and
`tests/native_delivery/test_i7_qlib.py`. Raw receipts match the snapshot manifest.

Per symbol (streaming profile of `bars.json`):

| symbol | bars | span | dup dates | null rows | adj_close outside [low,high] | max calendar gap |
|---|---|---|---|---|---|---|
| SPY | 2,766 | 2015-01-02…2025-12-31 | 0 | 0 | 0 | 4 d |
| TLT | 2,766 | 2015-01-02…2025-12-31 | 0 | 0 | 0 | 4 d |
| AAPL | — | **missing** | — | — | — | — |

SPY/TLT date sets are identical; fields per bar are
`date, open, high, low, adj_close, volume`. Raw meta: SPY = NYSEArca/ETF,
TLT = NasdaqGM/ETF, `America/New_York`. Bytes stay outside git (vendor
redistribution terms per snapshot manifest); only hashes/aggregates are committed.

## AAPL: honest gap

No AAPL bars snapshot exists on disk. Searched: `~/private-advisorai-data/`
(only the SPY/TLT snapshot above), this worktree, and the sibling checkouts
`advisorai-v3{,-continuation,-research,-s2-research}` by filename
(`*AAPL*`, `*bars*.{json,csv,parquet}`, depth ≤ 5). The AAPL evidence manifests
in `docs/evidence/` are SEC EDGAR submissions/company-facts, not bars;
`synthetic-daily-2015-2025-v1` contains SPY/TLT only and is labelled synthetic.
Nothing was fabricated or fetched to fill this.

## Gaps vs the I5 demo ("qualified dated AAPL, SPY and TLT bars")

Full list with remedies in the JSON `gaps_vs_i5_demo`. Summary:

- **G1 (blocker for the demo leg):** AAPL bars absent entirely.
- **G2:** SPY/TLT end 2025-12-31 — no 2026 bars for any symbol.
- **G3:** no per-bar `first_available_at`/ingestion timestamps (snapshot-level
  `frozen_at` only); known-at-cutoff is inferred from bar date, not recorded —
  not yet a qualified PIT snapshot by the I5 Tests criteria.
- **G4:** no exchange calendar stored; ≤4-day gaps are holiday-consistent but unverified in-snapshot.
- **G5:** single publisher (Yahoo v8); no independent secondary-feed comparison.
- **G6:** no unadjusted close stored (adjustment-consistent OHLC per prior audit
  I7.1c, re-verified here); unadjusted prices not reconstructible.
- **G7:** private/local bytes only, not reproducible from the repo alone.

## Not claimed

I5 PASS, qualified/PIT-complete bars, AAPL bars, 2026 coverage, redistribution
rights, or any fetch/credential/order.
