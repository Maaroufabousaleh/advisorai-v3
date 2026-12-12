# Local endpoint (loopback gateway facade)

`POST /v1/chat/completions` on the canonical local endpoint
(`src/advisorai/api/local_endpoint.py`, entry point
`src/advisorai/api/local_endpoint_server.py`) is an authenticated loopback
OpenAI-compatible facade: scoped Bearer agent tokens (hashed at rest, see
`scripts/make_local_token.py` and `configs/local-endpoint.example.json`),
server-side logical aliases only, and every call recorded through the
`GatewayRecorder` ledger. Callers never select a provider, tier, or privacy
class; attempts to elevate are typed `403`s.

## Streaming: buffered SSE

Clients that default to streaming (for example Hermes) send
`stream=true`. That is now served instead of rejected, with an honest
latency profile:

- **Buffered, not token-streamed.** Delegates on `ModelGatewayPort` expose
  `complete()` only — `PolicyGateway`, `TierRouter`, and the free-first
  chain have no streaming surface to pass through — so the request first
  runs the ordinary non-streaming dispatch and the finished completion is
  then rendered as SSE chunks. **Time-to-first-token equals full generation
  time.** True upstream streaming requires a delegate streaming API first.
- **Chunk shape** (OpenAI-compatible): a role chunk
  (`delta: {"role": "assistant", "content": ""}`), one content chunk per
  word/line piece (concatenating `delta.content` reproduces the final
  message exactly), a single `tool_calls` chunk when the completion carries
  tool calls, a finish chunk with `finish_reason`, an optional usage chunk
  when the request sends `stream_options: {"include_usage": true}`, and a
  terminating `data: [DONE]`.
- **Gates are identical.** Auth, alias/tier/privacy elevation checks, the
  per-profile tool gate, the embeddings-alias rejection, daily-budget
  spend, delegate-side policy/cache behavior, and recording all run exactly
  as for `stream=false` — one dispatch, budget spent once. Streaming adds
  no second call and no cache bypass.
- **Errors stay JSON before the first chunk.** Because the body is
  pre-rendered from a finished completion, no error can occur mid-stream.
  Any failure during dispatch (401/403/404/400/429/502/503) is returned as
  the usual typed OpenAI error envelope with `application/json`, never as
  SSE and never followed by `[DONE]`.
- **Per-alias opt-out.** An alias profile with `allows_streaming=False`
  keeps the typed `400 stream_not_supported` rejection and is never
  dispatched. The default alias profiles admit buffered streaming.

## Verify (offline, no live calls)

```sh
python -m pytest tests/api/test_local_endpoint.py -q
```

The suite uses fake delegates and asserts SSE shape, content reassembly,
tool-call chunks, budget-spent-once, and typed-JSON errors before the first
chunk. A live Hermes retest through this endpoint is a separate follow-up
with its own small budget; it is not claimed by the offline tests.
