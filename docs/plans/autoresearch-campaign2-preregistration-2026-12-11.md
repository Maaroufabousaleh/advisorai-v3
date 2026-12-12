# Autoresearch Campaign 2 — Preregistration (2026-12-11)

Status: **preregistered before any trial**. This document is committed
before the campaign executes; its commit predates every trial record it
governs. A change to any term below is a new preregistration.

Scope label: **exploratory-dev only**. No promotion authority exists in
this campaign; a "keep" advances the dev incumbent for the next trial
and records a non-approved validation proposal in the Research Brain.
Nothing here promotes, admits, or trades.

This campaign is the successor to campaign 1
(`docs/plans/autoresearch-campaign1-preregistration-2026-12-11.md`,
executed at `21658a0` preregistration → #314), under the fixed
generator interface (#317): the generation prompt now embeds a
validated example candidate plus the explicit forbidden-patterns list,
artifact-missing carries structured detail, relay startup retries
boundedly, and infrastructure failure before Hermes launches is a
typed campaign-stop consuming no trial. Gate criteria below are
**identical** to campaign 1 — no gate weakening.

## Step 1 outcome: candidate-interface investigation (before preregistration)

What a candidate actually receives, from the campaign-1 runner and
harness evidence (`src/advisorai/research/autoresearch.py`,
`scripts/run_autoresearch_campaign1.py`, #276/#304/#317):

- Signature: `score(series, calendar, idx) -> float | None`, implemented
  as **one top-level function, `import math` only**, pure (no I/O,
  network, randomness, or time). `calendar` is the ordered list of ISO
  date strings; `idx` is the signal-date index into it.
- `series` maps ISO date strings to **close prices for one symbol**.
  The harness loops symbols and calls `score` once per symbol per
  signal date with that symbol's closes-only series
  (`candidate_contract_text`: "series maps ISO date strings to
  closes"). The candidate is never handed opens, highs, lows, VWAP,
  or any per-symbol cross-section in a single call.
- `BarsData` (the dev snapshot candidates are scored against) carries
  exactly `calendar`, `opens`, and `closes`.
  `BarsData.from_provider` reads only the `open` and `close` provider
  series. The candidate sandbox child is fed `closes` only
  (`_candidate_child_main(code, closes, calendar, signals, ...)`).

**Volume / dollar-volume verdict: NOT available in the interface.**
The rebuilt qlib provider does store a `volume.day.bin` feature per
symbol on disk, but nothing in the harness loads it into `BarsData`,
passes it to the candidate sandbox, or exposes it to `score`. Inside
`score` a candidate can compute only closes-derived quantities
(returns, trailing volatility, smoothing, price level). Dollar volume
(`close × volume`) is therefore **not computable by candidate code as
run**, and no closes-only proxy (e.g. price level) may be relabelled
as dollar-volume conditioning — that would fake the family.

Preregistered consequence: **liquidity-conditioned momentum is
untestable-by-interface in this campaign.** It is excluded from
`hypothesis_families` below and declared here as a limitation, exactly
as campaign 1's preregistration declared the closes-only constraint.
Testing it would require a separately preregistered interface
widening (volume loaded into `BarsData` and passed to candidates);
that change is out of scope and is not smuggled into this campaign.

## Campaign contract (frozen)

- `campaign_id`: `campaign2-2026-12-11`
- Harness: `src/advisorai/research/autoresearch.py` (`CampaignSpec`,
  #304, generator interface as fixed by #317) over the frozen #276
  accounting (`scripts/run_simple_baselines.py`, imported never copied).
- Runner: `scripts/run_autoresearch_campaign2.py` (added with the
  results commit; implements exactly this contract and refuses to run
  unless this preregistration is in HEAD, the #314 enforcement).

### Hypothesis families (only these, in priority order)

1. **Short-term reversal (1–5d horizons)** — rank by the negative of
   the trailing 1-trading-day to 5-trading-day close-to-close return,
   variants within that horizon band. Campaign 1 tested this only as
   a blend component (T3, T7); it was never a standalone family.
2. **Low-volatility (vol-scaled / reward-to-vol ranking)** — rank by
   low trailing volatility, or by return per unit trailing volatility
   (reward-to-vol). Closes-computable. Campaign 1's low-vol family
   produced no evaluated candidate.
3. **Vol-scaled momentum refinement (T3 lineage)** — refinements of
   campaign-1 T3 (vol-scaled, smoothed 12-to-1-month momentum skipping
   the most recent month, plus a small short-term-reversal blend;
   T3 IC 0.01859, net +447.44%, 4/7 folds — best evaluated candidate
   of campaign 1, still a discard). Refinements vary one axis at a
   time relative to that shape: smoothing window, volatility window,
   horizon pair, or reversal-blend weight. All closes-computable.

Excluded by the interface finding above: liquidity-conditioned
momentum on dollar volume (untestable-by-interface; see Step 1).

### Budgets (hard stops, identical to campaign 1)

| Budget | Cap |
|---|---|
| Trials | ≤ 12 |
| Upstream model calls (loop accounting, `calls_used`) | ≤ 40 |
| Upstream model calls (observed at the proxy, `/v1/chat/completions` posts) | ≤ 40 |
| Upstream calls per generation | ≤ 5 (hard kill beyond) |
| Wall clock | ≤ 1800 s (30 min), checked between trials by the loop |
| Spend | $0 — free-tier upstream model only (`:free` id) |

Call accounting, as campaign 1: the loop charges the per-generation
expected cap (5) for every generator-side failure, so loop calls can
exceed observed proxy posts; both accountings are enforced against
the same 40 cap and both are reported. The generator hard-kills a
generation exceeding its per-generation observed cap and raises
`GeneratorExhausted` before any generation that could breach 40.

### Keep criteria (identical to campaign 1, frozen)

A candidate is **kept** (dev-incumbent replacement only) iff ALL pass
(`decide_verdict`, #304):

- pooled mean IC ≥ trial-adjusted floor
  `0.03 + 0.001 × trials_attempted` (tightens every trial, crashes and
  discards included — i.e. IC ≥ 0.033 at trial 3, the campaign-1
  quoted adjusted floor);
- pooled mean IC ≥ incumbent IC + `0.005` (fail-closed if incumbent IC
  is missing);
- pooled net % > EW buy-and-hold pooled net % (frozen harness);
- fold wins vs EW ≥ 4 of 7 dev folds (years 2016–2022).

Otherwise the verdict is `discard` (or `crash`/`timeout` as typed).
No criterion is tuned after seeing results; the adjusted floor at any
trial index is a formula, never a choice.

### Incumbent seed

`mom12_1` (12-1 momentum), frozen-harness IC **0.0179** on dev folds
(#276; re-evaluated 0.01785 in campaign 1). The campaign re-evaluates
the incumbent on the same provider snapshot before trial 0 and
records the value; small drift vs 0.0179 does not change the seed.

### Data discipline (identical to campaign 1)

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

### Generation and sandbox posture (identical pattern to campaign 1)

- Generator: Hermes (agent venv) via a host loopback LiteLLM proxy,
  upstream model `openrouter/meta/muse-ember-1.1:free` behind the alias
  `hermes-smoke-free` — the #303 pattern with bounded relay-startup
  retry (#317). The real OpenRouter key never enters the sandbox: it
  is resolved in the proxy process only via `CredentialResolver`
  (LITELLM scope, name cited, value never recorded); the sandbox
  child receives a synthetic key only. Secrets are never sourced into
  a shell.
- Network: **isolated netns** — bwrap `--unshare-all` with NO
  `--share-net`; the only socket crossing into the sandbox is the one
  proxy UDS, published by the host loopback relay and consumed by the
  in-sandbox relay shim (#303 isolated mode). The #304
  `HermesHypothesisGenerator` share-net wiring is not used for
  generation, as in campaign 1 (declared deviation, not silent).
- Candidate code executes only in the loop's bwrap no-network runner
  (`evaluate_candidate_code`, `sandbox_mode="bwrap"`, fail-closed: no
  subprocess fallback for live candidates). AST allowlist unchanged:
  `math` import only, pure `score(series, calendar, idx)`, no
  I/O/network, no dunder access, no banned names. A static
  pre-dispatch contract check (#317 `validate_candidate_contract`)
  rejects violations with named reasons; sandbox execution remains
  authoritative.
- Execution requires the explicit env gate
  `ADVISORAI_RUN_CAMPAIGN2=1`; without it the runner refuses before
  spawning anything (mirrors the campaign-1 gate).

### Logging (record of record, identical to campaign 1)

Per #304: every trial (keeps, discards, crashes, timeouts) is stored
in the Research Brain registry (`ResearchRegistry`) and mirrored to a
campaign JSONL log. That registry + JSONL are the record for discarded
trials; **no per-trial negative-results-log entries** are created by
this campaign. A single NR entry records the campaign-level reusable
learning (judged on the evidence, as preregistered in campaign 1).

### Comparison baseline

Manual best from #276: `mom12_1`, dev IC 0.0179, pooled net +417.42%,
5/7 fold wins vs EW — itself a FAIL against the IC gate. Campaign 1
best evaluated candidate: T3, IC 0.01859. Campaign-2 results are
compared against both lines in the evidence doc.

## Preregistered measurement plan (exactly what the evidence doc reports)

All rates use **trials attempted** (logged `TrialRecord`s) as the
denominator. A `GeneratorInfrastructureFailure` before Hermes launches
stops the campaign typed (`infrastructure_failed`), consumes no trial,
and is reported in the infrastructure row, not silently dropped.

- **Valid-generation rate** = trials whose generation completed with a
  contract-valid artifact (generation detail `status=completed`:
  artifact present and passing the static contract check + AST
  allowlist in the generator) ÷ trials attempted. Campaign-1 value
  for reference: 3/9 generations reached evaluation (T2, T3, T7).
- **Evaluated rate** = trials with computed harness metrics
  (`metrics is not None` on the trial record) ÷ trials attempted.
  Campaign-1 reference: **3/9**. The pre-stated success direction for
  this campaign is an evaluated count **above 3/9 at comparable trial
  counts** (and a higher fraction); the measured count and fraction
  are both reported against that line, whatever the outcome.
- **Distinct hypotheses** = number of distinct normalized hypothesis
  summaries among contract-valid generations, and (separately)
  distinct candidate code SHA-256 values excluding the loop's
  `# generator failed` crash placeholder. Duplicates are counted, not
  hidden: a repeated hypothesis is evidence about the generator.
- **Failure taxonomy** — every non-evaluated trial is attributed to
  exactly one of {model, prompt, contract, infra} by this frozen
  deterministic mapping (applied by the runner's evidence builder
  from the recorded exception type and reason strings; an explicit
  `unclassified` row is reported if anything escapes the mapping):
  - `infra`: `GeneratorInfrastructureFailure` (relay/proxy startup),
    `SandboxUnavailable`, campaign `stop_reason` of
    `infrastructure_failed` or `sandbox_unavailable`.
  - `contract`: artifact produced but rejected by the candidate
    contract / AST allowlist (`CandidateContractError`, a
    `candidate_contract_violated:` reason, or a generator-side
    `candidate_*_forbidden` / `candidate_score_missing` /
    `candidate_not_python` validation error) — the generated code
    violated the stated interface.
  - `prompt`: `ArtifactMissingError` — Hermes finished without writing
    the required artifact despite the prompt's explicit write-once
    instruction and embedded contract example (an instruction-
    following failure of the model×prompt pair; attributed to the
    prompt leg because #317's prompt/example fix is the intervention
    under test — a single-arm campaign cannot split model capability
    from prompt wording, and this caveat is carried in the evidence).
  - `model`: generation exceeded its per-generation caps
    (`hermes_wall_time_budget_exceeded`, `upstream_call_cap_breached`),
    candidate evaluation timed out (`CandidateTimeout` / verdict
    `timeout`), or an evaluated candidate was degenerate
    (`metrics` present but pooled IC `None` — the model produced code
    that scores nothing usable).
  - Evaluated trials with a non-`None` IC (verdict `keep` or
    `discard`) are **not** generator failures: they are signal results
    judged by the keep legs, reported as such.
- **Reproducibility notes**: HEAD commit at run start (job of the
  preregistration-in-HEAD check), upstream model id, per-trial
  observed proxy posts and loop charges, wall seconds, provider
  manifest verification (file count, bars calendar/symbol counts,
  sealed-2023+ flag), incumbent re-evaluation, registry counts
  before/after, JSONL line count vs trials, and
  secret-absence scan of the evidence blob. The registry database and
  JSONL live under the runner's gitignored work dir
  (`var/research-campaign2/`); "same persistence" as campaign 1 means
  the same registry+JSONL mechanism and counts reported the same way.

## Stop conditions

Trial budget (12), call budget (40, either accounting), wall budget
(1800 s), generator exhaustion, infrastructure failure, or sandbox
unavailability — whichever the loop reports as `stop_reason`.
Exceeding a budget is a campaign failure, not a rounding choice.
