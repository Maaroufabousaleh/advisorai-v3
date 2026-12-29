# S14 — Retention deletion planner (dry-run only)

Slice: config-declared retention per category over sealed/closed entries,
producing a deterministic deletion *plan*. No executor exists in this
slice: nothing is unlinked, moved, or written. Destructive eviction is a
follow-on that needs explicit owner authorization; the plan hard-codes
`executor_authorized: false` and constructing a plan claiming otherwise
raises (`RetentionPlan.__post_init__`).

## What landed

- `src/advisorai/lake/retention.py` — pure planner (`plan_retention`,
  `plan_retention_for_catalogue` read-only over catalogue `query()` +
  `list_archive_events()`), mirroring the S8 archival planner's
  conventions (canonical-JSON manifest hash excluding `generated_at`,
  fail-closed on duplicate identities / malformed archive events).
- `retention:` block in `configs/storage.yaml` — extremely conservative
  defaults: only sealed `spool` payloads **strictly older than 30d** with
  verified archive proof may ever be planned; `lake`, `evidence`,
  `ledgers`, `backups`, `artifacts` are `retain_indefinitely`. A category
  with no rule is refused outright (fail-closed allowlist).
- `scripts/storage_retention.py` — read-only CLI: prints the plan JSON,
  refuses to create a missing catalogue DB, accepts sealed/pinned/category
  attestation JSON files. No execute mode.
- Tests: `tests/data/test_storage_retention.py` (21 tests, synthetic
  entries/files/DBs only).

## Eligibility (all must hold; each failure is an exclusion reason)

1. Known placement (resolved category is a known S1 category, tier known)
   — else `unknown_placement`.
2. Explicit rule for the category — else `no_retention_rule`;
   `retain_indefinitely` — else `retain_indefinitely`.
3. Sealed/closed by explicit caller attestation (the catalogue has no
   sealed column) — else `not_sealed`.
4. Not pinned/in-use (S10 pins are transient; caller snapshots them) —
   else `pinned_in_use`; source path present — else `missing_source_path`.
5. Archive proof: irreplaceable entries need ≥2 distinct providers with a
   verified event for the current sha256 under the content-derived archive
   key (floor, overrides any rule waiver) — else
   `irreplaceable_insufficient_verified_archives`; replaceable entries
   follow the rule's `require_verified_archive` — else `unarchived_required`.
   Unverified / wrong-key / changed-since-archive events never count.
6. Age/size rule hits: age strictly greater than `older_than_days`
   (exactly at threshold does not hit; unknown age excluded), size at
   least `min_size_bytes`; both declared ⇒ both must hit.

Each planned candidate lists path, sha256, bytes, verified archive proof
(provider events), and rule hits, plus a ledger-ready record
(`hash_before_unlink_sha256`, idempotency key
`storage-retention:<plan_id>:<sha256>:<version>`) for the future
authorized executor: re-hash before unlink, then append the deletion
event under the same key family. That protocol is designed here;
executing it is not.

## Evidence (synthetic only)

`storage-s14-retention-2026-12-29.json` is the CLI plan over a synthetic
catalogue (6 entries, tmp files, fixed `--now 2026-12-29T12:00:00+00:00`):
1 planned (`spool-old-planned`, sealed + 2 verified archives + 60d old),
5 excluded — one per reason (`retain_indefinitely`,
`irreplaceable_insufficient_verified_archives`, `not_sealed`,
`pinned_in_use`, `age_not_exceeded`). All synthetic files verified intact
after planning (zero deletions).

No real-spool read-only counts: no catalogue DB copy was available on
this host at planning time (`var/advisorai/catalogue.sqlite3` absent in
both the main checkout and this worktree), so this evidence is synthetic
only, stated rather than fabricated.

Verification commands (CPU-only, serial):
`pytest tests/data/test_storage_retention.py` → 21 passed; neighboring
storage suites (archival/placement/catalogue/budget/usage) → 96 passed.
