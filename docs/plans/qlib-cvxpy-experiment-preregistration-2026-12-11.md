# Qlib CVXPY-in-the-loop experiment — preregistration (dated 2026-12-11)

**Status: REGISTERED BEFORE ANY RUN OF THIS EXPERIMENT.** No optimizer
weight was computed for any test signal before this document was
committed. (The only pre-registration computation was an import/smoke
check of `solve_mean_variance` on a toy 2-asset problem verifying the
shared venv has CVXPY 1.9.4 and the scope gate fails closed — no
experiment data involved.) Deviations are appended under "Deviations"
with dates; outcomes after a deviation are labelled as such.

## 1. Context

PR #263 (merged) ran the corrected Qlib experiment (105-ticker viewed
universe, walk-forward 2016–2025, next-open execution, 5 bps costs):
Top20-LGBM equal-weight compounded net **+860.49%**, mean weekly IC
**+0.0125**, costs Σ 3218.0 bps, annualised one-way turnover 32.4×;
momentum-252 baseline +880.37%. Its models were rejected under the
preregistered gate (NR-2026-12-10-05). CVXPY optimisation was *not*
tested there because CVXPY is absent from the pinned `/tmp/i7-clean`
venv (verified again at registration: `ModuleNotFoundError`), while
the shared venv `/mnt/c/projects/advisorai-v3/.venv` has
**CVXPY 1.9.4** (CRITICAL: solvers CLARABEL/OSQP/SCS/SCIPY/HIGHS/OSQP
available) — verified at registration.

This experiment asks one bounded question: **holding the #263 signal
fixed, do CVXPY mean-variance weights (turnover-penalised, risk-
constrained) beat equal-weight Top20 on compounded net after costs?**

## 2. Environment split (exact, recorded)

- **Stage 1 — signals (`/tmp/i7-clean/bin/python`, qlib 0.9.7 +
  LightGBM 4.7.0):** reuses #263's runner helpers verbatim (manifest
  fail-closed verification 632 files, Alpha158 materialisation, label
  `Ref($open,-6)/Ref($open,-1)-1`, yearly folds 2016–2025, ≥6-day
  purge, eligibility = finite feature+label row). Fits the same fold
  LightGBMs and stores, per test signal (519), the predicted 5-day
  return for **every eligible name** (not just Top20) to the workdir.
  Sanity: its Top20 equal-weight recomputation must reproduce #263's
  +860.49% / IC +0.0124524 within rounding, else the run stops.
- **Stage 2 — optimise + account (shared venv python, CVXPY 1.9.4):**
  loads Stage-1 signals and provider opens/closes by the same pure
  helpers (no Qlib needed in this stage); weights via
  `advisorai.portfolio.optimizer.solve_mean_variance(..., enabled=True)`
  (scope-enabled in-run per Main's instruction; the port's fail-closed
  disabled-by-default gate is exercised, not bypassed — `enabled=True`
  is the documented research opt-in). Repo `src/` is put on the path
  explicitly; both python versions and CVXPY version are recorded in
  the evidence JSON. No package is installed anywhere.

## 3. Optimizer problem per rebalance (fixed a priori, no tuning)

For each weekly signal after the first (first execution uses
equal-weight Top20 as the entry book, as in #263):

- **Universe U** = union of this week's Top20 (by Stage-1 score,
  tie-break by symbol — identical selection rule to #263) and names
  held last week (so `current_weights` is well-defined; dropped names
  may be sold toward 0). Expected returns = Stage-1 predicted 5-day
  returns for names in U (all eligible names were scored).
- **Covariance Σ** = 5 × trailing-60-trading-day daily adj-close return
  covariance over U, computed at the signal date (complete rows only;
  ≥40 complete rows required, else the eq fallback below applies).
  Σ is symmetrised before submission (port requires exact symmetry).
- **Current weights w₀** = last week's executed weights restricted to
  U (0 for new Top20 entrants), renormalised only if rounding drift
  occurred (recorded).
- **Objective/constraints** are exactly the port's
  `solve_mean_variance`: maximise `μ·w − γ·w′Σw − (5bps/1e4)·‖w−w₀‖₁`
  s.t. `Σw=1`, `0≤w≤max_weight`, `‖w−w₀‖₁≤max_turnover`, with
  **γ = risk_aversion = 2.0**, **cost_bps = 5.0** (the actual accounting
  cost rate — not a tuned penalty), **max_weight = 0.20**,
  **max_turnover = 1.0** (L1; one-way ≤0.5/week), solver CLARABEL.
  These round values are registered here; no search over γ, caps or
  penalty is permitted in this experiment.
- **Fallback (registered):** if the port raises
  (`OptimizerInfeasible`/unavailable), DCP/solver status is not
  optimal, covariance data are insufficient, or the returned weights
  fail `Σw≈1`/bounds recheck, that week uses equal-weight Top20 and
  increments a recorded fallback counter. No silent skipping.
- **Accounting** is #263's fixed accounting verbatim (Deviation-D1
  version): execution at next open, cost 5 bps per unit on |Δw|
  charged multiplicatively at the execution open, daily open-to-open
  compounding, same span 2016-01-11–2025-12-29, same 519 intervals.

## 4. Gate (unchanged from #263, no retuning)

Candidate = CVXPY-weighted Top20-LGBM. It is called *gate-passing*
only if **all** hold on the pooled span:
1. compounded net > equal-weight Top20-LGBM compounded net (+860.49%),
2. compounded net > momentum-252 compounded net (+880.37%),
3. mean weekly signal IC > **0.02** (unchanged threshold).

Registered expectation management: leg 3 is already known to fail —
the signals are identical to #263's, whose IC is +0.0124524 < 0.02 — so
the overall gate **cannot pass** in this experiment regardless of the
weights. The experiment is still run to measure legs 1–2 (does
optimisation improve net-of-cost compounding on identical signals?).
**Even a hypothetical gate pass is NOT promotion**: the window is
VIEWED and survivorship-biased; promotion would require a forward
(post-2025) holdout under a new preregistration (reopen trigger).

## 5. Metrics, budget, stopping

Metrics: compounded net/gross %, Sharpe, Sortino, maxDD, cost Σbps,
one-way turnover (total + annualised), fallback count, solver status
counts, mean/max solve time — for the CVXPY strategy and, recomputed
in-stage for sanity, equal-weight Top20-LGBM and momentum-252.
Budget: same 10 folds, one solve per rebalance (≤519), no tuning
loops of any kind. Stop conditions: Stage-1 sanity mismatch vs #263
eq results; CVXPY import/version mismatch vs 1.9.4 recorded;
>25% fallback weeks (recorded and reported as an optimizer-feasibility
finding, run still completed with fallbacks). Outcome recorded either
way in the negative-results log (next number -07 given -06 is
allocated elsewhere in flight) with framework-vs-strategy verdicts
separated: framework = does the real CVXPY port execute correctly
in-loop at this scale; strategy = the §4 gate.

## Deviations

_None at registration._
