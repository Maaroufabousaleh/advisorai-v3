# Qlib corrected experiment — preregistration (dated 2026-12-10)

**Status: REGISTERED BEFORE ANY RUN OF THIS EXPERIMENT.** No model was
fitted, no strategy was evaluated, and no result in §5–§6 was computed
before this document was committed. Any deviation is appended under
"Deviations" (Dated) below and results after a deviation are labelled
as such. Windows, costs, strategies and acceptance criteria may not be
changed after seeing results.

**Scope:** research experiment only. No trading authority, no
promotion, no orders. The 2010–2025 universe window and the 2023–2025
sub-window are **VIEWED** data: all results are retrospective
(walk-forward within viewed data, §3). No untouched-test or holdout
claim is made anywhere in this experiment.

## 1. Prior evidence motivating this study

- PR #242 (I7 spike, SPY/TLT only): recorded gross +4335.63 / net
  +2063.63 bps (arithmetic sums), SPY buy-and-hold +8767.23 bps
  (compounded endpoint), IC mean 0.040.
- Audit #259 (`docs/plans/i7-qlib-audit-2026-12-10.md`, this stack's
  parent chain): the mixed arithmetic-vs-compounded comparison
  understated the loss (corrected compounded net +1841.30 bps); close-*t*
  execution is not executable (lag-1 close +1550.01, next-open
  open-to-open +3727.16 compounded — all lose to SPY BH); the 2-asset
  universe is degenerate (ternary IC, `CSZScoreNorm` labels collapse to
  ±0.707107, 1-tree early stop). Framework PASS, strategy REJECTED.
- Universe v1 (#262, head `d62aeed`): 105 present-day tickers,
  2010-01-04–2025-12-31, Alpha158 materialises for all 105 (smoke PASS).
  **Survivorship bias HIGH and explicit** (0 delisted tickers; not
  point-in-time membership): long-horizon levels are upward-biased for
  every strategy including baselines; only *relative* comparisons on
  identical eligibility/execution are interpretable.

## 2. Data (verified before registration, read-only)

- Provider: `/tmp/omp-qlib-universe/artifacts/qlib-universe/qlib_provider`
  (105 instruments, calendar 4024 trading days 2010-01-04–2025-12-31).
  Manifest `docs/evidence/qlib-universe-manifest.json` (in repo at
  `d62aeed`): **all 632 provider files sha256-verified against the
  manifest at registration time (0 missing, 0 mismatches)**; the runner
  re-verifies this before use and fails closed on mismatch.
- Price basis (manifest `provider_price_basis`): open/high/low =
  Yahoo chart OHLC × dividend adj_factor (chart already split-adjusted),
  close = total-return `close_adj`, vwap = close_adj. OHLC/close are
  adjustment-coherent (resolves audit suspect (c) by construction).
  `vwap := close_adj` persists from the builder, so Alpha158 `VWAP0`
  is identically 1.0 (audit suspect (d)); disclosed, 1 of 158 features.
- No paid data, no new downloads, no secrets. Raw/provider stay outside
  git; only aggregates are recorded.

## 3. Methodology (corrected per audit #259)

- **Features:** upstream Qlib `Alpha158` handler (qlib 0.9.7) over all
  105 instruments, materialised once for 2010–2025. `learn_processors=[]`
  (raw labels, no `CSZScoreNorm` — with the audit's §(g) finding, the
  cross-sectional z-score is not used even at 105 assets, so label
  magnitude is preserved); rows with non-finite features/labels are
  dropped deterministically at fold slicing.
- **Label (horizon-matched to execution):** 5-trading-day executable
  return `Ref($open,-6)/Ref($open,-1) − 1` — from the open one trading
  day after the sample date to the open five trading days after that.
  A training sample dated *t* is only usable once its label is realised
  at open *t+6*.
- **Walk-forward folds (expanding window, yearly):** for each test year
  Y ∈ {2016, …, 2025} (10 folds): valid = sample dates in Y−1, test
  signals = weekly signal dates in Y, train = all earlier samples.
  **Purge:** train/valid samples require label-realisation date
  (open *t+6*) strictly before the next fold segment's first date
  (≥6-trading-day embargo — exceeds the 5-day holding horizon).
  Features at signal date *t* use only data ≤ *t* (trailing Alpha158).
- **Signals & execution:** signal dates = last trading day of each
  calendar week present in the provider calendar, restricted to test
  years. Decision at signal close *t*; **execution at the next trading
  day's open**; holding interval runs open-to-open to the next
  rebalance's execution open. Intervals whose end-demanded open falls
  after 2025-12-31 are dropped (registered in advance).
- **Eligibility (point-in-time within the visible series):** an
  instrument is eligible at signal *t* iff it has a finite feature row
  at *t* (model strategies), a finite trailing 252-day adj-close return
  at *t* (momentum), finite 60-day realised vol at *t* (vol-scaling),
  and finite provider opens at both the execution and interval-end
  dates. No eligibility rule uses future data.
- **Costs:** flat **5 bps per unit traded per asset** (supersedes the
  SPY 4 / TLT 5 ETF contract) on `|Δweight|` at each execution,
  charged multiplicatively `(1−cost)·(1+gross)` in the compounded
  equity. Daily equity marks are open-to-open.
- **Accounting:** compounded returns everywhere (no arithmetic sums
  reported as totals; arithmetic sums, if shown, are labelled).
  Turnover reported both as script-style units (Σ|Δw|) and one-way
  (½Σ|Δw| per rebalance, summed and annualised).

## 4. Strategies (all: same universe, signals, execution, costs)

1. **Top20-LGBM / Top20-Ridge (primary):** rank eligible names by
   predicted 5-day executable return; hold top 20 **equal-weight**
   (5% each). Vol-scaled variant (secondary, same Top20 selection):
   weights ∝ 1/trailing-60d-volatility, normalised.
   - LightGBM: sklearn `LGBMRegressor(objective='mse', learning_rate=0.05,
     num_leaves=31, n_estimators=1000, early_stopping_rounds=50 on the
     valid year, n_jobs=4, deterministic=True, seed/bagging/feature
     seeds 20261210)`. (Same core params as #242; `n_jobs=4` +
     `deterministic=True` replaces qlib's single-thread setting for
     wall-time at 105-asset scale; determinism spot-checked, §7.)
   - Ridge: `Pipeline(StandardScaler, Ridge(alpha=1.0))`, scaler fit on
     the train fold only.
   - **CVXPY optimiser: NOT used** (registered here, before runs): cvxpy
     is absent from the pinned `/tmp/i7-clean` venv and installing into
     it would mutate the shared pinned environment (the #242 masked-deps
     lesson). Equal-weight primary + inverse-vol secondary are
     closed-form and need no optimiser.
2. **Momentum-252 baseline:** score = trailing 252-trading-day
   adj-close return at signal date; Top20 equal-weight, same execution.
3. **Buy-and-hold equal-weight baseline:** static equal weight over
   instruments with a finite open at the first experiment execution
   (2016, first test fold), held to the last interval end; entry cost
   5 bps (exit cost reported as a memo line). Late listings excluded —
   survivorship-exposed by construction, like every series here.
4. (Ridge is strategy 1b above; no other models.)

## 5. Metrics (per strategy, pooled over all completed test folds)

Compounded gross % and net % (primary), arithmetic sums labelled as
such only; Sharpe (daily open-to-open net returns, ×√252), Sortino
(downside deviation, ×√252), max drawdown % on the compounded daily
equity; total one-way turnover and annualised turnover; total cost
drag; mean weekly-signal Spearman IC (score vs realised executable
interval return) overall and per fold; winner counts and eligibility
counts. All strategies share identical intervals so comparisons are
like-for-like.

## 6. Hypotheses and acceptance criteria (registered before running)

- **H1 (signal):** Top20-LGBM mean weekly IC > 0.02 pooled.
- **H2 (value over baselines):** Top20-LGBM compounded net > both
  momentum-252 and buy-and-hold-EW compounded net over the pooled span.
- **H3 (ridge parity check):** Ridge IC ≤ LGBM IC is *not* assumed;
  either model may win — both are reported, neither is tuned.
- **Promotion gate (candidate, not trading approval):** a strategy is
  called a *candidate for forward paper evaluation* only if H1 and H2
  both hold for it. Anything else is REJECTED FOR PROMOTION in this
  scope and recorded in the negative-results log if it is a model
  strategy. Even a pass is a viewed-window, survivorship-biased result:
  it earns a forward (post-2025) preregistered paper evaluation, never
  an untouched-test or live claim.

## 7. Budget and stopping criteria (registered before running)

- **Compute budget:** ≤10 folds (2016–2025); one LightGBM + one Ridge
  fit per fold; no hyperparameter search, no extra folds, no universe
  edits. Wall-clock cap 60 min for the full run in `/tmp/i7-clean`;
  if exceeded, stop after the last *completed* fold and report only
  completed folds (labelled partial). A fold whose LightGBM raises is
  recorded as failed for that strategy and the run continues with the
  remaining folds (no silent skipping).
- **Determinism:** fixed seeds everywhere; after the main run, one
  fold (2016, smallest train) is refit and its predictions compared
  exactly — mismatch is reported as a finding, not hidden.
- **Data fail-closed:** manifest hash mismatch, <100 instruments in
  provider, or non-finite execution opens for >5% of (signal,
  instrument) pairs stops the run before any fitting.
- **No peeking remedies:** no redefinition of folds, costs, K, or
  eligibility after results; any bug fix after a first run is a logged
  deviation and the affected results are rerun under a new dated
  heading, never overwritten silently.

## 8. Framework vs strategy verdicts

Reported separately, as in audit #259: (i) *framework* — does real Qlib
Alpha158 + LightGBM execute correctly at 105-asset scale (provider,
feature materialisation, purge-correct folds, deterministic reruns)?
(ii) *strategy* — do the §4 strategies clear §6 on this viewed,
survivorship-biased universe? A framework PASS with strategy FAIL —
or the reverse — are both legitimate outcomes and are recorded as such.

## Deviations


- **D0 (2026-12-11, pre-fit runner bugs, no results produced):** first
  launches failed before any fitting — qlib `prepare` returns
  (group, name) tuple columns (flattened), and the label-alignment check
  used a relative tolerance that explodes when the true return is ~0
  (switched to absolute tolerance 1e-4; verified label ==
  open[t+1]→open[t+6] exactly on samples). No fitted results existed
  at the time of these fixes.
- **D1 (2026-12-11, execution-day accounting bug in first completed
  run):** `run_strategy` updated weights at execution day *i* and then
  applied the *pre-execution* return [open(i−1), open(i)) to the new
  weights (every rebalance effectively one day early), and the loop
  starting at `start_idx+1` skipped the first execution day entirely —
  which left buy-and-hold EW at 0.00% (its only execution was the
  skipped first day). The buggy first run (all 10 folds, 68.6 s) is
  preserved and quoted in the results doc as SUPERSEDED; the fix
  (day *i* = [open_i, open_{i+1}), weights/cost applied at open_i before
  that day's return) was committed and the experiment rerun in full.
  All reported results are from the rerun.
