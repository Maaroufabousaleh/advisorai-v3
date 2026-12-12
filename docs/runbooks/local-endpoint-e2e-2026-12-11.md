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
