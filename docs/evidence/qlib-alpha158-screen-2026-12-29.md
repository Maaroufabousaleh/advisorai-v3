# Qlib Alpha158 screen — evidence (preregistered BEFORE run, 2026-12-29)

**Status: REGISTERED BEFORE ANY RUN OF THIS SCREEN.** No Qlib model was
fitted and no screen result below was computed before this header was
written. This is an informational-only screening run: **no promotion
path, no trading authority, no orders**, regardless of outcome.
Negative/inconclusive/blocked results are recorded equally.

## Preregistration (exact single config; no sweep)

- **Purpose:** bounded screen of real Qlib Alpha158 + one model vs the
  incumbent `mom12_1`, on dev data only.
- **Runner:** `scripts/run_qlib_alpha158_screen.py` (this PR), reusing
  `scripts/run_qlib_corrected_experiment.py` helpers (manifest verify,
  provider reads, purge, label) and the frozen autoresearch harness
  (`src/advisorai/research/autoresearch.py::evaluate_scores` /
  `evaluate_incumbent`, `scripts/run_simple_baselines.py` accounting).
  No second accounting convention is introduced.
- **Data:** provider `/home/maaro/omp-campaign3-data/qlib-universe`
  (105 present-day tickers, **survivorship HIGH**, not PIT membership),
  manifest `docs/evidence/qlib-universe-manifest-rebuilt-2026-12-13.json`
  (fail-closed sha256 verify before any read). Everything truncated to
  **dev ≤ 2022-12-31**; the sealed/consumed 2023+ window is never read
  by the screen (handler `end_time=2022-12-31`, bars truncated before
  scoring). Raw/provider data stay outside git.
- **Features/handler:** upstream Qlib `Alpha158`, instruments=all 105,
  `2010-01-01..2022-12-31`, `learn_processors=[]`,
  label `Ref($open,-6)/Ref($open,-1)-1` (5-trading-day open-to-open,
  horizon-matched as in the corrected experiment). Known disclosure
  from prior audits: provider `vwap := close_adj`, so `VWAP0 ≡ 1.0`
  (1 of 158 features).
- **Model (single config):** LightGBM if importable in the locked env,
  else Ridge — decided by import availability only, not by results.
  - LightGBM: `LGBMRegressor(objective='mse', learning_rate=0.05,
    num_leaves=31, n_estimators=1000, early_stopping=50 on valid year,
    feature_fraction=0.8, bagging_freq=1, deterministic=True,
    seeds=20261210, n_jobs=1)`. (`n_jobs=1` is a safety override of the
    corrected experiment's `n_jobs=4`.)
  - Ridge fallback: `Pipeline(StandardScaler, Ridge(alpha=1.0))`,
    scaler fit on train fold only.
- **Folds:** expanding walk-forward, test years **2016–2022** (7 folds,
  autoresearch dev years); valid = Y−1; train = all earlier; purge:
  sample *t* usable iff its label (realised at open *t+6*) is strictly
  before the next segment start (≥6-trading-day embargo), per
  `last_usable_sample_idx` in the corrected runner.
- **Evaluation definition (identical for Qlib scores, incumbent, EW):**
  weekly signals = last trading day of each ISO week
  (`signal_dates_iso`); decision at signal close *t*, execution at the
  **next trading day's open**, held open-to-open to the next signal's
  execution open (~1 week); intervals ending after 2022-12-31 dropped.
  Realised interval return = `open[end]/open[exec] − 1` (actual
  interval, not the training label). **IC = mean over weekly signals
  of Spearman rank correlation(score, realised interval return)**
  over eligible symbols (finite score + finite realised return).
  Portfolio: Top-20 equal-weight by score, flat **5 bps per unit
  traded per asset** on `|Δweight|` at each execution, compounded
  daily open-to-open (autoresearch/`run_simple_baselines.run_segment`).
  EW baseline: buy-and-hold equal-weight over symbols with finite opens
  at span start and end. Incumbent `mom12_1` =
  `close[idx−21]/close[idx−252] − 1` (recent month skipped), scored
  through the same `evaluate_scores`.
- **Safety/budget:** CPU-only serial on EVERY python invocation:
  `CUDA_VISIBLE_DEVICES="" OMP_NUM_THREADS=1 MKL_NUM_THREADS=1
  OPENBLAS_NUM_THREADS=1 nice -n 15`, Qlib/lightgbm worker threads 1,
  `n_jobs=1`. Wall-clock cap 900 s for the Qlib path; if exceeded,
  stop after the last completed fold and label results partial.
  If the Qlib path cannot start within budget, record the exact
  blocker honestly instead of improvising installs.
- **Deps:** locked project env only (`uv run --locked` / project
  `.venv`). **No pip installs** (would require a lock-change PR).
  If `import qlib` fails, record the exact error and stop the Qlib
  path; the incumbent/EW baseline on the identical eval definition
  is still computed so the comparison target is on record.
- **Hypotheses (screening only):** H1 Qlib mean IC > incumbent mean IC
  on identical intervals. H2 (only if sim completes) Qlib Top-20
  compounded net > incumbent net and > EW net pooled 2016–2022.
  Neither outcome earns any promotion claim.

## Results

<!-- filled after the single preregistered run; see .json for machine record -->

**Outcome: BLOCKED at Qlib import — no Qlib fit was run.** Per the
preregistration's dep rule (locked env only, no pip installs without a
lock-change PR), the screen stopped at the first real Qlib invocation
attempt. This is recorded as the result, not worked around.

- **Exact blocker** (project `.venv`, python 3.12.3, invoked with
  `CUDA_VISIBLE_DEVICES="" OMP_NUM_THREADS=1 MKL_NUM_THREADS=1
  OPENBLAS_NUM_THREADS=1 nice -n 15`):
  `ModuleNotFoundError: No module named 'qlib'` — raised at
  `scripts/run_qlib_alpha158_screen.py` (`run_qlib_path`, `import qlib`).
  `grep -ci qlib uv.lock` = 0 hits and `pyproject.toml` declares no
  qlib/pyqlib dependency; LightGBM 4.7.0 *is* in the lock (optional
  `models` extra) and importable in the project venv, but Alpha158
  feature materialisation requires qlib itself. The historical
  `/tmp/i7-clean` venv (pyqlib 0.9.7 `--no-deps` + pinned deps, per
  #242/#263) no longer exists on this machine and was not recreated:
  recreating it would be an install outside the lock.
- **Qlib IC / net: `null` (not computed).** Delta vs incumbent: `null`.
  No Qlib signal, score, or simulation exists for this screen; H1/H2
  are **untested**, not failed.
- **Incumbent `mom12_1` on the identical eval definition** (computed
  before the Qlib attempt, frozen autoresearch harness, dev
  ≤2022-12-31, 105-sym survivorship-labelled universe, manifest
  632 files sha256-verified, calendar_dev 2010-01-04..2022-12-30):
  pooled mean weekly Spearman IC **0.01785** (363 signals, mean
  eligible 98.26), compounded net **+417.42%** (gross +439.67%),
  EW buy-and-hold net **+281.36%**, SPY net +124.83%, fold wins vs EW
  5/7, one-way turnover 42.10, span 2016-01-11..2022-12-27.
  Per-fold mean IC: 2016 −0.0234, 2017 +0.0657, 2018 +0.0250,
  2019 +0.0065, 2020 +0.0230, 2021 −0.0332, 2022 +0.0629.
  This reproduces campaign-1's re-evaluated incumbent
  (IC 0.01785, net +417.42%, EW +281.36%,
  `docs/evidence/autoresearch-campaign1-2026-12-11.json`) to float
  noise, validating the harness/provider path used here.
- **Runtime/resources:** total wall ≈8 s (user 2.19 s on the recorded
  run) for manifest verification (632 files), incumbent/EW
  evaluation, and the failed Qlib import; `elapsed_s` in JSON 6.55 s
  for the final committed run (identical blocker/incumbent values;
  only the import-line numbers shifted after a lint-only import
  reorder). Single-threaded
  (`n_jobs=1`, thread envs =1, CPU-only) throughout; far under the
  900 s cap. No setup threatened the ~15 min CPU bound — the blocker
  is a missing locked dependency, not compute.
- **To unblock (future, separately preregistered):** a lock-change PR
  adding pyqlib (pinned, e.g. 0.9.7 as in #242/#263) plus its pinned
  deps to `uv.lock`, or an explicitly approved pinned venv recipe
  recorded like `/tmp/i7-clean` was. The runner in this PR is ready:
  with qlib importable in the locked env it executes the single
  preregistered config unchanged (no sweep, no retuning).
- **Verdict:** framework — BLOCKED (dependency), strategy — UNTESTED.
  No promotion claim of any kind; informational-only as registered.

Machine record: `docs/evidence/qlib-alpha158-screen-2026-12-29.json`
(blocker traceback verbatim; incumbent folds/metrics in full).
