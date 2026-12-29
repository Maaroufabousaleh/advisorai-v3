# Storage S8 incremental archival planner — evidence (2026-12-29)

Slice: incremental archival planner (`src/advisorai/lake/archival.py`,
catalogue `archive_events` + `irreplaceable` in
`src/advisorai/lake/catalogue.py`, CLI `scripts/storage_archival.py`)
per inventory memo `docs/evidence/storage-lifecycle-inventory-2026-12-29.md`
S8 on the S7→S8→S9 spine. Base: `origin/main` @ `3997fbf` (incl. S7),
branch `omp/storage-s8-planner`, worktree `/tmp/omp-storage-s8`.

**Zero transfers.** The planner is pure/dry-run: it reads catalogue
entries + archive events and provider *names* only (`.name` on an
`ArchiveBackend`-shaped object; `put`/`get`/`verify` are never called —
test doubles raise if touched), moves no file, and writes no catalogue
rows. It emits a per-provider job manifest JSON for the S9 queue.
COLD archival remains **NOT QUALIFIED** (Provider B raw-listing defect,
S13 open); `provider_a`/`provider_b` are backend identities for
planning, not a qualification claim.

## Delta semantics

An entry counts as archived on a provider only when a **verified**
archive event for that provider records the entry's **current** sha256
under the content-derived key `entries/<2-hex>/<sha256>`. Changed since
archive (verified event, different `archived_sha256`) re-queues with
reason `changed_since_archive`; unverified events, wrong-key events,
other-version events, and events on non-qualified providers never
satisfy. Partial state queues only to the missing provider.

Schema extension is additive and migration-safe: an `irreplaceable`
column (DEFAULT 1) and an append-only per-provider `archive_events`
table — one row per provider is required because "archived" is
per-provider. Pre-S8 rows and pre-S8 snapshots without the field import
fail-closed as irreplaceable.

## Two-provider rule (never silently single-copy)

Irreplaceable is the fail-closed default. Such entries are planned to
**every** qualified provider and require ≥2 (config floor; `<2`
rejected). With fewer qualified providers they are emitted as flagged
`blocked` decisions with **no job at all** — including when their one
existing copy is current. Replaceable entries (explicitly marked) need
one copy. Duplicate provider names are rejected; there is no implicit
default provider.

## Batching, order, resumability

Eligible tiers default `cold, warm` (cold first; hot skipped), then
oldest registration. Jobs are bounded by `max_job_bytes` (1 GiB: a job
is one whole-payload `copyto` batch, bounding memory/temp payload
against the 6.5 GiB archive-profile ceiling and matching
`placement.large_bytes`) and `max_entries_per_job` (100). An entry over
the byte cap becomes a flagged singleton job, never dropped.
`job_id` and the plan `manifest_sha256` are content-derived excluding
`generated_at`, so re-planning unchanged state at a later instant
reproduces the identical manifest; S9 records verified events per
completed item and the next plan queues only what is still missing.

## Tests (synthetic)

`tests/data/test_storage_archival.py` — 24 passed: new/changed/
unchanged/partial delta per provider, unverified + wrong-key +
other-version non-satisfaction, cold-first ordering, byte/entry batch
caps, oversize singleton, one-provider flagging for irreplaceable
(incl. already-copied-on-the-one-provider), replaceable single-copy,
no-provider blocking, missing-source blocking, duplicate-provider and
`<2` config rejection, manifest-hash idempotence across instant/input
order, input-mutation purity, exploding-backend non-invocation,
catalogue event record/list/idempotence + unverified→verified retry,
pre-S8 DB migration and legacy-snapshot fail-closed import, real
`storage.yaml` archival block loads.

Run with the S3/S7 suites: **52 passed**, ruff clean. Env:
`CUDA_VISIBLE_DEVICES="" OMP_NUM_THREADS=1 MKL_NUM_THREADS=1
OPENBLAS_NUM_THREADS=1 nice -n 15`.

## Evidence run (S3 DB copy, source untouched)

Source: `/tmp/omp-storage-s3-evidence/catalogue.sqlite3` (469 rows, all
warm, 6,572,224 bytes), SHA-256 `a93aa803…e990` before **and** after.
All work ran on a copy in `/tmp/omp-storage-s8-evidence/`; the planner
reads no payload files, and zero archive events exist on the copy after
the run.

| Leg | providers | manifest_sha256 | result |
|---|---|---|---|
| dry-run | provider_a + provider_b | `ae9efbde…cca65` | 469 queued, 10 jobs (5×100/69 entries per provider), 13,144,448 transfer bytes |
| dry-run | provider_a only | `e6b8ccb0…8e6bcfaeb87a7468bbf031d2884b` | 469 flagged blocked, 0 jobs (pre-S8 rows are fail-closed irreplaceable) |
| re-plan +1d | provider_a + provider_b | `ae9efbde…cca65` | identical manifest and job ids |

Full hashes/counts: `storage-s8-archival-2026-12-29.json`.
