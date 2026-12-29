# Hermes incremental tool-streaming leg (phase-3) — 2026-12-29

## Verdict

**PASSED — Hermes consumed incrementally relayed tool-call deltas.** Over
the direct-streaming endpoint, the `write_file` tool turn was served by
the endpoint's incremental relay (`_streaming_respond` → harness
`stream_complete` → FreeFirst → adapter SSE fragments), not the buffered
rendering that served the #392 leg. Pairing intact (provider tool-call id
`call-63e7428d-…` answered verbatim in turn 2), artifact validator
**passed**, 2/2 dispatches, $0, retries 0, ≥20 s spacing.

Live calls spent: **2 / 2**, $0 billed / estimated on both turns.

Evidence: `local-endpoint-e2e-hermes-stream-phase3-2026-12-29.json`
(same runner shape as #392: `--direct-streaming --phases hermes-only`,
pinned `nvidia/nemotron-3.5-super-vl:free`, `--max-output-tokens 8192`,
180 s Hermes wall, CPU-only serial env, endpoint stopped after, port 4000
verified free post-run; surviving venv
`/home/maaro/omp-campaign3-data/hermes-smoke-venv` used explicitly).

| Item | Result |
|---|---|
| Runner | `completed`, `failure=null`; Hermes `completed`, exit 0 |
| Turn 1 | `tool_optional`, `finish_reason=tool_calls`, first-try `write_file`; delegate `streamed=true`, elapsed 39.085 s |
| Turn 2 | `finish_reason=stop`, plain text accepted; tool-result `tool_call_id` == turn-1 provider id (pairing intact); `streamed=true`, elapsed 0.875 s |
| Spacing | Turn-1 dispatch 12:05:15Z; turn-2 dispatch 12:06:14Z (≥20 s enforced in-wrapper, counted at first chunk) |
| Artifact | validator **passed** |
| Cost | billed/estimated sums 0 (`cost_usd` 0/0) |

## Why this proves the incremental path (not buffered)

The buffered fallback calls `delegate.complete()` directly and never sets
`streamed` in the harness delegate log; both turns here carry
`"streamed": true` with `cache_hit: false`, which only the wrapper's
`stream_complete` passthrough writes. That method runs only when the
endpoint's streaming guard passes, which for tools-bearing requests
requires `supports_tool_streaming` attestation through the whole chain
(wrapper → FreeFirst probe → concrete adapter). The endpoint then relays
each chunk as it is pulled (`_streaming_respond`), and the concrete
adapter emits per-fragment chunks as provider SSE arrives (offline-pinned
in `tests/contracts/test_streaming_phase3.py`, including a gated loopback
case where the first tool fragment reaches the client before the delegate
produces the rest).

Caveat, same as #392: Hermes-side chunks are not tapped by the harness, so
there is no Hermes-internal TTFT split; the `streamed` log flag plus the
guard code path are the observables. The evidence JSON's
`hermes.streaming.mode` still carries the runner's pre-phase-3 static
label (`direct_endpoint_buffered_sse`); the runner label was corrected to
`direct_endpoint_streaming` in this change for future legs.

## What landed (phase-3)

1. **Adapter** (`integrations/llm.py`): tool-call fragments assembled by
   `index` across chunks (arguments concatenated, id/name captured,
   interleaved indices supported); chunks carry fragments; terminal chunk
   is the fully assembled call validated through the unchanged
   `_parse_success` path. Malformed/conflicting fragments, index gaps,
   truncated arguments and unexpected tool deltas fail closed. A name
   fragment arriving for an index whose name is already set (identical
   repeat or different value) is a redefinition and fails closed at
   ingestion, before that fragment is relayed — names are sent once, in
   the first fragment. A present non-list `tool_calls` value (even falsy)
   is malformed; null/absent carries no fragments and an empty list is
   left to terminal validation.
   Structured-output streaming remains refused; reasoning deltas are not
   relayed. Capability attested via `supports_tool_streaming = True`,
   distinct from TEXT streaming.
2. **Wrappers**: FreeFirst probes its factory delegate (cached, fail-closed
   to buffered); PolicyGateway/TierRouter attest only when *every*
   selectable delegate attests.
3. **Harness**: `LoggingCacheDelegate.stream_complete` passes through to
   the inner delegate (exact cache bypassed, cap + pacing + logging kept,
   attempts counted at terminal/failure); buffered terminal chunk from
   `complete()` when the inner delegate cannot stream.
4. **Endpoint**: tools-bearing `stream=true` relays incrementally only
   when the delegate attests `supports_tool_streaming`, mode is
   TOOL_OPTIONAL/TOOL_REQUIRED and no structured `response_format` is
   present; otherwise the buffered rendering is unchanged (canary-pinned).
   Tool fragments forward as OpenAI
   `tool_calls` deltas; terminal
   whole-response validation/recording unchanged, and any call the
   fragments somehow missed is synthesized once at the terminal chunk so
   the client-visible shape always equals the `complete()` shape. When
   the first fragment for an index carries no provider id, the buffered
   rendering's synthesized id (`call_<request-hex>_<index>`) is assigned
   at that first relayed delta and repeated on every later fragment for
   the index, so id-less fragment streams assemble client-side with a
   non-null, consistent id matching the `complete()` shape (first
   relayed id wins per index).

Offline: `test_streaming_phase3.py` (15 cases: assembly ordering, truncated
arguments, index gap, missing index, name-redefinition pre-relay failure,
present-but-falsy malformed `tool_calls`, structured refusal, gated loopback
incremental arrival, buffered canary verbatim, stream-vs-complete record
equality, id-less fragments with synthesized consistent ids + record
equality, harness passthrough + buffered default) plus the phase-1/2
streaming suites — all green. (Name-redefinition, falsy-`tool_calls` and
id-less synthesis were reviewer-requested hardening on PR #394 after the
live leg; no further live calls were spent on them.)

Reproduce (bounded, gated):

```bash
ADVISORAI_RUN_LOCAL_ENDPOINT_E2E=1 python scripts/run_local_endpoint_e2e.py \
  --direct-streaming --phases hermes-only \
  --primary-model nvidia/nemotron-3.5-super-vl:free \
  --max-upstream-attempts 2 --prior-upstream-attempts 0 \
  --max-output-tokens 8192 --hermes-wall-seconds 180 \
  --hermes-venv /home/maaro/omp-campaign3-data/hermes-smoke-venv \
  --evidence-out docs/runbooks/local-endpoint-e2e-hermes-stream-phase3-2026-12-29.json
```
