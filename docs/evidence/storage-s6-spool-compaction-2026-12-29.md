# Storage S6 — spool compaction: evidence (2026-12-29)

Base: `origin/main` @ `bcf9458` (Merge PR #434, storage S5). Branch `omp/storage-s6-compact`.
Real apply was **not** run: dry-run report only in this slice.

## What landed

| Piece | Path |
|---|---|
| Compaction library | `src/advisorai/collectors/compaction.py` — `scan_spool_files` (sealed-age guard, session+UTC-day grouping, per-file SHA-256/bytes/rows/first+last-line hashes in one streaming pass), `estimate_compression` (gzip ratio measured in-memory on the largest samples), `compact_group`/`apply_compaction` (temp write → fsync → rename → fsync dir → re-open + verify → exclusive manifest write + fsync → per-source unchanged re-check → unlink + fsynced `compaction-log.jsonl` line per removal), `verify_archive`, `find_archived_member_lines`. |
| Tool | `scripts/compact_spool.py` — dry-run by default (JSON report, writes nothing). `--apply` compacts groups; `--min-age-hours` (default 24), `--max-files` bounds scans for estimates, `--sample-files` sizes the ratio sample. |
| Reader compatibility | `RawHttpSpool` in `src/advisorai/collectors/sources.py` now also loads a compacted cycle file's records from its verified archive (discovery via `archive_dir_for(path)` + sibling manifest source-path match), merging by `message_id` with the plain file — existing `read()` callers (qualification scripts) keep working after a source is replaced by its archive. Appending after compaction recreates the plain file with only new records; reads merge both. |
| Tests | `tests/data/test_spool_compaction.py` (6 tests, synthetic `tmp_path` trees only) |

Format decision, checked against the lockfile: `zstandard` is **not** in
`pyproject.toml`/`uv.lock` (0 matches), and Python 3.12 has no stdlib
`compression.zstd`. The stdlib **gzip fallback** is therefore used
(`tar.gz` archives), and every manifest records `compression="gzip"`,
`requested_format="auto"`, `resolved_format="tar.gz"` and the fallback
note. Rollback = the archive itself: members are the exact source bytes,
named per-source in the manifest.

Safety properties, stated plainly:

- Only regular non-symlink files matching the pattern, ≥ min size, with
  mtime ≤ now − sealed-age guard (default 24 h) are eligible; future
  mtimes are ineligible. The live appendable spool is never touched.
- Grouping is by session (per-cycle `<run>/cycles/cycle-*/<source>/` maps
  to `<run>/<source>`) + UTC day of mtime; archives land in
  `<group-dir>/compacted/` so `RawHttpSpool` discovery stays bounded.
- Verification (archive SHA-256, exact member set, per-source
  SHA-256/bytes/rows/first+last-line hashes recomputed from the archive)
  gates source removal; failure keeps all sources intact and removes only
  the just-created archive. A source changed since scan (or during the
  write) aborts its group before any removal.

## Synthetic verification

```
30 passed in 0.52s   (tests/data/test_spool_compaction.py + test_spool_dedup.py + test_collectors.py)
ruff check: all checks passed (compaction.py, sources.py, compact_spool.py, tests)
```

Proven: round-trip equality through `RawHttpSpool.read()` after sources
are replaced by the archive (payloads identical); manifest completeness
(archive SHA-256/bytes, per-source SHA-256/bytes/rows/line hashes,
`removal_list`, fsynced `source_removed` log lines, positive reclaimable);
dry-run (library + CLI default) leaves the tree bit-identical and creates
no `compacted/` dirs; sealed-age guard skips young files
(`too_young_sealed_age_guard`) and future-mtime files (`future_mtime`);
simulated verification failure keeps both sources and leaves no archive
or manifest; a source mutated after scan aborts with `source_changed`
and nothing is removed.

## Real-spool dry-run (read-only, nice -n 15, CPU-only env, 22s wall)

Target: `/mnt/c/projects/advisorai-v3/artifacts/phase3/public-market-data-durable`
(main checkout, read-only), bounded `--max-files 120 --sample-files 5`:

```
files_scanned=120  eligible_files=120  eligible_bytes=599,944,169  groups=28  capped=true
sampled_bytes=116,724,638  sampled_compressed_bytes=6,657,000  compression_ratio=0.057032
projected_archive_bytes=34,215,812  projected_reclaimable_bytes=565,728,357
```

**Reclaimable estimate on the sampled sealed spool: ~565.7 MB of 599.9 MB
(94.3%)**, gzip ratio measured on the 5 largest sampled files. The largest
group (run `20260810T231500Z-two-hour-r2`, binance, 2026-08-10) merges 20
per-cycle files / 466.9 MB into one archive. Zero `compacted/` directories
were created by the dry-run (verified post-run).

Extrapolation, labelled as such: at the measured 0.057 ratio, the full
15.65 GB spool measured by S5 would project to ~14.8 GB reclaimable. That
is an extrapolation from a path-ordered sample of early runs, not a
full-spool measurement; depth-payload JSON dominates S5's per-cycle
files, so the lever is real, but the gated apply below must be preceded
by a fresh full dry-run.

Consequences:

- S5 proved the spool is content-unique (dedup reclaimable = 0); S6 is the
  lever that actually shrinks it: ~18× compression on measured samples
  against ~12.9 GB/day growth (inventory memo).
- No real compaction was applied in this slice. The machinery is proven
  on synthetic trees; real apply remains a gated operator action.

## Follow-on (gated, not done here)

```
nice -n 15 python scripts/compact_spool.py <sealed-spool-root> --json-out <report.json>   # full dry-run first
nice -n 15 python scripts/compact_spool.py <sealed-spool-root> --apply                     # only after review
```

Never against a spool still being appended to; the 24 h sealed-age guard
is the default protection, not a substitute for pointing at sealed runs.
