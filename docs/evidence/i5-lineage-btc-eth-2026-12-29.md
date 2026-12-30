# I5-LINEAGE — BTC/ETH crypto source lineage manifest (2026-12-29)

Inventory item **I5-LINEAGE** (`docs/evidence/roadmap-gaps-inventory-2026-12-29.md`,
rank 12): join the existing qualified BTCUSDT and ETHUSDT snapshot hashes
into one lineage manifest (publisher, endpoint, entitlement, timestamps,
raw/normalized hash) using existing catalogue code.

Machine-readable manifest: `i5-lineage-btc-eth-manifest-2026-12-29.json`
(built by `scripts/build_i5_crypto_lineage_manifest.py`, offline, no network,
no snapshot bytes read). This closes only the lineage-manifest slice; I5
stays OPEN and the gaps below are explicitly not closed.

## What the manifest joins

| Symbol | Qualification | `bars_sha256` | Bars / span | Snapshot `fetched_at` | Evidence |
|---|---|---|---|---|---|
| BTCUSDT | QUALIFIED (accepted 2026-11-17) | `1ee07b5b24a5640da47e8be89964daf63a9bee86e18e8488fbf7136a10e53dce` | 3,332 / 2017-08-17…2026-09-30 | not recorded in evidence | `docs/plans/btc-input-qualification-evidence.md`; `btcusdt-paper-v1-candidate.md`; harness/test pin |
| ETHUSDT | QUALIFIED at 2026-10-01T00:00Z (2026-12-29) | `e05980989827b01b4c9a000216f4e543116b3f5146113d39ce75e2a73bc3ab67` | 3,332 / 2017-08-17…2026-09-30 | `2026-12-29T15:34:07Z` | `docs/evidence/i1-ethusdt-2026-12-29.json` (+ `.md`); harness pin |

Common source: `binance-public-spot-archive` (Binance public data archive),
**publisher** Binance / host `data.binance.vision`, monthly 1d klines for
110 UTC months 2017-08…2026-09:

- `https://data.binance.vision/data/spot/monthly/klines/{SYMBOL}/1d/{SYMBOL}-1d-{YYYY}-{MM}.zip`
- sibling `.zip.CHECKSUM` verified per file by `fetch_month()` before parsing.

The exact 110 expanded URL pairs per symbol are represented by a pinned
digest (`expanded_url_pairs_sha256`): BTC `184f2d12…86b3d8`, ETH
`3b1e0512…0ee6f1`; first/last pairs are embedded in the manifest.

**Entitlement:** public unauthenticated archive (no API key, no credentials
read or sent). Retention/redistribution terms were **not** reviewed; no
redistribution claim is made and bars bytes stay out of git.

## Lineage chain and honest evidence status

Per symbol, four links are recorded with an explicit status and
`field_provenance` map:

| Link | BTCUSDT | ETHUSDT |
|---|---|---|
| monthly archive `.zip` checksums → `bars.json` | `declared_verified_at_fetch_not_reverified_here` (raw bytes + per-file checksum values not retained) | same (manifest records `per_file_checksum_verified=true`) |
| `bars.json` → `manifest.json` `bars_sha256` | `evidence_backed` (pin in committed docs/scripts/tests; bytes out of tree not re-hashed here) | `evidence_backed` (hash pinned in committed i1 JSON; bytes out of tree) |
| manifest → `QualificationReport` QUALIFIED | `evidence_backed` (owner-accepted handoff 2026-11-17; qualifier default `as_of = max_close + 1`) | `evidence_backed` (i1 JSON explicitly records `qualified_as_of_ms=1790812800000`; BTC-default qualifier rejects ETH) |
| qualifier → I1 consumer pin | `evidence_backed` (`scripts/run_i1_nautilus_backtest.py`, `tests/native_delivery/test_i1_nautilus.py`) | `evidence_backed` (`scripts/run_i1_nautilus_backtest.py` `QUALIFIED_ETH_BARS_SHA256`) |

**Catalogue join (existing code):** each snapshot row is projected through
`advisorai.lake.catalogue.CatalogueEntry` (`advisorai.storage-catalogue.v1`,
identity `sha256`+`version="v1"`, ticker `BTCUSDT`/`ETHUSDT`, date span,
`irreplaceable=True`) and validated by the constructor. The projection is
marked `registration_status: NOT_REGISTERED`: catalogue rows are rebuilt by
scanning real files, and the out-of-tree snapshot files are absent. No fake
catalogue DB row was written.

## What is *not* claimed / open gaps

- **G1** raw archive bytes and the 110 per-file checksum values per symbol
  are not retained; re-verifying archive→bars requires a network re-fetch
  that reproduces `bars_sha256`.
- **G2** snapshot `bars.json`/`manifest.json` are not on disk in this
  worktree (only the private SPY/TLT ETF snapshot exists under
  `~/private-advisorai-data`); hashes come from committed evidence, not
  re-hashed here.
- **G3** no per-bar `first_available_at`/ingestion timestamp: bars carry UTC
  day + `cutoff_rules`; BTC `fetched_at` is unrecorded, ETH has snapshot-level
  `fetched_at` only.
- **G4** single publisher/archive family; no independent secondary feed.
- **G5** entitlement/redistribution terms not reviewed.
- **G6** catalogue entries are schema-validated projections, not registered
  DB rows (absent bytes).

Not claimed: I5 PASS, I5 demo closure, raw-hash re-verification, per-bar PIT
availability, independent secondary comparison, redistribution rights, or
any network/credential/order/venue action.
