# Structured-output streaming: keep refused (decision, 2026-12-29)

## Decision

**Keep refusing incremental streaming for `STRUCTURED_OUTPUT` mode. Do not
implement stream-with-terminal-validation now.** Structured requests continue
to be served whole via `complete()` — internally as one validated
`GatewayResponse`, and at the local endpoint as buffered SSE rendered from
the finished completion. Revisit only when a named consumer requirement
below is met; the slice decomposition for that case is specified at the end.

Base: `39393d6` (post-#390 phase-2 relay, #394 phase-3 tool-delta streaming).
Docs-only record; no code change proposed or made by this document.

## Current state (evidence)

### Typed-adapter fail-closed semantics are whole-document

- `STRUCTURED_OUTPUT` always sends a strict `response_format`
  (`json_schema`, `strict: true`, schema from `GATEWAY_OUTPUT_SCHEMAS`)
  in `_build_payload`: `src/advisorai/integrations/llm.py:1035-1042,1167-1176`.
- Validation happens once, on the complete content, in `_parse_success`:
  `json.loads` must yield a mapping (`malformed_typed_json` /
  `typed_output_not_object`), then `validate_gateway_output` runs the
  pydantic schema and any violation raises `invalid_typed_output`:
  `src/advisorai/integrations/llm.py:1348-1394` (typed-required branch),
  `src/advisorai/ports.py:203-213`. The Gemini adapter has the identical
  whole-document abort: `src/advisorai/gateway/gemini.py:567-594`.
- The port contract forbids tools in structured mode
  (`src/advisorai/ports.py:614-615`) and requires a terminal chunk to
  carry a fully validated `GatewayResponse` with a finish reason
  (`src/advisorai/ports.py:907-972`, esp. 920-935, 956-972).
- Downstream, `PolicyGateway._validate_response` re-enforces the same
  invariant on the terminal response: structured responses must carry a
  `typed_payload`, must satisfy the output-kind schema, and must not
  contain tool calls (`src/advisorai/gateway/policy.py:2423-2640`;
  structured branch at 2531, 2564, 2609). The invariant callers rely on is
  therefore: **any structured response that reaches a caller is
  schema-valid; invalid output aborts before any response exists.**

### Refusal points today (three layers, deliberately redundant)

1. **Concrete OpenAI-compatible adapter** — `stream_complete` raises
   `GatewayTransportError(error_type="unsupported_streaming_mode",
   no_cross_provider_fallback=True)` before dispatch for
   `STRUCTURED_OUTPUT` and for combined tools+structured-output:
   `src/advisorai/integrations/llm.py:283-322` (guard at 307-322; the
   streamed payload also strips `response_format` at :335). The docstring
   states the admitted shapes explicitly (:286-296). Pinned with zero
   transport calls in `tests/contracts/test_streaming_phase3.py:357-367`
   (`test_adapter_structured_output_streaming_stays_refused`) and
   `tests/integrations/test_gateway_streaming.py:255-263`
   (`test_adapter_stream_non_text_mode_is_rejected_before_dispatch`).
2. **Endpoint guard** — the incremental relay is entered only for
   TEXT-without-tools, or tools-bearing
   `TOOL_OPTIONAL`/`TOOL_REQUIRED` with no `response_format` and a
   delegate attesting `supports_tool_streaming`:
   `src/advisorai/api/local_endpoint.py:1406-1421`. A structured profile
   or explicit `response_format` maps to `STRUCTURED_OUTPUT`
   (`src/advisorai/api/local_endpoint.py:920-941`) and therefore falls
   through to `delegate.complete(...)` (:1435) and the buffered SSE
   rendering (`_respond` :1036-1055 → `_chat_completion_sse_events`
   :1617-1677, including the optional usage chunk). External
   OpenAI-compatible clients are thus **served, not refused** — they get
   a complete, schema-valid SSE stream with usage on request; only
   time-to-first-token equals full generation time.
3. **Capability attestation pattern** — tool streaming was admitted only
   behind a distinct attestation (`supports_tool_streaming = True`,
   `src/advisorai/integrations/llm.py:72-78`), propagated fail-closed
   through `PolicyGateway` (`src/advisorai/gateway/policy.py:1562-1582`),
   `TierRouter` (`src/advisorai/gateway/tier_router.py:945-958`) and
   free-first (`src/advisorai/gateway/free_route.py:843-862`); the
   endpoint checks it with `is True` (:1412). No analogous structured
   attestation exists — correctly, per this decision.

### An inconsistency the guard currently masks

`TypedGatewayAdapter.stream_complete` is a buffered default: run
`complete()` once, yield one terminal chunk
(`src/advisorai/gateway/adapters.py:332-355`). The Gemini adapter
inherits it (`src/advisorai/gateway/gemini.py:184`), so a direct
internal caller invoking `stream_complete` with `STRUCTURED_OUTPUT` on
Gemini gets a single validated terminal chunk, while the
OpenAI-compatible adapter hard-refuses. The endpoint guard prevents
this accidental divergence from becoming client-visible. Any future
admission must be attestation-based (like `supports_tool_streaming`),
never mere `getattr`-presence of `stream_complete` — wrapper delegates
already use `getattr` discovery in `delegate_stream_chunks`
(`src/advisorai/gateway/core.py:34-55`).

### Endpoint relay / peek behaviour (post-#390/#394)

`_streaming_respond` (`src/advisorai/api/local_endpoint.py:1057-1293`)
pulls the first chunk **before** returning the response, so a
pre-first-chunk failure stays a typed JSON `502` (:1080-1105); after
that, each chunk is relayed as an SSE delta as pulled (:1163-1271),
usage is emitted only from the validated terminal response
(:1257-1270), and `[DONE]` is sent only on clean finish (:1272). A
mid-stream failure records one failed attempt and terminates without
`[DONE]` (:1139-1152, :1274-1286). This is the mechanism a structured
stream would inherit — and its core problem: **bytes relayed before
terminal validation cannot be unsent**, and the only post-hoc signals
this relay has are "stop without `[DONE]`" or a terminal chunk that
never arrives.

## Consumer survey (is there a real consumer on main?)

| Consumer | What it uses | Needs incremental structured? |
|---|---|---|
| Council internal roles | `EvidenceCouncil` roles are plain callables returning `RoleResult`; no gateway streaming (`src/advisorai/agents/council.py:72-120`). Gateway-facing internal callers use synchronous `complete()` and consume `typed_payload` whole (e.g. decision remote `src/advisorai/decision/remote.py:317`, qualification requests `src/advisorai/gateway/lifecycle.py:1777`, bakeoffs `src/advisorai/phase0/bakeoffs.py:639`). | **No.** Batch, whole-response semantics; a partial JSON delta has no consumer. |
| Hermes (agentic harness) | Tool calls. Already streaming incrementally since phase-3: `TOOL_OPTIONAL` tool-delta relay, live leg passed 2026-12-29 (`docs/runbooks/local-endpoint-e2e-hermes-stream-phase3-2026-12-29.md`). | **No.** Hermes turns are tool turns (`finish_reason=tool_calls`), not structured-output turns. |
| External OpenAI-compatible clients (endpoint `stream=true`) | Buffered SSE over `complete()` with validated content, finish reason, and optional usage chunk (`src/advisorai/api/local_endpoint.py:1617-1677`); canary-pinned lossless reassembly (`tests/api/test_local_endpoint.py:379,758`). | **Not blocked.** Served correctly today; incremental delivery would only improve TTFT, which no named client has required for structured profiles. |

No consumer on main calls `stream_complete` with `STRUCTURED_OUTPUT`
and expects incremental deltas. Implementing now would be speculative.

## Options matrix

| Option | Semantics | Verdict |
|---|---|---|
| **A. Keep refused (status quo)** | Structured served via `complete()`; endpoint renders buffered SSE after validation. `invalid_typed_output` aborts before any client-visible byte. | **Adopt.** Preserves the fail-closed invariant at all three layers; zero new client contract. Cost: TTFT = full generation for structured profiles only. |
| **B. Stream deltas, validate at terminal, signal rejection after the fact** | Relay raw JSON deltas pre-validation; terminal chunk carries `typed_payload` or rejects. | **Reject.** Breaks the invariant: clients receive bytes that may prove invalid (`malformed_typed_json` / `invalid_typed_output` / `typed_output_not_object`, `src/advisorai/integrations/llm.py:1356-1394`). Relayed chunks cannot be unsent (`src/advisorai/api/local_endpoint.py:1163-1271`). Post-hoc signaling has no sound shape (below). |
| **C. Validate-then-relay ("fake streaming")** | Accumulate provider deltas, validate whole, then emit deltas rapidly. | **Reject as streaming.** Identical TTFT to buffered rendering, plus a second assembly path to maintain. The endpoint already does exactly this honestly (`_content_pieces` split of the finished completion). |
| **D. Incremental partial-JSON schema validation** | Validate prefixes against the JSON schema as deltas arrive. | **Reject.** Pydantic output-kind schemas (`src/advisorai/ports.py:193-213`) include whole-document/cross-field constraints; prefix validity cannot prove final validity, so the terminal rejection problem of B remains, with more machinery. Strict provider `json_schema` reduces but does not eliminate invalid output. |

### Why post-hoc rejection signaling (option B) cannot be made sound today

- **Terminal error event** (`data: {"error": {...}}` after content
  chunks): not part of the OpenAI SSE chunk schema this endpoint emits;
  SDK/client parsers variously ignore it, treat it as a chunk, or fail
  opaquely. No named client has pinned behaviour against it (the relay
  was explicitly pinned against Hermes' parser for the no-`[DONE]`
  convention instead).
- **Custom `finish_reason`** (e.g. `invalid_typed_output`): chunk finish
  reasons are short tokens by contract (`src/advisorai/ports.py:937-947`)
  and the OpenAI taxonomy clients expect is
  `stop|length|tool_calls|content_filter`. A custom value risks being
  treated as success-with-stop by lenient clients — the worst outcome:
  invalid structured content accepted as complete.
- **Withhold `[DONE]` / truncate**: already the mid-stream failure
  convention (:1274-1286), indistinguishable from a network drop or
  provider truncation (`truncated_stream`,
  `src/advisorai/integrations/llm.py:718-734`). For structured output
  this conflates "invalid" with "incomplete" and leaves clients holding
  partial JSON with no typed cause.
- **Usage chunk after rejection**: the endpoint emits usage only from a
  validated terminal response (:1257-1270); emitting it for a rejected
  stream would imply a successful, billable completion shape and
  corrupt metering reconciliation.

Every variant either breaks a client contract or silently downgrades
validation from a hard abort to advisory text. That is a worse failure
mode than refusing to stream.

### Cache / record-shape implications (supporting A)

- Streamed calls **bypass the exact-response cache** — no lookup, no
  store (`src/advisorai/gateway/policy.py:1594-1601`, :1759-1760).
  Structured streaming would inherit that bypass, losing cache reuse
  that `complete()` structured calls get, for no consumer benefit.
- The ledger record (`GatewayCallRecord`, `src/advisorai/gateway/core.py:136-160`)
  has `succeeded` + `first_token_latency_ms` but no field for
  "bytes relayed, then rejected at terminal validation". Option B would
  need a new record shape distinguishing relayed-but-invalid from
  never-dispatched, or the audit trail understates what clients saw.
  Under A this state cannot occur.

## Recommendation

**Keep refused (option A).** Leave all three refusal layers as-is:
adapter guard (`llm.py:307-322`), endpoint guard
(`local_endpoint.py:1406-1421`), and the absence of any structured
streaming attestation. Structured clients keep receiving validated,
complete responses over the buffered path. This is a deliberate
contract decision, not a missing feature: the refusal pins
(`tests/contracts/test_streaming_phase3.py:357-367`,
`tests/integrations/test_gateway_streaming.py:255-263`) should be read
as intended behaviour and updated only together with a revisit.

## Revisit triggers (any one reopens this decision)

1. A **named consumer** requires incremental structured deltas — e.g. a
   specific external client whose UX/contract demonstrably fails on
   buffered structured SSE (TTFT bound, interactive partial-JSON
   rendering), identified by client + version + requirement, not by
   analogy to TEXT/tool streaming.
2. A named OpenAI-compatible client **pins in writing** how it treats
   each post-hoc rejection signal from the matrix above (error event,
   custom `finish_reason`, truncation), verified against that client's
   actual parser, making option B's signaling sound for that client.
3. Provider-side structured streaming gains a **server-side validity
   guarantee** stronger than today's strict `json_schema` best effort,
   such that terminal invalid output is contractually impossible on an
   admitted route — at which point relaying deltas no longer risks
   emitting invalid content.
4. Internal structured consumers move to streaming consumption (a real
   `stream_complete(STRUCTURED_OUTPUT)` caller on main that processes
   deltas incrementally), replacing today's whole-response `complete()`
   usage.

## If a trigger fires: exact slice decomposition

1. **Port** (`src/advisorai/ports.py`): add a distinct
   `supports_structured_streaming` attestation (mirroring
   `supports_tool_streaming`, `llm.py:72-78`); decide and document the
   terminal-rejection chunk shape against trigger 2's pinned client
   behaviour before any adapter work. No `getattr`-presence admission.
2. **Adapter** (`src/advisorai/integrations/llm.py`): stop stripping
   `response_format` on the admitted structured-stream path (:335);
   assemble deltas; run the unchanged `_parse_success` typed validation
   (:1348-1394) before the terminal chunk; emit the pinned rejection
   signal (never a success finish reason, never a usage chunk) on
   `invalid_typed_output`. Resolve the Gemini buffered-default
   divergence (`adapters.py:332-355`) so all adapters share one
   structured-stream semantic. Combined tools+structured stays refused
   unless separately triggered.
3. **Wrappers** (`policy.py`/`tier_router.py`/`free_route.py`): propagate
   the new attestation fail-closed like `supports_tool_streaming`
   (`policy.py:1562-1582`, `tier_router.py:945-958`,
   `free_route.py:843-862`); keep fallback-before-first-chunk only;
   decide cache policy explicitly (tee + store-on-clean-terminal-validation
   only — never store relayed-then-rejected content), replacing the
   blanket bypass at `policy.py:1594-1601` for this mode only if justified.
4. **Endpoint** (`src/advisorai/api/local_endpoint.py`): relax the guard
   at :1406-1421 only for attested delegates + structured mode; keep the
   peek-first-chunk rule (:1080) so dispatch failures stay typed JSON;
   usage chunk only after validated terminal (:1257-1270); exactly one
   ledger record, extended (separate change) with a
   relayed-then-rejected outcome if option B signalling is adopted.
5. **Tests/pins**: flip the two refusal pins cited above to admitted-
   behaviour pins; add invalid-at-terminal, truncated, disconnect, and
   cache cases; pin the named client's parser against the rejection
   signal end-to-end (offline fake first, live leg only with budget).

Until a trigger fires, none of the above is scheduled work.
