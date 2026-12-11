# I2 FULL council real run — PASS completion, attempts 1–4 progression (2026-12-11)

Status: **attempts 1–3 partial (preserved verbatim below); attempt 4 via the
merged #287 free-first gateway as amended by #290/#291 is a PASS council
completion — 4/4 specialists validated live, gate passed, typed LONG
proposal, US$0.00 billed.** Attempt 1: one bounded execution, ≥20s
spacing, 1/4 validated. Attempt 2 (only deviation ≥90s spacing): 1/4
validated, a different role. Attempt 3: free-first mode, muse-ember pinned
first, gateway-owned scheduling, 30-minute wall budget — 0/4 validated,
US$0.00 billed, gate ABSTAIN. Attempt 4: qual-matrix chain (muse →
super-vl → ultra → router), 4096 output-token budget, gateway fix2
rotation/dated-alias acceptance — 4/4 validated, gate passed. **Roadmap
I2 board flipped to PASS (INTEGRATION) on the aggregate record:** live —
I2.1/I2.5 in attempt 4, I2.3 live-partial in attempts 1–3 completed by
attempt 4's gate (skeptic oppose retained, supporting 3/4); offline,
already PASS-marked in the roadmap I2 evidence note — I2.2 dedup tests
and I2.4 revoked-tool/injection legs (attempt 4 also live-exercised 429
rotation + dated-alias zero-cost verdicts, $0, zero trading writes).

## What ran

- Script: `scripts/run_i2_council.py` (branch `omp/i2-council`, base
  `origin/main@c1043e3`, which includes PR #279 TEXT mode and the #278
  smoke evidence; PR #280 attempts 4–5 were read for the proven TEXT shape
  but not merged). Invoked once with the explicit network gate
  `ADVISORAI_RUN_NETWORK_COUNCIL=1`. Script sha256 at dispatch:
  `3d61d3344813c502…` (a post-run lint-only import reorder changed the
  file hash afterwards; no behavior change).
- Specialists: all four `default_specs` roles from
  `src/advisorai/agents/pydantic_council.py` — `data_verifier`
  (`venue-tape`), `technical_flow` (`momentum-quant`),
  `skeptic_base_rate` (`base-rate`), `risk_opportunity` (`risk-budget`) —
  each a real `pydantic_ai.Agent` (`retries=0`, no tool leg) delegating
  through `build_direct_gateway` (`OpenAICompatibleGatewayAdapter`) in
  `GatewayInvocationMode.TEXT`. Each reply was parsed as JSON-as-text and
  validated as `SpecialistOutput` in-script and again by the `Agent`.
- Prompt: the synthetic frozen PUBLIC packet text per role
  (`BTCUSDT last=65000 …`, momentum, base-rate and risk-budget lines from
  `frozen_packet`), tiny prompts (161 input tokens on the validated call).
- Bounds as run: ≥20s spacing between call starts, max 8 model calls
  (4 used), per-call `max_output_tokens=1024`, `maximum_attempts=1`, 90s
  generation timeout, per-call US$0.10 expected/billed caps plus a
  runner-enforced cumulative US$0.10 cap, `allow_fallbacks=False`,
  `require_parameters=True`. Cumulative billed cost: US$0.00.
- Credentials: `DIRECT_LLM` scope → `ADVISORAI_LLM_API_KEY` (SET by
  presence) via `CredentialResolver` only; non-secret route names
  `ADVISORAI_LLM_PROVIDER` / `ADVISORAI_LLM_MODEL` /
  `ADVISORAI_LLM_BASE_URL` read by name. Zero secret values in the script
  output, this document, the tests, or the PR diff. `secrets.env` was
  never sourced/executed.
- Join: validated outputs (and honest abstentions for failures) went
  through the existing `EvidenceCouncil.run_wave` → `EvidenceGraph.gate`
  → `ReferenceDecisionAdapter` proposal path. No trading authority
  exercised; no orders, OMS, or RiskKernel state touched.

## Recorded outcome (single council execution, 2026-12-11T16:32:14Z)

Script exit 1 (`status="partial"`), 4 model calls / 4 network attempts,
requested gateway `openrouter`, total billed cost US$0.00.

| Specialist | Status | Actual model | Latency | In / out / reasoning tok | finish | Cost (est/billed) |
|---|---|---|---|---|---|---|
| `data_verifier` | failed — `GatewayTransportError` `http_429` (HTTP 429) | — | 545 ms | — | — | — |
| `technical_flow` | failed — `GatewayTransportError` `http_429` (HTTP 429) | — | 351 ms | — | — | — |
| `skeptic_base_rate` | failed — `GatewayTransportError` `http_429` (HTTP 429) | — | 333 ms | — | — | — |
| `risk_opportunity` | **passed, typed-validated** | `nvidia/nemotron-3-ultra-550b-a55b-20260604:free` (provider `Nvidia`, endpoint selected) | 10768 ms (gateway 10730 ms) | 161 / 407 / 313 | `stop` | 0.00 / 0.00 |

Validated stance summary (`risk_opportunity`): stance `support`, claim
"The synthetic source defines an open risk budget with a 1.5% stop
distance to enable small starter positions.", source_family
`risk_budget`, origin `risk-engine-v1`, uncertainty 0.1, dissent `[]`,
unresolved `false`.

Graph outcome: gate **not passed** (`source_families:1<2`,
`factor_families:1<3`, `missing_deterministic_check`); proposal typed
**ABSTAIN** (`proposal_abstained=true`); roles with evidence
`[risk_opportunity]`; roles abstained
`[data_verifier, technical_flow, skeptic_base_rate]`; disagreement
retained the three abstention records. pydantic-ai 2.24.0.

`[INFERENCE]` The three fast 429s (≤545 ms each, before response parsing,
so no `finish_reason`/token metadata) despite 20s spacing, followed by a
success on the fourth call after ~60s+ of cumulative spacing, are
consistent with provider free-tier admission that 20s spacing does not
satisfy (compare smoke attempt 4: 429 at 481 ms; attempt 5: success
after a ≥490s backoff). Not proven by sanitized fields alone. A future
authorized council run should use materially longer spacing (≥60s, or
the ~10-minute backoff that worked at smoke scope) or a paid route —
under fresh authorization, not as a retry here.

## I2 criteria mapping for this run (exact claim)

Roadmap I2 PASS requires I2.1–I2.5 with at least three native agent
roles, a verified model request, source-family deduplication, retained
dissent, safe handling of denied/invalid responses, and a valid typed
decision or abstention, with zero trading-state writes.

| Criterion | This run |
|---|---|
| I2.1 native invocation + model identity/prompt versions/timestamps/token-cost, ≥1 real upstream call | **Partially demonstrated live:** 4 real gateway calls attempted; 1 typed-validated live specialist with actual model/provider, tokens (161/407/313 reasoning), `finish_reason="stop"`, latency, US$0.00 cost, endpoint selected. Not met at council scope: PASS needs ≥3 live-validated roles; only 1 validated. |
| I2.2 syndication/source-family dedup | Not exercised live (all validated `syndication_chain=[]`); offline council tests already PASS this (roadmap evidence note). Unchanged by this run. |
| I2.3 contradictory sources + skeptic objection retained | **Partially:** abstention dissent for the 3 failed roles was retained into the proposal input; no live specialist dissent was produced (the one validated role returned `dissent=[]`). Offline tests retain skeptic dissent. |
| I2.4 revoked tool / injection / timeout-malformed → explicit abstention, zero mutation | **Met for live failure handling in this run:** typed 429 failures became explicit abstentions with no evidence; zero trading-state writes. Tool-revocation/injection legs remain offline-test evidence. |
| I2.5 valid typed proposal or auditable ABSTAIN | **Met:** gate failed honestly and the path produced a typed ABSTAIN proposal naming the missing families. |

**Label exactly: PARTIAL council completion (1/4 specialists validated
live). Roadmap I2 stays IN PROGRESS; no I2.1–I2.5 PASS is claimed from
this run.** The missing piece for an I2 PASS is now narrow: one
authorized council execution (same script) in which at least three
specialists validate live — most likely requiring longer free-tier
spacing or a paid route — joined to a passing gate.

## Attempt 2 (authorized, 2026-12-11) — PARTIAL again (1/4), STOP

Attempt 1 above is preserved verbatim. Attempt 2 was separately
authorized under the same bounds (4 specialists, TEXT mode, `retries=0`,
US$0.10 cumulative cap, synthetic PUBLIC packet, 90s/call). **Only
deviation:** spacing between call starts 20s → 90s (the script was
invoked via `run_council(spacing_seconds=90.0)` behind the same
`ADVISORAI_RUN_NETWORK_COUNCIL=1` gate; `scripts/run_i2_council.py`
itself byte-identical, sha256 `e4d1489669b7611c…`, the post-lint hash).
Hypothesis under test (attempt 1's `[INFERENCE]`): 429s were free-tier
admission curable by longer spacing.

- Recorded at `2026-12-11T16:36:32Z`: status `partial`, model calls /
  network attempts 4 / 4, total billed cost US$0.00, script exit
  (function) clean. Wall time ≈301 s.

| Specialist | Status | Actual model | Latency | In / out / reasoning tok | finish | Cost (est/billed) |
|---|---|---|---|---|---|---|
| `data_verifier` | failed — `GatewayTransportError` `http_429` (HTTP 429) | — | 426 ms | — | — | — |
| `technical_flow` | failed — `GatewayTransportError` `http_429` (HTTP 429) | — | 365 ms | — | — | — |
| `skeptic_base_rate` | **passed, typed-validated** | `nvidia/nemotron-3-ultra-550b-a55b-20260604:free` (provider `Nvidia`, endpoint selected) | 12419 ms (gateway 12360 ms) | 155 / 607 / 518 | `stop` | 0.00 / 0.00 |
| `risk_opportunity` | failed — `GatewayTransportError` `blank_content`, `finish_reason=length`, reasoning 1022 tok | — | 5405 ms | — / — / 1022 (failure metadata) | `length` | — |

Validated stance summary (`skeptic_base_rate`): stance `oppose`, claim
"The source reports a 45% historical breakout base rate after similar
momentum.", source_family `base_rates`, origin `research-archive`,
uncertainty 0.7, dissent `[]`, unresolved `false`.

Graph outcome: gate **not passed** (`source_families:0<2`,
`factor_families:0<3`, `unsupported_evidence_abstained`,
`missing_deterministic_check` — the one validated role opposed, so
supporting evidence = 0); typed **ABSTAIN** proposal; roles with
evidence `[skeptic_base_rate]`; the other three abstained with dissent
retained.

- **Hypothesis not confirmed:** the first two calls still returned fast
  429s (≤426 ms) despite 90s spacing and a ~4.5-minute gap since attempt
  1. Within-run spacing alone did not cure free-tier admission in
  either attempt; in both runs exactly one specialist validated live
  (a different role each time — allocation looks provider-side, not
  role-specific). `[INFERENCE]` remaining levers are a materially
  longer backoff (smoke attempt 5 succeeded after ~490 s) or a paid
  route; choosing between them is the owner's paid-route decision.
- New diagnostic from attempt 2's fourth call, enabled by PR #279's
  sanitized failure metadata: `blank_content` with
  `finish_reason=length` and 1022 reasoning tokens — the reasoning
  model consumed the 1024 output-token cap before emitting content.
  This failure mode is distinct from the 429s and is recorded, not
  retried (per-call cap unchanged under the attempt-2 bounds).
- **Label exactly: PARTIAL again (1/4). I2 stays IN PROGRESS; no I2 PASS
  claimed.** Per authorization: **STOP — no attempt 3.** Two authorized
  executions, eight live calls total, US$0.00 billed, zero trading
  writes on both.

## Attempt 3 (free-first via #287, 2026-12-11) — PARTIAL (0/4), STOP

Attempts 1–2 above are preserved verbatim. Attempt 3 was authorized as one
bounded execution through the merged free-first gateway (#287) on this
branch: `scripts/run_i2_council.py --free-first` (new free-first mode in
this PR), TEXT mode, synthetic PUBLIC packet unchanged, `Agent` retries=0,
`meta/muse-ember-1.1:free` pinned FIRST in the candidate chain with
`nvidia/nemotron-3.5-super-vl:free` and `liquid/lfm-3-1.7b:free` as the
recorded fallbacks. The gateway (`build_free_first_gateway`) verified the
candidates against the live catalogue at zero price, owned spacing
(10/min token bucket), Retry-After/backoff and rotation on breaker/429;
runner spacing defaulted to 0 in this mode. Council-wide wall budget
1800s, deadline-aware (not yet attempted specialists would be recorded
`not_attempted_deadline`; `deadline_exceeded=false` — wall was not the
constraint). US$0 enforced in layers: per-call generation budgets capped
expected/billed at US$0.00, the gateway's catalogue + post-dispatch cost
verdict (observed live below), and a runner-level priced-response
rejection. Credentials: `DIRECT_LLM` scope via `CredentialResolver` only
(`credential_refs: [ADVISORAI_LLM_API_KEY]` by name), `secrets.env` never
sourced, zero secret values in output. One execution only; not restarted.

- Recorded at `2026-12-11T19:34:45Z`: runner status `failed` (exit 1),
  mode `free_first`, specialist calls 4, gateway dispatches **6**
  (derived from the gateway `attempt_index` values recorded per specialist
  below; the as-run `network_attempts` counter reported 10 because it
  double-counted delegate attempt entries forwarded inside the gateway's
  attempt metadata — counting fixed in this PR and unit-tested, execution
  not restarted), total billed cost US$0.00, wall ≈46s.

| Specialist | Status | Gateway dispatches (candidate → outcome) | Latency |
|---|---|---|---|
| `data_verifier` | failed — `FreeRouteError` `transport_error` | 1: `meta/muse-ember-1.1:free` → delegate `blank_content`, `finish_reason=length`, reasoning 1022 tok (1024 output cap consumed before content) | 3646 ms |
| `technical_flow` | failed — `FreeRouteError` `http_429` (last dispatch) | 3: muse → `paid_response_rejected` (`alias_unverified`, resolved `meta/muse-ember-1.1-20261208:free`); nvidia → `paid_response_rejected` (`alias_unverified`, resolved `nvidia/nemotron-3.5-super-vl-20261015:free`); liquid → `http_429`, `Retry-After` 1.0s (resolved `liquid/lfm-3-1.7b-20261106:free`) | 6870 ms |
| `skeptic_base_rate` | failed — `FreeRouteError` `transport_error` | 1: `meta/muse-ember-1.1:free` → `blank_content` / `length`, reasoning 1022 tok | 3235 ms |
| `risk_opportunity` | failed — `FreeRouteError` `transport_error` | 1: `meta/muse-ember-1.1:free` → `blank_content` / `length`, reasoning 1022 tok | 4567 ms |

Graph outcome: gate **not passed** (`source_families:0<2`,
`factor_families:0<3`, `missing_deterministic_check`); typed **ABSTAIN**
proposal (`proposal_abstained=true`); roles with evidence `[]`; all four
roles abstained with dissent retained. Zero trading-state writes.

- Diagnostics (`[INFERENCE]` where marked): (a) the pinned muse model
  repeatedly consumed the 1024 output-token cap on reasoning and returned
  blank content (same failure mode as attempt 2's fourth call), and the
  free gateway treated that as a non-retryable transport error — three
  roles stopped after a single dispatch with **no rotation** to the
  fallback candidates. (b) Where muse/nvidia did return content, the
  gateway's post-dispatch cost verdict rejected it as `alias_unverified`:
  the resolved dated variant ids were not verified against the catalogue
  candidate ids. Fail-closed held — US$0.00 billed and no priced response
  was accepted — but the verdict blocked otherwise-free responses.
  `[INFERENCE]` Both (a) and (b) are gateway follow-ups in the #287
  scheduler/verdict, not runner bounds; neither was changed here because
  attempt 3 had to execute the merged gateway as-is, exactly once.
- **Label exactly: PARTIAL (0/4 specialists validated live). I2 stays
  IN PROGRESS; no I2 PASS claimed.** Next step is a gateway follow-up
  (rotate on blank/length; verify dated alias resolutions against the
  catalogue) followed by one fresh authorized execution — or the owner's
  paid-route decision from attempts 1–2. No attempt 4 under this
  authorization.

### Attempt 3 criteria mapping

| Criterion | Attempt 3 |
|---|---|
| I2.1 native invocation + verified model, ≥3 live roles | **Not met:** 4 specialist calls / 6 gateway dispatches attempted with candidate + resolved model ids recorded, but 0 specialists typed-validated live. |
| I2.2 syndication/source-family dedup | Not exercised live (0 validated outputs); offline evidence unchanged. |
| I2.3 contradictory sources + skeptic dissent retained | **Partially:** all four abstention records retained into the proposal input; no live specialist dissent produced. |
| I2.4 denied/invalid → explicit abstention, zero mutation, $0 | **Met for live handling:** typed failures became abstentions, two priced/alias responses rejected and recorded by the gateway verdict, US$0.00 billed, zero trading-state writes. |
| I2.5 valid typed proposal or auditable ABSTAIN | **Met:** gate failed honestly; typed ABSTAIN naming the missing families. |

## Attempt 4 (free-first via #287+#290+#291, 2026-12-11) — PASS (4/4)

Attempts 1–3 above are preserved verbatim. Attempt 4 was one bounded
execution (no restart) through the merged free-first gateway as amended
by #290 (fix2: rotate on `blank_content`/`length`, accept verified dated
free snapshots with explicit zero cost) and the #291 qualification
matrix. Only runner changes vs attempt 3 (`scripts/run_i2_council.py`):
(a) candidate chain per the qual matrix —
`meta/muse-ember-1.1:free` (L1, pinned first) →
`nvidia/nemotron-3.5-super-vl:free` (L2) →
`nvidia/nemotron-3-ultra-550b-a55b:free` (L3) → `openrouter/free` (L3
router; kept in `candidate_models` last, not the gateway `router_model`
slot which schedules directly after the pinned model), replacing the
old muse/super-vl/liquid default; (b) free-first
`GenerationBudget.max_output_tokens=4096` (direct mode unchanged at
1024) for reasoning headroom; (c) the gateway's file-backed daily
request budget (default 200/day) pinned to the worktree
`artifacts/i2-council-free-budget.json` (gitignored; recorded count 5
after this run = dispatches). TEXT mode, synthetic PUBLIC packet
unchanged, `Agent` retries=0, gateway-owned spacing/backoff/rotation,
1800s council-wide wall (`deadline_exceeded=false`). Costs fail-closed
in layers as in attempt 3: per-call budgets capped expected/billed at
US$0.00, gateway catalogue + post-dispatch zero-cost verdict, and
runner priced-response rejection. Credentials: `DIRECT_LLM` scope via
`CredentialResolver` only (`credential_refs: [ADVISORAI_LLM_API_KEY]`
by name), `secrets.env` never sourced, zero secret values in output.

- Recorded at `2026-12-11T20:08:08Z`: runner status `passed` (exit 0),
  mode `free_first`, specialist calls 4, gateway dispatches **5**
  (`network_attempts=5`), total billed cost US$0.00.

| Specialist | Status | Resolved model (provider) | Dispatches | Finish | In / out / reasoning tok | Latency (elapsed / gateway) | Cost est/billed |
|---|---|---|---|---|---|---|---|
| `data_verifier` | passed, typed-validated | `meta/muse-ember-1.1-20261208:free` (Google) | 1: muse → success, `alias_dated_resolved_zero` | `stop` | 142 / 1364 / 1276 | 6422 / 5442 ms | 0.00 / 0.00 |
| `technical_flow` | passed, typed-validated | `nvidia/nemotron-3.5-super-vl-20261015:free` (Nvidia) | 2: muse → `http_429`; super-vl → success, `alias_dated_resolved_zero` | `stop` | 156 / 677 / 579 | 84304 / 15940 ms (elapsed includes gateway backoff before the successful dispatch) | 0.00 / 0.00 |
| `skeptic_base_rate` | passed, typed-validated | `meta/muse-ember-1.1-20261208:free` (Google) | 1: muse → success, `alias_dated_resolved_zero` | `stop` | 131 / 1600 / 1520 | 4444 / 4431 ms | 0.00 / 0.00 |
| `risk_opportunity` | passed, typed-validated | `meta/muse-ember-1.1-20261208:free` (Google) | 1: muse → success, `alias_dated_resolved_zero` | `stop` | 142 / 1556 / 1466 | 3975 / 3968 ms | 0.00 / 0.00 |

Validated stances: `data_verifier` support (uncertainty 0.1),
`technical_flow` support (0.15), `skeptic_base_rate` oppose (0.4),
`risk_opportunity` support (0.2); all `dissent=[]`, `unresolved=false`,
distinct source families (`venue_market_data`, `quant_signals`,
`base_rates`, `risk_budget`). Graph outcome: gate **passed**
(`gate_reasons=[]`, supporting evidence 3), typed **LONG** proposal
(`proposal_abstained=false`); roles with evidence all four; roles
abstained `[]`. Zero trading-state writes; no orders, OMS, or
RiskKernel state touched.

- Diagnostics: (a) the 4096 budget was decisive for the pinned muse
  model — its three validated replies used 1364–1600 output tokens
  (1276–1520 reasoning), above the old 1024 cap that produced
  `blank_content`/`length` in attempt 3 and the qual T2 cell. (b) Fix2
  worked as designed live: dated resolutions were accepted only via
  `alias_dated_resolved_zero`, and one muse `http_429` rotated to
  super-vl (L2) which validated. Ultra/router (L3) were not needed.
  `[INFERENCE]` Both fixes, not the chain tail, explain the change
  from attempt 3's 0/4.
- **Label exactly: PASS council completion (4/4 specialists validated
  live, gate passed, typed LONG proposal).** This satisfies the
  attempt-4 authorization's PASS condition (all four validated + gate
  proposal per I2 criteria, mapped below). On the aggregate record the
  roadmap I2 board is flipped to PASS (INTEGRATION): live legs are
  I2.1/I2.5 (this run) and I2.3 (live-partial in attempts 1–3, completed
  by this run's gate); offline legs, already PASS-marked in the roadmap
  evidence note, are I2.2 dedup and the I2.4 revoked-tool/injection
  legs — not newly re-exercised live beyond the live `http_429`
  rotation, dated-alias verdicts, and retained opposing stance.

### Attempt 4 criteria mapping

| Criterion | Attempt 4 |
|---|---|
| I2.1 native invocation + verified model, ≥3 live roles | **Met live:** 4/4 specialists typed-validated via real `pydantic_ai.Agent` (retries=0) + gateway calls; resolved dated model ids, providers, gateway, tokens (incl. reasoning), `finish_reason=stop`, latencies, and US$0.00 est/billed recorded per call (table above). |
| I2.2 syndication/source-family dedup | Not exercised live with syndicated sources (packet families are distinct; all four retained as separate source families in the gate join); offline evidence unchanged. |
| I2.3 contradictory sources + skeptic dissent retained | **Met for this run's live evidence:** the skeptic's opposing stance was retained as non-supporting evidence (supporting evidence 3 of 4, proposal still typed from the gate) rather than averaged away; no specialist emitted a `dissent` entry (`dissent=[]` ×4). Offline retained-dissent tests unchanged. |
| I2.4 denied/invalid → explicit abstention, zero mutation, $0 | **Met for live handling:** the one `http_429` dispatch was contained by gateway rotation to L2 (no abstention needed); no priced response was accepted (dated-alias verdicts above), US$0.00 billed, zero trading-state writes. Tool-revocation/injection legs remain offline-test evidence. |
| I2.5 valid typed proposal or auditable ABSTAIN | **Met:** gate passed and the path produced a valid typed LONG proposal (`proposal_abstained=false`, `gate_reasons=[]`). |

## Tests (offline, no network in CI)

`tests/native_delivery/test_i2_council.py` (10 tests, fake adapters): the
original 6 (all-specialist TEXT-mode run with retries=0 shape joining to
gate + proposal; ≥spacing waits; per-specialist typed failure recorded as
partial; cumulative cost cap; fail-closed with no key; env gate) plus 4
free-first tests: qual-matrix chain pinned in exact order (muse L1 →
super-vl L2 → ultra → router, no liquid, no `router_model` slot) with the
artifacts daily-budget path, `max_output_tokens=4096`, zero per-call cost
budgets and no runner spacing, priced response rejected and recorded with
the budget cap stopping further attempts, wall-deadline expiry recorded
as `not_attempted_deadline` with zero dispatch, and dispatch counting
from gateway `attempt_index` rather than forwarded delegate entries. Run:
`PYTHONPATH=src .venv/bin/python -m pytest tests/native_delivery/test_i2_council.py -q`
→ 10 passed. Existing `test_i2_smoke.py` / `test_i2_pydanticai.py`
untouched.
