# Autoresearch Campaign 1 — Preregistration (2026-12-11)

Status: **preregistered before any trial**. This document is committed
before the campaign executes; its commit predates every trial record it
governs. A change to any term below is a new preregistration.

Scope label: **exploratory-dev only**. No promotion authority exists in
this campaign; a "keep" advances the dev incumbent for the next trial
and records a non-approved validation proposal in the Research Brain.
Nothing here promotes, admits, or trades.

## Campaign contract (frozen)

- `campaign_id`: `campaign1-2026-12-11`
- Harness: `src/advisorai/research/autoresearch.py` (`CampaignSpec`,
  #304) over the frozen #276 accounting
  (`scripts/run_simple_baselines.py`, imported never copied).
- Runner: `scripts/run_autoresearch_campaign1.py` (added with the
  results commit; implements exactly this contract).

### Hypothesis families (only these)

1. Vol-scaled momentum, varying horizons.
2. Short-term reversal, varying horizons.
3. Liquidity-conditioned momentum (dollar-volume tercile interaction).
4. Low-volatility.

Interface limitation, declared in advance: the frozen candidate
interface receives **closes only** (`score(series, calendar, idx)`),
so family 3 cannot observe dollar volume directly. Proposals in that
family must condition on a closes-derived proxy or abstain (return
`None`); the harness is not modified to widen the interface mid-campaign.

### Budgets (hard stops)

| Budget | Cap |
|---|---|
| Trials | ≤ 12 |
| Upstream model calls (cumulative, observed at the proxy) | ≤ 40 |
| Upstream calls per generation | ≤ 5 (hard kill beyond) |
| Wall clock | ≤ 1800 s (30 min), checked between trials by the loop |
| Spend | $0 — free-tier upstream model only (`:free` id) |

Call accounting: observed `/v1/chat/completions` posts in the LiteLLM
proxy log per generation (the #303/#294 counting method). The generator
hard-kills a generation that exceeds its per-generation cap, tracks the
cumulative observed total itself, and raises `GeneratorExhausted`
before any generation that could breach 40. The loop independently
enforces `call_budget=40` against reported `calls_used`.

### Keep criteria (CampaignSpec defaults, frozen)

A candidate is **kept** (dev-incumbent replacement only) iff ALL pass
(`decide_verdict`, #304):

- pooled mean IC ≥ trial-adjusted floor
  `0.03 + 0.001 × trials_attempted` (tightens every trial, crashes and
  discards included);
- pooled mean IC ≥ incumbent IC + `0.005` (fail-closed if incumbent IC
  is missing);
- pooled net % > EW buy-and-hold pooled net % (frozen harness);
- fold wins vs EW ≥ 4 of 7 dev folds (years 2016–2022).

Otherwise the verdict is `discard` (or `crash`/`timeout` as typed).
No criterion is tuned after seeing results.

### Incumbent seed

`mom12_1` (12-1 momentum), frozen-harness IC **0.0179** on dev folds
(#276, `docs/plans/simple-baselines-results-2026-12-11.md`). The
campaign re-evaluates the incumbent on the same provider snapshot
before trial 0 and records the value; small drift vs 0.0179 is
attributable to the rebuilt-provider revision disclosed in #276 (D1)
and does not change the seed.

### Data discipline

- Dev window only: bars are truncated to `window_end=2022-12-31`
  **before** any read/scoring (`BarsData.from_provider` truncates the
  calendar first; `evaluate_scores` re-truncates). 2023+ is
  CONSUMED/VIEWED and is never read by this campaign.
- Provider: the rebuilt qlib universe at
  `/tmp/omp-baselines/artifacts/qlib-universe`, verified fail-closed
  against `docs/evidence/qlib-universe-manifest-rebuilt-2026-12-11.json`
  before any price is read.
- Survivorship label (carried, HIGH residual bias): 105 present-day
  tickers, 0 delisted in provider; constituents selected with
  hindsight. Only relative comparisons on identical
  eligibility/execution are interpretable.

### Generation and sandbox posture

- Generator: Hermes (agent venv) via a host loopback LiteLLM proxy,
  upstream model `openrouter/meta/muse-ember-1.1:free` behind the alias
  `hermes-smoke-free` — the #303 pattern. The real OpenRouter key never
  enters the sandbox: it is resolved in the proxy process only via
  `CredentialResolver` (LITELLM scope, name cited, value never
  recorded); the sandbox child receives a synthetic key only.
- Network: **isolated netns** — bwrap `--unshare-all` with NO
  `--share-net`; the only socket crossing into the sandbox is the one
  proxy UDS, published by the host loopback relay and consumed by the
  in-sandbox relay shim (#303 `run_hermes_real_model_smoke.py` isolated
  mode). The #304 `HermesHypothesisGenerator` wiring delegates to the
  demonstrator's share-net launcher, which does **not** attest egress
  denial; it is therefore not used for generation here — the runner
  reuses the demonstrator pattern with the #303 relay instead, per the
  campaign brief. This deviation is declared, not silent.
- Candidate code executes only in the loop's bwrap no-network runner
  (`evaluate_candidate_code`, `sandbox_mode="bwrap"`, fail-closed: no
  subprocess fallback for live candidates). AST allowlist: `math`
  import only, pure `score(series, calendar, idx)`, no I/O/network.
- Execution of this campaign requires the explicit env gate
  `ADVISORAI_RUN_CAMPAIGN1=1`; without it the runner refuses before
  spawning anything (mirrors the #303 smoke gate).

### Logging (record of record)

Per #304: every trial (keeps, discards, crashes, timeouts) is stored
in the Research Brain registry (`ResearchRegistry`) and mirrored to a
campaign JSONL log. That registry + JSONL are the record for discarded
trials; **no per-trial negative-results-log entries** are created by
this campaign. A single NR entry is added only if the campaign as a
whole produces a reusable learning (declared here in advance, judged
on the evidence, not per-trial).

### Comparison baseline

Manual best from #276: `mom12_1`, dev IC 0.0179, pooled net +417.42%,
5/7 fold wins vs EW — itself a FAIL against the IC gate. Campaign
results are compared against that line in the evidence doc.

## Stop conditions

Trial budget (12), call budget (40 observed), wall budget (1800 s),
generator exhaustion, or sandbox unavailability — whichever the loop
reports as `stop_reason`. Exceeding a budget is a campaign failure,
not a rounding choice.
