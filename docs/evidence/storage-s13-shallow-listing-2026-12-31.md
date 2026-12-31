# Storage S13 — bounded shallow raw-listing fallback: evidence (2026-12-31)

Base: `origin/main` @ `7c2a31a` (Merge PR #450) plus owner decision packet
`8d50128`; branch `omp/owner-packet-2026-12-31`. This is the offline part of
S13 only (`storage-lifecycle-inventory-2026-12-29.md` §S13 and §1.2). No real
qualification run was performed; no provider network I/O, no provider access,
and no secrets were read.

The owner decision packet (`docs/runbooks/owner-decision-packet-2026-12-31.md`)
was corrected on this branch by `56ab6cd` (review fixes: P06 181-decision
timeline, hold evidence references, shallow listing command, S6 measured
dry-run numbers).

## What changed

| Piece | Path |
|---|---|
| Raw-listing modes | `scripts/qualify_rclone_archive.py`: recursive `rclone lsf --recursive` remains the default; new explicit `--raw-listing-mode shallow` fallback, with `--shallow-max-directories` (default 256) and `--shallow-max-depth` (default 8) ceilings. |
| Shallow traversal | Lists one directory per bounded `rclone lsf --max-depth 1 --format p` call (BFS over directories), joining relative paths to match the recursive listing shape. Every call uses the same `--timeout-seconds` per-operation timeout and scoped process environment as the recursive path. |
| Fail-closed completeness | A listing is usable only if every directory call succeeds, no call times out or returns nonzero, the directory/depth ceilings are not exceeded, and the root listing is nonempty. Empty subdirectories are valid and contribute zero entries (the walk continues); an empty root listing, failed/timed-out call, or budget/depth overrun fails closed. Failure classes are sanitized: `timeout`, `rclone_not_installed`, `process_error`, `provider_command_failed`, `empty_listing`, `listing_budget_exceeded`, `listing_depth_exceeded`, `invalid_listing_entry`, `invalid_shallow_bounds`; provider output is never emitted or persisted. |
| Same assertions | `_raw_result` applies the same opaque-object check (new object count > 0) and plaintext checks (source filename/key must not appear in raw paths) to both modes; an incomplete/empty/unchanged listing never passes. Evidence records `raw_listing_mode`, `raw_listing_bounds`, and per-provider raw-layer `mode`/`failure_class`. |
| Runbook | `docs/runbooks/rclone-archive-qualification.md` documents the explicit shallow fallback command and states it carries no gate credit until a fresh `--real` passing root exists. |
| Tests | `tests/phase0/test_rclone_qualification.py` (offline fake runner over a synthetic raw tree; no network). |

## Test matrix (offline, CPU-only serial env)

Command:

```bash
CUDA_VISIBLE_DEVICES="" OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 nice -n 15 \
  PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 PYTHONPATH=src:. \
  /mnt/c/projects/advisorai-v3/.venv/bin/python -m pytest \
  tests/phase0/test_rclone_qualification.py -q
```

Result: `11 passed in 25.51s` (after the empty-subdirectory follow-up).
`ruff check` on the changed script and test: `All checks passed!`.

| Case | Expected | Result |
|---|---|---|
| Recursive raw listing timeout + output sanitization (pre-existing) | recursive args, timeout passed, output parsed | passed |
| Recursive default / shallow explicit parser + invalid mode rejected | default `recursive`, shallow choice accepted, bogus rejected | passed |
| Fixture parity recursive vs shallow on synthetic nested tree | identical before/after sets and new-object delta; shallow calls use `--max-depth 1`, never `--recursive`, same timeout | passed |
| Shallow verifies opaque object without plaintext leak | `status=passed`, new object count 1, filename/key not exposed or serialized; leaks classified `plaintext_exposed` | passed |
| Shallow timeout / nonzero / missing binary / OSError | `entries=None`, sanitized `failure_class`, no provider stdout in result, `_raw_result` failed | passed |
| Incomplete shallow listing (depth ceiling, directory budget, mid-walk directory failure) | no partial set returned; `status=failed` | passed |
| Empty subdirectories alongside opaque objects | empty subdirs contribute zero entries, walk continues, tree still passes | passed |
| Empty root or unchanged listing | `empty_listing`, `no_new_object`; never passed | passed |

## What remains operator-gated

- A fresh explicit run with the scoped `ARCHIVE_RCLONE` configuration on the
  workstation holding `secrets.env`:
  `scripts/qualify_rclone_archive.py --real` (recursive default, or
  `--real --raw-listing-mode shallow` as the fallback for Provider B).
  This requires the operator; it was **not** run here.
- Fresh immutable root evidence is required; the earlier partial root
  `20260810T152950.120379Z` remains failed/quarantined and carries no gate
  credit.
- COLD archival stays `NOT QUALIFIED` until a fresh explicit `--real` root
  passes; fixture/offline parity does not close the gate.
