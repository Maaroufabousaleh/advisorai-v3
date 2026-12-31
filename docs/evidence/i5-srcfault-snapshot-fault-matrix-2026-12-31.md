# I5-SRCFAULT — pinned snapshot loader fault-injection matrix (2026-12-31)

Inventory item `I5-SRCFAULT` (`docs/evidence/roadmap-gaps-inventory-2026-12-29.md`,
rank 15; roadmap L267): demo-level fault exercises over an existing pinned
snapshot loader — source loss, gap detection, duplicate/revised-bar handling,
and bounded rate-limit fallback. This slice adds **tests only** with synthetic
fixtures and records gaps; no production semantics were invented or widened.
No network, no credentials, no private snapshot bytes were used.

## Loader under test

- Qualification gate: `advisorai.research.btc_spot.qualify_snapshot` — the
  manifest hash-pinned (`bars_sha256`) qualification gate for BTCUSDT/ETHUSDT
  snapshots used by I1/I5 lineage evidence and tests
  (`tests/native_delivery/test_i1_nautilus.py`,
  `tests/native_delivery/test_i5_lineage.py`).
- Replay loader: `advisorai.research.replay.load_snapshot_bars` — reads
  `bars.json` for I1 (`scripts/run_i1_nautilus_backtest.py`) and I5 replay
  paths.
- Acquisition fetch path: `advisorai.research.btc_spot.fetch_month` — public
  archive download with per-file `.zip.CHECKSUM` verification
  (`scripts/fetch_btcusdt_snapshot.py`).
- Existing contract tests: `tests/research/test_btc_spot.py`.
- New fault-injection tests: `tests/research/test_srcfault_snapshot.py`
  (11 tests, all offline/synthetic).

## Fault matrix

| # | Fault | Injection | Observed behavior (current contract) | Verdict |
|---|---|---|---|---|
| 1 | Dropped bar in sequence (gap) | Remove `2024-01-03` from `bars.json`, re-pin `bars_sha256` | `qualify_snapshot` raises `ValueError: snapshot has date gap 2024-01-02..2024-01-04`; no report returned; snapshot bytes unchanged. `load_snapshot_bars` returns the 4 remaining bars only; `2024-01-03` is not synthesized/filled. | **FAIL-CLOSED** at qualifier; **NO SILENT FILL-IN** |
| 2 | Dropped bar at build time | Pass `klines` with middle day missing to `build_snapshot` (existing test) | `build_snapshot` raises `ValueError: snapshot build: date gap …` before writing | **FAIL-CLOSED**, no partial snapshot |
| 3 | Duplicate bar | Insert duplicate `2024-01-02` row, re-pin hash | `qualify_snapshot` raises `ValueError: snapshot has duplicate bar date: 2024-01-02`; `build_snapshot` rejects duplicate input (`duplicate bar dates`) before creating the snapshot dir | **FAIL-CLOSED**, no double count |
| 4 | Revised bar (same timestamp, changed value) under existing pin | Change `2024-01-03` `adj_close` `101.0 → 101.5`; leave manifest hash unchanged | `qualify_snapshot` raises `ValueError: snapshot bars hash does not match manifest`. Raw `load_snapshot_bars` returns the revised `101.5` with a digest different from the manifest pin. | **FAIL-CLOSED** at qualifier; **GAP (raw loader has no pin check)** |
| 5 | Same-timestamp revision with manifest explicitly re-pinned | Change value and recompute manifest `bars_sha256` + `rows` | `qualify_snapshot` returns `QUALIFIED` with the new `snapshot_hash`; rows/span unchanged; no revision id/timestamp field exists in report or manifest | **GAP (no revision-tracking semantics)** — explicit re-pin creates a new snapshot identity, not a silent in-place overwrite |
| 6 | Source loss — missing `bars.json` | Delete `bars.json` from built snapshot | `qualify_snapshot` raises `ValueError: snapshot is missing bars.json or manifest.json`; `load_snapshot_bars` raises `FileNotFoundError`; no partial report | **FAIL-CLOSED** (generic exception types — see G4) |
| 7 | Source loss — missing `manifest.json` | Delete `manifest.json` | `qualify_snapshot` raises same `ValueError`; no report offered | **FAIL-CLOSED** |
| 8 | Source loss — missing snapshot directory | Point at non-existent root | `qualify_snapshot` raises same `ValueError`; `load_snapshot_bars` raises `FileNotFoundError` | **FAIL-CLOSED** |
| 9 | Malformed source row at build | Truncate one kline row to 11 fields, call `build_snapshot` | `ValueError: malformed kline: expected 12 fields, got 11`; snapshot root directory is never created | **FAIL-CLOSED**, no partial snapshot |
| 10 | Rate limit — HTTP 429 on checksum request | Monkeypatch `btc_spot.urlopen` to raise `HTTPError(429)` | `fetch_month` raises `HTTPError` code 429 after exactly **1** request (`…zip.CHECKSUM`), `timeout=60`; no retry, no fallback to `PUBLIC_KLINES_API` | **FAIL-FAST / bounded attempt**; **GAP: no retry/backoff fallback** |
| 11 | Rate limit — HTTP 429 on archive request after checksum succeeds | Monkeypatch: checksum returns bytes, zip raises `HTTPError(429)` | `fetch_month` raises `HTTPError` code 429 after exactly **2** requests (checksum + zip), `timeout=60` each; no retry | **FAIL-FAST / bounded**; **GAP: no retry/backoff fallback** |
| 12 | Archive checksum mismatch | Monkeypatch: checksum expects `f…f`, zip bytes differ | `fetch_month` raises `ValueError: checksum mismatch for …` after the 2 requests, before parsing or writing | **FAIL-CLOSED** |

## Recorded gaps (no production change in this slice)

- **G1 — No revision semantics.** The loader has no revision id, revision
  timestamp, or history. A same-timestamp changed value under the existing pin
  is rejected as a hash mismatch (fail-closed), and an explicitly re-pinned
  manifest is accepted as a new `snapshot_hash` with no revision metadata.
- **G2 — No bounded rate-limit retry/backoff in the snapshot loader.**
  `fetch_month` uses stdlib `urlopen` with `timeout=60` and no retry,
  backoff, or `Retry-After` handling; HTTP 429 fails immediately as
  `HTTPError`. Bounded retry/backoff logic elsewhere in the repo (e.g.
  `integrations/http.py`, gateway) is not wired into this loader path.
- **G3 — Raw replay loader has no manifest/gap/duplicate validation.**
  `load_snapshot_bars` only reads and hashes `bars.json`; gap, duplicate, and
  pin enforcement live in `qualify_snapshot`. The I1 script consumes the raw
  loader after out-of-band qualification, so callers must not treat a raw load
  as qualified.
- **G4 — Generic source-loss exceptions.** Missing files raise plain
  `ValueError` / `FileNotFoundError` rather than a dedicated typed snapshot
  error class; behavior is still fail-closed (no partial report, no snapshot
  mutation).

## Verification

CPU-only serial env (`CUDA_VISIBLE_DEVICES="" OMP_NUM_THREADS=1
MKL_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 nice -n 15`), offline, synthetic
fixtures only:

```
PYTHONPATH=src .venv/bin/python -m pytest \
  tests/research/test_srcfault_snapshot.py \
  tests/research/test_btc_spot.py -q
# 20 passed in 3.27s
```

New file alone: 11 passed. `ruff check tests/research/test_srcfault_snapshot.py`
passed. No real BTCUSDT/ETHUSDT snapshot bytes or pins were touched.

## Not claimed

No I5 PASS, no production rate-limit fallback, no revision history or
quarantine state machine, no change to I1 qualification policy, and no
fault-injection run against private/live snapshot bytes.
