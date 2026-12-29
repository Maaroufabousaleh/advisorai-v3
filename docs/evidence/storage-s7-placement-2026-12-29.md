# Storage S7 placement tiers — evidence (2026-12-29)

Slice: HOT/WARM/COLD placement policy + dry-run move plan
(`src/advisorai/lake/placement.py`, catalogue decision log in
`src/advisorai/lake/catalogue.py`, CLI `scripts/storage_placement.py`)
per inventory memo `docs/evidence/storage-lifecycle-inventory-2026-12-29.md`
S7. Base: `origin/main` @ `cc2368e` (incl. S1 budgets + S3 catalogue),
branch `omp/storage-s7-placement`, worktree `/tmp/omp-storage-s7`.

**No file was moved, copied, or deleted.** The planner is pure; applying a
plan updates catalogue metadata only (`tier` column + append-only
`placement_decisions` log). S8 (archival planner) / S9 (transfer queue)
execute actual moves later.

## Policy (steering tiers → catalogue fields)

Recency reference: explicit access hint > tracked `last_accessed_at`
(new additive catalogue column) > `registered_at` > `created_at` >
date bounds; nothing usable ⇒ keep current tier.

Rule precedence (first match wins): hard-cold artifact types
(spool-archive/backup/document/…) and doc names → COLD; hard-hot
(ledger/current-state/active) → HOT; provider snapshots idle past the
warm window → COLD (recent → WARM); completed experiments → COLD (recent
→ WARM); large (≥1 GiB) but recent → WARM bounded retrieval cache; recent
gold/features/models → HOT; idle > 90d → COLD; default WARM. S1
critical/exceeded pressure sheds boundary entries one tier colder
(hard-hot never shed). Per-tier budget overage demotes the idlest
non-hard entries one tier; COLD overage is reported, never demoted.

Tier budgets derive from S1 category caps by explicit partition of the
100 GiB total (`PlacementConfig.for_categories`, mirrored in the new
`placement:` block of `configs/storage.yaml`): HOT = spool+ledgers
(32 GiB), WARM = lake+artifacts (40 GiB), COLD = backups+evidence
(28 GiB).

No flapping: demotion requires idle past the crossed tier boundary +
3d hysteresis, promotion requires idle inside boundary − 3d, and every
change requires 48h dwell in the current tier (dwell read from the
decision log). Re-applying the same `plan_id` is a no-op
(`UNIQUE(plan_id, sha256, version)`).

## Tests (synthetic)

`tests/data/test_storage_placement.py` — 19 passed: rule precedence
(hard cold/hot, docs, provider snapshots, completed experiments, large
cache), hot/warm recency, unknown-recency keep, hysteresis blocks
borderline demotion/promotion, min-age-in-tier blocks hard rules,
budget projection + demotion, pressure shedding, access-hint override,
S1→tier budget derivation, real `storage.yaml` loads for both S1 and S7,
dry-run purity (catalogue untouched), apply idempotency + no-flap
re-plan + source file bytes unchanged, `record_access` persistence,
legacy snapshot (pre-`last_accessed_at`) import.

Run with the S3/S1 suites: **62 passed**, ruff clean. Env:
`CUDA_VISIBLE_DEVICES="" OMP_NUM_THREADS=1 MKL_NUM_THREADS=1
OPENBLAS_NUM_THREADS=1 nice -n 15`.

## Evidence run (S3 DB copy, source untouched)

Source: `/tmp/omp-storage-s3-evidence/catalogue.sqlite3` (469 rows, all
warm, 6,572,224 bytes), SHA-256
`a93aa803…e990` before **and** after. All work ran on a copy in
`/tmp/omp-storage-s7-evidence/`; no `source_path` file was written.

| Leg | now | plan_id | moves | result |
|---|---|---|---|---|
| dry-run at registration | 2026-12-29T22:00Z | `f19d0cf4afe823b6` | 0 / 469 keep | all default-warm; projected warm 6,572,224 B vs 40 GiB budget |
| dry-run, future-clock scenario | 2027-04-05T00:00Z | `1a628cb705708cec` | 469 | all idle_cold; projected cold 6,572,224 B vs 28 GiB budget |
| apply (copy only) | same | `1a628cb705708cec` | 469 updated, 469 logged | copy tiers: cold=469 |
| re-plan same instant | same | `424313755d5493c0` | 0 / 469 keep | no flap |

The future-clock leg is a labelled synthetic-clock scenario over real
catalogue rows (~97d after registration), not a claim about real access
recency. Full hashes/counts: `storage-s7-placement-2026-12-29.json`.
