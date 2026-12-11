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
