# I7 Optuna Hyperparameter Study — Preregistration (2026-12-29, memo only)

Status: **preregistered before any Optuna trial**. This memo is the
rank-8 `I7-OPTUNA` slice from
`docs/evidence/roadmap-gaps-inventory-2026-12-29.md` (roadmap I7 item 3:
"run a bounded real Optuna study on only the preregistered
training/validation split; retain all trials, seeds, budget and chosen
configuration; untouched holdout not used for tuning"). It specifies
the study only. **No Optuna code is added, nothing is installed, and
no trial is run in this slice.** Execution is a second, separately
gated slice (see "Execution precondition" below). A change to any
term below is a new preregistration.

Current admission state (unchanged by this memo): Optuna is
`ADOPTED-IN-PLAN`, `NOT PRESENT` as a dependency, `PLAN ONLY`
(`docs/reference/technology-decision-register.md`, Optuna row: MIT,
bounded Alpha Team hyperparameter search, not a portfolio solver;
requires preregistered search space/trial budget/seed, no test-set
optimization, immutable trial ledger, pruning/cost limits, and a
predeclared best-trial rule). I7 remains **OPEN**.

## Why this study, and what #375 already established

PR #375 (`docs/evidence/qlib-alpha158-screen-sidecar-2026-12-29.md`,
sidecar rerun of the #374 screen) ran exactly **one** preregistered
config end-to-end (Alpha158, dev ≤2022, purge 6, 56.5 s wall, all 7
folds, CPU serial `n_jobs=1`): LightGBM `learning_rate=0.05`,
`num_leaves=31`, `feature_fraction=0.8`, `n_estimators=1000` with
50-round early stopping on the valid year, `bagging_freq=1`, all
LightGBM seeds `20261210`, `deterministic=True`. Results on the
identical frozen harness, dev 2016–2022:

| Strategy | Mean weekly IC | Pooled net (5 bps) | Max DD |
|---|---|---|---|
| Qlib Alpha158 + LightGBM (#375 single config) | +0.021545 | +354.61% | −50.06% |
| Incumbent `mom12_1` (same eval) | +0.017849 | +417.42% | −34.84% |
| EW buy-and-hold | — | +281.36% | — |

#375 verdict: H1 (IC above incumbent, Δ +0.00370) numerically
supported, H2 (net above incumbent) **failed** — one-way turnover
220.35 vs incumbent 42.10 paid ~112 pp of gross to costs, and early
stopping fired almost immediately in every fold (best iterations
1–40 of 1000). The study below is therefore *not* a confirmation
run: it is a bounded hyperparameter search whose only lawful output
is one finalist config that must still survive the campaign gates
(multiplicity section). The expected outcome, stated before any
trial, is **discard** (see the adjusted-floor arithmetic below),
recorded either way.

## Frozen study contract

- **Study name:** `i7-optuna-alpha158-2026-12-29-v1` (direction:
  **maximize**). A materially different study gets a new name and a
  new preregistration.
- **Sampler:** Optuna `TPESampler(seed=20261229, n_startup_trials=10)`
  — Tree-structured Parzen Estimator, univariate (the default,
  independent-parameter) form, suited to this 3-parameter space.
  `n_ei_candidates` and any other sampler argument are frozen to the
  pinned version's defaults *in the execution manifest before the
  first trial* (see HEAD-gate); they may not be chosen after seeing
  trial results. The first 10 trials are sampler-startup (random)
  draws from the space; trial 0 is the enqueued #375 default (next
  section), which counts as one of the 40.
- **Pruner: none** (`pruner=None`, no intermediate per-fold values
  reported). Justification, frozen here so it cannot be revisited
  mid-study: the objective (pooled 7-fold mean IC) is only defined
  on a complete trial; reporting per-fold intermediates for pruning
  would select on early folds (2020 is an outlier fold in #375) and
  would create partial objectives with ambiguous budget accounting.
  Wall-clock caps (below) are the stop mechanism instead. The
  register's "pruning/cost limits" requirement is met by cost limits
  plus this explicit no-pruner choice, recorded as a decision.
- **Trial budget: 40 attempted trials, hard cap.** Every attempt
  counts — complete, failed, crashed, timed out, or invalid —
  including the enqueued trial 0. There is no extension, no resume
  to top up the budget, and no "free" retry inside the study.
- **Seeds (all frozen, none searched):**

  | Seed | Value | Source |
  |---|---|---|
  | Optuna sampler (`TPESampler.seed`) | `20261229` | study date; fixed here |
  | LightGBM `random_state`, `bagging_seed`, `feature_fraction_seed`, `data_random_seed` | `20261210` (all four, every trial) | #375 `SEED`, unchanged |
  | Campaign harness seed (`CampaignSpec.seeds`) | `(12345,)` | frozen `CampaignSpec` default, unchanged |

- **Enqueued trial 0 (anchor/sanity):** before `optimize`, the
  runner enqueues the exact #375 config (`learning_rate=0.05`,
  `num_leaves=31`, `feature_fraction=0.8`; all fixed parameters as
  in #375). Sanity gate: trial 0's objective must reproduce the
  #375 pooled mean IC `0.021544954659850776` to <1e-9. A mismatch is
  a harness failure: the study aborts, records a crash, and is not
  re-run with adjusted settings (campaign-5 pattern).

## Search space (derived from the #375 config params only)

Only parameters literally present in the #375 `fit_single_model`
config are searched. Ranges are bounded around the #375 point:

| Parameter | Optuna call | Range | #375 value (in range) |
|---|---|---|---|
| `learning_rate` | `suggest_float("learning_rate", 0.01, 0.20, log=True)` | [0.01, 0.20] log-uniform | 0.05 |
| `num_leaves` | `suggest_int("num_leaves", 7, 127)` | integers 7–127 | 31 |
| `feature_fraction` | `suggest_float("feature_fraction", 0.4, 1.0)` | [0.4, 1.0] | 0.8 |

**Fixed, never searched** (identical every trial, verbatim #375):
`objective="mse"`, `n_estimators=1000` as a cap only with
`early_stopping=50` on the valid year (best iteration is fit-derived,
not a search dimension), `bagging_freq=1`, `deterministic=True`,
`n_jobs=1`, seeds above; upstream Qlib `Alpha158` handler
(instruments = all 105 provider instruments, `2010-01-01..2022-12-31`,
`learn_processors=[]`); label `Ref($open,-6)/Ref($open,-1)-1`;
provider manifest fail-closed verify; the frozen evaluation harness
(below). The Alpha158 frame is materialised **once per study
invocation** and reused for every trial (same rows/masks as #375:
310,818 feature rows, 158 features, label-alignment check ≤1e-4);
a per-trial handler rebuild is not permitted because it would make
trials differ in inputs, not just parameters.

**Explicitly excluded from the space:** model family (the #375
Ridge fallback is an import-availability branch, not a search arm —
the study runs LightGBM in the pinned sidecar or does not run);
feature handler/set, label expression, universe, purge, fold
definition, `top_k`, costs, incumbent, `n_estimators`, early-stopping
patience, and `bagging_freq`. Searching any of these is a new
preregistration.

## Objective and evaluation definition (identical harness)

- **Objective returned to Optuna:** pooled **mean weekly IC** over
  dev folds 2016–2022, maximized — the campaign primary metric
  (`CampaignSpec.ic_min` floor and `min_delta` are defined on it).
  Net return, turnover, drawdown, and fold wins are recorded for
  every trial but are **not** part of the objective; that #375's
  H2 failed on net/turnover despite higher IC is disclosed here so
  the IC-only objective is a conscious, frozen choice, not an
  oversight. (A composite objective would be a different
  preregistration.)
- **Eval (verbatim #374/#375, frozen #276 accounting, imported
  never copied):** expanding walk-forward test years **2016–2022**
  (7 folds); valid = year Y−1; train = all earlier usable samples;
  purge 6 (`last_usable_sample_idx`: a sample at *t* is usable iff
  its label, realised at open *t+6*, is strictly before the next
  segment start). Weekly signals = last trading day of each ISO
  week; decision at signal close *t*, execution at the next trading
  day's open, held open-to-open ~1 week; intervals ending after
  2022-12-31 dropped. IC per signal = Spearman rank correlation of
  score vs realised interval return over eligible symbols; pooled
  IC = mean over the 363 weekly signals. Portfolio: Top-20
  equal-weight, flat **5 bps per unit traded per asset** on
  `|Δweight|`, compounded — via `evaluate_scores` in
  `src/advisorai/research/autoresearch.py`, with incumbent `mom12_1`
  and EW buy-and-hold recomputed on the identical eval in the same
  run, exactly as #375.
- **Incomplete trials have no objective:** a trial that does not
  complete all 7 folds (crash, timeout, insufficient rows, harness
  error) is recorded `FAIL` in the ledger, counts toward the 40,
  receives no imputed objective, and can never be the best trial.

## Holdout-untouched statement

- **Sealed 2023+ is never touched.** Wording matters: 2023–2025 is
  *consumed/viewed* data (prior experiments read it; roadmap/I7
  audit records it VIEWED), so this study claims **no fresh holdout**
  — it claims only that 2023+ is excluded *a priori* and unread by
  every trial. No fresh forward holdout exists or is created here
  (that requires a wide PIT universe and genuinely future data per
  the I7 reopen criteria; `I7-QLIBUNIV` remains credential-blocked).
- **Mechanism (fail-closed, identical to #375/campaigns):** handler
  `end_time=2022-12-31`; calendar truncated to ≤2022-12-31 before
  any read, with an explicit raise if truncation fails;
  `CampaignSpec.window_end` refuses any value >2022-12-31 and
  `dev_years` must lie within 2016–2022 (both enforced in
  `__post_init__`); bars truncated before scoring. The study
  evidence must assert `max_date_used ≤ 2022-12-30` and
  `max_interval_end ≤ 2022-12-31` (the #375 recorded values).
  Any detection of a date >2022-12-31 reaching a trial aborts the
  study as BLOCKED; it is not retried with adjusted settings.
- **Carried caveats (unchanged):** survivorship **HIGH** (105
  present-day tickers, 0 delisted, not PIT membership); provider
  `vwap := close_adj` (`VWAP0 ≡ 1.0`, 1 of 158 features). Relative
  comparisons on identical eligibility/execution are interpretable;
  unbiased performance claims are not.

## Multiplicity accounting: Optuna trials vs campaign trials

Two record types, **one** multiplicity ledger — the double-counting
loophole closed in `docs/plans/autoresearch-evaluation-2026-12-11.md`
("loop trials and Optuna trials are one counted budget") stays
closed here:

- **Optuna trials are not campaign trials.** They receive no
  `decide_verdict`, no keep/discard, and no Research Brain campaign
  trial record. The sampler ranks configs; that is all. `optuna_attempted`
  counts every objective attempt (cap 40, failures included).
- **Promotion still requires the campaign gates.** Exactly **one**
  finalist (best-trial rule below) may be submitted, in a *separate
  follow-on slice under its own preregistration*, as a single
  campaign trial through `decide_verdict`
  (`src/advisorai/research/autoresearch.py`). It is *kept* (dev
  incumbent replacement within that campaign only, `promoted=false`
  everywhere, no PAPER admission) iff **all** frozen legs pass:
  pooled mean IC ≥ trial-adjusted floor
  `0.03 + 0.001 × trials_attempted`; pooled mean IC ≥ incumbent
  IC + `0.005` (fail-closed if incumbent missing; #375 recorded
  incumbent IC 0.017849…, threshold ≈0.02285, but the follow-on
  campaign re-evaluates the incumbent same-run); pooled net > EW
  pooled net; fold wins vs EW ≥ 4 of 7.
- **Carried multiplicity (frozen here, stricter than a fresh
  reset):** the follow-on campaign's `trials_attempted` for its
  single trial is `optuna_attempted` (the actual count from the
  study ledger, not the reset campaign index). At the full budget
  that is `0.03 + 0.001 × 40 = 0.070` — vs which the #375 config's
  0.021545 and any plausible 3-parameter variant are expected to
  **discard**. This is deliberate: 40 looks at the dev data cannot
  be laundered into a trial-0 floor of 0.030. Prior dev looks
  (#375 screen, #377 sticky, campaign 5) are disclosed in the
  follow-on preregistration as prior evaluations; they are not
  silently re-counted or silently forgotten.
- **Best-trial rule (predeclared, register requirement):** the sole
  finalist is `argmax(objective)` over **COMPLETE** trials only,
  ties broken by lowest trial number. No runner-up substitution:
  if the best trial fails any campaign leg (e.g. net ≤ EW despite
  top IC — the #375 failure shape), the outcome is discard. Picking
  a different trial by net/turnover after seeing all results would
  be an uncounted second selection and is prohibited.

## Compute budget estimate (from the #375 timing, 56.5 s/screen)

#375 measured 56.5 s wall (runner `elapsed_s` 55.95) for one full
7-fold screen including one-time Alpha158 materialisation, CPU-only
serial. Sizing the study on that per-screen cost as the conservative
per-trial ceiling (the frozen design materialises features once, so
expected per-trial cost is lower — but **no trial is added because
a trial ran fast**):

| Trials | Ceiling at 56.5 s/trial | vs study wall cap 3600 s |
|---|---|---|
| 20 (CampaignSpec default `trial_budget`) | 1130 s ≈ 18.8 min | 31% |
| **40 (chosen)** | **2260 s ≈ 37.7 min** | **63%** |

40 is chosen because TPE needs the 10 startup trials plus a guided
phase long enough to exploit a 3-D space, and 40 still fits the
frozen `CampaignSpec.wall_budget_seconds=3600` default with headroom
for materialisation and ledger export. Hard caps, whichever fires
first: **40 attempted trials; 3600 s study wall; 300 s per-trial
wall** (a trial exceeding 300 s is a timeout: recorded, counted,
no objective). Environment identical to #375: pinned sidecar venv
(pyqlib 0.9.7 / LightGBM 4.7.0, CPython 3.12.3), `CUDA_VISIBLE_DEVICES=""`,
all thread envs =1, `n_jobs=1`, concurrency 1, `nice -n 15`; main
lock untouched by this study (any lock change is a separate PR).
Peak RSS and per-trial wall seconds are recorded per trial.

## Stop rules (any termination is final for this preregistration)

The study stops at the first of: (1) 40 attempted trials; (2) 3600 s
study wall; (3) trial-0 sanity mismatch (>1e-9 vs #375 IC) —
harness failure, abort; (4) any >2022-12-31 date, provider-manifest
mismatch, or label-alignment failure (>1e-4) — abort as BLOCKED;
(5) Optuna version differing from the version frozen in the
execution manifest, or import failure in the sidecar — abort before
trial 0, recorded as BLOCKED (no improvised installs mid-study).
After any stop: no rerun, no extension, no seed/space/sampler
change, no resuming the study to add trials. A follow-up needs a
new preregistration and a new study name.

## HEAD-gate and execute-once discipline (for the future runner)

The execution slice must implement, and its PR must demonstrate,
the campaign-pattern guards (campaigns 1–5 / #351):

- The runner **refuses to start** unless this memo is present in
  `HEAD` (blob recorded in the run manifest), the env flag
  `ADVISORAI_RUN_I7_OPTUNA=1` is set, the pinned sidecar freeze
  (including the exact Optuna version, MIT license recorded)
  matches the environment, and no study with this name / output
  ledger already exists (execute-once: a second invocation with
  the same study name fails closed).
- The runner is committed in a **separate PR after this memo
  merges** and before any trial; the trial-0 sanity gate, the
  2023+ truncation asserts, and the budget caps are code-level
  refusals, not operator promises.
- Evidence (outside git, immutable local artifacts root; only the
  manifest/summary committed): full Optuna trial ledger exported
  immutably — every trial number, params, sampler seed, objective
  or FAIL reason, per-fold IC/net/drawdown, pooled net %, turnover,
  best iteration per fold, wall seconds, LightGBM seeds — plus
  HEAD commit, this memo's blob hash, provider manifest SHA-256
  and verified-file count, sidecar freeze, thread-env record, and
  the sealed-window asserts. All trials/seeds/budget retained,
  including every failure (roadmap I7.3).

## Execution precondition and downstream path

Per the gaps inventory, execution is a second slice **gated on
beating the recorded baselines**: the study itself only *searches*;
its finalist earns a campaign trial, and a *kept* label only by
beating the recorded incumbent (IC 0.017849…, net +417.42%) and EW
(+281.36%) through **all** campaign legs at the carried floor
above. Expected outcome is discard at the adjusted floor. Whatever
the outcome: no promotion authority, no orders, no PAPER-V1 claim,
I7 stays OPEN, and any finalist still owes NautilusTrader
independent replay (`I7-NAUTREPLAY`) before any wider claim. This
memo closes only the preregistration half of `I7-OPTUNA`; the
bounded study itself remains outstanding until the gated execution
slice runs.

## Sources

- Inventory item `I7-OPTUNA` (rank 8, CPU-actionable-now):
  `docs/evidence/roadmap-gaps-inventory-2026-12-29.md` (+ `.json`).
- Roadmap I7 completion item 3 and Qlib/baseline evidence:
  `docs/plans/native-first-integration-roadmap.md` (I7 section).
- #375 timing/config/results:
  `docs/evidence/qlib-alpha158-screen-sidecar-2026-12-29.md` (+ `.json`);
  runner `scripts/run_qlib_alpha158_screen.py`
  (`fit_single_model`: lr 0.05, num_leaves 31, feature_fraction 0.8,
  seeds 20261210, early stopping 50).
- Frozen harness/gates: `src/advisorai/research/autoresearch.py`
  (`CampaignSpec`: `trial_budget=20`, `wall_budget_seconds=3600`,
  `ic_min=0.03`, `ic_tightening_per_trial=0.001`, `min_delta=0.005`,
  `min_fold_wins=4`, `seeds=(12345,)`, window/dev-year guards;
  `decide_verdict`); one-budget multiplicity rule:
  `docs/plans/autoresearch-evaluation-2026-12-11.md` §4–5.
- HEAD-gate/execute-once pattern:
  `docs/plans/autoresearch-campaign5-preregistration-2026-12-29.md`.
- Admission: `docs/reference/technology-decision-register.md`
  (Optuna row, ADOPTED-IN-PLAN / NOT PRESENT / PLAN ONLY).
