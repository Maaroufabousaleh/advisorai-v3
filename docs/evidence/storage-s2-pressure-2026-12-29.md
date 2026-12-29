# Storage S2 pressure detection — evidence (2026-12-29)

Slice: S2 pressure detection per inventory memo
(`docs/evidence/storage-lifecycle-inventory-2026-12-29.md`, S2 row), on the
S1 spine (`src/advisorai/resources/storage_budget.py`, `configs/storage.yaml`).
Governor seam only (`src/advisorai/resources/governor.py`): no writer-path
changes. Base: `origin/main` @ `5ec4665` (incl. S1, S10), branch
`omp/storage-s2-pressure`, worktree `/tmp/omp-storage-next`.

**Synthetic/fake volumes only. No real disk pressure was created.**
Fake `disk_usage` results are injected into `PsutilMetricsProbe`; the one
real-filesystem probe test reads a `tmp_path` volume read-only.

## Semantics

- **Probe**: `PsutilMetricsProbe(disk_path=None, disk_usage_fn=None)` samples
  `shutil.disk_usage` (injectable, S1 `usage_from_disk` shape) →
  `MeasuredResources.disk_free_bytes` / `disk_total_bytes` (default `None`
  for backward-compatible construction). Disk failures mirror the GPU
  probe: exception, malformed result, or impossible figures
  (`free > total`, negative, bool/non-int) yield `(None, None)` = unknown.
  `MeasuredResources` itself rejects negative/non-integer and
  `free > total` values. Disk fields are recorded in the existing
  `resource_measurement_recorded` ledger payload.
- **Budget wiring**: `ResourceGovernor(..., storage_budget=...)` (optional;
  `None` = pre-S2 behaviour). `storage_pressure(measured, incoming_bytes=0)`
  returns the S1 `StoragePressureReport` for the measured (optionally
  projected) free space. The S1 `enforcement_enabled` flag still governs
  refusal (shipped default warn-only): levels are always reported, refusal
  requires enforcement on.
- **Admission** (enforcement on, `_storage_rejection`, after concurrency):
  - Critical workloads (`CRITICAL_WORKLOADS`: account/order/fill state,
    reconciliation, risk, kill switch, critical raw-market persistence)
    are **never refused or shed for storage pressure, including unknown
    measurements and large declared writes** (ADR 0002) — checked first.
  - Storage-writing workloads (`STORAGE_WRITING_WORKLOADS` class set, or
    any request declaring `ResourceRequest.storage_bytes > 0`) are refused
    when the projected free space breaches the S1 reserve (level
    EXCEEDED), and fail closed when the disk measurement is unknown
    (mirrors GPU-unavailable refusal).
  - Optional shed-list workloads that do not write storage (e.g. browser)
    are refused under a breached reserve next — optional work sheds first,
    mirroring `load_shedding_candidates()` order.
  - Essential non-critical compute (e.g. CPU-bound without declared
    storage) is not refused for disk pressure.
  - WARNING/CRITICAL pressure bands report without refusing, matching S1
    `admit()` (refusal only on projected breach).
- **Shedding identification**: `storage_pressure_shed_candidates(measured?)`
  returns active leases to shed under EXCEEDED pressure in prescribed
  load-shedding order (optional first, then other non-critical
  storage-writing), critical leases excluded always. Like the existing
  shedding list it identifies only — it never releases leases itself.
  Returns `()` with no budget, unknown disk, or sub-EXCEEDED pressure.
- `ResourceRequest.storage_bytes` (validated non-negative int, forwarded
  by `admit_profile`) is the declared-write seam; no other writer path was
  touched.

## Tests (synthetic)

`tests/resources/test_storage_pressure.py` — 18 passed: injected-fake and
real-tmp probe population; unknown on raising/impossible/garbage
`disk_usage`; `MeasuredResources` disk validation; reserve-breach refusal
for storage-writing classes; projected-write refusal (11 GiB free − 2 GiB
write vs 10 GiB reserve); admission above reserve; essential compute not
refused; optional shed-first refusal; unknown-disk fail-closed for storage
writers only; warn-only S1 semantics preserved (EXCEEDED reported, admitted);
no-budget back-compat; pressure-level wiring OK→CRITICAL→EXCEEDED incl.
projection; **critical workloads never refused under breached reserve and
never refused with unknown disk (explicit ADR 0002 tests, all five critical
classes)**; shed-candidate ordering in prescribed sequence with critical
leases excluded and no auto-release; request validation.

Combined run: `tests/resources/test_storage_pressure.py
tests/resources/test_governor.py tests/resources/test_storage_budget.py` —
**63 passed**, ruff clean on changed files. Env:
`CUDA_VISIBLE_DEVICES="" OMP_NUM_THREADS=1 MKL_NUM_THREADS=1
OPENBLAS_NUM_THREADS=1 nice -n 15` (serial, CPU-only).

Full machine-readable evidence: `storage-s2-pressure-2026-12-29.json`.
