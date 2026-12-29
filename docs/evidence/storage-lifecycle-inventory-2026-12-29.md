# Storage lifecycle inventory — what exists, what works, gaps vs the tiered target

Date: 2026-12-29 · Base: `origin/main` @ `672262d` (Merge PR #427) · Read-only inspection; no code, config, or data was changed.
Method: source/test search in the worktree plus bounded `nice -n 15` `du`/`find` measurement of the main checkout (`/mnt/c/projects/advisorai-v3`). No secrets were opened; the rclone section is from code, tests, runbook, and recorded evidence only.

## 1. What exists today

### 1.1 Cold archive (rclone-crypt): a qualified-boundary adapter, not a running lifecycle

| Piece | Path | Shape |
|---|---|---|
| Port | `src/advisorai/ports.py:1000-1034` | `ArchiveObject{key, content_hash(64-hex), size_bytes, encrypted}`; `ArchiveBackend` protocol `put/get/verify`. Local data/ledgers stay authoritative. |
| Adapter | `src/advisorai/archive/rclone.py` (314 lines) | `RcloneCryptBackend`: `rclone copyto` up/down via temp files, safe-key validation (relative POSIX, no `..`), SHA-256 returned on `put`, `verify()` = restore + size + hash compare. `RcloneArchiveConfig.from_resolver()` builds config from exactly the `ARCHIVE_RCLONE` credential scope (`src/advisorai/config/secrets.py:192`): `RCLONE_CONFIG`, `RCLONE_CONFIG_PASS`, and either singular `RCLONE_REMOTE`/`RCLONE_CRYPT_REMOTE` (one-provider fixtures) or the suffixed `_A`/`_B` pairs (two-provider gate; mixing refused). Process env is minimal (`PATH`, `LANG=C`, the two rclone vars); provider output is captured and classified (`timeout`, `rclone_not_installed`, `provider_command_failed`, …) into a sanitized `RcloneCommandError` — never persisted. Optional bounded per-operation `timeout_seconds`. |
| Automation | `src/advisorai/expansion/archive.py` (110 lines) | `ArchiveAutomation.archive(key, payload)`: `put`+`verify` on every backend, then independent `get`+hash on every backend; `ArchiveVerification.passed` requires ≥2 distinct providers, all uploads and restores verified, no reasons. Optionally appends an `archive_verification_recorded` ledger event (incident namespace, idempotent key `archive:<key>:<hash>`) to `SqliteLedgers`. |
| Qualification | `scripts/qualify_rclone_archive.py` (622 lines), `docs/runbooks/rclone-archive-qualification.md` (schema `advisorai.phase0.rclone-crypt-two-provider-qualification.v1`) | Explicit `--real` opt-in; without it, zero network calls. Fresh nonce payload; per provider: raw `lsf --recursive` before/after (bounded timeout, plaintext filename must not appear), crypt upload/restore, three-way SHA equality, canonical `ArchiveAutomation`, and failure drills (provider-A-down/B-restorable, B-down/A-restorable, interrupted-copy retry, checksum mismatch, corrupted local restore). Immutable hashed evidence dir. Missing scoped config ⇒ `PENDING_OPERATOR_ACTION`, exit path recorded, no provider output. |
| Tests | `tests/expansion/test_rclone.py` (5 tests: key safety, A/B config, singular compat, ambiguous-config rejection, sanitized failures), `tests/phase0/test_rclone_qualification.py` (raw-listing timeout + sanitization), `tests/expansion/test_controlled_expansion.py:203-230` (two-provider pass, single-provider fails, ledger recording) | Fixture/runner-level only; the real-runner path is exercised by the qualification script, not unit tests. |
| Config | `configs/v3_core.yaml:47-49` | `storage.active: local_parquet_duckdb_sqlite`, `storage.archive: manual_tested_rclone_crypt`. `configs/resources/envelopes.yaml` gives the `archive` profile a 6.5 GiB RAM ceiling, no GPU. |

**Production callers: none.** `ArchiveAutomation`/`RcloneCryptBackend` are instantiated only by the qualification script, the Phase-0 bake-off fixture runner (`scripts/run_phase0_component_bakeoff.py`, in-memory fake runner, `real_rclone_invoked: False`), and tests. There is no scheduler, worker, queue, or incremental driver. This matches the recorded posture everywhere (`docs/plans/status.md`, `gate-matrix.md`, `continuation-checkpoint.md`): *archive/rclone remains externally deferred and untouched*; architecture §12 admits only "manual/tested rclone-crypt restore before automation."

### 1.2 The Provider B qualification failure (record)

Fresh controlled run `artifacts/phase0/rclone-crypt-qualification/20260810T152950.120379Z` (immutable, gitignored evidence dir; hashes preserved in docs):

- Independent Provider A **and** Provider B crypt uploads and restores passed; source SHA-256 == A restored == B restored.
- All injected/real failure-recovery drills passed.
- Provider A raw-layer enumeration passed (one new opaque object, no plaintext key).
- **Provider B raw-layer *recursive* enumeration (`rclone lsf --recursive` on the raw remote) returned a sanitized provider command failure.** Output is classified in memory and discarded by design, so the precise provider-side cause is not recorded — only the classification.
- Consequence, recorded identically in `docs/runbooks/rclone-archive-qualification.md` ("Latest measured state"), `docs/plans/status.md:1703-1719`, `docs/plans/gate-matrix.md:1053,1226-1234`, and `docs/plans/continuation-checkpoint.md:1447-1453,1600-1607`: root is **failed/quarantined**, gate status `EXTERNALLY MEASURED / PARTIAL / NOT QUALIFIED`, archive gate **closed**. Required next step per the checkpoint: *"Resolve the reviewed Provider B raw listing, then run a fresh explicit qualification. The manual provider copy statement is not admission evidence."*
- One code fix already landed from this: the raw listing now carries the same bounded per-operation timeout as crypt operations (`tests/phase0/test_rclone_qualification.py` regression), without converting an incomplete listing into a pass.

So the failure is narrow and specific: the *raw-layer backing check* for Provider B, not upload, encryption, restore, or hashing on either provider.

### 1.3 Local data lake: immutable, content-addressed, manifest-verified (the working core)

`src/advisorai/lake/storage.py` (329 lines), `DataLake(root)`:

- **Layout:** `<root>/<tier>/<dataset>/date=<first_available_at UTC date>/<content_hash>.parquet` plus sibling `<content_hash>.manifest.json`. Tiers are Bronze/Silver/Gold (`ArtifactTier`, `src/advisorai/contracts/core.py:161`).
- **Write:** `write_bronze` (exact raw payload row + source family/origin/availability/ingestion/parser metadata; naive or out-of-order timestamps refused) and `write_observations` (Silver/Gold only, duplicate observation IDs refused). Content hash = SHA-256 of canonical JSON rows; artifact ID is a stable `uuid5` of the hash. Parquet written with **zstd compression** to a temp file then hard-linked into place (exclusive); manifest written `xb` + fsync. Re-writing identical content verifies and returns the existing artifact — never overwrites. Identical content therefore deduplicates *within the lake by construction* (same hash ⇒ same path).
- **Read:** `read_rows`/`read_manifest` verify manifest metadata, row count, and content hash before admission; path escape from the lake root is refused.
- **Query:** `src/advisorai/lake/query.py` `LakeQuery` — in-memory DuckDB, SELECT/WITH only, mutation keywords refused, remote URLs refused, every referenced path must resolve under the lake root; Polars `scan_parquet` with the same root check.
- **Snapshots (PIT):** `src/advisorai/lake/point_in_time.py` `SnapshotBuilder` refuses any observation/artifact available after the `as_of` cutoff.
- **Tests:** `tests/data/test_immutable_lake.py` (deterministic content-addressed rebuild, corruption detection on read, Silver write, naive-timestamp refusal), `tests/data/test_lake_query.py` (read-only enforcement). Rebuild drills: `scripts/run_phase1_local_rebuild.py`, `recovery/rebuild.py`.
- **Production writers:** none in `src/` call `write_bronze`/`write_observations` — only rebuild/bake-off scripts and tests. Collectors normalize to `PointInTimeObservation`s and spool raw (`RawHttpSpool`, crash-safe append-only JSONL with hash-conflict refusal, `src/advisorai/collectors/sources.py:176`) but no lake write is wired on the hot path yet.

### 1.4 Ledgers and other persistent stores (SQLite is the existing catalogue substrate)

- `src/advisorai/ledger/sqlite.py` `SqliteLedgers` — one SQLite **WAL** DB, separate namespaces (incl. the incident namespace `ArchiveAutomation` writes to), idempotent append; `src/advisorai/ledger/outbox.py` — same pattern for the event outbox (`EventBusPort` default).
- `src/advisorai/research/registry.py` `ResearchRegistry` — SQLite WAL, content-hash-unique append-only records with lineage links; the closest existing "searchable catalogue" pattern (projection ≠ truth is already its stated doctrine).
- `src/advisorai/config/bundles.py` `ConfigBundleStore` — content-addressed config bundles with activate/rollback; `src/advisorai/session/backups.py` `OwnerStateBackupStore` — whole-state backup manifests with per-file SHA-256, SQLite integrity checks, verified restore (the existing restore-drill pattern).
- Resource admission: `src/advisorai/resources/governor.py` samples **RAM and GPU only** (`PsutilMetricsProbe`: `psutil.virtual_memory` + `nvidia-smi`); there is no disk probe anywhere in `src/`. `configs/resources/envelopes.yaml` budgets RAM/GPU per profile, nothing disk-shaped.
- The one bounded cache with eviction in the tree: `src/advisorai/gateway/prompt_cache.py:608` — `max_bytes` (default 10 MB) FIFO rotation dropping oldest lines. Nothing equivalent protects/expires lake or spool storage.
- GitHub Actions artifact retention (`retention-days: 90/365` in two workflows) is the only retention policy in the repo, and it governs CI artifacts, not local data.
- Architecture authority: ADR 0002 (`docs/decisions/0002-local-data-and-resource-authority.md`) + architecture §4.2 — tiers Live spool / Bronze / Silver / Gold / Ledgers / Query / Cold(rclone-crypt); "Plain manifest-managed Parquet is the baseline. DuckLake is admitted only if its measured catalog/versioning value exceeds its operational cost." Phase 0 already ran that comparison and **rejected DuckLake** (`docs/plans/gate-matrix.md:1051`: snapshot/reopen worked, but a second catalog added footprint and relocation complexity without enough value). Any catalogue work must therefore be a rebuildable projection over the manifests (SQLite), not a second store of record — consistent with `ResearchRegistry` doctrine.

### 1.5 Storage vocabulary mismatch to resolve in design

The target tiering (HOT/WARM/COLD) does not exist as names in code. Today's mapping is: **HOT** ≈ live spool (`RawHttpSpool`) + ledgers + active lake partitions; **WARM** ≈ closed Bronze/Silver/Gold partitions (immutable, manifest-managed — but nothing marks a partition "closed" or moves it); **COLD** ≈ rclone-crypt bundles (adapter exists, lifecycle does not). Bronze/Silver/Gold is a *processing* tiering (raw → normalized → frozen), orthogonal to the *placement* tiering (hot → warm → cold). The slice plan below keeps both axes and adds placement as manifest metadata, not a rename.

## 2. Measured footprint (grounds the 100 GiB budget)

Measured 2026-12-29 in `/mnt/c/projects/advisorai-v3` (`nice -n 15 du/find`, read-only). Caveat: that checkout is on a recovery branch and `var/` there is not the live state root — figures are a floor for one checkout, not cluster truth. A separate inventory of the actual state dir (`ADVISORAI_STATE_DIR`, default `var/advisorai`) is slice S0.

| Path | Size | Note |
|---|---|---|
| Filesystem `C:\` (`/mnt/c`) | **925 GiB total, 911 GiB used, 14 GiB available (99%)** | The repo lives on a functionally full disk. A 100 GiB budget cannot be placed here today. |
| `/tmp` (`/dev/sdd`) | 1007 GiB total, 726 GiB available (25%) | The only local filesystem that could host a 100 GiB HOT/WARM tier without new hardware. |
| `artifacts/phase3` | **15 GiB** (5,494 `.jsonl`, 211 `.json`, 5,759 files) | Almost all of it one subsystem, below. |
| `artifacts/phase3/public-market-data-durable` | 15 GiB | Four-hour runs r5/r6/r7 ≈ 2.9–3.1 GiB each; two-hour runs ≈ 1.3–1.5 GiB. |
| `artifacts/phase4` / `phase0` / `phase2` | 125 MiB / 6.3 MiB / 2.3 MiB | Evidence-sized, not lifecycle-sized. |
| `var` (this checkout) | 516 KiB; `ledgers.sqlite3` 88 KiB | Live state root not measured here (see caveat). |
| Lake parquet in `var`+`artifacts` | 6 `.parquet` + 6 manifests total | The lake is barely populated; almost all bytes are collector spool/evidence JSONL, not lake partitions. |

Two measured facts drive the design:

1. **Growth rate.** A 4-hour durable collection run writes ≈ 3 GiB of mostly `raw-http.jsonl`. Continuous collection ⇒ ≈ 18 GiB/day ⇒ a 100 GiB budget fills in **≈ 5–6 days**; even a 12 h/day duty cycle fills it in under two weeks. Budget, per-category caps, and pressure/refusal behavior are not optional garnish — without them the durable collector exhausts the disk on its own. (And on `C:` with 14 GiB free, ≈ 18 collection-hours from full.)
2. **Duplication.** The largest files are per-cycle `raw-http.jsonl` copies of identical size (23,345,142 / 23,345,138 bytes repeated across cycles within a run) — the spool re-persists the same snapshot each cycle. Content-addressed dedup at the spool/artifact layer would cut this subsystem's footprint by an order of magnitude before any cold tiering matters. The lake already dedups by hash; the spool and evidence writers do not.

## 3. Gap map vs the target tiered architecture

Verdicts: **EXISTS** (implemented + tested) · **PARTIAL** (primitive exists, lifecycle missing) · **MISSING**.

| Target capability | Verdict | Evidence / gap |
|---|---|---|
| HOT/WARM/COLD placement tiers | PARTIAL | Bronze/Silver/Gold + spool + rclone adapter exist as separate mechanisms (§1.5), but no placement metadata, no partition closing, no movement between tiers, no HOT/WARM/COLD vocabulary in code or config. |
| 100 GiB configurable budget | MISSING | No disk budget anywhere. `configs/v3_core.yaml` storage block is two strings; envelopes budget RAM/GPU only. Measured §2 shows why this is urgent. |
| Per-category budgets (lake/spool/artifacts/ledgers/backups/evidence) | MISSING | No categories, no accounting, no refusals tied to size. |
| Free-space reserve | MISSING | `C:` is at 14 GiB free with no guard; nothing reads `disk_usage`. |
| Pressure detection | MISSING | `PsutilMetricsProbe` measures RAM/GPU only (`resources/governor.py:104-139`); `ResourceGovernor` has no disk input, no pressure states, no shedding for storage. |
| Content-addressed dedup | PARTIAL | Lake: yes, by hash-path construction (§1.3). Spool/evidence/artifact writers: no — measured identical 23.3 MB copies per cycle (§2). Archive keys are caller-chosen, not content-derived. |
| Compression / immutable partitioning | EXISTS (lake) / MISSING (spool) | Lake: zstd Parquet, `date=` partitioned, exclusive-create, verified-on-read. Spool: append-only JSONL, uncompressed, no partition/close concept. |
| Incremental archival | MISSING | `ArchiveAutomation` uploads a whole duck-typed payload per call; no diff against what is already archived, no partition bundling, no "already archived at hash X" index. The ledger event it optionally writes is the seed of such an index but nothing reads it. |
| On-demand retrieval | PARTIAL | `RcloneCryptBackend.get` + `verify` work synchronously and whole-payload (`bytes` in RAM). No cache admission, no streaming/range, no retrieval budget, no materialization into the lake. |
| Bounded cache + eviction + reader protection | MISSING (for data) | Only the prompt-cache FIFO exists (§1.4). No lake/spool cache, no pin/refcount so eviction cannot unlink a file under an active reader (the lake's verify-on-read assumes stable files). |
| Transfer queue with retry/backoff/resume | MISSING | `put` is one synchronous `copyto` with a timeout; no queue, no retry, no resume. (Retry/backoff *patterns* exist elsewhere — `gateway/free_route.py` backoff steps, `integrations/http.py` exponential retry — but nothing applies them to transfers.) Rclone `copyto` has no resume; resume must come from idempotent re-upload of immutable, content-addressed bundles (§4, S7/S8). |
| Post-upload + restore integrity | EXISTS (performed at qualification) | `ArchiveAutomation` does upload-verify + restore-verify + hash equality on every call; the qualification script adds raw-layer checks and drills. Missing only as a *periodic* drill over already-archived objects (nothing re-verifies old bundles). |
| Searchable catalogue (SQLite or existing) | PARTIAL | No lake catalogue: discovery today means walking `<tier>/<dataset>/date=*/` and reading manifests. SQLite catalogue *patterns* exist (`ResearchRegistry`, ledgers) and DuckLake was measured and rejected (gate-matrix:1051) — a rebuildable SQLite projection over manifests is the compliant shape, unbuilt. |
| Catalogue snapshots / manifests | PARTIAL | Per-artifact manifests exist and are hashed/verified. No whole-catalogue snapshot, export, or rebuild-verify artifact (cf. `OwnerStateBackupStore` for ledgers). |
| Usage metrics / forecasts / alerts | MISSING | No per-category accounting, no growth-rate estimation, no threshold alerts (the notification machinery in `governance/notifications.py` exists but nothing feeds it storage signals). |

Net: the **primitives are unusually good** (immutable lake with verified reads, two-provider-verified crypt archive, WAL ledgers, backup/restore store, sanitized failure taxonomy) and the **lifecycle is absent** (no budgets, no placement, no movement, no queue, no catalogue, no metrics). This is a wiring-and-policy build, not a rewrite. Nothing below replaces the lake, the manifests, or `ArchiveBackend`.

## 4. Slice decomposition (each ≤ 1 agent slice; dependencies noted)

Order is dependency-driven; S0–S2 are the safety floor and should land before any continuous-collection growth. "Slice" = one module/config surface + its tests, reviewable alone.

| # | Slice | Scope (files) | Depends on |
|---|---|---|---|
| S0 | **State-dir inventory tool** (read-only) | `scripts/inventory_storage.py`: walks a given state root, emits per-category bytes/file-counts/largest-files + per-hash duplicate groups (the §2 measurement, reproducible on the real `ADVISORAI_STATE_DIR`). Read-only by construction. | — |
| S1 | **Storage budget policy** | `src/advisorai/resources/storage_budget.py` + `configs/storage.yaml`: total budget (default 100 GiB, configurable), per-category caps (lake/spool/artifacts/ledgers/backups/evidence), free-space reserve floor; pure decision function `admit(category, bytes) -> ok/refuse+reason`, fail-closed. No I/O beyond config load. | S0 (category names/sizes) |
| S2 | **Pressure detection** | Extend `PsutilMetricsProbe` with `shutil.disk_usage` → `MeasuredResources.disk_free_bytes`; governor admission refuses storage-writing workloads under pressure (reserve breached) and sheds optional work first, mirroring existing load-shedding. Critical ledger writes are never shed (ADR 0002). | S1 |
| S3 | **Lake catalogue (SQLite projection)** | `src/advisorai/lake/catalogue.py`: rebuildable SQLite index over `*.manifest.json` (hash, tier, dataset, date partition, bytes, first_available_at) following the `ResearchRegistry` WAL/idempotent pattern; manifests remain truth, catalogue rebuild-from-manifests is a tested operation; queries route through it, falling back to walk when absent. Explicitly *not* DuckLake (§1.4). | — (can run parallel with S1) |
| S4 | **Catalogue snapshots** | Export/import of the catalogue as canonical hashed JSON (reuse `DatasetManifest`-style canonicalization + exclusive-create immutable write, as in `qualify_rclone_archive.py:_write_immutable_evidence`); snapshot-then-rebuild-verify drill mirroring `OwnerStateBackupStore.verify/restore`. | S3 |
| S5 | **Spool/evidence dedup** | Content-addressed blob store for `RawHttpSpool` payloads and cycle artifacts: identical bytes stored once (hash name), spool rows reference hashes; the measured 23.3 MB-per-cycle repeats collapse. Keep crash-safety (write-temp-then-link) and conflict-refusal semantics of the spool. | S0 (duplicate groups) |
| S6 | **Partition closing + compression for spool** | Sealed-run compaction: closed spool segments → zstd Parquet (or zstd JSONL) under the lake layout with a manifest; only sealed segments are compactable, active segment never touched. This is the architecture's named `data-writer` "bounded compaction" (§10.1) that does not exist yet. | S5 (dedup first, then compact), S3 preferred |
| S7 | **Placement tiers (HOT/WARM/COLD metadata)** | Add placement + `closed_at`/archive-state fields to manifest/catalogue records (additive, backward-compatible reads); policy function maps tier/dataset/age/size → placement; no data moves in this slice — metadata only. Resolves §1.5 vocabulary gap. | S3 |
| S8 | **Incremental archival planner** | Given catalogue + archive ledger index, compute the set of closed partitions/bundles whose content hash is not yet archived on both providers; bundle per partition (manifest + parquet → single payload with content-derived key). Pure planner + tests over fixtures; no network. | S7, S3 |
| S9 | **Transfer queue (retry/backoff/resume)** | SQLite-backed queue in the ledger/outbox style (`src/advisorai/ledger/` pattern): jobs = (key, hash, provider), states queued→uploading→verifying→done/failed, bounded attempts with exponential backoff+jitter (reuse `free_route` backoff shape), per-op timeout via existing `timeout_seconds`. Resume = idempotent re-`put` of the same content-addressed bundle (safe: same key+hash); a partially uploaded object is detected by verify-failure and re-sent. Worker drives existing `RcloneCryptBackend` unchanged. | S8 |
| S10 | **Bounded retrieval cache with reader protection** | `src/advisorai/lake/retrieval_cache.py`: on-demand `get` from cold → admitted into a size-bounded local cache (per S1 category cap) with pin/refcount handles; eviction (LRU) skips pinned entries and fails closed (refuses admission) rather than evicting under a reader; hash verified before a cached copy is handed out. Generalizes the prompt-cache FIFO pattern, with pins. | S1, S9 (retrieval path) |
| S11 | **Periodic integrity drills** | Verify-only mode for archived bundles: sample/all objects → restore to temp → hash compare → ledger event; scheduled/manual runner script extending the qualification script's drill set, no uploads. Also re-verifies lake manifests against S3 catalogue. | S9 (index), S3 |
| S12 | **Usage metrics, forecast, alerts** | Daily per-category usage events appended to ledgers (bytes, growth rate from S0-style walks embedded as a recorder); pure forecast fn (days-to-budget / days-to-reserve at current rate — §2's arithmetic as code); threshold alerts through existing `governance/notifications.py` dedup machinery. | S1, S2 |
| S13 | **Provider B raw-listing resolution** (operator-action + small code) | Diagnose why recursive `lsf` fails on Provider B raw remote while crypt listing/copy works (suspects: provider listing limits/pagination on recursive walks, timeout already bounded — next lever is a bounded non-recursive/shallow listing variant in the qualification script with the same opaque-object/no-plaintext assertions, then a fresh explicit `--real` qualification run). **No gate credit until a fresh passing root exists**; fixture work can proceed without provider access, the real run needs the operator. Blocks any claim that COLD is qualified, not the local slices above. | Operator (scoped `ARCHIVE_RCLONE` config), S11 shape |
| S14 | **Retention policy enforcement** | Config-declared retention per category (age/size, sealed-only), executed only on closed partitions/segments, every deletion ledger-recorded with hash before unlink; fail-closed on any doubt (unknown placement, pinned, unarchived-and-required). Deliberately last: retention before S5–S9 exist would delete the only copies. | S5, S6, S7, S9 |

Dependency spine: **S0 → S1 → S2** (safety floor) · **S3 → S4, S7 → S8 → S9 → S10/S11** (lifecycle) · **S5 → S6 → S14** (spool economics) · **S12** after S1/S2 · **S13** parallel, operator-gated.

## 5. Explicit non-goals / preserved decisions

- No DuckLake (measured and rejected, gate-matrix:1051); no second store of record — catalogue is a projection, manifests remain truth.
- No change to `ArchiveBackend`/`RcloneCryptBackend` semantics; all lifecycle slices sit above the existing port.
- Local lake + ledgers remain authoritative; cloud remotes never become compute truth (ADR 0002, runbook).
- Provider B failure is **not** waived, retried-until-green, or redescribed: until S13 produces a fresh passing root, COLD archival stays `NOT QUALIFIED` and S9's real queue must not be pointed at production data.
- 100 GiB is a *budget*, not a placement: with `C:` at 14 GiB free, HOT/WARM placement needs the `/dev/sdd` filesystem or parameter reduction from S0's real-state-dir numbers before S1's defaults are tuned.
