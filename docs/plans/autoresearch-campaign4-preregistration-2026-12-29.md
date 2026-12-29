# Autoresearch Campaign 4 — Hermes v2 (super-vl) Preregistration (2026-12-29)

Status: **preregistered before any trial**. This document is committed
in a distinct dated commit before the runner exists and before any
trial executes; its commit predates every trial record it governs
(runner-enforced: the runner refuses unless this file is in HEAD and
`ADVISORAI_RUN_CAMPAIGN4=1` — the campaign 1–3 pattern). A change to
any term below is a new preregistration.

Scope label: **exploratory-dev only**. No promotion authority exists
in this campaign; a "keep" advances the dev incumbent within the
campaign and records the trial in the Research Brain registry.
Nothing here promotes, admits, or trades.

This campaign is the preregistered reopen of campaign 3 Arm B
(NR-2026-12-13-14: "Arm B only under a new preregistration naming a
currently-available $0 model"). Campaign 3 Arm B measured nothing
about the model or prompt: the pinned `meta/muse-ember-1.1:free`
free slug had been retired upstream (HTTP 404 on all 8 generations,
no substitution made). The muse slug is now formally retired in
code (#342 re-pin) and must fail closed, never fall back to its paid
counterpart. Campaign 4 therefore runs a **single Hermes arm** on
the v2 FeatureFrame contract (#330) with the re-pinned primary
`nvidia/nemotron-3.5-super-vl:free` (verified $0, all pricing
fields, in the 2026-12-29 catalogue snapshot
`configs/models/model-catalogue-summary.json`, `verified_free`;
council re-qualification 4/4 calls at $0.0 in #348). Campaign 3
Arm A already rejected its six frozen deterministic specs under
identical gates; campaign 4 asks the narrower question campaign 3
Arm B could not answer: can LLM (Hermes/super-vl) generation on the
v2 contract produce a candidate that passes the frozen gates?

## Campaign contract (frozen)

- `campaign_id`: `campaign4-2026-12-29`, a `CampaignSpec` with
  `feature_contract_version=2`, over the frozen #276 accounting
  (`scripts/run_simple_baselines.py`, imported never copied) via
  `evaluate_scores` / `decide_verdict`
  (`src/advisorai/research/autoresearch.py`). One arm, one bounded
  run, executed **once**: any termination ends the campaign; no
  rerun, no extension, no post-hoc tuning.
- Candidate interface: pure `score(frame, symbol, idx) -> float | None`,
  `import math` only, AST allowlist unchanged (#330). `frame` is the
  PIT-sliced v2 payload (dollar volume now computable in-interface:
  `dollar_volume`, `liquidity_20`, `realized_vol_20`, per-date
  cross-sectional pct ranks); no row beyond `idx` exists in the
  payload handed to the candidate.
- Runner: `scripts/run_autoresearch_campaign4.py` (committed after
  this preregistration and before any trial; refuses unless this
  preregistration is in HEAD and `ADVISORAI_RUN_CAMPAIGN4=1`).

### Hypothesis families (only these, in priority order)

1. **Standalone low-volatility** — rank by `−realized_vol_20`, or
   reward-to-vol forms (return per unit trailing volatility).
   (Untested as an LLM family in campaign 2; campaign 3 Arm A
   tested the single frozen `−vol` spec deterministically —
   IC −0.01026, discarded — LLM-generated variants are a different
   candidate set and are tested here on their own definitions.)
2. **Liquidity-conditioned momentum** — `mom63-5` style momentum
   conditioned on dollar-volume/`liquidity_20` terciles or ranks
   (untestable-by-interface in campaigns 1–2; frozen deterministic
   versions rejected in campaign 3 Arm A).
3. **Volume-momentum interaction** — momentum scaled/interacted by
   volume or dollar-volume ranks/levels.
4. **Reversal-refinement (campaign-2 T0 lineage)** — refinements of
   campaign-2 T0 (vol-scaled, clipped 1–5d reversal with trend
   alignment; campaign-2 best, IC 0.02088, still a discard),
   varying one axis at a time.

### Budgets (hard stops)

| Budget | Cap |
|---|---|
| Trials | ≤ 10 |
| Generation calls (loop accounting, count-at-dispatch: expected 4/generation charged before dispatch) | ≤ 40 |
| Generation calls (observed at proxy, `/v1/chat/completions` posts) | ≤ 40 |
| Observed calls per generation | ≤ 4 (hard kill beyond) |
| Wall clock (loop) | ≤ 1800 s, checked between trials |
| Spend | $0 hard — free-tier upstream only (`:free` id); any priced response is a typed stop (below) |
| Pacing | ≥ 20 s between the end of one generation and the dispatch of the next (generator-enforced sleep, recorded per trial) |
| Retries | 0 (Hermes `api_max_retries: 0`; proxy `num_retries: 0`; no runner retry) |

Call accounting, as campaigns 1–3: the loop charges the
per-generation expected cap (4) at dispatch for every generation,
so at most 10 generations fit the 40 cap in both accountings
(10 × 4 = 40). The generator hard-kills a generation exceeding 4
observed posts and raises `GeneratorExhausted` before any
generation that could breach 40 observed posts or the wall reserve.

### Keep criteria (identical to campaigns 1–3, frozen)

A candidate is **kept** (dev-incumbent replacement within this
campaign only) iff ALL pass (`decide_verdict`, #304):

- pooled mean IC ≥ trial-adjusted floor
  `0.03 + 0.001 × trials_attempted` (0-based trial index; crashes
  and discards included);
- pooled mean IC ≥ incumbent IC + `0.005` (fail-closed if incumbent
  IC missing; incumbent re-evaluated once on the campaign snapshot);
- pooled net % > EW buy-and-hold pooled net % (frozen harness);
- fold wins vs EW ≥ 4 of 7 dev folds (years 2016–2022).

Otherwise `discard` (or `crash`/`timeout` as typed). No criterion is
tuned after seeing results; the adjusted floor is a formula, never
a choice. **No promotion authority.**

### Incumbent seed

`mom12_1` (12-1 momentum) under the frozen harness, re-evaluated on
this campaign's snapshot and recorded (campaigns 1–3: IC 0.01785).

### Data discipline (identical to campaigns 1–3)

- Dev window only: bars truncated to `window_end=2022-12-31`
  **before** any read/scoring. 2023+ is CONSUMED/VIEWED and is
  never read by this campaign.
- Provider: the qlib universe at
  `/home/maaro/omp-campaign3-data/qlib-universe`, verified
  fail-closed against its manifest
  (`docs/evidence/qlib-universe-manifest-rebuilt-2026-12-13.json`;
  runner refuses on any mismatch) before any price is read.
  Manifest SHA-256 and verification counts are recorded in the
  evidence. Same snapshot as campaign 3 (no new data view).
- Survivorship label (carried, HIGH residual bias): present-day
  tickers, constituents selected with hindsight. Only relative
  comparisons on identical eligibility/execution are interpretable.

### Generation and sandbox posture

- Generator: Hermes (agent venv) via host loopback LiteLLM proxy,
  upstream **`openrouter/nvidia/nemotron-3.5-super-vl:free`** behind
  alias `hermes-smoke-free` — the campaign 1–3 pattern with the
  hardened relay (#332 startup hardening; #343 connect-timeout fix
  so idle >30 s buffered responses are not severed mid-pump).
  Hermes runs in bwrap `--unshare-all` with NO `--share-net`; the
  only socket crossing into the sandbox is the proxy UDS published
  by the host loopback relay and consumed by the in-sandbox relay
  shim. Hermes sandbox config sets `model.max_tokens=8192`
  (precedent: #344/#345/#347 — super-vl spends reasoning tokens
  before first content and exhausts small output budgets;
  council re-qualification #348 used 4096 through the gateway).
- The real OpenRouter key never enters the sandbox: resolved in
  the proxy process only, **by name** via `CredentialResolver`
  (LITELLM scope; source name cited in the record, value never
  recorded). The sandbox child receives a synthetic key only.
  Secrets are never sourced into a shell.
- **Priced / 404 rule (no substitution):** the proxy config names
  exactly one upstream (super-vl `:free`). If any generation
  returns a priced response (`estimated_cost_usd > 0`) or an
  upstream unavailable/404 response (the campaign-3 muse pattern:
  `NotFoundError` / "unavailable for free"), the generator raises a
  typed `GeneratorInfrastructureFailure`
  (`kind=upstream_priced` / `kind=upstream_unavailable`), the loop
  stops the campaign (`infrastructure_failed`), and the stop is
  recorded in the evidence. No other model is ever substituted
  inside this campaign — in particular the paid muse slug and the
  paid (non-`:free`) super-vl slug are both forbidden.
- Candidate evaluation: the v2 bwrap no-network runner (FeatureFrame
  payload in, PIT-sliced per signal inside bwrap, `--unshare-all`,
  `--cap-drop ALL`). Fail-closed: if bwrap, the Hermes venv/clone,
  or the sandbox work dir is unavailable, evaluation stops typed
  (`SandboxUnavailable`) — no subprocess fallback for live
  candidates. The spawn-subprocess v2 path is used by the evidence
  builder solely to recompute identical scores for regime splits.
- Execution requires `ADVISORAI_RUN_CAMPAIGN4=1`; the single
  execution is invoked CPU-only
  (`CUDA_VISIBLE_DEVICES="" OMP_NUM_THREADS=1 MKL_NUM_THREADS=1`,
  `nice -n 15`), serial, concurrency 1.

### Logging (record of record)

Per #304: every trial (keeps, discards, crashes, timeouts) is
stored in the Research Brain registry (`ResearchRegistry`,
`var/research-campaign4/research-registry.sqlite3`, gitignored)
and mirrored to the campaign JSONL log. Discarded trials live in
the registry/JSONL only; **no per-trial negative-results-log
entries**. A single NR entry (next sequential id,
NR-2026-12-29-15) records the campaign-level reusable learning,
judged on the evidence.

## Preregistered measurement plan (exactly what the evidence reports)

All rates use **trials attempted** (logged `TrialRecord`s) as the
denominator. A typed upstream/infrastructure stop before a trial
record consumes no trial, is reported in the infrastructure row,
and ends the campaign (the stopped generation's observed calls and
pacing are still recorded).

Per trial: verdict, family, hypothesis, code SHA-256, pooled mean
IC, pooled net % (and EW/SPY nets), one_way_turnover, pooled max
drawdown %, fold wins vs EW (of 7), per-fold IC/net/drawdown,
adjusted IC floor at that trial index, discard reasons, wall
seconds, prompt SHA-256, observed proxy posts, pacing sleep
applied before dispatch. Regime splits (same frozen
`evaluate_scores` on dev-year subsets of the identical score
matrix): **≤2019** (2016–2019), **2020**, **≥2021** (2021–2022) —
each reporting mean IC, pooled net %, one_way_turnover, pooled max
drawdown %, n intervals.

Campaign-level metrics: **valid-generation rate** = trials whose
generation completed with a contract-valid artifact
(`status=completed`) ÷ trials attempted; **evaluated rate** =
trials with computed harness metrics ÷ trials attempted;
**distinct hypotheses / code hashes**: distinct normalized
hypothesis summaries among contract-valid generations, and distinct
candidate code SHA-256 excluding the loop's `# generator failed`
crash placeholder; **failure taxonomy** (frozen campaign-2/3
mapping, applied by the runner from recorded exception types and
reason strings): `infra` / `contract` / `prompt` / `model` /
`evaluated` / `unclassified`, plus the typed upstream-stop row when
it fires; **totals vs budgets** (trials, both call accountings,
wall, spend, pacing compliance); **reproducibility**: HEAD commit
at run start, provider manifest SHA-256 + verification counts,
incumbent re-evaluation, per-trial prompt/code hashes, observed
proxy posts per trial, registry counts before/after, JSONL line
count vs trials, secret-absence scan of the evidence blob, and the
cross-check re-evaluation assertion (spawn-path recomputation must
match recorded ICs). Generation is a hosted free-tier model call
and is not bit-reproducible; prompt/code hashes make every
candidate auditable.

## Stop conditions

Trial budget, call budget (either accounting), wall budget,
generator exhaustion, infrastructure failure (including the typed
upstream priced/unavailable stop), or sandbox unavailability —
whichever the loop reports as `stop_reason`. Exceeding a budget is
a campaign failure, not a rounding choice. **Termination is final
for this preregistration**: no rerun and no extension afterward,
whatever the stop reason; a follow-up needs a new preregistration.
