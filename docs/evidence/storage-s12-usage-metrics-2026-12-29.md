# Storage S12 — usage metrics, forecast, alerts (2026-12-29)

Base: `origin/main` incl. S2 (worktree `/tmp/omp-storage-s12`, branch
`omp/storage-s12-metrics`). Spec: inventory §4 S12 row
(`storage-lifecycle-inventory-2026-12-29.md`). CPU-only serial env
(`CUDA_VISIBLE_DEVICES="" OMP/MKL/OPENBLAS_NUM_THREADS=1 nice -n 15`)
for all test/evidence runs.

## What shipped

- **Recorder** — `src/advisorai/resources/storage_usage.py`:
  `record_from_state_root()` reuses the S0 walker (`walk_storage`,
  hashing off by default) and appends one `storage_usage_daily` event
  per (UTC day, category) to the existing `SqliteLedgers` under a new
  additive `storage` namespace (`storage_events` table). All six S1
  categories are emitted daily (0 when absent) plus any non-S1 category
  found (e.g. `other`). Idempotency key
  `storage-usage:<day>:<category>`: re-recording the identical snapshot
  returns the prior event; different bytes for a recorded day raise
  `IdempotencyConflict` — a daily snapshot is immutable, never silently
  overwritten.
- **Forecast** — pure `forecast_usage(samples, budget_bytes,
  reserve_bytes=...)`: endpoint (first-to-last) linear rate,
  `days_to_budget = (budget - current)/rate`,
  `days_to_reserve = (free - reserve)/rate`. Fewer than 2 samples (or
  no elapsed time) → `status="unknown"`, rate/days `None`, reason
  `insufficient_history:*` — never fabricated. Observed breaches
  (over budget / reserve already breached) report 0 days as a
  measurement, not a projection. `forecast_all()` covers every
  recorded category against its S1 cap plus a summed `total` series.
- **Alerts** — `StorageAlertManager` routes warn/critical projection
  crossings (`warn_days=30`, `critical_days=7` from the new
  `usage_metrics` block in `configs/storage.yaml`) through the existing
  `NotificationRouter` + `NotificationDeduplicator`. Alert identity is
  stable per (category, level) (figures live in the body only, so the
  governance dedup key is constant). Repeats within `dedup_window`
  (7 days) are suppressed by the manager; after the window the
  deduplicator entry is cleared so a renewed crossing delivers again;
  escalation warning → critical fires immediately.
- **CLI** — `scripts/storage_usage_metrics.py`: walk + record + print
  forecast JSON (`--dry-run` appends nothing).

## Tests (synthetic)

`tests/resources/test_storage_usage.py` (10 tests) plus affected suites:
**80 passed** (`tests/resources/ tests/ledger/test_audit.py
tests/data/test_ledgers.py`), ruff clean. Proven: per-day/category
idempotency (same snapshot → same event ids; next day new row; changed
bytes same day → conflict); exact forecast math (10→20 GiB over 2 days
= 5 GiB/day → 16.0 days to 100 GiB, 8.0 days to reserve); 1 sample →
explicit unknown with no days; flat series → `not_growing`; alert
delivery via a fake channel through the real router (first crossing
delivered, repeat inside window suppressed, escalation immediate,
renewed crossing after window delivered again).

## Real-state evidence run

One bounded read-only walk (hashing off, `nice -n 15`, ~220 s over the
WSL `/mnt/c` mount) of `/mnt/c/projects/advisorai-v3/artifacts` via the
CLI into a throwaway ledger (`/tmp/s12-evidence/ledgers.sqlite3`, not
committed). 7 `storage_usage_daily` events recorded for 2026-12-29;
figures match S01 exactly (total 15,955,675,474 B; spool
15,647,348,982 B ≈ 48.6% of the 30 GiB spool cap; total ≈ 14.9% of the
100 GiB budget). The S12 forecast itself is honestly **`unknown`**
(one recorded day — insufficient history); it becomes projected once a
second daily sample exists.

Scenario only (NOT the S12 forecast): at the inventory §2 planning
rate for continuous durable collection (~18 GiB/day), the spool's
remaining headroom lasts ≈0.9 days and the total budget ≈4.7 days —
which is why the daily recorder matters before continuous collection
resumes. Full machine-readable evidence: `storage-s12-usage-metrics-2026-12-29.json`.
