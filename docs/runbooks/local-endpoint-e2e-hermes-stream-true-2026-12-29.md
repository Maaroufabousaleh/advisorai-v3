# Hermes consumer E2E over the true-streamed endpoint (post-#390) — 2026-12-29

## Verdict

**The live Hermes leg PASSED as a consumer of the endpoint's `stream=true`
path, but it did NOT receive true incremental chunks.** Both Hermes turns
were served by the endpoint's buffered SSE rendering (all events after
`complete()` returns). This is an exact, recorded non-incremental cause —
not a Hermes rejection: Hermes consumed the buffered SSE cleanly, the
2-turn `write_file` → stop pairing is intact, and the artifact validator
passed. True incremental relay is unreachable for Hermes today because
the endpoint only relays incrementally for TEXT requests with no tools,
and Hermes sends tool definitions on every turn. The endpoint must keep
the buffered (or `stream=false`) fallback for tool-bearing turns until a
tool-streaming slice lands. No code was changed (per assignment: diagnose
first, report); the two blockers that are harness-trivial vs design-level
are separated below.

Live calls spent: **2 / 2** (one leg, two turns counted at dispatch),
$0 billed / estimated on both. Cost: **$0**.

## Live leg (evidence JSON: `local-endpoint-e2e-hermes-stream-true-2026-12-29.json`)

Same harness/task shape as the #347 r4 leg 2 and the #370 paper-to-code
leg: `--direct-streaming --phases hermes-only`, pinned primary
`nvidia/nemotron-3.5-super-vl:free`, `--max-output-tokens 8192`,
180 s Hermes wall, retries 0, ≥20 s dispatch spacing enforced in the
harness pacing delegate, CPU-only serial
(`CUDA_VISIBLE_DEVICES=""`, thread caps 1, `nice -n 15`). Endpoint on
`127.0.0.1:4000` (verified free before and after; started/stopped by the
runner). No relay shim (`shim_used=false`, relay target = endpoint port;
the in-sandbox loopback relay/UDS machinery is the runner's unchanged
isolation path).

| Item | Result |
|---|---|
| Runner status | `completed`, `failure=null`; Hermes `completed=true`, exit 0, 51.058 s |
| Turn 1 | `invocation_mode=tool_optional`, tools `[patch, read_file, search_files, write_file]`, `finish_reason=tool_calls`, first-try `write_file`; Nvidia / `nvidia/nemotron-3.5-super-vl-20261015:free`; delegate elapsed 25.534 s; billed/estimated 0.0 |
| Turn 2 | Same tools/mode; `finish_reason=stop`, plain text accepted; tool-result message `tool_call_id=call-fc1f2785-0c43-424b-897e-292377af86f1` == turn-1 assistant tool-call id (pairing intact); billed/estimated 0.0 |
| Spacing | Turn-1 dispatch 11:47:55Z; turn-2 dispatch 11:48:41Z (≥20 s enforced) |
| Artifact | `/sandbox/hypothesis.json` SHA-256 `7b534f8e9fd369ee07819f1b57868b29a341cdcffcf93581e5ecf037141cb7e6`; validator **passed** |
| Usage (Hermes) | `api_calls=2`, in 6181 / out 1558 / total 7739 tokens, estimated cost 0.0 |
| Auth / paid | Wrong token 401 `unauthorized`; correct 200; only `advisor-fast` visible, all `paid=false`; paid-alias probe 404 `model_not_found` (no upstream spent on probes) |
| Isolation | bwrap `--share-net` absent (`bwrap_net_unshared=true`); child env names recorded; secrets absent from evidence (`secret_values_absent_from_evidence`) |
| Streaming mode recorded by runner | `direct_endpoint_buffered_sse` — "first byte after delegate completes" |

Chunks received on the Hermes side are not tapped by the harness (no
relay tap was added, to avoid perturbing the proven leg); the observable
proxies are the delegate-log elapsed per turn and the endpoint path
taken, both of which show the buffered rendering: every SSE event is
emitted only after `complete()` returns, so TTFT ≈ total generation
time per turn (25.5 s / 1.6 s delegate elapsed). The harness does not
record `first_token_latency_ms` (buffered path records `None` by design,
#390 stage 6), so no live TTFT-vs-total split exists for this leg; the
offline probe below supplies the controlled comparison.

## Why true incremental streaming did not reach Hermes (exact cause chain)

1. **Endpoint eligibility guard** (`src/advisorai/api/local_endpoint.py`,
   `payload.stream and callable(stream_complete) and not tools and
   invocation_mode is TEXT`): incremental relay requires no tools and
   TEXT mode. Live Hermes turns both carry the four file tools with
   `tool_optional` mode → guard false → buffered `_respond` path.
2. **Harness delegate hides `stream_complete`**:
   `LoggingCacheDelegate` in `scripts/run_local_endpoint_e2e.py` exposes
   only `complete()` (probe case D: `has_stream_complete=false`), so the
   endpoint's `getattr(delegate, "stream_complete", None)` is `None`
   even for a hypothetical TEXT turn. The inner
   `FreeFirstGatewayAdapter` *does* expose `stream_complete` post-#390.
   Forwarding it in the harness wrapper (with pacing counted at first
   chunk and streamed calls bypassing the exact cache, mirroring
   PolicyGateway semantics) would be a trivial harness-only change —
   but alone it does not help Hermes, because of (1) and (3).
3. **Adapter/relay are TEXT-only by design** (phase-1 scope, #388/#390):
   `OpenAICompatibleGatewayAdapter.stream_complete` rejects tool-bearing
   requests, and `_streaming_respond` forwards only `content_delta`
   (tool-call fragments carried on `GatewayChunk` are not rendered).
   Streaming tool calls needs the deferred assembler slice (fragment
   assembly by `tool_call_index` + whole-response validation strategy
   for tool calls). This is a design slice, not a trivial fix, and was
   not forced here.

Net: until (3) lands, the endpoint must renegotiate tool-bearing
`stream=true` requests to the buffered rendering (current behavior) —
equivalently `stream=false` upstream with SSE re-rendering at the edge.
Hermes showed no buffering-assumption failure against buffered SSE
(it consumed multi-event SSE on both turns, pairing intact); whether
Hermes' streaming parser accepts *incrementally arriving* tool-call
fragments remains **unproven and currently unreachable** — no claim is
made for it. For TEXT, Hermes uses the OpenAI Python SDK streaming
parser (same parser that consumed the buffered events here), and the
probe below proves the endpoint emits incremental chunks to a streaming
client before completion; a direct Hermes-plus-incremental live
observation for TEXT was not achievable through the shipped guard
without bypassing it, which the assignment forbids.

## Offline probe (0 dispatches; `local-endpoint-e2e-hermes-stream-probe-2026-12-29.json`)

Real endpoint (uvicorn, loopback, free port) with fake delegates; raw
HTTP client records per-event arrival times. Gated case: the delegate
yields chunk 1, blocks, and is released 1 s after the client observes
chunk 1.

| Case | Setup | `stream_complete` calls | `complete()` calls | Arrival pattern |
|---|---|---|---|---|
| A | Streaming delegate, TEXT, no tools, `stream=true` | 1 | 0 | **Incremental**: first content at 33 ms, second at 1034 ms, `[DONE]` 1036 ms (TTFT ≪ total) |
| B | Same delegate, `stream=true` **with tools** (Hermes shape) | 0 | 1 | Buffered: all events at ≈404 ms, only after the 400 ms `complete()` returns (TTFT ≈ total) |
| C | Complete-only wrapper delegate (harness shape), TEXT, `stream=true` | 0 (inner) | 1 | Buffered: all events at ≈403 ms after `complete()` |
| D | Static: runner `LoggingCacheDelegate` / inner `FreeFirstGatewayAdapter` | — | — | `has_stream_complete`: harness `False`, inner `True` |

Cases B and C reproduce, with zero upstream spend, exactly the path the
live Hermes leg took (tools present **and** wrapper without
`stream_complete` — either alone forces buffered).

## Bounds and safety

- ≤2 dispatches budget, counted at dispatch: 2 spent (turn 1 + turn 2),
  retries 0, ≥20 s spacing, $0 ceilings in the harness `GenerationBudget`
  (unchanged shipped defaults), endpoint killed/stopped after the leg,
  port 4000 verified free post-run.
- CPU-only serial environment for all endpoint/Hermes-adjacent Python
  (`CUDA_VISIBLE_DEVICES=""`, `OMP/MKL/OPENBLAS_NUM_THREADS=1`,
  `nice -n 15`); sequential legs (single leg); no relay shim in the
  direct-streaming path beyond the runner's standard isolated loopback
  relay with short UDS.
- Credentials via the runner's existing resolver path (source name
  recorded in evidence; secret values absent from evidence, scanned).
  The surviving Hermes venv used was
  `/home/maaro/omp-campaign3-data/hermes-smoke-venv` (the runner's
  `/tmp/hermes-smoke-venv` default no longer exists), passed explicitly
  via `--hermes-venv`; no code change.
- One pre-dispatch local failure occurred before the live leg (env
  assignment placed after `nice`); it launched nothing and spent no
  dispatch. The corrected leg above is the only live leg.

## Recommendation (for owner/main decision; nothing implemented here)

1. Keep buffered fallback for tool-bearing `stream=true` (current
   behavior) — Hermes works today over it, $0, pairing intact.
2. Optional trivial harness fix: forward `stream_complete` through
   `LoggingCacheDelegate` with pacing-at-first-chunk + cache-bypass, so
   future TEXT-mode Hermes legs (if any) can exercise the incremental
   path through the canonical harness.
3. Real fix is the deferred tool-streaming slice: adapter fragment
   assembly by index, endpoint rendering of `tool_call` deltas,
   terminal validation identical to `complete()`. Only then can the
   Hermes `write_file` turn itself stream incrementally, and only then
   is the "Hermes accepts incremental tool-call chunks" question
   testable live within a ≤2-dispatch budget.

Reproduce (bounded, gated):

```bash
ADVISORAI_RUN_LOCAL_ENDPOINT_E2E=1 python scripts/run_local_endpoint_e2e.py \
  --direct-streaming --phases hermes-only \
  --primary-model nvidia/nemotron-3.5-super-vl:free \
  --max-upstream-attempts 2 --prior-upstream-attempts 0 \
  --max-output-tokens 8192 --hermes-wall-seconds 180 \
  --hermes-venv /home/maaro/omp-campaign3-data/hermes-smoke-venv \
  --evidence-out docs/runbooks/local-endpoint-e2e-hermes-stream-true-2026-12-29.json
```
