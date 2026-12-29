# Storage S11 periodic integrity drills — evidence (2026-12-29)

Slice: verify-only integrity drill runner
(`src/advisorai/lake/integrity_drills.py`,
`scripts/storage_integrity_drill.py`, catalogue
`integrity_drill_events` ledger in `src/advisorai/lake/catalogue.py`),
per inventory memo `docs/evidence/storage-lifecycle-inventory-2026-12-29.md`
S11 on the S3/S9 spine. Base: `origin/main` @ `71810e0` (incl. S3, S4,
S9, S10), branch `omp/storage-s11-drills`, worktree
`/tmp/omp-storage-s11`.

**Synthetic + local filesystem only. No real backends were drilled.**
The runner wires local-filesystem backends (`LocalFilesystemBackend`,
the S9 drill backend) only; remote providers stay unqualified
(**COLD NOT QUALIFIED**, S13 open) and are refused by default.

## Semantics

The archived population is the latest *verified* `archive_events` row
per `(sha256, version, provider)`, canonicalised by
`(provider, sha256, version, archive_key)` and sampled with
`random.Random(seed)` (`--sample-size`, default all). The sampled key
set is recorded in every report, so a run is reproducible from
population + seed. Each sampled object is re-read with
`backend.get` — the only backend method the runner calls (no `put`,
no `verify` shortcut) — and re-hashed against the catalogue SHA-256.

Lake manifests under `--lake-root` are always checked exhaustively:
manifest `content_hash`/`schema_version` identity must have a matching
catalogue row (S3), the artifact must exist at its recorded size, and
catalogue `lake-parquet` rows with no manifest under the root are
named mismatches in the reverse direction. (Lake `content_hash`
hashes the canonical rows, not the Parquet bytes, so artifact byte
re-hashing is deliberately not used.)

Every checked entry appends one `integrity_drill_events` ledger row
to the catalogue (outcome `ok`/`mismatch`/`missing`/`error`, expected
and observed hashes, detail, drill id, timestamp). Drill rows are
audit evidence only — they never create or retract `archive_events`.
`verdict` is `PASS` only when at least one entry was checked and all
are `ok`; non-`ok` outcomes name sha256/provider/key in `diffs` and
exit 1. `--dry-run` computes population/sample with zero backend
calls and zero ledger rows.

Qualification mirrors S9/S10: a provider not in
`qualified_providers` is refused before any backend call or ledger
write unless the explicit `allow_unqualified_override` is passed
(recorded as `override_used` in the report).

## Tests (synthetic)

`tests/data/test_storage_integrity_drills.py` — 15 passed: all-ok path
(3 gets, 0 puts via counting backend, ledger rows recorded);
corrupted object detected and named (mismatch + observed hash);
missing object detected and named; no-backend-for-provider named
error; seeded sample reproducibility across two runs (identical
`sampled_keys`, recorded in report); sample/seed validation;
unqualified refusal (zero gets, zero ledger rows) and override path;
dry-run (zero calls/rows, sample still computed); empty population
fails loudly; lake manifests re-verified ok against catalogue +
artifact size; lake manifest hash tamper detected (not in
catalogue); lake artifact corruption detected (size mismatch);
catalogue lake entry without manifest named; drill-event recording
idempotency per drill id.

Run with the S3/S4/S7/S8/S9/S10 suites: **114 passed**, ruff clean.
Env: `CUDA_VISIBLE_DEVICES="" OMP_NUM_THREADS=1 MKL_NUM_THREADS=1
OPENBLAS_NUM_THREADS=1 nice -n 15`.

## Evidence run (synthetic local FS)

`/tmp/omp-storage-s11-evidence/` — 5 synthetic cold entries archived
to `local_a` (verified `archive_events`, objects at content-derived
keys) plus a 2-manifest DataLake registered by S3 scan.

1. **PASS run** (`--seed 42 --sample-size 3 --qualified-provider
   local_a --lake-root …`): sampled 3 of 5 archived entries
   (`26a9379a…`, `d85ead6e…`, `ae3556e5…`), all ok; 2 lake manifests
   ok; 5 ledger rows; `backend_gets=3`, `backend_puts=0`, exit 0.
   Full report: `storage-s11-integrity-drills-2026-12-29.json`.
2. **Corruption run** (same seed/sample, first sampled object
   overwritten, second deleted): verdict FAIL, exit 1,
   `{'mismatch': 1, 'missing': 1, 'ok': 3}` — the mismatch names
   `entries/26/26a9379a…` with observed sha256 `244f29ec…`, the
   missing names `entries/d8/d85ead6e…`. Identical seed selected the
   identical sampled keys, which is how the tampered keys were the
   sampled ones.
3. **Dry run** (same seed/sample): `DRY_RUN`, 3 sampled, 0 gets,
   0 recorded events, exit 0.
4. **Unqualified run** (no `--qualified-provider`): refused before
   any call — `unqualified archive provider(s) ['local_a']: COLD
   NOT QUALIFIED …`, exit 1.

Still gated follow-on: drilling any real remote provider and any
COLD qualification claim (needs the S13 fresh passing root). The
runner is schedule/manual via `scripts/storage_integrity_drill.py`;
pass a *copy* of a real catalogue DB (drill ledger rows are written
to the DB given). Snapshot schema v1 still does not carry
`archive_events` (S4) and likewise not drill events — a rebuilt
catalogue starts a fresh drill ledger.
