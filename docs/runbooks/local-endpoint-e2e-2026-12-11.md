# Local endpoint E2E proof — Hermes through the canonical endpoint (#312)

Date: 2026-12-11 · Script: `scripts/run_local_endpoint_e2e.py` ·
Evidence: `local-endpoint-e2e-2026-12-11.json` (run 1, all phases) and
`local-endpoint-e2e-hermes-2026-12-11.json` (final Hermes-leg attempt).

## Verdict

The shipped endpoint facade is **proven live** against real free upstreams:
scoped auth, exact cache, daily quota, primary-kill fallback, paid
fail-closed, prompt passthrough (hash-equal), and sandbox isolation all
pass with recorded evidence below. The **Hermes task through the endpoint
did not complete**: every attempt failed at the delegate/tool layer
(root causes below), so the A/B task-success comparison is a
**FAIL for the endpoint leg vs the #303 baseline pass**. No further
attempts were made once the ≤8 budget was nearly exhausted (7 counted).

## Composition (as run)

- Tokens minted locally by `scripts/make_local_token.py` into
  `.advisorai-coord/local-endpoint-e2e.tokens.json` (gitignored, hashes
  only): `e2e-hermes` (advisor-fast, daily 10), `e2e-curl` (advisor-fast),
  `e2e-quota` (advisor-fast, daily 3). Plaintext stayed in the harness
  process; Hermes received it only as the dummy `OPENAI_API_KEY`.
  Evidence records token scopes only — no token values or hashes
  (`secret_values_absent_from_evidence: true`, includes the resolved
  OpenRouter key, name-only source `OPENROUTER_API_KEY`).
- Endpoint on `127.0.0.1:4000`, `budget_approved=False`, generation
  budget 1024 tok / 120 s / 1 attempt. Delegate (server-side, owner
  composition): `FreeFirstGatewayAdapter` over
  `OpenAICompatibleGatewayAdapter` → `https://openrouter.ai/api/v1`,
  catalogue-verified free chain only.
- Hermes in bubblewrap `--unshare-all`: host relay publishes one unix
  socket bound into the sandbox; inner shim republishes it on TCP
  loopback. Sandbox config pins model `advisor-fast` for the session.

### Recorded deviations

1. **Stream shim (harness-only).** Endpoint v1 rejects `stream=true`
   (typed 400). Hermes' designed stream-unsupported fallback did not
   engage within `api_max_retries: 0` (run 1: HTTP 400, zero upstream).
   A loopback shim between relay and endpoint rewrites `stream=true` →
   `stream=false`, forwards Authorization unchanged, and synthesizes SSE
   chunks from the completed JSON. Endpoint/delegate untouched.
2. **Exact cache around FreeFirst, not PolicyGateway.** PolicyGateway
   contributor/public routes reject tools by design
   (`gateway/policy.py`: "contributor routes cannot receive tools"), so
   the Hermes tool leg cannot front through it. The cache proof uses the
   shipped `ExactResponseCache`/`exact_cache_key` wrapped on the
   FreeFirst delegate; tool responses are never cached
   (`response_is_valid_for_cache` rejects `tool_calls`).
3. **Super-vl pinned for final attempts.** Muse (primary) returned
   invalid tool arguments twice (below); final attempts pinned
   `nvidia/nemotron-3.5-super-vl:free` first, recorded as such.

## Checklist

| Item | Result | Evidence |
|---|---|---|
| Scoped auth (wrong token 401) | **PASS** | run1 `auth.wrong_token_status=401`, `wrong_token_code=unauthorized`; correct token 200 |
| Session-pinned alias | **PASS (attempts)** | Hermes config + `-m advisor-fast` for every call; all curl calls `advisor-fast`; delegate log shows one alias throughout (`hermes_config_model`) |
| Fallback (kill primary → super-vl) | **PASS** | run1 `fallback`: primary `e2e-disabled/dead-primary:free`, chain `[super-vl]`, HTTP 200, actual `nvidia/nemotron-3.5-super-vl-20261015:free` (Nvidia via openrouter). Curl primary also rotated muse→super-vl (2 attempts) |
| Quota counters (daily=3 → 429) | **PASS** | run1 `quota.statuses=[200,200,200,429]`, `exhausted_429=true` (3 spends are cache hits; facade spends before dispatch) |
| Exact cache (repeat → hit, 0 upstream) | **PASS** | run1 `exact_cache`: identical content, `upstream_attempts_on_repeat=0`, cache `hits=1 misses=1 entries=1` |
| Prompt P0 passthrough (hash) | **PASS** | Curl: client messages SHA == delegate-received SHA (`f5cd5d4b…`). Hermes: delegate user-message SHA `354a9cc4…` == SHA-256 of the `-z` prompt stripped (870→869 chars; Hermes strips the trailing newline pre-send) |
| Isolation (netns no external route) | **PASS** | run1/final `isolation_probe`: DNS `gaierror`, external TCP `OSError`, HTTPS `URLError`, inner-relay TCP `connected`; bwrap `--share-net` absent; child env names exactly the 9 expected (probe leg) |
| Actual provider per call | **PASS** | Delegate log per call: e.g. `actual_provider=Nvidia`, `actual_model=nvidia/nemotron-3.5-super-vl-20261015:free`, `actual_gateway=openrouter`, costs 0 |
| Paid fail-closed | **PASS** | `/v1/models` shows only `advisor-fast`, `all_paid_false=true`, `budget_approved=false`; `advisor-paid` probe → 404 `model_not_found`. No paid alias exists in the shipped table to resolve |
| Hermes task success (endpoint leg) | **FAIL** | See root causes; artifact never written on endpoint attempts |
| ≤8 calls, ≥20 s spacing, $0 | **PASS** | 7 counted dispatches (below); wrapper paces ≥20 s before every miss dispatch (from previous completion; FreeFirst rotation backoff ≥60 s); billed/estimated sums 0.0 in every run |
| Endpoint stopped after | **PASS** | `endpoint_stopped=true`; port 4000 verified free after runs |

## A/B vs #303 baseline (direct LiteLLM proxy, recorded — not re-run)

| | #303 baseline (LiteLLM → muse) | Endpoint leg (this proof) |
|---|---|---|
| Task (same packet/prompt/validator) | completed, artifact valid | **failed** (all attempts) |
| Model calls | 2 | muse: 1/attempt ×2 (invalid tool args); super-vl: 1 dispatched ×2 (hang, below) |
| Hermes elapsed | 10.671 s | 12.0 s (muse, fail), 73.3 s / 71.5 s (super-vl, abort) |
| Tool-call validity | valid `write_file` | muse: `invalid_tool_arguments` (adapter schema validation); super-vl: no completed response |
| Cost | $0 (`estimated_cost_usd=0.0`) | $0 |

### Hermes-leg root causes (in order found)

1. **Run 1 — stream rejection.** Hermes' first request carried
   `stream=true`; endpoint v1 answered the typed 400 and Hermes surfaced
   it as terminal within `api_max_retries: 0` (stdout:
   `HTTP 400: stream=true is not supported…`). Zero upstream spent.
   Mitigated by the recorded SSE shim deviation for later runs.
2. **Runs 2–3 — muse invalid tool arguments.** With the shim, Hermes
   reached the delegate (tools `patch/read_file/search_files/write_file`).
   Muse's tool call failed the adapter's schema validation:
   `error_type=invalid_tool_arguments`, `failure_reason=transport_error`,
   terminal in FreeFirst (no rotation to super-vl on this class).
   [INFERENCE] The direct adapter forces `temperature: 0` in its payload,
   whereas the #303 LiteLLM path forwarded Hermes' own sampling — the
   same model/prompt produced valid arguments there.
3. **Runs 4–5 — super-vl hang.** Pinned super-vl dispatched (delegate
   entry logged at dispatch in run 5) but produced no response within
   Hermes' client patience (~71 s → `Connection error`), despite raised
   `HERMES_*_TIMEOUT=900` env. Because the shim (and endpoint v1) is
   non-streaming, Hermes sees no first byte until the delegate completes;
   the delegate entries for runs 4–5 have no outcome (still in flight
   when evidence was written). Each counted as 1 dispatched attempt.

## Upstream attempt accounting (≤8)

| Run | Attempts | What |
|---|---|---|
| 1 (all phases) | 3 | curl muse-fail + super-vl (2), fallback super-vl (1); Hermes 0 (stream 400) |
| 2 (hermes-only, muse+shim) | 1 | invalid tool arguments |
| 3 (hermes-only, muse, diagnostics) | 1 | `invalid_tool_arguments` confirmed |
| 4 (hermes-only, super-vl) | 1 (counted) | dispatched, hung; no delegate outcome logged |
| 5 (hermes-only, super-vl + timeouts) | 1 (counted) | dispatched, hung; entry at dispatch, no outcome |
| **Total** | **7** | all $0; spacing ≥20 s enforced in-wrapper |

Note: run 1's JSON top-level `status: completed` predates a script fix
(status now requires the Hermes validator to pass); its
`hermes.validator` field records the leg failure faithfully.
Intermediate run 2–4 JSONs were overwritten by run 5's file; their
summaries above are from the run outputs of this session.

## Reproduce (bounded, gated)

```bash
ADVISORAI_RUN_LOCAL_ENDPOINT_E2E=1 uv run --extra dashboard \
  python scripts/run_local_endpoint_e2e.py            # all phases, ≤8 attempts hard-capped
# Hermes leg only, counting prior spend:
ADVISORAI_RUN_LOCAL_ENDPOINT_E2E=1 uv run --extra dashboard \
  python scripts/run_local_endpoint_e2e.py --phases hermes-only \
  --prior-upstream-attempts 3 \
  --evidence-out docs/runbooks/local-endpoint-e2e-hermes-2026-12-11.json
```

## Follow-ups implied (not done here)

- Hermes streaming vs endpoint v1: either endpoint SSE support or a
  shipped stream-negotiation shim; Hermes' fallback does not engage at
  `api_max_retries: 0`.
- FreeFirst rotation on `invalid_tool_arguments` (different model may
  format valid arguments) is a product decision in the gateway layer.
- Adapter-forced `temperature: 0` vs caller sampling for tool legs.

## Addendum — streaming retest after #326 (2026-12-11)

Base: `origin/main` at `ce38732` (includes #326 buffered-SSE endpoint
streaming and #323), branch `omp/hermes-retest`. Evidence:
`local-endpoint-e2e-hermes-streaming-retest-2026-12-11.json` (one Hermes
invocation, hermes-only phase). The historical verdict above stands for
the #322 run; this addendum records the bounded retest only.

### Harness change for the retest

`scripts/run_local_endpoint_e2e.py` gained `--direct-streaming` (sandbox
relay publishes the real endpoint `127.0.0.1:4000`; no SSE shim — the
shipped #326 facade serves `stream=true` itself as buffered SSE),
`--max-upstream-attempts` (hard cap), and `--hermes-wall-seconds`.
Default behaviour is unchanged. No endpoint/delegate code changed.

### Result: **PASS** (validator) — 2 of 4 budgeted dispatches, $0

| Item | Result | Evidence |
|---|---|---|
| stream=true accepted, SSE consumed | **PASS** | Same Hermes config as #322 run 1, where `stream=true` drew a typed 400 with zero delegate dispatches. Now: `streaming.shim_used=false`, `relay_target=127.0.0.1:4000`, `delegate_calls=2` — requests reached the delegate and Hermes executed the returned tool call. Buffered semantics (#326): first byte arrives only after the delegate completes, so no TTFT claim is made |
| Task + validator | **PASS** | `hermes.validator=passed`, artifact SHA-256 `6c8f1543…`, `prompt_verbatim_in_user_message=true`, Hermes exit 0, elapsed 27.604 s |
| Actual provider/model per call | Call 1: `actual_provider=Google`, `actual_model=meta/muse-ember-1.1-20261208:free`, `actual_gateway=openrouter`, `finish_reason=tool_calls`, `tool_calls=[write_file]`, 4.283 s, costs 0.0. Call 2: no actual model (provider error, below) | Delegate log in evidence JSON |
| Tool-argument validity (vs #322) | **PASS on call 1** | Muse emitted a schema-valid `write_file` call this time; the #322 `invalid_tool_arguments` failure did not recur |
| Budget gate | **PASS** | Gate refusal verified pre-run (exit 2 without `ADVISORAI_RUN_LOCAL_ENDPOINT_E2E=1`, no evidence file written). Cap 4, dispatch-counted 2 (`dispatch_counted_delegate_calls=2`, `upstream_attempts_total=2`), dispatch spacing 24.3 s (≥20 s enforced in-wrapper from prior completion), billed/estimated sums 0.0. No re-runs; remaining budget deliberately unspent |
| Auth / paid fail-closed | **PASS** (reproduced same run) | Wrong token 401 `unauthorized`, correct 200, `all_paid_false=true`, `budget_approved=false`, `advisor-paid` probe 404 `model_not_found` |
| Isolation | **PASS** (reproduced same run) | DNS `gaierror`, external TCP `OSError`, HTTPS `URLError`, inner-relay TCP `connected`, `--share-net` absent |
| Endpoint stopped | **PASS** | `endpoint_stopped=true`; port 4000 verified free after the run |
| Secrets in evidence | **PASS** | `secret_values_absent_from_evidence=true` (check covers minted tokens and the resolved OpenRouter key, name-only source `OPENROUTER_API_KEY`) |

### Honest caveat: second-turn provider failure

Call 2 (Hermes' confirmation turn after the tool result) failed
provider-side: delegate log `error_type=http_400`, `provider_name=Meta`,
`gateway=openrouter`, attempt `GatewayTransportError` at 204 ms, surfaced
by Hermes as `API call failed … HTTP 502: configured gateway delegate
failed to complete the request` (usage: `api_calls=2, failed=true`).
The artifact from call 1 was already written and validates, so the task
verdict is PASS, but the clean two-call completion of the #303 baseline
did not reproduce. Attribution: **provider/model-side** (upstream HTTP
400 on the follow-up payload), not endpoint streaming — call 1 traversed
the full `stream=true` → buffered-SSE → tool-execution path, and per
#326 any pre-first-chunk failure is returned as typed JSON (here the
502), never as SSE. [INFERENCE] The upstream rejected the second-turn
request shape; evidence records only sanitized status/provider fields,
no raw payload, so the exact rejection reason is not observable here.
No further attempts were made to chase this within the retest budget.

### Reproduce (bounded, gated)

```bash
ADVISORAI_RUN_LOCAL_ENDPOINT_E2E=1 uv run --extra dashboard \
  python scripts/run_local_endpoint_e2e.py --phases hermes-only \
  --direct-streaming --max-upstream-attempts 4 --hermes-wall-seconds 240 \
  --primary-model meta/muse-ember-1.1:free \
  --evidence-out docs/runbooks/local-endpoint-e2e-hermes-streaming-retest-2026-12-11.json
```

Note: the offline streaming suite (`tests/api/test_local_endpoint.py`)
could not be collected in this worktree's venv pre-run (missing `httpx2`
package for starlette's TestClient); the live run above used the real
uvicorn server. That is an environment gap, not an endpoint result.

## Addendum — multi-turn root cause (#327 call 2) and fix (2026-12-11)

The #327 retest attributed call 2's `http_400` (Meta via openrouter) to
the provider. Offline replay of the delegate request builder shows the
rejection was **our translation defect**, not provider-side:
Hermes' turn-2 history (`system, user, assistant(tool_calls), tool`)
reached the upstream with both pairing fields stripped — the assistant
message had no `tool_calls` and the tool message had no `tool_call_id`
(evidence JSON records the delegate-side roles/chars: assistant 78 ch,
tool 196 ch). An orphan tool result is exactly the shape strict
providers reject with HTTP 400, which surfaced here as the typed 502.

Loss points, in order:

1. `GatewayMessage` (`ports.py`) carried only `role`+`content`
   (`extra="forbid"`, `content` min-length 1): `tool_calls` /
   `tool_call_id` / `name` had nowhere to live, and a canonical
   assistant tool-call message (`content` null/absent/"") was rejected
   or forced through as bare text.
2. The local endpoint converted each inbound message with
   `_message_text()` only, discarding `model_extra` (`tool_calls`,
   `tool_call_id`, `name`, reasoning fields) silently.
3. `OpenAICompatibleGatewayAdapter._build_payload` dispatched
   `model_dump()` messages verbatim, so the stripped shape went
   upstream; `_parse_success` also dropped the provider-issued tool
   call `id`, and `_chat_response` synthesized ids from the request
   id alone (identical for parallel calls).

Not causal: `FreeFirstGatewayAdapter`/`TierRouter`/`PolicyGateway`
pass message objects through unchanged; the Gemini adapter rejects
tool modes outright (now also tool history, fail-closed, instead of
flattening roles). The #322 contributor-route tool rejection is
intentional policy on a different path — #327 dispatched upstream,
so policy never saw it. Reasoning fields are unsupported on this
surface: the endpoint now drops them explicitly with a warning log
and never forwards or fabricates them.

Fix: `GatewayToolCall` + `tool_calls`/`tool_call_id`/`name` on
`GatewayMessage` with shape validation (tool_calls assistant-only,
unique ids, blank content only with tool_calls or tool role);
`GatewayRequest` pairing validation whenever tool history is present
(every tool result answers the preceding assistant block, fully
answered before continuing; trailing prefill allowed; legacy bare
tool-label text without tool fields is unaffected); endpoint
converter preserving ids/order, requiring `tool_call_id` on tool
messages, and returning typed 400s (`orphan_tool_result` /
`unanswered_tool_call` / `invalid_message` / `invalid_tool_call`)
before dispatch; `to_provider_dict()` wire shaping shared by the
OpenAI adapter and prompt-cache hashing (plain messages unchanged);
provider call `id` preserved in response parsing
and synthesized-uniquely-per-call only when absent.

Offline proof: endpoint 2-turn test (turn-1 id echoed into turn 2 with
empty assistant content, reasoning dropped+logged, pairing asserted
at delegate and provider-dict level), malformed-history typed-400
tests with zero dispatches, adapter round-trip test (response `id`
preserved; turn-2 payload asserted byte-shape), and ports
shape/pairing tests. Sanitized failing/passing payload shapes are in
the test fixtures (`call_provider_9`, `call_abc123` shapes).

Live proof (bounded: 3 upstream calls total, all $0, ≥20 s spacing via
the harness pacing): two Hermes attempts through the fixed endpoint
both died on call 1 with the known muse `invalid_tool_arguments`
flake (#322 runs 2–3; artifact missing, 1 dispatch each, endpoint
stopped cleanly) — turn 2 was never reached via Hermes. The remaining
budget was spent on one direct-provider replay of the exact fixed
turn-2 wire shape (`assistant.content=""` + `tool_calls[{id}]`, then
`tool{tool_call_id, name, content}`, `write_file` tool definition,
`meta/muse-ember-1.1:free`): **HTTP 200 from Meta via OpenRouter**,
`finish_reason=stop`, cost `0`. The pre-fix shape (assistant without
`tool_calls`, tool without `tool_call_id`) is the orphan-result shape
reproduced offline above; Meta's 400 on that shape in #327 is thereby
explained without further spend. Clean Hermes 2-turn completion
remains gated on muse call-1 tool-argument validity, a separate
known flake, not on message translation.

## Addendum — clean 2-turn follow-up after #333/#342 (2026-12-28)

Base: `origin/main` at `7f178ef` (includes #333 tool-pairing fix and
#342 super-vl re-pin after muse retirement), branch `omp/hermes-2turn`.
Evidence: `local-endpoint-e2e-hermes-2turn-2026-12-28.json` (run 1) and
`local-endpoint-e2e-hermes-2turn-run2-2026-12-28.json` (run 2, after the
relay fix below). Both runs: `--direct-streaming`, hermes-only,
primary `nvidia/nemotron-3.5-super-vl:free`, 120 s Hermes wall cap,
same #327/#322 task + validator. **Verdict: clean 2-turn completion
NOT achieved** — turn 1 never produced a tool call in either run, so
turn 2 (and live wire pairing) was never reached. Per-leg attribution
below; one shipped defect found and fixed in this change.

### Harness changes (this branch)

- Delegate log now records sanitized per-message tool-pairing shape
  (`tool_calls[{id,name}]`, `tool_call_id`, `name`; no content beyond
  the existing sha/chars) so a reached turn 2 would prove pairing on
  the wire from evidence alone.
- Fallback chain excludes the retired muse slug unless explicitly
  pinned (super-vl primary → `[super-vl, lfm]`).

### Run 1 — relay socket-timeout defect (fixed in this change)

1 dispatch counted at delegate entry, no outcome recorded (delegate
still in flight when evidence was written; counted as 1 dispatched,
$0). Hermes: `API call failed after 1 retries: Connection error.`
after 68.7 s; artifact missing; prompt verbatim
(`prompt_verbatim_in_user_message=true`, system 5165 ch + user 869 ch,
tools `[patch, read_file, search_files, write_file]` reached the
delegate intact). This reproduces the #322 runs 4–5 "~70 s super-vl
hang" — now root-caused offline: both relay connect paths left a 30 s
socket timeout on the pump socket (`socket.create_connection(timeout=30)`
leaves it set; the sandbox UDS side set it explicitly), so any
response idle >30 s was severed mid-pump by the relay itself,
regardless of the Hermes-side `HERMES_*_TIMEOUT=900` envs (verified
present in the child env). Fast models (muse ~4 s in #327) never
tripped it; slow buffered-SSE generations always did.

Fix: `_connect_tcp_blocking` / `_connect_uds_blocking` in
`src/advisorai/capabilities/loopback_relay.py` clear the timeout
after connect (30 s bounds connect only; pumps block indefinitely),
with regression test `test_relay_connect_helpers_clear_connect_timeout`.
Full relay suite: 11 passed.

### Run 2 — provider/model blank-content (turn 1), turn 2 not reached

With the relay fix, Hermes ran 99.3 s and received the typed endpoint
502 (`configured gateway delegate failed`) instead of a severed
connection — the relay defect no longer fires. Delegate outcome:
`FreeRouteError`, `failure_reason=blank_content_length`, rotated
super-vl → LFM (2 upstream attempts, both $0):

| Attempt | Model | Latency | error_type | finish | reasoning_tokens |
|---|---|---|---|---|---|
| 1 | `nvidia/nemotron-3.5-super-vl:free` | 17 187 ms | `blank_content` / `blank_content_length` | `length` | 1024 |
| 2 | `liquid/lfm-3-1.7b:free` | 6 878 ms | `blank_content` / `blank_content_length` | `length` | 1024 |

Both reasoning models exhausted the endpoint generation budget
(1024 output tokens) on reasoning tokens and returned empty content
— no tool call was ever issued, so Hermes wrote no artifact
(`validator=failed:hermes_artifact_missing`, `api_calls=1,
failed=true`). Attribution: **provider/model-side** (reasoning-budget
exhaustion at the harness's 1024-token generation cap), not endpoint
translation (prompt/tools reached the delegate verbatim; typed 502
surfaced correctly) and not Hermes (surfaced the 502 terminally,
`api_max_retries: 0`).

### Budget accounting (≤4 counted at dispatch, ≥20 s spacing, $0)

| Run | Dispatches | What |
|---|---|---|
| 1 | 1 | super-vl dispatched, relay-severed at 30 s idle; outcome unobservable (worst case the orphaned delegate completed rotation attempts after evidence snapshot — counted as 1, the dispatch-counted convention; even worst-case total stays ≤4) |
| 2 | 2 | super-vl blank/length (17.2 s) → LFM blank/length (6.9 s) |
| **Total** | **3 / 4** | billed/estimated sums 0.0 both runs; `secret_values_absent_from_evidence=true`; endpoint stopped, port 4000 verified free after each run |

Remaining budget (1) deliberately unspent: a clean 2-turn needs ≥2
further dispatches, and re-running unchanged would repeat the
1024-token reasoning exhaustion deterministically.

### What stands between here and a clean 2-turn (not done here)

- Generation budget for the Hermes leg: 1024 output tokens is below
  these reasoning models' spend before first content token. Raising
  the harness endpoint budget (and/or a non-reasoning primary) is the
  next bounded attempt; needs a fresh ≤4 budget.
- Live wire pairing (turn-2 `tool_calls` + `tool_call_id`) remains
  proven offline by the #333 tests and the #327 direct-provider
  replay (HTTP 200 on the fixed shape); this session's added shape
  capture will evidence it live once a turn 1 tool call succeeds.

### Reproduce (bounded, gated)

```bash
ADVISORAI_RUN_LOCAL_ENDPOINT_E2E=1 python scripts/run_local_endpoint_e2e.py \
  --phases hermes-only --direct-streaming --max-upstream-attempts 4 \
  --hermes-wall-seconds 120 \
  --primary-model nvidia/nemotron-3.5-super-vl:free \
  --evidence-out docs/runbooks/local-endpoint-e2e-hermes-2turn-2026-12-28.json
```

## Addendum — raised-budget retry after #343 (2026-12-28)

Base: `origin/main` at `32bc524` (includes #343 relay fix and #342
super-vl primary), branch `omp/hermes-2turn-r2`. Evidence:
`local-endpoint-e2e-hermes-2turn-r2-2026-12-28.json` (leg 1) and
`local-endpoint-e2e-hermes-2turn-r2-run2-2026-12-28.json` (leg 2).
Fresh budget: ≤4 dispatches counted at dispatch, ≥20 s spacing,
retries 0 (`api_max_retries: 0`), $0-verified after each leg,
180 s Hermes wall cap per leg, sequential legs with the endpoint
stopped and port 4000 verified free between and after runs.
**Verdict: budget fix proven for turn 1; clean 2-turn completion
still NOT achieved** — turn 2 now fails deterministically for a
newly isolated reason (below). Validator PASS both legs.

### Budget knob (exact)

The 1024 cap was harness-level, not shipped:
`scripts/run_local_endpoint_e2e.py` constructed
`GenerationBudget(max_output_tokens=1024, ...)` and passed it to
`create_local_endpoint_app(generation_budget=...)`. The shipped
default is 2048 (`src/advisorai/ports.py` `GenerationBudget`,
used by `local_endpoint.py` when no budget is passed) and was not
changed. This branch adds a harness-only CLI flag
`--max-output-tokens` (default still 1024) feeding that same
`GenerationBudget(max_output_tokens=args.max_output_tokens, ...)`
construction (`timeout_seconds=120` unchanged — it is already at
the `GenerationBudget` ceiling of 120). Both legs ran with
`--max-output-tokens 8192`; the value and knob are recorded in
each evidence file under `bounds.max_output_tokens` /
`bounds.generation_budget_knob`. The endpoint clamps a caller's
own `max_tokens` to this ceiling (`min(...)` in
`local_endpoint.py`), so 8192 is the effective per-generation cap
when Hermes asks for more.

### Leg 1 and leg 2 — turn 1 now passes at 8192

Both legs (primary `nvidia/nemotron-3.5-super-vl:free`,
`--direct-streaming`, hermes-only, same #327/#322 task):

| Leg | Turn 1 (dispatch 1) | Turn 2 (dispatch 2) |
|---|---|---|
| 1 | `finish_reason=tool_calls`, `write_file` issued; actual `Nvidia` / `nvidia/nemotron-3.5-super-vl-20261015:free`; 27.4 s, first attempt | pairing intact at delegate (below); provider reply rejected by adapter; typed 502 to Hermes |
| 2 | `finish_reason=tool_calls`, `write_file` issued; same actual provider/model; 15.0 s, first attempt | identical turn-2 failure |

Versus #343 run 2 (both super-vl and LFM `blank_content`/`length`
at `reasoning_tokens=1024`, no tool call ever issued): the raised
ceiling removes the turn-1 exhaustion — 2/2 first-attempt tool
calls. (Success-path delegate entries do not record
`reasoning_tokens`, so exact reasoning spend above 1024 is not
observable in evidence; the outcome contrast is.)

### Wire pairing at turn 2 — live evidence (passes)

Both leg turn-2 delegate entries record the full sanitized
pairing shape: assistant message with
`tool_calls=[{id: call-…, name: write_file}]` followed by tool
message with the same `tool_call_id`. The #333 translation fix
therefore holds live end-to-end through relay + endpoint +
delegate. Hermes executed the turn-1 `write_file` tool in the
sandbox; the artifact validates (`hermes.validator=passed`,
prompt verbatim, exit 0, `api_calls=2`).

### Turn-2 failure attribution (deterministic, both legs)

Turn 2 did not complete: Hermes surfaced
`HTTP 502: configured gateway delegate failed to complete the
request` (`failed=true, completed=false`), so the model never
returned a consumable final answer and the clean-two-call #303
shape still has not reproduced through this endpoint composition.
Per-leg attribution is identical in both legs:

- Provider (super-vl via OpenRouter) answered in ~0.9–1.1 s with
  `finish_reason=stop`, `reasoning_tokens=18`, non-blank plain
  content and no tool call (raw content is not in evidence by
  design). [INFERENCE] It was an ordinary chat confirmation of
  the completed tool result.
- The shipped `OpenAICompatibleGatewayAdapter`
  (`src/advisorai/integrations/llm.py`) in `TOOL_OPTIONAL` mode
  requires typed JSON when a response carries no tool call
  (valid tool calls bypass the typed parse — which is why turn 1
  passes). Plain chat text fails `json.loads` →
  `malformed_typed_json` → `GatewayTransportError`.
- `FreeFirstGatewayAdapter` did not rotate on this
  `transport_error` (single attempt record per turn 2), the
  endpoint returned the typed 502, and Hermes (retries 0)
  terminated. Attribution: **adapter contract / composition** —
  the tool-optional typed-output requirement mismatches a Hermes
  chat turn whose correct reply is plain text. Not the
  generation budget (reasoning 18 ≪ 8192), not pairing stripping
  (#333 shape present above), not the relay (#343 fix held;
  turn 1 traversed it), and not Hermes.

This was not fixed here: the assignment scope was the
harness-level budget raise only (no shipped gateway changes),
and the fresh ≤4 dispatch budget is exhausted (below). The
adapter's turn-2 typed-JSON requirement for no-tool-call
`TOOL_OPTIONAL` responses is the next bounded fix candidate,
after which a fresh clean-2-turn attempt is needed.

### Budget accounting (fresh ≤4, ≥20 s spacing, $0)

| Leg | Dispatches (counted at dispatch) | Spacing | Cost |
|---|---|---|---|
| 1 | 2 (turn 1 tool call + turn 2 attempt, both super-vl first-try) | turn gap 47 s (in-harness pacing) | billed/estimated sums 0.0 |
| 2 | 2 (same shape; `--prior-upstream-attempts 2`) | ≥20 s after leg 1 (sleep + startup; in-harness turn gap 35 s) | billed/estimated sums 0.0 |
| **Total** | **4 / 4** | | `secret_values_absent_from_evidence=true` both legs; auth `all_paid_false=true`, paid probe 404; endpoint stopped, port 4000 free after each leg |

Remaining budget: 0. No further dispatches were made; re-running
unchanged would repeat the deterministic turn-2
`malformed_typed_json` rejection.

### Reproduce (bounded, gated)

```bash
ADVISORAI_RUN_LOCAL_ENDPOINT_E2E=1 uv run --extra dashboard \
  python scripts/run_local_endpoint_e2e.py --phases hermes-only \
  --direct-streaming --max-upstream-attempts 4 \
  --hermes-wall-seconds 180 --max-output-tokens 8192 \
  --primary-model nvidia/nemotron-3.5-super-vl:free \
  --hermes-venv /home/maaro/omp-campaign3-data/hermes-smoke-venv \
  --evidence-out docs/runbooks/local-endpoint-e2e-hermes-2turn-r2-2026-12-28.json
```

Leg 2 additionally passes `--prior-upstream-attempts 2` and writes
the `...-r2-run2-2026-12-28.json` evidence file. Gate refusal
(exit 2 without the env flag) was verified before any dispatch.

## Addendum — clean 2-turn attempt after #345 (2026-12-28, r3)

Base: `origin/main` at `6f534fc` (includes #344 raised-budget legs
and #345 plain-text `TOOL_OPTIONAL` acceptance), branch
`omp/hermes-2turn-r3`. Evidence:
`local-endpoint-e2e-hermes-2turn-r3-2026-12-28.json` (leg 1) and
`local-endpoint-e2e-hermes-2turn-r3-run2-2026-12-28.json` (leg 2).
Same harness/task as #344: `--direct-streaming`, hermes-only,
primary `nvidia/nemotron-3.5-super-vl:free`, `--max-output-tokens
8192`, 180 s Hermes wall cap per leg, sequential legs with the
endpoint stopped and port 4000 verified free between and after
runs. Fresh budget: ≤4 dispatches counted at dispatch, ≥20 s
spacing, retries 0, $0-verified. Gate refusal (exit 2 without
`ADVISORAI_RUN_LOCAL_ENDPOINT_E2E=1`, no evidence file) verified
before any dispatch. CPU-only serial execution
(`CUDA_VISIBLE_DEVICES=""`, thread caps, `nice -n 15`).

**Verdict: transport clean 2-turn achieved both legs; validator
PASS in neither leg** — so clean 2-turn completion (acceptance
requires turn-1 tool call + turn-2 plain-text final accepted +
Hermes exit clean + validator PASS + wire pairing) is **not**
achieved. Budget exhausted (4/4); no further dispatches made.

### Both legs — turn 1 tool call, turn 2 plain text accepted, pairing live

| Leg | Turn 1 (dispatch 1) | Turn 2 (dispatch 2) |
|---|---|---|
| 1 | `finish_reason=tool_calls`, `write_file`; Nvidia / `nvidia/nemotron-3.5-super-vl-20261015:free`; 42.4 s, first attempt | `finish_reason=stop`, no tool call, 1.05 s; plain-text reply accepted — Hermes `completed=true, failed=false, api_calls=2`, exit 0, stdout `done` |
| 2 | `finish_reason=tool_calls`, `write_file`; same actual provider/model; 26.9 s, first attempt | `finish_reason=stop`, no tool call, 0.94 s; plain-text reply accepted — Hermes `completed=true, failed=false, api_calls=2`, exit 0, stdout `done` |

This is the fixed #344 turn-2 failure: in #344 the identical
plain-text reply was rejected as `malformed_typed_json` (typed
502, Hermes `failed=true`); after #345 both legs complete the
second turn with no adapter error, no rotation, and no 502.

Wire pairing at turn 2 is live in both legs: the assistant
message carries `tool_calls=[{id: call-…, name: write_file}]`
and the following tool message carries the identical
`tool_call_id` (`call-8d5ac5bd-…` leg 1, `call-a5fd5f5f-…`
leg 2). Prompt verbatim at the delegate in both legs.

### Validator failures — per-leg attribution (model-side artifact content)

The artifact was written in both legs (tool executed), but the
shipped hypothesis validator (`validate_hypothesis` in
`scripts/run_hermes_real_model_smoke.py`: every required string
field must be a non-blank string) rejected it, on a *different*
field each leg:

| Leg | Validator result | Hermes elapsed |
|---|---|---|
| 1 | `failed:hypothesis_field_invalid:economic_rationale` | 67.451 s |
| 2 | `failed:hypothesis_field_invalid:preregistered_plan` | 51.742 s |

Attribution: **provider/model-side** — super-vl's `write_file`
arguments omitted/blanked a required string field in each leg
(evidence records the typed validator reason and artifact
SHA-256 only, not raw artifact content, so empty-vs-missing is
not observable here). The differing field across legs indicates
stochastic field omission in artifact generation, not a
deterministic transport defect. Not the adapter (#345 path
completed turn 2 in both legs), not pairing (live evidence
above), not the relay, not the generation budget (turn 1 issued
tool calls first-try at 8192 in both legs), and not Hermes
(exit 0, `done`, completed=true in both legs). Top-level
evidence `status=failed` in both legs follows the shipped
status rule (status requires the Hermes validator to pass).

### Budget accounting (fresh ≤4, ≥20 s spacing, $0)

| Leg | Dispatches (counted at dispatch) | Spacing | Cost |
|---|---|---|---|
| 1 | 2 (turn 1 tool call 42.4 s + turn 2 at +62 s from dispatch 1; in-harness pacing) | turn gap ≥20 s enforced in-wrapper | billed/estimated sums 0.0 |
| 2 | 2 (`--prior-upstream-attempts 2`; first dispatch 02:48:53Z, 35 s after leg-1 turn-2 dispatch) | ≥20 s after leg 1 (sleep + startup; in-harness turn gap likewise) | billed/estimated sums 0.0 |
| **Total** | **4 / 4** | | `secret_values_absent_from_evidence=true` both legs; endpoint stopped, port 4000 free after each leg and at final check |

Remaining budget: 0. No further dispatches were made. Standalone,
a further attempt would need a fresh ≤4 budget; the transport
contract (#343 relay + #344 budget + #345 plain-text acceptance)
now holds end-to-end, and the remaining failure mode is
super-vl artifact field omission, a model-side content-quality
flake outside the endpoint path.

### Reproduce (bounded, gated)

```bash
ADVISORAI_RUN_LOCAL_ENDPOINT_E2E=1 uv run --extra dashboard \
  python scripts/run_local_endpoint_e2e.py --phases hermes-only \
  --direct-streaming --max-upstream-attempts 4 \
  --hermes-wall-seconds 180 --max-output-tokens 8192 \
  --primary-model nvidia/nemotron-3.5-super-vl:free \
  --hermes-venv /home/maaro/omp-campaign3-data/hermes-smoke-venv \
  --evidence-out docs/runbooks/local-endpoint-e2e-hermes-2turn-r3-2026-12-28.json
```

Leg 2 additionally passes `--prior-upstream-attempts 2` and writes
the `...-r3-run2-2026-12-28.json` evidence file. Gate refusal
(exit 2 without the env flag) was verified before any dispatch.

## Addendum — fresh bounded attempt r4 after r3 (2026-12-28)

Base: `omp/hermes-2turn-r3` at `7b74456` (stacked on #346), branch
`omp/hermes-2turn-r4` (worktree `/tmp/omp-hermes5`). Evidence:
`local-endpoint-e2e-hermes-2turn-r4-2026-12-28.json` (leg 1) and
`local-endpoint-e2e-hermes-2turn-r4-run2-2026-12-28.json` (leg 2).
Same harness/task as r3: `--direct-streaming`, hermes-only,
primary `nvidia/nemotron-3.5-super-vl:free`, `--max-output-tokens
8192`, 180 s Hermes wall cap per leg, sequential legs with the
endpoint stopped and port 4000 verified free between and after
runs. Fresh budget: ≤4 dispatches counted at dispatch, ≥20 s
spacing, retries 0, $0-verified. Gate refusal (exit 2 without
`ADVISORAI_RUN_LOCAL_ENDPOINT_E2E=1`, no evidence file) verified
before any dispatch. CPU-only serial execution
(`CUDA_VISIBLE_DEVICES=""`, `OMP_NUM_THREADS=1`,
`MKL_NUM_THREADS=1`, `nice -n 15`). No extension beyond 4
dispatches was sought or needed.

**Verdict: PASS on leg 2** — clean 2-turn completion achieved:
turn-1 `write_file` tool call + turn-2 plain-text final accepted
+ Hermes exit clean (`completed=true, failed=false, api_calls=2`,
exit 0, stdout `done`) + validator PASS + wire pairing live.
Leg 1's transport was likewise clean but the validator rejected
its artifact on a single omitted field (model-side content
flake, as in r3); leg 2 passed. Top-level evidence
`status=completed` follows the shipped rule (status requires
the Hermes validator to pass).

### Per-leg results

| Leg | Turn 1 (dispatch) | Turn 2 (dispatch) | Validator / Hermes |
|---|---|---|---|
| 1 | `finish_reason=tool_calls`, `write_file`; Nvidia / `nvidia/nemotron-3.5-super-vl-20261015:free`; 29.2 s, first attempt | `finish_reason=stop`, no tool call, 0.836 s; plain text accepted | `failed:hypothesis_field_invalid:economic_rationale`; elapsed 55.63 s, exit 0, `completed=true` |
| 2 | `finish_reason=tool_calls`, `write_file`; same actual provider/model; 16.256 s, first attempt | `finish_reason=stop`, no tool call, 0.869 s; plain text accepted | **`passed`**; elapsed 54.501 s, exit 0, `completed=true` |

Wire pairing at turn 2 is live in both legs: assistant
`tool_calls=[{id: call-…, name: write_file}]` followed by tool
message with the identical `tool_call_id`
(`call-6d2b06d8-…` leg 1, `call-5c6f4934-…` leg 2). Prompt
verbatim at the delegate in both legs (`354a9cc4…`).

Attribution for the leg-1 validator failure: **provider/
model-side** — super-vl's `write_file` arguments omitted/
blanked `economic_rationale` (evidence records the typed
validator reason and artifact SHA-256 only, so empty-vs-missing
is not observable). Not the adapter (#345 plain-text acceptance
held in both legs), not pairing (live above), not the relay,
not the generation budget (turn 1 issued tool calls first-try
at 8192 in both legs), and not Hermes (exit 0, `done`,
`completed=true` in both legs). The leg-2 pass on the identical
harness/task confirms the residual failure mode is stochastic
super-vl artifact field omission, not a deterministic transport
defect.

### Budget accounting (fresh ≤4, ≥20 s spacing, $0)

| Leg | Dispatches (counted at dispatch) | Spacing | Cost |
|---|---|---|---|
| 1 | 2 (turn 1 at 02:51:13Z, turn 2 at 02:52:02Z) | turn gap 49.2 s (in-harness pacing) | billed/estimated sums 0.0 |
| 2 | 2 (`--prior-upstream-attempts 2`; turn 1 at 02:52:41Z — 38.8 s after leg-1 turn-2 dispatch — turn 2 at 02:53:17Z) | ≥20 s between legs and turn gap 36.3 s (in-harness pacing) | billed/estimated sums 0.0 |
| **Total** | **4 / 4** | | `secret_values_absent_from_evidence=true` both legs; auth `all_paid_false=true`, paid probe 404 `model_not_found`; endpoint stopped, port 4000 free after each leg and at final check |

Remaining budget: 0 of 4. No further dispatches were made after
the leg-2 pass.

### Reproduce (bounded, gated)

```bash
ADVISORAI_RUN_LOCAL_ENDPOINT_E2E=1 uv run --extra dashboard \
  python scripts/run_local_endpoint_e2e.py --phases hermes-only \
  --direct-streaming --max-upstream-attempts 4 \
  --hermes-wall-seconds 180 --max-output-tokens 8192 \
  --primary-model nvidia/nemotron-3.5-super-vl:free \
  --hermes-venv /home/maaro/omp-campaign3-data/hermes-smoke-venv \
  --evidence-out docs/runbooks/local-endpoint-e2e-hermes-2turn-r4-2026-12-28.json
```

Leg 2 additionally passes `--prior-upstream-attempts 2` and writes
the `...-r4-run2-2026-12-28.json` evidence file. Gate refusal
(exit 2 without the env flag) was verified before any dispatch.

## Addendum — paper-to-code through the canonical endpoint (2026-12-29)

Base: `origin/main` at `04163df` (includes #368; the clean-2-turn
transport contract #343 relay + #344 budget + #345 plain-text
acceptance + super-vl pin #342/#347 stands), branch
`omp/paper-to-code`. Evidence:
`docs/evidence/paper-to-code-endpoint-2026-12-29.json` (+ `.md`
summary). Runner: `scripts/run_paper_to_code_endpoint.py` (gated by
`ADVISORAI_RUN_PAPER_TO_CODE=1`; reuses this harness's delegate,
pacing counter, token minting, and direct-streaming relay verbatim;
endpoint stopped between legs with port 4000 verified free — one leg
sufficed).

Task: preregistered short-term-reversal candidate
(`score(frame, symbol, idx)` on the v2 FeatureFrame contract;
hypothesis/spec/gates written to the evidence header at 08:08:27Z,
before the first dispatch at 08:09:40Z), implemented by Hermes
through the endpoint, AST-validated host-side, executed only in
no-network bwrap, evaluated on dev folds ≤2022 vs incumbent mom12_1.

| Item | Result |
|---|---|
| Dispatches | **2 / 6** counted at dispatch, ≥20 s pacing enforced in the shared delegate, retries 0, billed/estimated 0.0 both calls ($0 verified) |
| Turn 1 | `finish_reason=tool_calls`, `write_file` → `/sandbox/candidate.py`; Nvidia / `nvidia/nemotron-3.5-super-vl-20261015:free`, first attempt |
| Turn 2 | `finish_reason=stop`, plain text accepted; Hermes exit 0, `completed=true` — clean 2-turn on leg 1 |
| Artifact | SHA-256 `0116cd6b…d89d`; AST-valid (math-only, 3-arg signature); spec fidelity vs host reference: 36,448 pairs, 0 mismatches, max diff 0.0 |
| Prompt passthrough | Delegate user-message SHA == SHA-256 of prompt stripped (Hermes strips trailing newline) |
| Auth / paid | Wrong token 401; correct 200; only `advisor-fast` visible, all `paid=false`; `advisor-paid` probe 404 |
| Isolation | DNS `gaierror`, external TCP `OSError`, HTTPS `URLError`, inner relay `connected`; `--share-net` absent |
| Secrets | `secret_values_absent_from_evidence=true` (scan over serialized evidence) |
| Endpoint lifecycle | Started → leg ran → stopped; port 4000 verified free at end |

Downstream verdict (informative-only, no promotion): candidate
pooled IC +0.0065 vs incumbent +0.0178 — pooled-IC and incumbent-delta
gate legs fail, fold leg passes (4/7) → **discard** (NR-2026-12-29-16).
Failure attribution: no transport/adapter/model/sandbox failure on
any leg; sole attribution is `gate`. This is the first real coding
task carried end-to-end on the proven direct-streaming endpoint path
(the #312–#347 legs were a synthetic hypothesis artifact).

Reproduce (bounded, gated):

```bash
ADVISORAI_RUN_PAPER_TO_CODE=1 uv run --extra dashboard \
  python scripts/run_paper_to_code_endpoint.py \
  --hermes-venv /home/maaro/omp-campaign3-data/hermes-smoke-venv \
  --provider-root /home/maaro/omp-campaign3-data/qlib-universe \
  --evidence-out docs/evidence/paper-to-code-endpoint-2026-12-29.json
```

Gate refusal (exit 2 without the env flag, no evidence written) is
covered by `tests/native_delivery/test_paper_to_code_endpoint.py`.
CPU-only serial execution (`CUDA_VISIBLE_DEVICES=""`, thread caps,
`nice -n 15`) was used for the recorded run.

## Addendum 2026-12-29 — Hermes consumer over the true-streamed endpoint (post-#390)

One bounded leg (branch `omp/hermes-stream`, base `fc91db8` incl. #390):
same #347 shape (`--direct-streaming --phases hermes-only`, super-vl
primary, `--max-output-tokens 8192`, 180 s wall, retries 0, ≥20 s
spacing, $0 ceilings). Full record:
`local-endpoint-e2e-hermes-stream-true-2026-12-29.md` + `.json`;
offline probe: `local-endpoint-e2e-hermes-stream-probe-2026-12-29.json`.

| Item | Result |
|---|---|
| Dispatches | **2 / 2** counted at dispatch, retries 0, $0 billed/estimated both turns |
| Turn 1 | `tool_optional`, tools present, `write_file` first-try (`tool_calls` finish), Nvidia `nemotron-3.5-super-vl-20261015:free`, 25.534 s delegate elapsed |
| Turn 2 | Same tools/mode, plain-text `stop`; tool-result `tool_call_id` == turn-1 call id `call-fc1f2785-…` (pairing intact); Hermes exit 0, `completed=true` |
| Artifact | SHA-256 `7b534f8e…cb7e6`; validator **passed** |
| Streaming path actually taken | **Buffered SSE**, not incremental (runner records `direct_endpoint_buffered_sse`) |

Exact cause (no Hermes rejection; nothing forced): the endpoint relays
incrementally only for TEXT + no-tools requests
(`local_endpoint.py` streaming guard), the harness
`LoggingCacheDelegate` exposes no `stream_complete` (inner FreeFirst
does, post-#390), and adapter/relay tool streaming is the deferred
phase-1 slice. Offline gated probe (0 dispatches): TEXT/no-tools →
first content 33 ms vs total 1036 ms (incremental ✓); tools present →
`stream_complete` 0 calls, all events after `complete()` returns
(buffered). Recommendation recorded in the evidence file: keep buffered
fallback for tool-bearing `stream=true` until the tool-streaming slice
lands; Hermes incremental tool-call acceptance remains unproven/
unreachable today.
