# Quiet-canary flake classification — 2026-12-29

**Classification: CI-load/timing flake in the test harness. Not a real
intermittent production defect.** Confidence is high for the mechanism
(measured locally, below); the original CI failure text itself was not
re-inspected — after the reruns, GitHub check-runs for both PRs show
only the passing attempts, so classification rests on the reported
failing assertion (line 1451), the same-SHA rerun passes, and the
measured timing margin.

## Observation

- `tests/session/test_testnet_baseline_hydration.py::test_quiet_canary_cycles_abstain_with_reasons_and_record_no_traffic_outcomes`
  failed first-run CI on #372 (phase acceptance) and #373 (full suite),
  and passed on rerun in both cases at the same head SHA.
- Both PRs were docs-only (#372: `docs/evidence/skeptic-glm-retry-*`;
  #373: `docs/paper-v1-work-log.md`) — neither touched the test or the
  code under test. Same code, opposite result on rerun: load variance,
  not a code change.
- The reported failing assertion is line 1451:
  `assert outcomes, "quiet canary recorded no outcomes"`.

## Local evidence (pre-fix)

Worktree at `origin/main` (`7ce1d37`), CPU-only serial
(`CUDA_VISIBLE_DEVICES="" OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 nice -n 15`),
project venv pytest, single test ×3 sequential:

| run | result | wall |
|---|---|---|
| 1 | passed | 20.87s |
| 2 | passed | 19.14s |
| 3 | passed | 19.14s |

An instrumented replica of the same test body (timing wrappers around
`PaperRuntime.run_once`, `reconcile_once`, `checkpoint`, and
`_record_due_outcomes`; replica discarded, not committed) measured:

- `run_once` per cycle: 0.018–0.024s
- `reconcile_once` after cycle 1: **1.367s** (venue account snapshot over
  the multi-asset fixture)
- `checkpoint`: 0.007s; scheduler interval wait: 0.5s
- Cycle 2 therefore starts ≈ **1.91s** after scheduler start — against a
  **2.0s** wall-clock deadline checked at the top of the scheduler loop
  (`application.py:637-646`). Margin: ≈0.09s (~5% of budget), locally,
  on an idle machine.

## Mechanism

1. Each decision's horizon is 1h: `expires_at = snapshot.as_of + 1h`
   (`api/service.py:209-211`), recorded as `horizon_end`
   (`runtime/paper.py:604`).
2. An outcome is only due when `horizon_end <= cutoff`
   (`learning/paper.py:510-519`), and recording before the horizon
   closes is refused outright (`learning/paper.py:443-444`).
3. `_record_due_outcomes(cutoff)` runs after `run_once(cutoff)` in the
   same scheduler iteration (`application.py:687`). So the cycle-1
   decision (horizon ends at T0+1h) cannot produce an outcome at T0;
   the first outcome appears at **cycle 2** (cutoff T0+1h).
4. The test used the real clock with `interval_seconds=0.5`,
   `max_runtime_seconds=2`. Cycle 2 starts only if elapsed wall time at
   the loop-top deadline check is still < 2s. With a 1.37s reconcile
   between cycles, that margin is ~0.09s. Under CI load (slower
   reconcile, timer overshoot), the check trips first: the scheduler
   stops cleanly after cycle 1, `exit_code == 0` and the abstained-cycle
   assertions still pass, but `outcomes` is empty → failure at line 1451.
5. No shared state or ordering assumption is involved: fresh
   `tmp_path` ledgers, unique lock identity, and the test flaked under
   two different entry points (`scripts/verify_acceptance.py` and
   `pytest -q`). The only fragile assumption was "≥2 hourly cycles
   complete within 2s of wall time".

## Production risk

Test-only. The production semantics exercised here are correct by
design under a short runtime: a decision whose horizon has not closed
simply has no outcome yet; the decision record is durable
(`paper_decision_chain`, rehydrated on restart), remains reportable by
`unresolved_decisions` in a later cycle or session, and the session
still stops cleanly with reconciliation intact. Nothing is lost,
fabricated, or double-counted — outcomes are merely deferred until
after the 1h horizon. The real cost of this flake is CI signal noise:
false reds on docs-only PRs and rerun burden.

## Fix applied (this PR)

Deterministic test-side fix only; no assertion weakened, no retry
marker, no production behavior change:

- `build_testnet_owner_application` gains an optional `clock` seam
  (mirroring the existing `supervisor`/`stop_requested` seams); omitted
  → real wall-clock default, unchanged for all existing callers.
- The quiet-canary test passes a `VirtualSessionClock` starting
  2026-11-16T01:00Z (hour-aligned, just after the fake baseline
  snapshot at 00:05Z) with `accelerated_clock=True` and a virtual
  `max_runtime_seconds=7200`. Virtual elapsed time advances only when
  the scheduler computes the next cutoff (`clock.py`: `wait` never
  sleeps), so exactly two hourly cycles elapse regardless of wall-clock
  load — wall time now affects only how long the test takes, not how
  many cycles run. This is the same sanctioned pattern as
  `tests/native_delivery/test_i9_stage5_virtual_session.py`.

Post-fix local verification (same environment as above, single test ×3):

| run | result | wall |
|---|---|---|
| 1 | passed | 18.87s |
| 2 | passed | 18.56s |
| 3 | passed | 18.98s |

Neighbors unchanged/path intact: 2 tests in
`test_bounded_testnet_launch.py` passed; `ruff check` clean on both
changed files.

## Recommended action

Merge this fix; no production change. Optional follow-up (not done
here): audit the other `max_runtime_seconds=2` tests for any that
implicitly require a second cycle — those asserting only READY /
reconcile / clean-stop are satisfied by cycle 1 and are not exposed to
this failure mode.
