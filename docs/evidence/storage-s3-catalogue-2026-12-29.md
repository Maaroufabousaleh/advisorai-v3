# Storage S3 catalogue — evidence (2026-12-29)

Slice: SQLite storage catalogue (`src/advisorai/lake/catalogue.py`, CLI
`scripts/storage_catalogue.py`) per inventory memo
`docs/evidence/storage-lifecycle-inventory-2026-12-29.md` S3+S4 (inventory
branch `omp/storage-inventory` @ `cc65ed6`; S7 placement tier included as
the `tier` axis). Base: `origin/main` @ `74cf818` (branch
`omp/storage-s3-catalogue`, worktree `/tmp/omp-storage-s3`).

Shape: a *rebuildable projection* over existing assets. Manifests/files
remain truth — nothing is moved, copied, or deleted. Identity is
`(sha256, version)` (re-registering the same pair is a no-op; the same
checksum under a new version coexists). Stdlib `sqlite3`, WAL, following
the `ResearchRegistry` pattern. Placement `tier` (hot/warm/cold) is kept
separate from the lake processing tier (bronze/silver/gold).

Default DB location: `$ADVISORAI_STATE_DIR/catalogue.sqlite3`, else
`<repo>/var/advisorai/catalogue.sqlite3` (gitignored). This evidence run
used `/tmp/omp-storage-s3-evidence/catalogue.sqlite3` — the scanned roots
were never written to.

## Tests (synthetic, tmp DBs)

`tests/data/test_storage_catalogue.py` — 9 passed:
register/query-by-field, idempotent re-register, same-checksum/
different-version coexistence, date-overlap (incl. boundary), checksum
prefix (incl. bad-hex refusal), bad-checksum/tier rejection,
export/import round-trip + tamper refusal, rebuild-scan over a real
`DataLake` tree (manifest-pinned, artifact not double-counted, re-scan
idempotent, source tree untouched), symlink skip.

Run: `CUDA_VISIBLE_DEVICES="" OMP_NUM_THREADS=1 MKL_NUM_THREADS=1
OPENBLAS_NUM_THREADS=1 nice -n 15 python -m pytest
tests/data/test_storage_catalogue.py -q` → `9 passed`.

## Real read-only scan (main checkout, no writes to scanned roots)

| Root | registered | already present | manifest entries | file entries |
|---|---|---|---|---|
| `var/` | 5 | 2 | 0 | 7 |
| `artifacts/phase0/` | 446 | 39 | 4 | 481 |
| `docs/evidence/` | 18 | 0 | 0 | 18 |

Catalogue total: **469 rows**. The 4 phase0 lake manifests share one
content hash (`6caed2f6…1560`, bronze `native_market_messages`,
2026-08-08, 2399-byte parquet) → 1 catalogue row, demonstrating
idempotency on real data; parquet files pinned by a manifest are
recorded as `covered_by_manifest` skips. SQLite ledgers/sidecars are
skipped by suffix. `artifacts/phase3` (15 GiB spool) was deliberately
not hashed in this run.

Snapshot export (`/tmp/omp-storage-s3-evidence/snapshot.json`):
469 entries, `snapshot_sha256`
`a547b47d7357cc13e73a061584a021dc4e4064d4cfffab778ae7ea6c08301304`,
file SHA-256 `60ceed6dc13cdd1485c0ca648dae1fc90960caf3a11b13c8d038371646fd6659`.
Import into a fresh DB: `created=469, existing=0`. Tampered snapshots
are refused on hash mismatch (covered by test).
