# Local endpoint true-streaming: gap record (2026-12-29)

## Verdict

**Not implemented. No streaming primitive exists anywhere in the gateway
chain, so there is nothing incremental to relay.** `stream=true` on
`POST /v1/chat/completions` remains buffered SSE: the request runs the
identical non-streaming dispatch, and the finished completion is rendered
as OpenAI-compatible chunks afterwards
(`src/advisorai/api/local_endpoint.py`, module docstring and
`_chat_completion_sse_events`). Time-to-first-token therefore equals full
generation time. This record replaces a fake-streaming change: emitting
chunks parsed out of a `complete()` result is exactly what already ships,
and renaming it would not move TTFT.

Live calls spent: **0** (no upstream calls were wasted proving a local
absence). Cost: **$0**.

## Evidence (base `442ed96`, branch `omp/endpoint-stream2`)

| Layer | What exists today | File:line |
|---|---|---|
| Endpoint | `response = delegate.complete(gateway_request)`, then `_respond` renders pre-rendered SSE events via `StreamingResponse(iter(events))` | `api/local_endpoint.py:1154`, `_respond`/`_chat_completion_sse_events` |
| Port | `ModelGatewayPort` protocol has exactly one method, `complete(request) -> GatewayResponse`. No chunk type, no iterator surface | `ports.py:908-914`, `GatewayResponse` at `ports.py:744` |
| Policy gateway | `PolicyGateway.complete` only: redaction, classification, exact-cache lookup/store (`_complete_profiles`, cache hit returns a whole `GatewayResponse`), fallback across profiles | `gateway/policy.py:1401`, `:1557`, `:1598-1630` |
| Tier router | `TierRouter.complete` only (escalation/retry loop over whole responses) | `gateway/tier_router.py:720` |
| Free-first chain | `FreeFirstGatewayAdapter.complete` only (catalogue-verified free-model rotation over whole responses) | `gateway/free_route.py:996` |
| Typed adapter | Transport type is `Callable[[GatewayRequest], Mapping[str, object]]` — a whole decoded payload, returned once | `gateway/adapters.py:16-30` |
| OpenAI-compatible adapter | Forces `"stream": False` in the upstream payload (twice: initial build and the post-merge override), sends `Accept: application/json`, fetches via `post_json`, and parses one complete JSON object in `_parse_success` | `integrations/llm.py:286`, `:356`, `:138`, `:165`, `:562` |
| HTTP transport | `_urllib_request` does `response.read(max_response_bytes + 1)` and returns `(status, bytes, headers)`; `SafeHttpClient.request` returns one whole `HttpResponse`. There is no line iterator, no incremental read, and every guard (host allowlist, size cap, circuit, rate pacing) wraps the whole request | `integrations/http.py:113-135`, `:150`, `:263`, `:363` |
| Capability metadata | `RouteProfile.supports_streaming` is lifecycle metadata (populated at `lifecycle.py:367`) that **no dispatch path consumes** — grep finds it only in `gateway/lifecycle.py` and its contract test | `gateway/lifecycle.py:165` |
| Production wiring | The e2e/harness delegate is `LoggingCacheDelegate(FreeFirstGatewayAdapter(OpenAICompatibleGatewayAdapter(...)), ExactResponseCache)` — cache + fallback chain, all complete-only | `scripts/run_local_endpoint_e2e.py:260-293` |
| Existing pin | `test_generation_controls_are_injected_and_caller_overrides_do_not_win` asserts the upstream payload's `"stream" is False` | `tests/contracts/test_gateway_followup2.py:306` |

Upstream providers (OpenAI/OpenRouter) do offer SSE streaming, but that
was not verified live in this slice (0 calls spent): an upstream
capability proves nothing while every local layer above it is
whole-response.

## Why endpoint-local "streaming" was rejected

The endpoint only owns auth, elevation, budget spend, and recording
around `delegate.complete(...)`. Any incremental relay built there alone
would have to either (a) bypass the delegate — losing PolicyGateway
redaction/cache/fallback, TierRouter escalation, free-first rotation,
pre-dispatch cost authorization, and the single recorder write — or
(b) re-implement all of them beside the existing path. Both break the
preserved-semantics constraint (auth/quota/cache/fallback/
paid-fail-closed). The streaming surface has to be added layer by layer,
in the order below, with the endpoint last.

## Exact design required for true streaming

1. **Port (`ports.py`)** — add a `GatewayChunk` value (content delta,
   tool-call fragments by index, finish reason, optional usage) and an
   *optional* streaming protocol beside `complete()` (e.g.
   `stream_complete(request) -> Iterator[GatewayChunk]`). Delegates
   without it keep today's buffered endpoint rendering, unchanged.
2. **Transport (`integrations/http.py`)** — add a streaming POST that
   yields response lines incrementally while keeping the existing guards:
   HTTPS + host allowlist, cumulative size cap, circuit breaker, rate
   pacing. Deadline becomes total + idle timeout; closing the iterator
   must close the upstream response. **Never retry after the first byte.**
3. **Adapter (`integrations/llm.py`, `gateway/adapters.py`)** — send
   `stream: true` (+ `stream_options.include_usage`), `Accept:
   text/event-stream`; parse `data:` lines and `[DONE]`; assemble
   fragmented tool-call deltas by index; take usage/routing identity from
   the final chunk (the `_parse_success` equivalents). Decide and pin:
   reasoning deltas (currently only `reasoning_tokens` is counted) and
   structured output — recommended first slice is **TEXT mode only**,
   because structured/tool responses are validated whole today
   (`validate_gateway_output`); streaming them means either buffering
   until validation passes (no TTFT gain for those modes) or emitting
   unvalidated content (reject).
4. **Policy / tier / free-first / cache** — make each wrapper
   stream-aware: redaction and tier/tool checks stay pre-dispatch;
   exact-cache hit replays chunks from the cached complete response;
   cache miss tees chunks and stores only on clean finish; fallback and
   escalation are permitted **only before the first chunk** (after that,
   the client owns a partial completion and switching models would
   corrupt it).
5. **Endpoint (`api/local_endpoint.py`)** — replace `_respond`'s
   pre-rendered list with an async generator fed from the sync iterator
   (thread + queue). Errors before the first chunk stay typed JSON
   (today's behavior, pinned by tests); errors after the first chunk
   terminate the stream without `[DONE]` and record a failed attempt —
   pin this against Hermes' SSE parser before shipping. Client disconnect
   must close the upstream iterator and still record exactly once.
6. **Metrics** — add an additive `first_token_latency_ms` to
   `GatewayCallRecord` (`gateway/core.py:104`), set from the first
   content chunk. Buffered delegates must record `None`, never a
   synthesized TTFT. Token daily budget keeps spend-before-dispatch
   semantics; cost authorization stays pre-dispatch
   (`_authorize_pre_dispatch_cost`), with billed cost reconciled from the
   final usage chunk when present.

## Buffered-path correctness pinned offline (this PR)

New tests in `tests/api/test_local_endpoint.py` (all offline, fake
delegates only):

- `test_stream_true_is_buffered_no_chunk_before_complete_returns` —
  event-gated fake delegate: **zero bytes arrive before `complete()`
  returns**, then the full SSE body reassembles; exactly one dispatch and
  one successful record. This is the migration canary: flip it to assert
  incremental emission when step 5 lands.
- `test_stream_chunk_ordering_terminator_and_usage_position` — role
  chunk first, content in order, exactly one finish chunk, optional
  usage chunk last, exactly one `data: [DONE]` as the final bytes, stable
  `id`/`object`/`model`/`created` across chunks, with and without
  `stream_options.include_usage`.
- `test_stream_reassembly_is_lossless_and_matches_nonstream` (×4) —
  double spaces, tabs/newlines/CRLF, unicode, single word: streamed
  reassembly equals the non-streaming JSON content exactly.
- `test_stream_failure_never_emits_sse_bytes_and_records_one_failed_call`
  — dispatch failure under `stream=true` is typed JSON (502
  `gateway_failure`), contains no `data:` framing, no `[DONE]`, no
  upstream error text, and records exactly one failed call.

Finding from the lossless test: leading/trailing whitespace loss happens
at the typed boundary (`GatewayResponse` uses `str_strip_whitespace`,
`ports.py:744`), identically for stream and non-stream — the SSE piece
splitter (`_content_pieces`) itself is lossless. Pre-existing contract,
not a streaming regression; noted, not changed here.

## Verification performed

- `tests/api/test_local_endpoint.py`: **55 passed** (serial, CPU-only:
  `CUDA_VISIBLE_DEVICES="" OMP_NUM_THREADS=1 MKL_NUM_THREADS=1`,
  `nice -n 15`).
- `tests/contracts/test_gateway_followup2.py::test_generation_controls_are_injected_and_caller_overrides_do_not_win`
  plus `tests/contracts/test_gateway_lifecycle.py`: **16 passed**
  (upstream `stream: False` pin and `supports_streaming` metadata
  behavior unchanged).
- Live TTFT measurement: **not performed** — no streaming path exists to
  measure. The ≤2-call live budget stays reserved for the future
  implementation slice (sequential legs, ≥20s spacing, retries 0).

## Phase 1 update (2026-12-29, branch `omp/stream-phase1`)

Stages 1–3 of the design above are implemented; stages 4–6 (policy/tier/
free-first/cache wiring, endpoint relay, metrics) remain pending and
`stream=true` on the local endpoint is still buffered over `complete()`.

- **Port (stage 1).** `GatewayChunk` added beside `GatewayResponse`
  (`ports.py`): verbatim `content_delta` (no whitespace stripping),
  tool-call fragments by `tool_call_index` (carried, not yet assembled),
  optional finish reason and usage tokens, and a terminal-only
  `response` holding the fully validated whole `GatewayResponse`
  (a response-bearing chunk must carry a finish reason).
  `ModelGatewayPort.stream_complete` is an optional protocol
  declaration with deliberately no protocol-body default — that would
  be unreachable for structural delegates. The buffered default (one
  terminal chunk from `complete()`) lives on `TypedGatewayAdapter`,
  the real base class, so its subclasses inherit it; TierRouter /
  PolicyGateway / free-first wrappers have no `stream_complete` until
  stage-4 wiring, and complete-only delegates are unaffected.
- **Transport (stage 2).** `SafeHttpClient.stream_lines` yields decoded
  lines incrementally under the existing guards (HTTPS/host allowlist,
  pacing, circuit, cumulative size cap aborted mid-stream). Timeout
  keeps the whole-body semantics (per-read socket timeout; total budgets
  are enforced by the caller between lines). No retries at this layer;
  closing the iterator closes the upstream response.
- **Adapter (stage 3, TEXT only).** `OpenAICompatibleGatewayAdapter.
  stream_complete` rejects non-TEXT modes and tool-bearing requests,
  sends `stream: true` + `stream_options.include_usage` with
  `Accept: text/event-stream`, retries 429/503 only before the first
  chunk, fails closed on malformed SSE / tool deltas / truncation
  (no `[DONE]`, no finish reason), and validates the assembled deltas
  through the unchanged `_parse_success` budget/cost/identity checks.
  Tool-delta assembly, structured-output streaming, and reasoning-delta
  relay are explicitly deferred. `complete()` is byte-for-byte
  unchanged: the `stream: False` pin in
  `test_gateway_followup2.py` still passes.

Offline evidence (`tests/integrations/test_gateway_streaming.py`, fake
chunked transport): first content chunk arrives before the transport
completes; usage-only chunk handling; malformed-line, tool-delta, and
truncation fail-closed; 429 retry only pre-first-chunk; size-cap abort
and iterator-abandon both close the underlying response; port default
is a single buffered terminal chunk from the real
`TypedGatewayAdapter` default, and a response-bearing chunk without a
finish reason is rejected. Suites (serial, CPU-only, threads=1):
84 passed (streaming + followup2 + ports + local_endpoint),
69 passed (transports + adapters + lifecycle + invocation_modes).

Live evidence (1 dispatch, maximum_attempts=1, $0 budget ceilings):
TEXT stream vs `nvidia/nemotron-3.5-super-vl:free` via OpenRouter —
1 content chunk (`stream-ok`), first-chunk latency 967 ms, total
968 ms, finish `stop`, billed $0.0, actual identity
`Nvidia / nvidia/nemotron-3.5-super-vl-20261015:free`. The reply was
single-chunk, so this proves the live SSE path end-to-end (identity and
usage from the stream) rather than multi-chunk pacing, which the
offline fake-transport tests pin.

## Phase 2 update (2026-12-29, branch `omp/stream-phase2`)

Stages 4–6 of the design above are implemented; `stream=true` is now
incremental when the delegate actually streams. The phase-1 update above
described stages 1–3 only.

- **Policy wrappers (stage 4).** `TierRouter`, `PolicyGateway` (legacy and
  profile paths) and `FreeFirstGatewayAdapter` now expose
  `stream_complete` via getattr-discovery of the delegate
  (`delegate_stream_chunks` in `gateway/core.py`; complete-only delegates
  fall back to one buffered terminal chunk from `complete()`). All
  pre-dispatch gates run before the first chunk: redaction/secret
  fail-closed checks and profile admission (PolicyGateway), tier/privacy/
  quota/circuit and the zero-price/paid attestation gate (TierRouter —
  an unverified or unapproved priced delegate aborts fail-closed with
  zero chunks and zero dispatches), catalogue verification, budget/rate/
  circuit admission (free-first). Fallback/rotation/retry happen only
  before the first chunk reaches the caller; a mid-stream failure
  terminates the stream (no model switch) and records one failed attempt.
  The terminal chunk's response is validated and enriched exactly like
  `complete()` on every path and recorded through the same recorder
  calls, so its `GatewayCallRecord` shape is identical.
  **Streamed calls bypass the exact-response cache entirely** (no lookup,
  no store) on the PolicyGateway profile path — documented in
  `stream_complete`; `complete()` cache behavior is unchanged.
- **Endpoint (stage 5).** When the delegate exposes `stream_complete`
  and the request is TEXT mode with no tools, the endpoint peeks the
  first chunk (pre-first-chunk failures stay typed JSON 502, exactly as
  buffered, one failed record), then relays chunks incrementally via an
  async generator pulling the sync iterator in a worker thread. Role,
  content, finish, optional usage and `[DONE]` mirror the buffered
  rendering; mid-stream errors and truncation terminate without
  `[DONE]`; disconnect closes the delegate iterator and records once.
  Complete-only delegates keep the buffered path byte-for-byte (the
  #386 canary `test_stream_true_is_buffered_no_chunk_before_complete_returns`
  passes verbatim).
- **Metrics (stage 6).** Additive `first_token_latency_ms` on
  `GatewayAttempt`/`GatewayCallRecord`: set from the first content chunk
  on the incremental path, `None` for buffered delegates (never
  synthesized).

Offline evidence (`tests/contracts/test_streaming_phase2.py`, fake
streaming delegates, serial CPU-only): chunk arrives at a real loopback
client before the delegate completes (gated fake over HTTP;
`TestClient` buffers and cannot prove this); priced/unverified tier
stream aborts with zero dispatches; fallback before first chunk and
never after (TierRouter, free-first, PolicyGateway); stream-vs-complete
record-shape equality; cache not populated or replayed for streamed
calls while `complete()` still populates/replays; mid-stream error
terminates without `[DONE]` with exactly one failed record. Suites:
15 passed (phase-2), 68 passed (`test_local_endpoint` +
`test_gateway_streaming`, canary intact), 179 passed (tier/free/policy/
prompt-cache/phase-2), 37 passed (followup/lifecycle).

Live evidence (1 upstream dispatch, maximum_attempts=1, $0 ceilings,
retries 0; two earlier local attempts failed pre-dispatch on policy
routing-option validation and spent no upstream call): endpoint TEXT
stream over `OpenAICompatibleGatewayAdapter` direct (the sanctioned
fallback if policy live wiring sprawls; policy+endpoint is proven
offline through the full chain) — 14 content chunks, client TTFT
2047 ms < total 2583 ms, recorded `first_token_latency_ms` 2011 ms <
`latency_ms` 2547 ms, finish `stop`, billed $0.0, actual identity
`nvidia/nemotron-3.5-super-vl-20261015:free`. Versus the phase-1
single-chunk baseline (967 ms first ≈ 968 ms total), TTFT is now
strictly below total live.

## Files changed

- `tests/api/test_local_endpoint.py` — buffered-semantics tests above.
- `src/advisorai/api/local_endpoint.py` — module docstring now points at
  this gap record (no behavior change).
- `docs/runbooks/local-endpoint-streaming-gap-2026-12-29.md` (this file)
  and `local-endpoint-streaming-gap-2026-12-29.json`.
- Phase 2 (`omp/stream-phase2`): `src/advisorai/gateway/core.py`
  (`delegate_stream_chunks`, `first_token_latency_ms`),
  `src/advisorai/gateway/policy.py`, `src/advisorai/gateway/tier_router.py`,
  `src/advisorai/gateway/free_route.py` (stream pass-through),
  `src/advisorai/api/local_endpoint.py` (incremental relay),
  `tests/contracts/test_streaming_phase2.py`, this record and its JSON.
