# Storage S9 transfer queue — evidence (2026-12-29)

Slice: durable transfer queue (`src/advisorai/lake/transfer_queue.py`),
controlled local-filesystem backend (`src/advisorai/archive/local.py`),
`transfer_queue:` config block in `configs/storage.yaml`, per inventory
memo `docs/evidence/storage-lifecycle-inventory-2026-12-29.md` S9 on the
S7→S8→S9 spine. Base: `origin/main` @ `491d7d9` (incl. S8), branch
`omp/storage-s9-queue`, worktree `/tmp/omp-storage-s9`.

**Synthetic + local filesystem only. No real transfers.** Remote-provider
coverage is a fake rclone runner in tests; the rclone wiring
(`build_rclone_backends` over the existing `RcloneArchiveConfig` /
`RcloneCryptBackend`, unchanged) is programmatic only. **COLD stays NOT
QUALIFIED** (S13 open): the queue refuses unqualified providers by
default (below).

## Semantics

The queue consumes S8 `TransferJob` manifests as-is and executes them
serially (concurrency 1, in-process lock) against an explicit
`{provider: ArchiveBackend}` mapping — no implicit/default provider.
Per entry: hash-check the source against the catalogue SHA-256 before
any upload (mismatch refuses the put), `put` under the content-derived
key `entries/<2-hex>/<sha256>`, then verify by re-reading through the
backend and re-hashing against the catalogue SHA-256 (plus the backend's
own `verify()` and put-object consistency) — a backend that lies in
`verify()` still fails. Only a successful verification records a
**verified** `archive_events` row in the catalogue, which is exactly
what the S8 planner counts as archived on that provider.

Queue-local SQLite tables (`transfer_jobs` / `transfer_entries` /
`transfer_log`, additive, WAL + FULL sync) persist per-job/per-entry
status (`queued → uploading → verifying → done/failed`, plus
`dead_letter`, `cancelled`, `blocked_unqualified`), attempt counts,
errors, next-attempt times, and log lines. Retry is bounded
(`max_attempts`, default 3) exponential backoff + jitter
(`min(max_delay, base·2^(n−1))` + jitter ≤ 25% of the step, the
`free_route` shape), persisted across restarts; exhausted entries
dead-letter. Cancellation is cooperative (per-run event and/or persisted
request flag, checked between entries/attempts, consumed by the run
that honors it); killed runs (`BaseException`) propagate with the
in-flight attempt persisted.

Resume: a restart re-runs unfinished entries; entries verified in the
queue table **or** in the catalogue's archive events are skipped with no
duplicate `put`; an interrupted upload re-puts the same
content-addressed object idempotently.

## Qualification gate

A job whose provider is not in `qualified_providers` is refused before
any backend lookup: status `blocked_unqualified`, a `REFUSED … COLD NOT
QUALIFIED` warning in the persisted job log, zero backend calls, and
`run_pending` never picks it up implicitly. The only way through is an
explicit operator override (`allow_unqualified_override=True` on config
or run call), which persists a loud `OVERRIDE … UNQUALIFIED` warning
before transferring and must not be cited as qualification evidence.
`configs/storage.yaml` ships qualified = none, override = false.

## Tests (synthetic)

`tests/data/test_storage_transfer_queue.py` — 16 passed: local backend
put/get/verify + key safety + idempotent re-put; happy path executing a
real S8 plan (events recorded, objects at content keys, re-run makes no
puts); catalogue-event resume skip with a fresh queue DB; backend
failure mid-job → backoff (`[1.0, 2.0]` recorded) → success on attempt 3;
verify corruption (lying `verify()`) caught by re-hash → retry → success
with exactly one verified event; persistent corruption → dead-letter at
bounded attempts, entry never marked verified, other entries still done;
source-hash tampering refuses put; cooperative cancel between entries →
restart → resume with no duplicate verified puts; `KeyboardInterrupt`
kill mid-job → restart → resume likewise; persisted cancel-request
consumption; unqualified rclone refusal (fake runner, zero calls) and
override run (loud log, verified event); unqualified local refusal;
real `storage.yaml` fail-closed defaults; config/enqueue validation;
`run_pending` serial oldest-first.

Run with the S3/S7/S8 + rclone + S1 suites: **110 passed**, ruff clean.
Env: `CUDA_VISIBLE_DEVICES="" OMP_NUM_THREADS=1 MKL_NUM_THREADS=1
OPENBLAS_NUM_THREADS=1 nice -n 15`.

## Evidence run (synthetic local FS)

`/tmp/omp-storage-s9-evidence/` — 5 synthetic cold irreplaceable entries
planned by S8 to two qualified local providers (`local_a`, `local_b`):
2 jobs, 10 entry transfers, 10 verified archive events, 10 objects at
content-derived keys; re-plan afterwards: 5 up-to-date, 0 queued. A
second queue instance with **no** qualified providers refused the first
job (`blocked_unqualified`, REFUSED log), then completed it under the
explicit override with the OVERRIDE warning persisted. Full output:
`storage-s9-transfer-queue-2026-12-29.json`.

Still gated follow-on: any real rclone transfer and any COLD
qualification claim (needs the S13 fresh passing root). Retrieval/drill
consumers are S10/S11.
