# Quant quality study — preregistration (dated 2026-12-10)

**Status:** REGISTERED BEFORE ANY RUN OF THIS STUDY. No evaluation in
§4–§6 was executed before this document was committed. Any deviation is
appended under "Deviations" with a timestamp and reason; results obtained
after a deviation are labeled as such. No hyperparameters, windows, costs,
or acceptance criteria may be changed after seeing results.

**Scope:** research diagnosis only. No trading authority, no promotion,
no orders. A historical holdout win is never forward evidence.

## 1. Prior evidence motivating this study

From PR #240 (I4 model fabric, 2026-12-10, CPU, frozen synthetic fixture
`synthetic-daily-2015-2025-v1`, seed 20261114, labeled SYNTHETIC — not
market data):

| Model | Prior result |
|---|---|
| LightGBM 4.7.0 (shadow, 120 month-end SPY windows) | MAE 340.86 bps; net 6972.87 vs buy-and-hold 7185.51 bps; `adds_marginal_value=false` |
| Chronos-2-small (ONE window, cutoff 2847, 512-bar context, 21 steps) | MAE 107.43 vs naive 107.83 bps |
| TTM-R2 (same single window) | MAE 153.16 vs naive 107.83 bps (worse) |
| Kronos-small (same single window) | MAE 178.38 vs naive 107.83 bps (worse) |

Private-snapshot replay verdicts already on record
(`research-replay-v1.md`, Yahoo `etf-daily-2015-2025-v1`, tsmom-252 sign
policy, costs SPY 4 / TLT 5 bps): SPY buy-and-hold beat the tsmom policy in
every window (holdout 5539.44 vs 5531.91 bps, near-tie); in the private
holdout TLT tsmom lost less than buy-and-hold (−814.96 vs −1607.66 bps)
while losing heavily in screen. No candidate has ever beaten buy-and-hold
consistently on both symbols.

## 2. Hypotheses (registered before running)

- **H1 (no-signal fixture).** The synthetic fixture is an i.i.d. Gaussian
  geometric walk by construction (`research.synthetic`: SPY drift 3 bps/day,
  vol 0.80%; TLT drift 0, vol 0.60%; `random.gauss`, no autocorrelation, no
  vol clustering). Prediction: on synthetic data no lagged-return model
  beats naive-zero MAE out-of-sample beyond the drift term; ridge/LightGBM
  coefficients fit noise. Falsifier: lag 1/5/21 return autocorrelation
  materially ≠ 0 on synthetic, or a model beats naive MAE on synthetic
  holdout for both symbols.
- **H2 (drift dominance on real data).** On the private snapshot the
  dominant forecastable component over 21 bars is unconditional drift, not
  lagged-return structure. Prediction: momentum-drift and EWMA match or
  beat LightGBM/ridge MAE on private holdout; no model beats buy-and-hold
  net on BOTH private symbols in holdout (SPY buy-and-hold is hard to beat
  in a rising market; TLT has no drift to harvest).
- **H3 (vol-regime concentration).** Forecast error and model-vs-naive gaps
  concentrate in the high-realized-vol tercile. Prediction: high-tercile
  MAE is the largest for every model, and any model's MAE advantage over
  naive shrinks or reverses there.
- **H4 (single-window foundation-model results are uninformative).** The
  Chronos/TTM/Kronos numbers are n=1 windows. A 0.40 bps MAE edge
  (Chronos) is within single-window noise and cannot establish an
  expectation. This study does NOT rerun foundation models (scope
  boundary, registered here): their status remains "single-window evidence
  only". Falsifier would require multi-window reruns, out of scope.
- **H5 (turnover drag).** Sign-trading on noisy predictions pays repeated
  position-change costs that buy-and-hold avoids. Prediction: gross-to-net
  drag (net − gross) is materially larger for sign-trading models than for
  buy-and-hold, and explains part (not necessarily all) of the LightGBM
  6972.87 vs 7185.51 bps shortfall in PR #240.

## 3. Data (labels are part of the result)

| Dataset | Label | Source | Bars |
|---|---|---|---|
| `synthetic-daily-2015-2025-v1` | SYNTHETIC_FROZEN_FIXTURE (regenerated in-process via `research.synthetic.materialize`, hash-verified `4d30faa6…35dad`) | deterministic generator, seed 20261114 | SPY/TLT × 2869 |
| `etf-daily-2015-2025-v1` | REAL PRIVATE SNAPSHOT, READ-ONLY, not redistributable (only hashes/aggregates may be committed) | Yahoo Finance chart v8, local `~/private-advisorai-data/…`, manifest `bars_sha256=86183246…1e3` | SPY/TLT × 2766 |

Symbols: SPY, TLT. Field: `adj_close` only. No other data, no external
downloads, no credentials.

## 4. Evaluation design (frozen)

- **Cutoffs:** month-end indices exactly as `research.replay._month_end_cutoffs`
  (index ≥ 251, next bar in a different month, index+21 in sample). Same
  cutoff set for every model and horizon → paired comparisons.
- **Windows (by cutoff year, same preregistered split as replay):**
  screen 2015–2019, validation 2020–2022, holdout 2023–2025. Holdout is
  reported, never used for any fitting or selection in this study.
- **Forecast targets:** for horizon h ∈ {1, 5, 21} bars,
  `realized_h = close[T+h]/close[T] − 1`. (Trading track uses h=21
  close-to-close accounting for ALL models uniformly; this differs from
  replay's T+1-entry convention by one bar and is labeled as such — prior
  replay/PR #240 numbers are context, not replicated here.)
- **Features (past-only, at T):** `ret_5, ret_21, ret_63, mom_252` exactly
  as `research.lightgbm_runner.past_only_features`.
- **Training (ridge, LightGBM):** expanding window, retrained per cutoff.
  Rows: every index i ≥ 252 with i+h ≤ T (label fully realized before the
  cutoff), features at i, label `close[i+h]/close[i] − 1`. Overlapping
  labels are disclosed, not purged (mirrors PR #240 LightGBM).
- **Costs:** pinned `research.costs` all-in per unit position change:
  SPY 4 bps (1+1+2), TLT 5 bps (1+2+2). Trading: position_t = sign(pred_21)
  ∈ {−1, 0, +1}; gross_t = position_t × realized_21_bps;
  cost_t = |position_t − position_{t−1}| × all-in (previous position resets
  to 0 at each window start); net = Σ(gross − cost), chronological per
  (dataset, symbol, window). Buy-and-hold baseline: position ≡ +1
  (initial-entry cost only). Naive-zero trading net ≡ 0 by construction.

## 5. Candidate models (fixed hyperparameters; NO tuning)

1. `naive_zero` — pred ≡ 0. The MAE baseline.
2. `momentum_drift` — pred_h = mom_252(T) × h/252.
3. `ewma63` — exponentially weighted mean of daily returns up to T
   (halflife 63 bars), pred_h = ewma × h.
4. `ridge` — scikit-learn `Ridge(alpha=1.0)`, features above, expanding
   training per §4. Deterministic solver defaults.
5. `lightgbm` — PR #240 parameters verbatim (`num_leaves=7,
   min_data_in_leaf=5, learning_rate=0.1, num_iterations=50, seed=20261114,
   deterministic=True, num_threads=1`), retrained per cutoff/horizon on
   the label of §4 (deviation from PR #240's T+1-entry label, applied
   uniformly to ridge and LightGBM; logged here BEFORE running).

Foundation models (Chronos/TTM/Kronos): NOT rerun — see H4.

## 6. Metrics and acceptance criteria

Per (dataset, symbol, window, horizon, model): n, MAE (bps), RMSE (bps),
directional accuracy over pred≠0 cutoffs, active fraction.
Per (dataset, symbol, window): trading gross/net/trades/turnover for each
model + buy-and-hold.
Breakdowns: vol regime (63-bar realized-vol terciles per dataset×symbol
over all cutoffs — ex-post diagnostic label, never a model input:
MAE/dir-acc only) and horizon {1, 5, 21} (MAE table).
Diagnosis: daily-return autocorrelation at lags 1/5/21 per dataset×symbol.

**"Proceed to forward paper research" gate (all must hold; passing is NOT
promotion and authorizes nothing):**

- C1: private holdout, h=21 MAE < naive_zero MAE for BOTH symbols.
- C2: private holdout trading net > buy-and-hold net for BOTH symbols.
- C3: private validation, h=21 MAE < naive_zero MAE pooled (consistency).

Any candidate failing any criterion is recorded REJECTED (for promotion)
in the permanent negative-results log. The study succeeds if every
candidate receives a verdict with a reproducible table — a fully negative
outcome is a successful study.

**Reproducibility:** fixed seeds (§5), single-threaded LightGBM,
deterministic ridge; the results manifest excludes timestamps/elapsed so
two runs must produce byte-identical scientific payloads (hash recorded).
CPU only; RSS/elapsed recorded in the run log, not the manifest.

## Deviations

- **2026-12-10 (before main run; found by unit tests on a synthetic test
  series only, no evaluation results seen):** the deepest-horizon training
  set is empty/<10 rows at the earliest cutoffs. Ridge and LightGBM then
  predict 0.0 (identical to naive-zero) at that cutoff — mirroring the
  existing runner's <10-row `ModelUnavailable` threshold, without dropping
  cutoffs from paired comparisons. Affects only the earliest screen
  cutoffs; holdout/validation unaffected (verified in results by
  active-fraction and row counts).
- **2026-12-10 (after first run, bugfix; run-1 payload `a2ef8334…ada71`
  DISCARDED):** private screen `momentum_drift` MAE was NaN — the first
  private cutoff is index 251, where `mom_252` is undefined (features need
  ≥252 bars). Fix: momentum-drift predicts 0.0 (naive) when `mom_252` is
  non-finite; finite-output regression test added. Holdout/validation
  cutoffs (index ≫ 252) were unaffected, but only the rerun counts.

## Results (post-run pointer, added 2026-12-10)

All outcomes, hypothesis verdicts (H1–H5), and gate C1–C3 verdicts are
recorded in the permanent [negative-results log](negative-results-log.md)
(NR-2026-12-10-01). Payload sha256
`91b98fd512797e8599d14d35389242ca9175d51528d71ce2d3970474f7e0977e`
(two runs byte-identical). No candidate passed; no promotion claimed.

