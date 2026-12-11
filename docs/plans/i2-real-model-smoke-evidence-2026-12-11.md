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
