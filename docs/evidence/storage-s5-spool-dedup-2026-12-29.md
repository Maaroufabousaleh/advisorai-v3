# Storage S5 — spool dedup: evidence (2026-12-29)

Base: `origin/main` @ `5d88f32` (Merge PR #433, storage S0/S1). Branch `omp/storage-s5-dedup`.
Real apply was **not** run: zero replacements on real data in this slice.

## What landed

| Piece | Path |
|---|---|
| CAS write path | `src/advisorai/collectors/dedup.py` — `ContentAddressedStore.put_bytes/put_file`: identical bytes stored once under `objects/<sha[:2]>/<sha256>` (temp-write + fsync + exclusive hardlink), every reference appended to `manifest.jsonl` (refcount = lines per hash). A canonical object that re-hashes differently raises `DedupHashMismatch` — fail-closed, never overwritten. |
| Spool wiring | `RawHttpSpool(path, dedup_root=...)` in `src/advisorai/collectors/sources.py`: each *new* response payload is stored in the CAS before the spool line is written. Default off — existing callers unchanged. The per-file JSONL remains the provenance record; blobs dedup across spool files/cycles. |
| Tool | `scripts/dedup_spool.py` — dry-run by default (JSON report, writes nothing). `--apply` replaces duplicates with hardlinks to canonical only after re-hashing each file immediately before replacement + `(dev, ino, size, mtime_ns)` re-check; appends one JSONL manifest line per outcome (`path`, `sha256`, `canonical_path`, `inode_before/after`, `reason`); never deletes canonical; skips + reports cross-device and changed-during-run files. Scan groups by file size first and hashes only size-colliding files. |
| Tests | `tests/data/test_spool_dedup.py` (8 tests, synthetic `tmp_path` trees only) |

Safety property: live appendable spool files are never hardlinked by the tool
path (appending through one link would corrupt the other name). The tool is
for sealed files; the write path dedups at the payload-blob layer.

## Synthetic verification

```
49 passed in 1.90s   (tests/data/test_spool_dedup.py + test_collectors.py + test_transports.py)
```

Proven: identical copies collapse to one inode with contents intact and
canonical/differing files untouched; dry-run leaves inode+mtime+size snapshots
bit-identical; a file changed during the run is skipped
(`hash_changed_during_run`); a simulated cross-device duplicate is skipped
(`cross_device`); CAS stores identical bytes once with refcount recorded;
corrupted canonical objects fail closed on both write paths; two spool files
sharing a `dedup_root` store one blob object with refcount 2.

## Real-spool dry-run (read-only, nice -n 15, CPU-only env)

Target: `/mnt/c/projects/advisorai-v3/artifacts` (main checkout, read-only hashing).

```
files_scanned=3101  bytes_scanned=15,647,348,982  files_hashed=3044
duplicate_groups=0  duplicate_files=0  reclaimable_bytes=0   (4m17s wall)
```

**Reclaimable estimate on the real spool: 0 bytes at the whole-file level.**
The repeated 23,345,142-byte `raw-http.jsonl` files are *not* byte-identical —
identical size was inferred as duplication in the S0 inventory, and hashing
disproves it. Payload level agrees: two adjacent same-size files in run r5
(cycles 13 and 15, six records each, ~23.3 MB dominant depth payload per file)
share **no** `raw_sha256` — each cycle's snapshot genuinely differs. A
systematic 1-in-150 sample (21 files, 120 payloads, 105.8 MB) likewise found
zero duplicate payloads.

Consequences, stated plainly:

- Running `--apply` on today's spool would reclaim nothing; it was correctly
  not run. The gated follow-on is a no-op until a spool actually contains
  repeated bytes (e.g. identical bootstrap/config responses across cycles).
- The machinery's value now is (a) the write path: future identical payloads
  (retries across spool files, repeated qualification/bootstrap fetches) are
  stored once from the first write, and (b) a safe, audited tool whose
  dry-run settles the duplication question by hash instead of by size.
- The 15.65 GB phase3 footprint is real, growing, and *not* dedup-addressable.
  Compression/partition-closing (S6) and retention (S14) remain the levers;
  S5 does not shrink existing data.

## Follow-on (gated, not done here)

`scripts/dedup_spool.py <sealed-spool-root> --apply --manifest <path>` after a
fresh dry-run shows non-zero reclaimable bytes. Never against a spool that is
still being appended to.
