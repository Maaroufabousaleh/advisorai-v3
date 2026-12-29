# Storage S4 catalogue snapshots — evidence (2026-12-29)

Slice: immutable catalogue snapshots + snapshot-then-rebuild-verify
drill (`src/advisorai/lake/catalogue.py`, drill script
`scripts/storage_catalogue_snapshot_drill.py`, CLI export/import in
`scripts/storage_catalogue.py`) per inventory memo
`docs/evidence/storage-lifecycle-inventory-2026-12-29.md` S4. Base:
`origin/main` @ `299f821` (branch `omp/storage-s4-snapshots`, worktree
`/tmp/omp-storage-s4`). JSON twin:
`storage-s4-catalogue-snapshots-2026-12-29.json`.

## What changed

- **Truly exclusive-create snapshot write.** S3's `export_snapshot`
  claimed exclusive-create but wrote a `.tmp` file and `os.replace`d
  it over any existing snapshot. It now uses
  `_write_immutable_bytes` — the `qualify_rclone_archive.py:
  _write_immutable_evidence` pattern (`open("xb")`, flush+fsync file,
  fsync parent dir) — and raises `CatalogueError` ("immutable snapshot
  already exists…") leaving the existing file byte-identical. The
  catalogue CLI `export`/`import` commands report the refusal as JSON
  with exit 1 instead of a traceback.
- **Drill** (`run_snapshot_drill` + script): export-or-verify snapshot
  → rebuild into a *fresh* DB (existing rebuilt path refused, never
  wiped) → verify row-count equality, per-entry `(sha256, version)`
  field equality (tickers included, as child rows), and query
  spot-checks (by sha256, checksum prefix, dataset name, and ticker
  when a ticker-bearing entry exists). Verdict `PASS` only with zero
  diffs; any mismatch is a named diff (`entry_mismatch: sha256=…
  version=… field=… source=… rebuilt=…`, `snapshot_sha256_mismatch: …`,
  missing/extra rows, spot-check diffs) and exit 1. An existing
  `--snapshot` path is verified as-is (tamper drill); a fresh path is
  exported immutably first. The optional `--report` is itself
  exclusive-create.

## Coverage — stated honestly

Snapshot schema v1 carries **entries only**. The drill therefore
verifies `catalogue_entries` + `catalogue_tickers` (via entry tickers;
import rebuilds the child rows). **`placement_decisions` and
`archive_events` are in the DB schema but not in the snapshot, are not
rebuilt, and are reported under `uncovered` with source counts** — a
`PASS` is entries+tickers equality, never full-DB equality. Extending
the snapshot schema to carry decisions/events is future work, not
claimed here.

## Tests (synthetic, tmp DBs)

`tests/data/test_storage_catalogue_snapshot_drill.py` — 6 new, all
passing together with the 9 existing S3 tests (15 passed):

- immutable refusal: second export to the same path raises and the
  original bytes are unchanged;
- drill PASS on a synthetic catalogue (3 entries, multi-version,
  tickers 2+1+0), rebuilt `query()` equals source, all 4 spot-checks
  ok;
- drill FAIL naming a tampered-but-rehashed row (diff names the
  sha256/version and the `dataset_name` field);
- drill FAIL on a stale-hash tampered snapshot
  (`snapshot_sha256_mismatch`, no rebuild attempted);
- drill refuses a pre-existing rebuilt DB path (never wipes);
- drill PASS with `archive_events` reported uncovered (count 1,
  `not_rebuilt` coverage), never silently claimed.

Adjacent: `test_storage_placement.py` + `test_storage_archival.py
-k snapshot` → 3 passed.

Run: `CUDA_VISIBLE_DEVICES="" OMP_NUM_THREADS=1 MKL_NUM_THREADS=1
OPENBLAS_NUM_THREADS=1 nice -n 15 python -m pytest
tests/data/test_storage_catalogue_snapshot_drill.py
tests/data/test_storage_catalogue.py -q` → `15 passed`.

## Drill run against a copy of the S3 evidence catalogue

Source was a read-only SQLite backup copy of
`/tmp/omp-storage-s3-evidence/catalogue.sqlite3`
(`/tmp/omp-storage-s4-evidence-drill/catalogue-copy.sqlite3`, 469
rows); no real catalogue DB was written. Drill (exit 0):

| Check | Result |
|---|---|
| verdict / mode | `PASS` / `export_then_rebuild` |
| rows source → rebuilt | 469 → 469 (`created=469`) |
| snapshot_sha256 | `89456e12…32432cf5` |
| snapshot file SHA-256 | `492016b0…b8c399bab` |
| spot-checks | by_sha256 1=1, by_checksum_prefix 1=1, by_dataset_name 5=5 |
| ticker rows | 0 = 0 (S3 scan set no tickers; by_ticker covered synthetically) |
| uncovered | placement_decisions 0, archive_events 0 |
| diffs | none |

Re-running the script against the same rebuilt path correctly fails
(`rebuilt_db_already_exists`, exit 1) — fresh paths only.
