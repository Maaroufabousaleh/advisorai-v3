# Storage S10 bounded retrieval cache — evidence (2026-12-29)

Slice: bounded retrieval cache (`src/advisorai/lake/retrieval_cache.py`),
`retrieval_cache:` config block in `configs/storage.yaml`, per inventory
memo `docs/evidence/storage-lifecycle-inventory-2026-12-29.md` S10 on the
S9 spine (S1 budgets, S3 catalogue). Base: `origin/main` @ `6cb1972`
(incl. S9), branch `omp/storage-s10-cache`, worktree
`/tmp/omp-storage-s10`.

**Synthetic + local filesystem only. No real transfers.** Retrieval runs
against the controlled `LocalFilesystemBackend` (S9) at the same
content-derived keys `entries/<2-hex>/<sha256>`; the cache works with any
`ArchiveBackend` (the rclone-crypt backend is used unchanged when wired).
**COLD stays NOT QUALIFIED** (S13 open): retrieval refuses unqualified
providers by default (below).

## Semantics

`RetrievalCache.get(sha256, provider, *, version="v1")` resolves identity
from the S3 catalogue entry for `(sha256, version)` — unknown entries are
refused with zero backend calls — then serves from the bounded local warm
cache or fetches via `backend.get` under the content-derived key. Fetched
bytes are SHA-256-verified (and size-checked when the catalogue records a
size) against the catalogue **before** being cached or served; a mismatch
fails closed and is never cached. Verified copies are admitted atomically
(temp file + fsync + replace) under a `max_bytes` cap (LRU eviction);
every successful serve (hit or miss) updates the catalogue's
`last_accessed_at` via `StorageCatalogue.record_access` (S7 recency input).

- **Hit**: the cached copy is re-hashed on every read; a match serves with
  no backend call and bumps LRU recency.
- **Corrupt hit**: a cached copy failing re-hash/size is evicted and
  refetched **once**; if the refetch still fails verification the read
  fails closed (entry evicted, nothing served). A corrupt copy that is
  currently pinned fails closed *without* evicting the in-use entry.
- **Eviction/pins**: readers hold refcounted pins (`RetrievalCache.pin`,
  a context manager; nested pins refcount). Eviction is LRU and **never
  removes a pinned entry** — it skips pinned entries and evicts the
  least-recently-used unpinned ones (the just-admitted entry is exempt
  from its own admission pass). If the cache is still over cap afterwards
  (all remaining entries pinned, or one entry larger than the cap), the
  verified payload is served anyway and the excess is reported as
  `overage_bytes` on the result and in `stats()` — in-use data is never
  evicted to meet the budget. Releasing the last pin trims any overage
  the pin was holding open.

## Qualification gate (S9 semantics)

A provider not in `qualified_providers` is refused before any backend
lookup or call (`UnqualifiedProviderError`, zero backend calls). The only
way through is an explicit operator override
(`allow_unqualified_override` on the config or per call), logged loudly
and recorded on the result as `unqualified_override_used`. An S9
`TransferQueueConfig` can be passed as `qualification=` so retrieval and
transfer share one qualification decision (its list governs when given).
`configs/storage.yaml` ships qualified = none, override = false,
`max_bytes: 10GiB` (a subset of the 40 GiB warm tier, not additive).

## Tests (synthetic)

`tests/data/test_storage_retrieval_cache.py` — 22 passed: miss→verify→admit
then hit with no backend call; catalogue `last_accessed_at` updated on hit;
unknown-entry refusal with no backend call; corrupt fetch (same-length byte
flip) fails closed caching nothing; catalogue size mismatch refusal;
backend failure wrapped, nothing cached; corrupt-cache evict+refetch-once
success and fail-closed when the refetch is also corrupt; LRU eviction
order with hit-recency; pin protection (pinned survives, LRU unpinned
evicted instead; intact bytes for the pin holder; evictable after
release); nested pin refcounting; corrupt-pinned entry fails closed
without evicting; all-pinned over-cap serves anyway with
`overage_bytes == 50` (and trims to 0 on release); single oversized entry
served with overage reported; unqualified refusal (zero backend calls,
incl. unknown provider), explicit override recorded on the result,
qualified-without-override, shared S9 `TransferQueueConfig` governing both
directions, qualified-name-but-no-backend error; real `storage.yaml`
fail-closed defaults; config validation.

Run with the S3/S7/S8/S9 suites: **71 passed** (S10 + catalogue + archival
+ transfer queue), ruff clean on changed files. Env:
`CUDA_VISIBLE_DEVICES="" OMP_NUM_THREADS=1 MKL_NUM_THREADS=1
OPENBLAS_NUM_THREADS=1 nice -n 15`.

## Evidence run (synthetic local FS)

`/tmp/omp-storage-s10-evidence/` — 5 synthetic cold entries (~200 B each)
in the catalogue + local archive, cache cap 650 B: miss admits, hit serves
with `last_accessed_at` set; admitting the 4th entry evicts the LRU entry;
with the next entry pinned, admitting the 5th evicts the LRU *unpinned*
entry and the pinned copy reads back intact; tampering with a cached file
is detected on read and refetched (`refetched: true`, bytes correct); a
second cache with no qualified providers refuses retrieval
(`UnqualifiedProviderError`). Final stats: 600/650 B, overage 0, 3 entries.
Full output: `storage-s10-retrieval-cache-2026-12-29.json`.

Still gated follow-on: any real rclone retrieval and any COLD
qualification claim (needs the S13 fresh passing root). Periodic retrieval
drills are S11.
