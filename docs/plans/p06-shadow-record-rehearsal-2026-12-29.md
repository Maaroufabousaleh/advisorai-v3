# P06 shadow-record rehearsal — evidence (2026-12-29)

Rehearsal only: no arming, no daemon, no network, no inference, no live
orders. Owner arming of the forward window remains owner-only and is
unchanged by this note. Nothing here is a forward-window, backdating, or
readiness claim; the recorded dates are the script's deterministic
March-2024 fixture.

## Subject

- Worktree/branch: `/tmp/omp-p06-rehearse` on `omp/p06-rehearsal` at
  `7964faab0e24e4f7f6bf9d9ad35dc63569d348e9` (= `origin/main` at run time).
- Script: `scripts/run_shadow_record_day.py` (`run_shadow_days` in
  `src/advisorai/research/btc_shadow_job.py`); tests:
  `tests/research/test_shadow_record_day.py` (10 passed, see below).
- Precondition gap found and closed without installs: system `python3`
  lacks project deps (`ModuleNotFoundError: pydantic`). The existing
  project venv (`/mnt/c/projects/advisorai-v3/.venv`, pydantic 2.13.4)
  was used read-only; the script still imports the worktree's own `src/`.
  No packages installed, nothing fetched.
- All runs: `CUDA_VISIBLE_DEVICES="" OMP_NUM_THREADS=1
  MKL_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 nice -n 15`, state under
  `/tmp/p06-rehearse-runs/` only (no repo ledger writes; `git status`
  stayed clean during the runs).

## Intended invocation (from the script's own tests)

```bash
PY=/mnt/c/projects/advisorai-v3/.venv/bin/python3   # existing venv, read-only
# run1: fresh chain, record 2024-03-05 at close+2h (1709690400000)
$PY scripts/run_shadow_record_day.py --mode rehearsal --dates 2024-03-05 \
  --recorded-at-ms 1709690400000 --state-dir /tmp/p06-rehearse-runs/run1
# run2: chain from run1 (hosted handoff), catch up 2024-03-06..07
$PY scripts/run_shadow_record_day.py --mode rehearsal \
  --dates 2024-03-06,2024-03-07 --recorded-at-ms 1709863200000 \
  --state-dir /tmp/p06-rehearse-runs/run2 \
  --prior-state-dir /tmp/p06-rehearse-runs/run1
```

## Results

| Step | Exit | Outcome |
|---|---|---|
| run1 (`2024-03-05`) | 0 | `processed=[2024-03-05]`, 1 decision, no fills yet |
| run2 (prior=run1) | 0 | `processed=[2024-03-06, 2024-03-07]`, `quarantined=[2024-03-06]` (recorded past its cutoff → `missed=true`, abstained), `fills_logged=[2024-03-05]`, `prior_report_sha256` = run1 report hash |
| rerunA (run2 invocation repeated from same prior run1) | 0 | byte-identical to run2: all hashes below equal, incl. `report.json` |
| rerunB (same dates, prior=run2 itself) | 0 | already-recorded dates skipped silently by the job (`processed=[]`, `fills_logged=[]`); `decisions.jsonl`/`fills.jsonl`/`shadow_state.json` byte-identical to run2; only `report.json` differs (links run2's report hash) — **no duplicate orders/records** |
| neg1: `--prior-state-dir` absent | 1 | `ValueError: prior state … has no report.json`; state dir never created → no partial record |
| neg2: live inputs absent (receipts/snapshot/forward nonexistent) | 1 | `FileNotFoundError: …/no-receipts.json`; state dir never created → no partial record |

Hashes (sha256) and line counts:

| File | run1 | run2 = rerunA = rerunB (logs/state) |
|---|---|---|
| `decisions.jsonl` | `dac3757a…ffdba` (1 line) | `3f49e250…7b93bb` (3 lines: 03-05 missed=false signal=1; 03-06 missed=true; 03-07 missed=false signal=1) |
| `fills.jsonl` | absent (null in report) | `d25b1796…3f4b` (1 line: 2024-03-05 filled 2024-03-07 @ 209.0) |
| `shadow_state.json` | `3f3c7f79…07f47d` | `da12aa40…45abdd9` |
| `report.json` | `1f224975…9362c` | run2/rerunA `17466ae9…c02`; rerunB `9ccb88c7…60760d` (prior-link differs by design) |

`forward_hash` identical in every report:
`88a3eacb2bbd3bf999d87ea4089994c038e5668f4820e36553bcd505869f42f5`
(deterministic fixture view). run2's `prior_report_sha256`
(`1f224975…`) equals run1's `report.json` hash; rerunB's
(`17466ae9…`) equals run2's.

neg2 note, for the record: the live branch refuses unless flag + env are
present, so the env var was set only inside that one subprocess to reach
the input-read path; all three input paths were nonexistent, it failed
on the first read before any recording, and it arms nothing. Live arming
stays owner-only; without flag+env the same invocation refuses with
"live recording is not armed" (covered by the existing tests).

## Existing tests

`pytest tests/research/test_shadow_record_day.py -q` → **10 passed**
(fixture determinism, two-run chain with missed day, same-prior rerun
idempotency, tampered-prior fail-closed, live refusal, mode-mismatch
fresh-chain guards, window-end pin).

## Limits

Fixture dates/prices only; proves the record → chain → rerun → refuse
path end-to-end. It is not evidence about the real forward window
(≥2026-12-04), real data, costs beyond the job default, or readiness.
