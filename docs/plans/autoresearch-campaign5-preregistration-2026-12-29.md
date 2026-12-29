# Autoresearch Campaign 5 — Sticky-Qlib Formal Closure Trial Preregistration (2026-12-29)

Status: **preregistered before any campaign-5 trial**. This document is
committed in a distinct commit before the runner exists and before any
trial executes; its commit predates every trial record it governs
(HEAD-gate pattern, campaigns 1–4 / #351: the runner refuses unless
this file is in HEAD and `ADVISORAI_RUN_CAMPAIGN5=1`). A change to any
term below is a new preregistration.

Scope label: **exploratory-dev only, formal closure**. No promotion
authority exists in this campaign. Purpose is the formal
preregistered closure of the #377 sticky-Qlib variant through the
autoresearch campaign gates, with Research Brain persistence of the
verdict — **not** tuning, not a search for a keep.

## Expected outcome, stated BEFORE the run

**DISCARD is the expected verdict**, on numbers already recorded by
#375/#377 before this preregistration exists:

- Sticky/control pooled mean weekly IC +0.02154 (exact recorded
  0.021544954659850776) is **below** the trial-0 adjusted floor
  0.03 + 0.001×0 = **0.030**.
- ΔIC vs incumbent `mom12_1` is +0.00370 (recorded
  0.0036955747240545733), **below** the required +0.005.
- Pooled net > EW (+464.04% vs +281.36% in #377) and folds ≥ 4/7
  (4/7 in #377) are expected to pass their legs.

This campaign exists to record that expected discard formally, per
gate leg, in the Research Brain — the #377 screen was
informational-only with no campaign trial record. No parameter sweep
is authorised to change this outcome (see no-sweep statement below).

## Campaign contract (frozen)

- `campaign_id`: `campaign5-2026-12-29`, a `CampaignSpec` with
  `feature_contract_version=1` (legacy harness; the candidate is a
  precomputed score matrix, not generated candidate code),
  `trial_budget=1`, `call_budget=1` (no generation calls exist in
  this campaign; `calls_used=0` for the single trial),
  `wall_budget_seconds=900`, over the frozen #276 accounting
  (`scripts/run_simple_baselines.py`, imported never copied) via
  `evaluate_scores` / `decide_verdict`
  (`src/advisorai/research/autoresearch.py`). One trial, executed
  **once**: any termination ends the campaign; no rerun, no
  extension, no post-hoc tuning.
- Runner: `scripts/run_autoresearch_campaign5.py` (committed after
  this preregistration and before the trial; refuses unless this
  preregistration is in HEAD, `ADVISORAI_RUN_CAMPAIGN5=1`, and the
  campaign-5 evidence file does not yet exist — the
  execute-once guard, campaign 4 pattern).
- Trial numbering (verbatim gate formula): the single candidate is
  **trial_index 0** (0-based, first and only trial), so
  `trials_attempted=0` and the adjusted IC floor at this trial is
  `0.03 + 0.001 × 0 = 0.030`. Numbering resets per campaign, as in
  campaigns 1–4 (each campaign's T0 floor is 0.030; campaign 4's
  T7 floor was 0.037 at index 7).

### The single candidate (exact #377 sticky rule; no sweep)

**No parameter sweep.** Exactly one rule and parameter set is tested:
the frozen #377 rule verbatim. No alternative K, retention rank,
fill rule, feature set, model, seed, or cost assumption is run,
compared, or substituted in this campaign. Any other variant would
require a new preregistration.

- **Rule (verbatim #377):** portfolio size **K = 20**, retention
  rank **R = 30**, fill Top20. At each weekly signal, over the same
  eligible set the frozen harness uses for weights (finite score at
  that signal AND finite realised interval return), rank eligible
  symbols by score descending, ties by symbol ascending, 1-indexed:
  1. **Retain:** every previously held symbol whose current rank is
     ≤ 30 (held symbols absent/ineligible at this signal are dropped).
  2. **Fill:** fill the remaining slots to 20 from symbols in the
     current Top-20 not already retained, in rank order, taking only
     as many as needed to reach 20 holdings.
  3. If fewer than 20 symbols are eligible, holdings are retained
     plus Top-20 (all remaining eligible in rank order) up to the
     eligible count; weights stay equal-weight over actual holdings.
  4. First signal: no previous holdings, so holdings = Top-20.
     State carries continuously across year/fold boundaries in
     chronological signal order (one pooled portfolio; per-fold
     numbers are reporting slices). Equal weight `1/|holdings|`.
- **Implementation by import, never re-implemented:**
  `scripts/run_qlib_alpha158_sticky.py::sticky_weights` /
  `sticky_evaluate` (the #377 runner on main), which feeds the
  sticky weights through the same `run_segment` accounting
  `evaluate_scores` uses (flat 5 bps per unit traded per asset).
- **Signals (identical regeneration path as #375/#377):** the
  identical #375 path —
  `scripts/run_qlib_alpha158_screen.py::run_qlib_path` (same seed
  20261210, same LightGBM config, same folds 2016–2022, purge 6,
  label `Ref($open,-6)/Ref($open,-1)-1`, sidecar venv pyqlib 0.9.7 /
  LightGBM 4.7.0). #375 saved no score series, so scores are
  regenerated by that runner path, not reused from a saved file.
- **Control leg (harness sanity, same run):** non-sticky
  `evaluate_scores` on the regenerated signals must reproduce #375
  (mean IC 0.021545, exact recorded 0.021544954659850776). The
  runner fails closed unless same-run control IC matches #375 to
  <1e-9 and sticky IC equals same-run control IC to <1e-9 (IC is a
  property of raw scores, untouched by sticky selection, per #377).
  A mismatch ends the trial as a harness failure, recorded as such —
  it is never silently accepted or re-run with adjusted settings.

### Keep criteria (identical to campaigns 1–4, frozen, verbatim)

A candidate is **kept** (dev-incumbent replacement within this
campaign only) iff ALL pass (`decide_verdict`, #304):

- pooled mean IC ≥ trial-adjusted floor
  `0.03 + 0.001 × trial` — at trial_index 0: **≥ 0.030**;
- pooled mean IC ≥ incumbent IC + `0.005` (fail-closed if incumbent
  IC missing; incumbent re-evaluated once on the campaign snapshot:
  recorded IC 0.017849379935796203, so threshold ≈ 0.02285);
- pooled net % > EW buy-and-hold pooled net % (frozen harness;
  recorded +281.36%);
- fold wins vs EW ≥ 4 of 7 dev folds (years 2016–2022).

Otherwise `discard` (or `crash`/`timeout` as typed). The verdict and
**each gate leg separately** are reported. No criterion is tuned
after seeing results; the adjusted floor is a formula, never a
choice. **No promotion authority** (`promoted=false` everywhere).

### Incumbent seed

`mom12_1` (12-1 momentum) under the frozen harness, re-evaluated on
this campaign's snapshot and recorded (campaigns 1–4 / #375 / #377:
IC 0.01785, net +417.42%, 5/7 folds).

### Data discipline (identical to campaigns 1–4 and #375/#377)

- Dev window only: bars truncated to `window_end=2022-12-31`
  **before** any read/scoring. 2023+ is CONSUMED/VIEWED and is
  never read by this campaign.
- Provider: the qlib universe at
  `/home/maaro/omp-campaign3-data/qlib-universe`, verified
  fail-closed against its manifest
  (`docs/evidence/qlib-universe-manifest-rebuilt-2026-12-13.json`;
  runner refuses on any mismatch) before any price is read.
  Manifest SHA-256 and verification counts recorded in the evidence.
- Survivorship label (carried, HIGH residual bias): 105 present-day
  tickers, constituents selected with hindsight, not PIT. Provider
  `vwap := close_adj` caveat as #375. Only relative comparisons on
  identical eligibility/execution are interpretable.

### Safety / budget posture (hard)

- CPU-only serial on **every** python invocation, sidecar included:
  `CUDA_VISIBLE_DEVICES="" OMP_NUM_THREADS=1 MKL_NUM_THREADS=1
  OPENBLAS_NUM_THREADS=1 nice -n 15 /tmp/omp-qlib-venv/bin/python`,
  `n_jobs=1`, concurrency 1.
- Wall-clock cap 900 s for the whole trial including signal
  regeneration (#377 run took ~50 s). No installs; sidecar venv as
  pinned in #375 (pyqlib 0.9.7 / LightGBM 4.7.0).
- No generation calls, no network model calls, no spend ($0 by
  construction), no orders, no promotion writes.

### Logging and Research Brain persistence (record of record)

Per #304: the single trial (keep, discard, crash, or timeout) is
stored in the Research Brain registry (`ResearchRegistry`,
`var/research-campaign5/research-registry.sqlite3`, gitignored) via
the campaign `_store_trial` path — a `CandidateFactorArtifact` plus
an `ExperimentArtifact`, linked `factor_tested_by_experiment`,
status `REJECTED` on discard (or `VALIDATED` only on a keep, which
is not expected and still carries no promotion). The runner then
retrieves the factor and experiment and records their statuses
and the registry counts before/after in the evidence (promotion
count must be unchanged). Discarded trial detail lives in the
registry + evidence JSON; **no per-trial negative-results-log
entries**. A single NR entry records the campaign-level reusable
learning: **NR-2026-12-29-17** (next free number after
NR-2026-12-29-16 on main at preregistration time; verified before
writing).

## Preregistered measurement plan (exactly what the evidence reports)

Per the single trial: verdict, pooled mean IC, pooled net % (and
EW/SPY nets), one_way_turnover, pooled max drawdown %, fold wins vs
EW (of 7), per-fold IC/net/drawdown, adjusted IC floor at trial 0,
incumbent+0.005 threshold, each gate leg pass/fail separately,
discard reasons from `decide_verdict`, sticky diagnostics (mean
retained/entered/exited per signal), wall seconds.
Harness sanity: same-run control IC and its delta vs #375 exact
0.021544954659850776; sticky-vs-control IC delta; incumbent
re-evaluation. Reproducibility: HEAD commit at run start,
preregistration-in-HEAD boolean, provider manifest SHA-256 +
verification counts, bars span/counts, signal provenance (best
iterations per fold from the #375 path diagnostics), registry
counts before/after with factor/experiment retrieval statuses,
thread-env record, `n_jobs=1`, sealed ≤2022-12-31 assertion
(`bars.max_date ≤ window_end`, max interval end ≤ 2022-12-31).

## Stop conditions

Trial budget (1), wall budget (900 s), harness-sanity invariant
failure (recorded as crash, campaign ends — no re-run with adjusted
settings), or provider/manifest refusal before any trial. **Any
termination is final for this preregistration**: no rerun and no
extension afterward, whatever the outcome; a follow-up needs a new
preregistration.
