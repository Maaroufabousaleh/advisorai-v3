# I2 real-model smoke — one specialist call attempted (2026-12-11)

Status: **typed failure recorded. This is not an I2 PASS and not a council
run.** Scope was exactly one bounded real PydanticAI specialist call
through the existing configured gateway, synthetic evidence only.

## What ran

- Script: `scripts/run_i2_smoke.py` (branch `omp/i2-smoke`, base
  `origin/main@e59e0f1`), invoked once with the explicit network gate
  `ADVISORAI_RUN_NETWORK_SMOKE=1`. No second call was made.
- Specialist: one `data_verifier` PydanticAI `Agent` (`retries=0`, no tool
  leg — a tool round-trip would be a second model call), output typed as
  `SpecialistOutput` from `src/advisorai/agents/pydantic_council.py`.
- Model path: a `FunctionModel` callable delegating to the existing
  `build_direct_gateway` adapter (`OpenAICompatibleGatewayAdapter`), so the
  call went through the configured gateway, not a provider SDK directly.
- Prompt: the synthetic frozen `venue-tape` packet text only
  (`BTCUSDT last=65000 …`), `data_class=PUBLIC`, `decision_impact` =
  non-critical, tiny prompt (well under 500 tokens).
- Bounds in the as-run script: `max_output_tokens=256`,
  `maximum_attempts=1`, generation timeout 90s (overall bound 120s),
  expected/billed cost caps US$0.10, `allow_fallbacks=False`,
  `require_parameters=True`.

## Credential provenance (names only)

- Secret scope: `DIRECT_LLM` → `ADVISORAI_LLM_API_KEY` (SET by presence),
  resolved via `CredentialResolver` for that one scope only.
- Non-secret route names read from the operator inventory:
  `ADVISORAI_LLM_PROVIDER`, `ADVISORAI_LLM_MODEL`,
  `ADVISORAI_LLM_BASE_URL` (all SET; `OPENROUTER_API_KEY` is also SET in
  the `LITELLM` scope per PR #275 §1 but was not used here).
- `secrets.env` was never sourced/executed and no secret value appears in
  the script output, this document, the test, or the PR diff. Offline
  tests assert the resolved scope never exposes other names (e.g. venue
  keys) and that the fake secret never reaches the output payload.

## Recorded outcome (single attempt)

| Field | Value |
|---|---|
| Recorded at | `2026-12-11T15:40:30Z` |
| Status | `failed` (script exit 1, typed) |
| Error class | `GatewayTransportError` |
| Error code | `blank_content` |
| HTTP status | none recorded (failure raised at response-parse stage, not an HTTP error status) |
| Model calls / network attempts | 1 / 1 |
| Requested gateway | `openrouter` |
| Credential refs | `ADVISORAI_LLM_API_KEY` |
| Elapsed (whole script call) | 2359 ms |
| Overall 120s bound exceeded | no |
| Model id returned | none (no parsed response identity on failure) |
| Tokens / cost | not recorded (failure before successful parse; no billed cost reported to the gateway ledger fields) |

`blank_content` is the gateway adapter's typed failure when the provider
response carries no usable message content and no tool calls. `[INFERENCE]`
Candidate causes, in order, none verified and no retry attempted under this
packet's one-call bound: (1) a reasoning-capable endpoint exhausting the
256 output-token cap before emitting content; (2) the endpoint returning
empty content for the strict `json_schema` response format. The next
authorized attempt should raise `max_output_tokens` (e.g. 1024) and/or use
`schema_mode="text"` for the route, still as a single call.

## Attempt 2 (authorized deviation, 2026-12-11) — same typed failure, stop

Attempt 1 above is preserved verbatim. Attempt 2 was separately authorized
under the same bounds (one call, synthetic packet, US$0.10 cap) on the
basis that `blank_content` at a 256-token cap on a reasoning endpoint is a
config defect, not a credential failure (attempt 1 reached the response
parse stage, so the route authenticated).

- **Only deviation:** `max_output_tokens` 256 → 1024 in
  `scripts/run_i2_smoke.py`. `schema_mode="text"` was **not** adopted: honest
  structured extraction requires the typed-JSON contract
  (`typed_json` route + structured-output invocation + `SpecialistOutput`
  validation in the `Agent`), and the adapter parses typed content under
  structured-output mode regardless of route `schema_mode`.
- Offline tests re-run before dispatch: 4 passed.
- Recorded at `2026-12-11T15:43:06Z`: status `failed` (exit 1, typed),
  `GatewayTransportError` / `blank_content`, HTTP status none recorded,
  model calls / network attempts 1 / 1, requested gateway `openrouter`,
  elapsed 7931 ms, overall bound not exceeded, no model id / tokens /
  cost recorded.
- `[INFERENCE]` The longer elapsed time with a 4× token cap and the same
  empty content weakens hypothesis (1) above; hypothesis (2) (empty
  content for this request shape — strict `json_schema` response format
  and/or the pinned provider options) is now the leading unverified
  candidate. Per the attempt-2 authorization: **no attempt 3**. Any future
  attempt needs fresh authorization and should change the response-format
  shape (e.g. text mode with Agent-side JSON extraction), not just caps.

## Attempt 3 (FINAL, authorized shape change, 2026-12-11) — deadline, STOP

Attempts 1–2 above are preserved verbatim. Attempt 3 changed call **shape
only** (same bounds/caps, `max_output_tokens=1024` retained): route
`schema_mode="text"`, invocation `TOOL_OPTIONAL` (the only existing mode in
which `OpenAICompatibleGatewayAdapter._build_payload` omits the strict
`json_schema` `response_format`), prompt asks for a JSON object as text,
and the script extracts it honestly — adapter typed parse, then `Agent`
validation against `SpecialistOutput` (validation failure would have been
recorded as a failure, not coerced). Because `GatewayRequest` validation
requires a reviewed tool for tool invocation modes, the council's synthetic
`lookup_source` tool was declared at the gateway layer only (never executed;
a provider tool-call reply would have failed honestly in extraction).
Offline tests before dispatch: 4 passed (including shape pins:
`TOOL_OPTIONAL`, `schema_mode="text"`, tools exactly `["lookup_source"]`).

- Recorded at `2026-12-11T15:51:22Z`: status `failed` (exit 1, typed),
  `GatewayTransportError` / `deadline_exhausted`, HTTP status none recorded,
  model calls / network attempts 1 / 1, requested gateway `openrouter`,
  elapsed 101309 ms (90s generation budget consumed; within the 120s
  overall bound), no model id / tokens / cost recorded.
- Removing the strict `response_format` therefore changed the failure mode
  (`blank_content` → `deadline_exhausted`) but produced no usable content
  either. Per authorization: **STOP — no attempt 4.**

### Precise adapter-shape blocker (follow-up code change needed, in `src/`)

The vocabulary in `src/advisorai/ports.py` + `src/advisorai/integrations/llm.py`
has no honest plain-text generation mode:

1. `GatewayInvocationMode` offers only `STRUCTURED_OUTPUT` (sends strict
   `response_format` json_schema and requires typed-JSON parse in
   `_parse_success`), `TOOL_OPTIONAL`, and `TOOL_REQUIRED`. `GatewayRequest`
   validation rejects tool modes with zero tools ("tool invocation modes
   require at least one reviewed tool"), which is what forced the declared
   `lookup_source` tool above.
2. `_parse_success` treats blank `message.content` as `blank_content` and
   never records `finish_reason` or reasoning-token usage in
   `failure_metadata`, so attempts 1–3 cannot distinguish "reasoning
   consumed the cap" from "endpoint returned empty content for this shape"
   from sanitized evidence alone. `[INFERENCE]` (elapsed 2.4s → 7.9s → >90s
   across shapes suggests the endpoint generates for a long time before any
   content is emitted — consistent with a reasoning model — but this is not
   proven by the recorded fields.)

A follow-up (reviewed `src/` change, not a smoke-script tweak) needs one of:

- **Add a true text invocation mode**: a `TEXT` mode in `GatewayInvocationMode`
  whose payload omits `response_format` *and* whose parse returns raw content
  without requiring typed JSON or a declared tool; structured extraction then
  happens honestly at the caller (`SpecialistOutput` validation), exactly as
  attempt 3 simulated through the tool-mode workaround.
- **Or add a RouteProfile capability** (e.g. `supports_structured_output=False`
  on an admitted reasoning endpoint) that omits `response_format` while
  keeping structured-output semantics downstream.

Either way, first record sanitized `finish_reason` + reasoning/content token
counts on failure paths in the adapter (metadata only, no content) so the
next authorized attempt can distinguish cap exhaustion from empty content
before spending its single call. Until then, this route cannot complete a
real specialist call within a 90s/US$0.10 budget through the existing
adapter shapes — that, not credentials (route authenticated and reached
response stage in attempts 1–2; attempt 3 dispatched and consumed the full
generation budget), is the blocker.

## Attempt 4 (authorized TEXT mode, 2026-12-11) — typed 429 failure, STOP

Attempts 1–3 above are preserved verbatim. Attempt 4 used the true TEXT
invocation mode merged in PR #279 (`GatewayInvocationMode.TEXT`: no
synthetic tool declaration, no `response_format`) — the follow-up the
attempt-3 blocker section above required. Same bounds otherwise: ONE
`data_verifier` call, `retries=0`, synthetic PUBLIC `venue-tape` packet,
`max_output_tokens=1024`, US$0.10 expected/billed caps, 90s generation
timeout in a 120s overall bound, env-gated
(`ADVISORAI_RUN_NETWORK_SMOKE=1`), credentials via `CredentialResolver`
`DIRECT_LLM` scope only (names only, zero secret values recorded). The
script parses the JSON-as-text reply and validates it as
`SpecialistOutput` honestly in-script (no coercion); sanitized
`finish_reason`/`reasoning_tokens` are recorded from the gateway
response on success and from `failure_metadata` on typed failure.
Offline tests before dispatch: 5 passed (fake TEXT-adapter success with
`finish_reason`/`reasoning_tokens`, typed failure carrying the new
metadata, malformed/wrong-shape JSON-as-text failing honestly,
fail-closed with no key, env gate).

- Recorded at `2026-12-11T16:14:55Z`: status `failed` (exit 1, typed),
  `GatewayTransportError` / `http_429`, HTTP status 429, model calls /
  network attempts 1 / 1, requested gateway `openrouter`, elapsed
  481 ms (120s overall bound not exceeded), no model id / tokens / cost
  recorded, and **no `finish_reason`/`reasoning_tokens` supplied** (the
  429 was raised before response parsing, so the new #279 metadata had
  nothing to record).
- Diagnostic progress vs attempts 1–3: the failure is no longer a
  response-shape failure (`blank_content` / `deadline_exhausted`); the
  TEXT-mode request reached the provider and returned a typed 429 in
  481 ms. `[INFERENCE]` The remaining blocker for this route is now
  provider-side rate-limit/admission behaviour, not the adapter's
  response-format shape or credentials (the route dispatched and was
  answered). No retry was made: per authorization, **STOP after attempt
  4 regardless of outcome.**
- This is **not** one successful real specialist call and not an I2/I2.1
  PASS; the multi-role council remains pending. Roadmap I2 stays
  **IN PROGRESS** pending one successful credentialed live call with
  real token/cost recorded.

## Attempt 5 (authorized FINAL backoff retry, 2026-12-11) — ONE real specialist call achieved

Attempts 1–4 above are preserved verbatim. Attempt 5 was authorized as
the FINAL attempt: byte-identical TEXT-mode script to attempt 4 (no
script/model changes; sha256 of `scripts/run_i2_smoke.py` at dispatch
recorded in the run log), ONE call after a ≥10-minute backoff from
attempt 4 (attempt 4 recorded 16:14:55Z; attempt 5 dispatched after a
490s sleep, recorded 16:25:37Z), same bounds (ONE `data_verifier` call,
`retries=0`, synthetic PUBLIC packet, US$0.10 caps, 90s/120s, env-gated,
`DIRECT_LLM` scope only, zero secret values). Hypothesis under test:
attempt 4's 429 was transient provider free-tier admission, curable by
backoff alone.

- Recorded at `2026-12-11T16:25:37Z`: status `passed` (exit 0), model
  calls / network attempts 1 / 1, elapsed 6896 ms (gateway latency
  6497 ms; 120s overall bound not exceeded), requested gateway
  `openrouter`, actual gateway `openrouter`, actual provider `Nvidia`,
  actual model `nvidia/nemotron-3.5-super-vl-20261015:free`,
  `finish_reason="stop"`, `reasoning_tokens=640`, input tokens 165,
  output tokens 747, estimated/billed cost US$0.00, endpoint selected,
  provider request id recorded in the script output JSON (sanitized
  metadata only; no secret values, no base URL).
- Typed `SpecialistOutput` validated in-script and by the `Agent`:
  stance `support`, source_family `venue_market_data`, origin
  `approved-venue`, uncertainty 0.1, dissent `[]`, unresolved `false`
  (claim text is the model's synthetic-tape sentence, recorded in the
  run output; not reproduced as evidence of anything beyond the call).
- **Label exactly: ONE real specialist call achieved.** This is still
  not a multi-role council run and not an I2/I2.1 PASS — the council
  (≥3 roles, retained dissent/abstention through the full path) remains
  pending. Roadmap I2 stays **IN PROGRESS** on that basis; the missing
  live-call piece for I2.1's single-call criterion is now satisfied at
  smoke scope only.
- Had attempt 5 returned 429 again, the blocker would have been
  recorded as provider free-tier admission with a paid-cap option as the
  owner's lever; that branch did not occur. No further attempt is
  authorized or needed at smoke scope. No trading authority exercised;
  no orders, OMS, or RiskKernel state touched.

## Tests (offline, no network in CI)

`tests/native_delivery/test_i2_smoke.py` (4 tests): one-call synthetic
specialist through a fake gateway adapter; typed 401 failure recorded
without secret leakage; fail-closed with no dispatch when the key is
absent; script refuses network access without
`ADVISORAI_RUN_NETWORK_SMOKE=1`. Run:
`PYTHONPATH=src .venv/bin/python -m pytest tests/native_delivery/test_i2_smoke.py -q`
→ 4 passed.

## What this does not establish

- No live multi-specialist council run, no `live_llm_call=True` council
  result, and no I2.1 PASS. Roadmap I2 stays **IN PROGRESS**; the missing
  piece is still one successful credentialed live provider call through
  the same `Agent` path with real token/cost recorded.
- No trading authority was exercised or granted; no orders, OMS, or
  RiskKernel state were touched.
