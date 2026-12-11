# I2 FULL council real run — PARTIAL completion (2026-12-11)

Status: **partial council completion. This is not an I2 PASS.** One bounded
real execution attempted all four council specialists sequentially through
the existing gateway in TEXT mode; one specialist validated live, three
returned a typed provider 429 and were recorded as auditable abstentions.
No retry was made: this packet authorized exactly one council execution
with `retries=0` per call.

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

## Tests (offline, no network in CI)

`tests/native_delivery/test_i2_council.py` (6 tests, fake adapters):
all-specialist TEXT-mode run with retries=0 shape joining to gate +
proposal; ≥spacing waits between call starts; per-specialist typed 429
recorded as partial (not PASS) with later specialists still attempted;
cumulative cost cap stops further attempts; fail-closed with no key and
zero dispatch; script refuses network without
`ADVISORAI_RUN_NETWORK_COUNCIL=1`. Run:
`PYTHONPATH=src .venv/bin/python -m pytest tests/native_delivery/test_i2_council.py -q`
→ 6 passed. Existing `test_i2_smoke.py` / `test_i2_pydanticai.py`
untouched.
