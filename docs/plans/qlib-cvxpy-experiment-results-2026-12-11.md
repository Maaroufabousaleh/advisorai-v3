# Qlib CVXPY-in-the-loop experiment — results (2026-12-11)

Preregistration: `qlib-cvxpy-experiment-preregistration-2026-12-11.md`
(committed `9ff300e` before any run; no deviations). Runner:
`scripts/run_qlib_cvxpy_experiment.py`, two stages with exact envs
recorded: Stage 1 signals in pinned `/tmp/i7-clean` (qlib 0.9.7,
LightGBM 4.7.0, no CVXPY), Stage 2 optimise/account in the shared
venv `/mnt/c/projects/advisorai-v3/.venv` (python 3.12.3, **CVXPY
1.9.4**, CLARABEL). Same VIEWED 2016–2025 span, folds, labels, purge,
next-open execution, 5 bps costs and compounded accounting as #263.

**Stage-1 sanity (gate to optimise):** recomputed equal-weight
Top20-LGBM net **+860.4918%** (recorded #263: +860.49%), momentum-252
**+880.3717%** (recorded: +880.37%), signal IC **+0.012452402532482927**
(exact). Signals are therefore identical to #263's, as preregistered.

## Optimizer execution (framework leg)

- 519 weekly intervals; first week equal-weight entry (preregistered).
- **515/518 attempted solves optimal** (CLARABEL; mean 7.07 ms, max
  81.18 ms per solve via the AdvisorAI `PortfolioOptimizerPort`,
  scope-enabled `enabled=True`).
- Fallbacks (preregistered equal-weight path, counted): 2× missing
  score for a held name, 1× `ArpackNoConvergence` (CVXPY quad_form
  eigen-check on that week's covariance). 0.4% fallback rate.
- Problem as registered: universe = Top20 ∪ held names (≤40),
  μ = fold-LGBM predicted 5-day returns, Σ = 5 × trailing-60d daily
  return covariance, γ=2.0, cost_bps=5.0 in-objective,
  max_weight=0.20, max_turnover L1 ≤1.0. No parameter was searched.

## Results (pooled compounded, 2016-01-11–2025-12-29)

| Strategy | Net % | Gross % | Sharpe | Sortino | MaxDD % | Cost Σbps | One-way turn (ann.) |
|---|---:|---:|---:|---:|---:|---:|---:|
| CVXPY Top20 (γ=2) | **+378.64** | +481.65 | 0.748 | 0.933 | −43.40 | 1948.8 | 194.9 (19.6×) |
| Equal-weight Top20-LGBM (#263) | +860.49 | +1225.24 | 0.928 | 1.214 | −53.19 | 3218.0 | 321.8 (32.4×) |
| Momentum-252 Top20 (#263) | +880.37 | +938.04 | 1.023 | 1.269 | −30.57 | 571.5 | 57.1 (5.7×) |

The optimizer does reduce turnover and cost drag (1948.8 vs 3218.0 bps
Σ; 19.6× vs 32.4× annualised) and drawdown (−43.40% vs −53.19%), but
its **gross** return collapses (+481.65% vs +1225.24%): at γ=2.0 the
variance term dominates the small cross-sectional spread of predicted
5-day returns, so weights tilt toward low-trailing-volatility names
rather than the highest-signal names, giving up far more gross return
than the cost saving is worth. (Interpretation recorded as observed
mechanism, not as a licence to retune γ — no tuning was or will be
done on this window.)

## Gate evaluation (preregistered §4, unchanged thresholds)

1. Beat equal-weight Top20-LGBM net: **FAIL** (+378.64% < +860.49%).
2. Beat momentum-252 net: **FAIL** (+378.64% < +880.37%).
3. Signal IC > 0.02: **FAIL** (+0.0124524, identical signals to #263 —
   registered in advance as already-known-to-fail).

**Gate FAIL on all three legs → CVXPY-weighted Top20-LGBM REJECTED FOR
PROMOTION in this scope** (NR-2026-12-10-07). Even a hypothetical pass
would not have been promotion: viewed, survivorship-biased window.

## Verdicts (framework vs strategy, separated)

- **Framework: PASS.** The real `PortfolioOptimizerPort`
  (`solve_mean_variance`, CLARABEL/CVXPY 1.9.4) executed in-loop at
  weekly scale: 515 optimal solves, typed scope gate honoured,
  fallbacks typed and counted, manifest-verified provider, exact
  #263 sanity reproduction across the two-venv split.
- **Strategy: FAIL.** Mean-variance weighting of the identical Top20
  signals at the single preregistered parameter point destroys
  compounded net vs both equal-weight and momentum. Reopen trigger:
  a *new* preregistration on point-in-time constituents with a forward
  (post-2025) holdout — the viewed window cannot reopen it, and γ
  must not be tuned on this window to manufacture a pass.

Reproduce: Stage 1 with `/tmp/i7-clean/bin/python … signals`, Stage 2
with the shared-venv python `… optimize` (exact commands in the
preregistration/runner docstring). Tests:
`tests/native_delivery/test_qlib_cvxpy_experiment.py` (5 deterministic).
