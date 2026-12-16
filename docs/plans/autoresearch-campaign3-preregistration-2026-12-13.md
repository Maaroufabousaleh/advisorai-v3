# Autoresearch Campaign 3 — Dual-Arm Preregistration (2026-12-13)

Status: **preregistered before any trial**. This document is committed
before either arm executes a trial; its commit predates every trial
record it governs (runner-enforced: the runner refuses unless this
file is in HEAD, the campaign-1/2 pattern). A change to any term
below is a new preregistration.

Scope label: **exploratory-dev only**. No promotion authority exists
in this campaign; a "keep" advances the dev incumbent for the next
trial within its arm and records a non-approved validation proposal
in the Research Brain. Nothing here promotes, admits, or trades.

This is the successor to campaigns 1–2 (#314, #321), now under the v2
FeatureFrame contract (#330) and the #332-hardened relay. The
closes-only limitation that made liquidity-conditioned momentum
untestable-by-interface in campaigns 1–2 is lifted by #330: volume
is loaded PIT into `BarsData`/`FeatureFrame`
(`dollar_volume = close × volume` approximation, `liquidity_20` =
20d mean dollar volume with min_periods=20, `realized_vol_20`,
per-date cross-sectional pct ranks). Campaign 3 is a **matched
dual-arm comparison**: Arm A (deterministic, no LLM) vs Arm B
(Hermes autoresearch v2) over identical gates, harness, data, and
incumbent. The question is not whether any candidate keeps; it is
whether LLM generation beats a small frozen set of deterministic
specifications at equal gate discipline.

## Campaign contract (frozen)

- `campaign_id` base: `campaign3-2026-12-13`; per-arm specs
  `campaign3-armA-2026-12-13` (deterministic) and
  `campaign3-armB-2026-12-13` (Hermes), each a `CampaignSpec` with
  `feature_contract_version=2`, over the frozen #276 accounting
  (`scripts/run_simple_baselines.py`, imported never copied) via
  `evaluate_scores` / `decide_verdict` (`src/advisorai/research/autoresearch.py`).
- Candidate interface (both arms): pure
  `score(frame, symbol, idx) -> float | None`, `import math` only,
  AST allowlist unchanged (#330: no import surface widened for v2).
  `frame` is the PIT-sliced v2 payload: no row beyond `idx` exists
  in the payload handed to the candidate.
- Runner: `scripts/run_autoresearch_campaign3.py` (committed before
  any trial; refuses unless this preregistration is in HEAD and
  `ADVISORAI_RUN_CAMPAIGN3=1`).

### Arm A — deterministic specs (no LLM, exactly ≤6)

Frozen now, in trial order. All are closes/volume-derived from the
v2 frame only; `mom63_5 = close[idx-5]/close[idx-63] − 1` (None if
either close missing/non-finite/≤0 or `idx < 63`);
`mom12_1 = close[idx-21]/close[idx-252] − 1` (None likewise,
`idx < 252`); `vol = realized_vol_20[symbol][idx]`;
`liq_rank = ranks["liquidity_20"][symbol][idx]`.

| # | Spec | Frozen definition |
|---|---|---|
| A0 | low-vol | `−vol` (rank by negative realized_vol_20); None if vol unavailable |
| A1 | liquidity-conditioned momentum | `mom63_5 × 0.25` if `liq_rank < 1/3`, else `mom63_5` (bottom dollar-volume tercile shrunk) |
| A2 | liquidity-conditioned momentum (tercile ladder) | `mom63_5 × (0.25 if liq_rank < 1/3 else 0.5 if liq_rank < 2/3 else 1.0)` |
| A3 | volume-momentum interaction | `mom63_5 × liq_rank` |
| A4 | vol-scaled momentum refinement | `mom12_1 / vol`; None if vol unavailable or ≤0 |
| A5 | vol-scaled momentum refinement (63-5) | `mom63_5 / vol`; None if vol unavailable or ≤0 |

Arm A generator is a deterministic in-process generator returning
these six candidate codes verbatim (code SHA-256 recorded per trial);
it makes **zero** LLM calls. Arm A evaluation is exact-reproducible:
re-running the same code on the same provider snapshot yields
bit-identical scores; the evidence builder re-evaluates each Arm A
spec and asserts equality with the recorded metrics.

### Arm B — Hermes autoresearch v2

#### Hypothesis families (only these, in priority order)

1. **Low-volatility** — rank by `−realized_vol_20`, or
   reward-to-vol forms (return per unit trailing volatility).
2. **Liquidity-conditioned momentum** — `mom63-5` style momentum
   conditioned on dollar-volume/`liquidity_20` terciles or ranks
   (now computable in-interface under v2; untestable in campaigns 1–2).
3. **Volume-momentum interaction** — momentum scaled/interacted by
   volume or dollar-volume ranks/levels.
4. **Reversal-refinement (campaign-2 T0 lineage)** — refinements of
   campaign-2 T0 (vol-scaled, clipped 1–5d reversal with trend
   alignment; campaign-2 best, IC 0.02088, still a discard),
   varying one axis at a time.

#### Budgets (hard stops)

| Budget | Arm A | Arm B |
|---|---|---|
| Trials | exactly 6 frozen specs | ≤ 12 |
| Upstream model calls (loop accounting, count-at-dispatch) | 0 (no LLM) | ≤ 40 |
| Upstream calls (observed at proxy, `/v1/chat/completions` posts) | 0 | ≤ 40 |
| Upstream calls per generation | — | ≤ 5 (hard kill beyond) |
| Wall clock | ≤ 1800 s (loop) | ≤ 1800 s (loop, checked between trials) |
| Spend | $0 | $0 — free-tier upstream only (`:free` id) |

Call accounting, as campaigns 1–2: the loop charges the
per-generation expected cap (5) at dispatch for every generation,
so loop calls can exceed observed proxy posts; both accountings are
enforced against the same 40 cap and both are reported. The
generator hard-kills a generation exceeding its per-generation
observed cap and raises `GeneratorExhausted` before any generation
that could breach 40 observed posts.

### Keep criteria (identical both arms, frozen)

A candidate is **kept** (dev-incumbent replacement within its arm
only) iff ALL pass (`decide_verdict`, #304):

- pooled mean IC ≥ trial-adjusted floor
  `0.03 + 0.001 × trials_attempted` (per-arm trial index, 0-based;
  crashes and discards included);
- pooled mean IC ≥ incumbent IC + `0.005` (fail-closed if incumbent
  IC missing; incumbent re-evaluated once on the campaign snapshot
  and shared by both arms);
- pooled net % > EW buy-and-hold pooled net % (frozen harness);
- fold wins vs EW ≥ 4 of 7 dev folds (years 2016–2022).

Otherwise `discard` (or `crash`/`timeout` as typed). No criterion is
tuned after seeing results; the adjusted floor is a formula, never
a choice. **No promotion authority in either arm.**

### Incumbent seed

`mom12_1` (12-1 momentum) under the frozen harness. Campaigns 1–2
re-evaluated it at IC 0.01785 on the 2026-12-11 rebuilt provider;
campaign 3 re-evaluates it on its own snapshot (below) and records
the value. Small drift does not change the seed.

### Data discipline (identical to campaigns 1–2)

- Dev window only: bars truncated to `window_end=2022-12-31`
  **before** any read/scoring. 2023+ is CONSUMED/VIEWED and is
  never read by this campaign.
- Provider: the qlib universe rebuilt 2026-12-13 with the unchanged
  builder (`scripts/build_qlib_universe.py`; the /tmp provider from
  campaigns 1–2 was lost to a tmp wipe) at
  `/home/maaro/omp-campaign3-data/qlib-universe`, verified
  fail-closed against its generated manifest
  (`docs/evidence/qlib-universe-manifest-rebuilt-2026-12-13.json`,
  committed with the results; runner refuses on any mismatch)
  before any price is read. Rebuild provenance, file count, and
  manifest SHA-256 are recorded in the evidence.
- Survivorship label (carried, HIGH residual bias): present-day
  tickers, constituents selected with hindsight. Only relative
  comparisons on identical eligibility/execution are interpretable.

### Generation and sandbox posture

- Arm B generator: Hermes (agent venv) via host loopback LiteLLM
  proxy, upstream `openrouter/meta/muse-ember-1.1:free` behind alias
  `hermes-smoke-free` — the #303/#317 pattern with the
  #332-hardened relay (direct-load stdlib core, short /tmp UDS
  paths, connect-probe readiness, flushed startup logs, typed
  stale-socket fast-fail). The real OpenRouter key never enters the
  sandbox: resolved in the proxy process only via
  `CredentialResolver` (LITELLM scope, source name cited, value
  never recorded); sandbox child receives a synthetic key only.
  Secrets are never sourced into a shell.
- Generation network: **isolated netns** — bwrap `--unshare-all`
  with NO `--share-net`; the only socket crossing into the sandbox
  is the proxy UDS published by the host loopback relay and consumed
  by the in-sandbox relay shim. (Declared pattern as campaigns 1–2,
  not the #304 share-net wiring.)
- Candidate evaluation (both arms): the **v2 bwrap no-network
  runner wired in this campaign** (demonstrator v2 eval runner:
  FeatureFrame payload in, PIT-sliced per signal inside bwrap,
  `--unshare-all`, `--cap-drop ALL`). Fail-closed posture is
  preserved and correct: if bwrap, the Hermes venv/clone, or the
  sandbox work dir is unavailable, evaluation raises typed
  `SandboxUnavailable` and the arm stops — **no subprocess fallback
  for live candidates, and no legacy-closes downgrade for v2
  candidates** (#330's fail-closed invariant, now satisfied by a
  real v2 runner instead of a refusal). The spawn-subprocess v2
  path remains the test/fake-generator path only, and is used by
  the evidence builder solely to recompute identical scores for
  regime splits (see Measurement) — never to score a trial.
- Execution requires the explicit env gate
  `ADVISORAI_RUN_CAMPAIGN3=1`; without it the runner refuses before
  spawning anything.

### Logging (record of record)

Per #304: every trial (keeps, discards, crashes, timeouts) in both
arms is stored in the Research Brain registry (`ResearchRegistry`,
`var/research-campaign3/research-registry.sqlite3`, gitignored) and
mirrored to per-arm campaign JSONL logs. Discarded trials live in
the registry/JSONL only; **no per-trial negative-results-log
entries**. A single NR entry (next sequential id,
NR-2026-12-13-14) records the campaign-level reusable learning for
both arms, judged on the evidence.

## Preregistered measurement plan (exactly what the evidence reports)

All rates use **trials attempted** (logged `TrialRecord`s) per arm
as the denominator. A `GeneratorInfrastructureFailure` before
Hermes launches stops Arm B typed (`infrastructure_failed`),
consumes no trial, and is reported in the infrastructure row.

Per arm, per trial: verdict, family, hypothesis, code SHA-256,
pooled mean IC, pooled net % (and EW/SPY nets), one_way_turnover,
pooled max drawdown %, fold wins vs EW (of 7), per-fold
IC/net/drawdown, adjusted IC floor at that trial index, discard
reasons, wall seconds. Regime splits (same frozen `evaluate_scores`
on dev-year subsets of the identical score matrix): **≤2019**
(2016–2019), **2020**, **≥2021** (2021–2022) — each reporting mean
IC, pooled net %, one_way_turnover, pooled max drawdown %, n
intervals. (Campaign 3 extends `evaluate_scores` additively with
pooled/per-fold `max_drawdown_pct` from the existing segment
metrics; no gate reads it.)

Comparison (matched): Arm A vs Arm B on every metric above —
evaluated count/rate, best IC, keeps, mean turnover, worst
drawdown, regime ICs — plus Arm B-only generation metrics:

- **Valid-generation rate** = Arm B trials whose generation
  completed with a contract-valid artifact (`status=completed`)
  ÷ trials attempted.
- **Evaluated rate** = trials with computed harness metrics
  ÷ trials attempted (per arm).
- **Distinct hypotheses / code hashes**: distinct normalized
  hypothesis summaries among contract-valid generations, and
  distinct candidate code SHA-256 excluding the loop's
  `# generator failed` crash placeholder (per arm; Arm A specs are
  distinct by construction and reported as the control).
- **Failure taxonomy** (Arm B, frozen mapping as campaign 2):
  `infra` / `contract` / `prompt` / `model` / `evaluated` /
  `unclassified`, applied by the runner from recorded exception
  types and reason strings.
- **Reproducibility**: HEAD commit at run start, provider manifest
  SHA-256 + verification counts, incumbent re-evaluation, per-trial
  prompt SHA-256 (Arm B; prompts are deterministic given prior
  results), code hashes, observed proxy posts per trial, wall
  seconds, registry counts before/between arms/after, JSONL line
  counts vs trials, secret-absence scan of the evidence blob, and
  the Arm A exact re-evaluation assertion. Arm B generation is a
  hosted free-tier model call and is not bit-reproducible; the
  record carries prompt/code hashes so every candidate is auditable.

## Stop conditions

Per arm: trial budget, call budget (either accounting, Arm B),
wall budget, generator exhaustion, infrastructure failure, or
sandbox unavailability — whichever the loop reports as
`stop_reason`. Exceeding a budget is a campaign failure, not a
rounding choice. Arm A always runs to its 6 frozen specs unless a
stop condition fires; Arm B runs after Arm A completes.
