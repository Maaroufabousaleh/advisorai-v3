# OpenCode ecosystem probe — 2026-12-11

Status: **documentation probe only; US$0 spent; no inference call made.**
Official-docs facts were fetched 2026-12-11 from the URLs in §1. One
unauthenticated, documentation-sanctioned catalogue `GET` was made (§3);
no authenticated request and no chat/decision/embedding inference was made
in this slice. Decision-call qualification is a separate, authorised slice.

## 1. Sources (official docs, fetched 2026-12-11)

| Page | URL |
|---|---|
| Console models (catalogue, endpoints, pricing) | https://opencode.ai/docs/console/models/ |
| OpenCode Go (plans, limits, client rules) | https://opencode.ai/docs/console/go/ |
| Inference API (auth, protocols, cost fields) | https://opencode.ai/docs/console/api/inference/ |
| Model list API (list shapes, fields, errors) | https://opencode.ai/docs/console/api/models/ |
| Models (TUI selection, aliases, free-model kill switch) | https://opencode.ai/docs/models/ |

Facts below are attributed to these pages as fetched on 2026-12-11. Model
lists and prices are mutable upstream; re-fetch before any spend.

## 2. Credential presence (by name only)

Checked by name only, never by value, and `secrets.env` was not sourced:

- Process environment: no variable matching `OPENCODE*` is present.
- Registry source `src/advisorai/config/secrets.py`: `OPENCODE_API_KEY`
  does not appear in `KNOWN_ENV_NAMES`, `SECRET_ENV_NAMES`, or any
  `CREDENTIAL_SCOPES` entry (grep-confirmed absent).
- Consequence under the existing `CredentialResolver`: an
  `OPENCODE_API_KEY` entry in the operator inventory would currently be
  rejected fail-closed as an unknown name. Adding it is a deliberate
  registry change (owner action, §8), not a side effect of setting an env
  var.

Because no key is present by name, **no authenticated models probe was
made** and Go subscription presence cannot be verified without an account
(§4). The single unauthenticated catalogue GET in §3 is the public list
the docs explicitly offer keyless callers; it is not workspace-entitlement
evidence.

## 3. Public catalogue probe (one unauthenticated GET)

`GET https://opencode.ai/inference/v1/models` → HTTP 200, `object: list`,
**119 models**. Per the model-list API doc, a keyless list contains every
public model; a keyed list contains only what that key's workspace can
use. Pricing fields are present (`cost.text.input.price` /
`cost.text.output.price`, USD per 1M tokens; `0` = free).

Free (`price: 0` input and output) and decision rows observed:

| Model id | Type | Input $/1M | Output $/1M |
|---|---|---|---|
| `big-pickle` | chat | 0 | 0 |
| `tidepool-alpha-free`, `seaglass-alpha-free`, `iceman-free` | chat | 0 | 0 |
| `deepseek-v4.1-flash-free` | chat | 0 | 0 |
| `flint-v1.1-free`, `hy4-flash-free` | chat | 0 | 0 |
| `mimo-v2.6-flash-free` | chat | 0 | 0 |
| `nemotron-3.5-lightning-free`, `nemotron-3.5-super-vl-free` | chat | 0 | 0 |
| `subq-savant-1.4-free` | chat | 0 | 0 |
| `muse-ember-1.1-free` | chat | 0 | 0 |
| `jev-1.13-free` | decision | 0 | 0 |

Paid decision rows observed: `jev-1.14` and `jev-1.13` (input $0.042,
output free). `muse-ember-1.0` is paid ($0.10/$0.50 ≤200K context) — the
`-free` suffix on `muse-ember-1.1-free` is load-bearing; never alias them.

No inference was called. This GET proves the public catalogue shape and
zero-price fields only; it does not prove any workspace may call these
models (§4).

## 4. Entitlement matrix (the distinction that matters)

Three different entitlements are conflated if read casually. They are
separate:

| | Console pay-as-you-go | Console free tier | OpenCode Go subscription |
|---|---|---|---|
| Price | Per-request / per-1M list price from workspace balance (+4.6% + $0.31 fee per credit purchase) | $0 for listed free models, limited time | Go $10/mo, Go Plus $40/mo, Go Teams $20/member/mo (term discounts to −10%) |
| Key | Console personal or service-account API key (`Bearer`) | Signed-in OpenCode account (`/connect`), or `OPENCODE_API_KEY` restores the provider in the TUI | The subscriber's personal/service-account key (Teams: any member's personal key) |
| Free chat models from a non-OpenCode client | n/a | **No — HTTP 403 even with an API key** ("Free-tier chat models require OpenCode; use paid models or Go from other clients") | Free models remain usable in OpenCode; Go key also covers Go-catalogue models from other clients under Go's client rules (§5) |
| Allowance accounting | `opencode.billing_source: balance` | `billing_source: free`, `cost: 0` | `billing_source: go` / `go-plus`; shared monthly allowance (5h = 20%, weekly = 50% Mon 00:00 UTC, monthly reset) |
| Decision/embedding models | List price | Embeddings excluded from free tier; `jev-1.13-free` listed free/limited-time (see ambiguity below) | **List price, no Go discount** — monthly limit equals what you pay ($10 Go / $40 Plus / $15 Teams per model) |
| Verified here? | No key present | Public catalogue only | Cannot verify without account — **owner action** |

Ambiguity recorded, not resolved by assumption: the 403 rule is stated for
free-tier **chat** models. `jev-1.13-free` is a decision model, and the
Console-models Jev example sends a Console API key to the SystemOne
endpoint generally. Whether `jev-1.13-free` is callable from a
non-OpenCode client with a key is **not stated explicitly** in the fetched
docs. That is exactly what the separate decision-qualification slice must
prove with one bounded call; this probe does not claim it, and nothing in
this design depends on impersonating the native client to obtain it (§5).

Free-model caveats from the docs (fetched 2026-12-11):

- All listed free chat models are "for a limited time"; several carry
  their own daily request limits (named: Muse Ember 1.1 Free, SubQ Savant
  1.4 Free).
- `muse-ember-1.1-free`: region-limited (Meta Geographic Use Policy),
  30-day data retention, no training on inputs.
- Training/retention exceptions: Big Pickle, Tidepool Alpha Free, Seaglass
  Alpha Free, Iceman Free, Flint 1.1 Free data may be used to improve the
  model during the free period. Nemotron `*-free` (NVIDIA endpoints):
  trial use only — do not submit personal or confidential data. SubQ
  Savant 1.4 Free: no training, but requests are retained and may be
  reviewed. Default for other Console models: zero retention, no training,
  with per-API exceptions (OpenAI 30d, Anthropic 30d, Google 55d, xAI 30d).
- `OPENCODE_DISABLE_FREE_MODELS=1` hides free `opencode`/`opencode-go`
  models from the TUI catalogue; explicitly selecting one then fails with
  `Model unavailable` (docs/models "Free models"). Free = no input price.

## 5. Client restrictions — no spoofing

Doc statements (2026-12-11):

- Console models page: "Free-tier chat models require OpenCode; use paid
  models or Go from other clients." Inference API page: free-tier chat
  models from other clients receive HTTP 403 even with an API key.
- Go page ("Where can I use it?"): Go is "designed for OpenCode and other
  coding agents that produce similar types of requests. Traffic is
  monitored for abuse." A client should (1) send typical coding-agent
  traffic, (2) identify itself with its **own** user agent (e.g.
  `my-coding-agent/1.0`), not a generic SDK/HTTP-library name, and
  (3) send a stable `x-opencode-session` per conversation. Decision and
  embedding requests do **not** need `x-opencode-session` and may be
  called by any client (RAG library, memory provider, script) with a Go key.
- Validated Go clients (docs, with version floors): OpenCode itself,
  Hermes ≥0.21.6, Claude Code (native session header recognised), Codex
  (preserve its native session header when forwarding), ZCode, Pi, jcode
  ≥0.81.6, OpenClaw, Kilo Code CLI, MiMo Code ≥0.1.16. Known-problematic:
  DeepSeek Harness (partial), GitHub Copilot Chat, Kimi Code.

**No proposal in this probe spoofs a native client.** Concretely:

- We do not mint `x-opencode-session` values imitating OpenCode/Claude
  Code/Codex sessions, do not reuse another client's session headers, and
  do not present AdvisorAI traffic as a validated coding agent.
- AdvisorAI's canonical gateway is not a coding agent, so Go **chat**
  traffic from it would fail Go's stated client expectation. The design in
  §7 therefore routes only decision/embedding traffic (any-client per the
  docs) through the gateway under Go/SystemOne, and leaves free/Go chat
  to genuinely native clients (a human on OpenCode, or OMP/OpenCode agent
  sessions) where the session header is that client's own.
- If a validated native client is ever embedded, its own native session
  header is preserved unchanged (as the docs instruct for Codex proxies),
  never synthesised.

## 6. Endpoints and auth (docs facts)

Base: `https://opencode.ai/inference`. Auth: `Authorization: Bearer
<token>` with a Console personal or service-account key (service keys need
**Models › Read** for the keyed lists). `x-api-key` is also accepted on the
model-list endpoints.

| Purpose | Path |
|---|---|
| OpenAI Chat Completions | `/inference/openai/v1/chat/completions` |
| OpenAI Responses | `/inference/openai/v1/responses` |
| Anthropic Messages | `/inference/anthropic/v1/messages` |
| Gemini | `/inference/google/v1beta/models/<model>:generateContent` |
| SystemOne decisions | `/inference/systemone/v1/systemone` |
| OpenAI Decisions format | `/inference/openai/v1/decisions` |
| OpenAI Embeddings | `/inference/openai/v1/embeddings` |
| Model list (Console) | `GET /inference/v1/models` |
| Model list (Go) | `GET /inference/go/v1/models` |
| SystemOne under Go | `/inference/go/systemone/v1/systemone` |
| Go usage meters | `GET /inference/go/v1/usage` |

Notes: Console "translates" — every text model also works through the
other APIs, but each model has one native family (table in § Linked
docs). Go mirrors the same paths under `/inference/go`. In the OpenCode
TUI, models are selected as `opencode/<model-id>` (Console) or
`opencode-go/<model-id>` (Go); those are TUI identifiers, not gateway ids.

SystemOne request shape (Jev): `{model, state, questions: {id: {type:
noul|choice|score, instructions, criteria?}}}`; answers return per
question id, evaluated in parallel. `gpt-6-luna-decision` and
`gemini-decision-1` accept the same request with media parts in `state`.
Pricing (per 1M tokens, Console = Go list): Jev input $0.042/output free;
Gemini Decision 1 $0.10/free; GPT 6 Luna Decision $0.10 ≤272K ($0.20
above), output free.

Every inference response reports cost beside usage: `usage.cost` (0 for
free and in-limit Go), `opencode.billing_source`
(`free|balance|go|go-plus|byok`), `opencode.list_cost`,
`opencode.allowance` (Go only), `opencode.tokens`. This is the field a
gateway must verify post-response before treating a call as free/Go-billed.

Model-list errors: 401 no/expired/revoked credentials; 403 key lacks
**Models › Read**. Go usage endpoint without a covering key: 401; with a
non-Go key: 403 `EntitlementError` ("OpenCode Go subscription required").

## 7. Integration design (via the canonical gateway, no second gateway)

Existing pattern to reuse (not a new stack): `PolicyGateway` +
`FreeFirstGatewayAdapter` (`src/advisorai/gateway/free_route.py`), which
already verifies every pricing field is exactly zero against a live
catalogue before dispatch, fails closed with no paid fallback, rotates
only over an explicit pinned chain, and accepts dated resolved snapshots
only with zero-cost evidence. The OpenCode route joins that pattern:

1. **Catalogue adapter (preflight).** `GET /inference/v1/models` (and
   `/inference/go/v1/models` when a Go key is authorised) parsed into the
   same zero-price check `free_route` already applies to the
   OpenAI-compatible catalogue: every cost field exactly 0, and — new for
   this provider — decision rows checked by `type: decision`. A keyed
   response is workspace-scoped; the public keyless list must never be
   treated as entitlement. Re-verify at every preflight (lists rotate).
2. **Alias routes.** Gateway aliases name the *entitlement*, never just
   the model: e.g. `opencode-free/<model-id>` (native-client only, §5),
   `opencode-systemone/<model-id>` (decision), `opencode-go-decision/<id>`,
   `opencode-go-embedding/<id>`. The bare model id is never an alias,
   because `muse-ember-1.1-free` vs `muse-ember-1.0` and `jev-1.13-free`
   vs `jev-1.13` differ only in entitlement/price, and dated snapshots
   rotate (existing dated-alias acceptance rule applies unchanged).
3. **Session pinning.** For chat traffic in a genuinely native client,
   the gateway preserves that client's own session header as-is. The
   gateway mints a stable session id only for its own decision/embedding
   calls, where the docs require none — and labels its own user agent
   honestly (e.g. `advisorai-gateway/1.0`). No header is ever fabricated
   to look like OpenCode, Claude Code, Codex, or another validated client.
4. **Post-response billing verification.** Accept a "free" claim only if
   `opencode.billing_source == "free"` and `cost == 0`; accept a Go claim
   only if `billing_source` is `go`/`go-plus` and reported `allowance`
   is recorded. Anything else (`balance`, missing fields, priced
   resolution) is a paid response: fail closed under a free/Go profile,
   exactly as `free_route` rejects paid resolutions today.
5. **Profiles.**
   - *Native free chat:* no gateway inference at all — the native
     OpenCode session is the client. Gateway use is limited to recording
     provenance for council/smoke runs already qualified on other routes.
     This is the only doc-compliant path for free chat models.
   - *SystemOne decision (gateway-served):* the candidate for the
     separate qualification slice — `jev-1.13-free` if the slice proves
     keyed non-native callability, else paid `jev-1.14` under an explicit
     per-call cap ($0.042/1M input). Synthetic/public `state` only until
     retention/training terms per model are cleared (§4 exceptions).
   - *Go decision/embedding (gateway-served):* any-client per docs;
     list-price accounting, monthly limit = amount paid. Requires a real
     Go subscription (owner action; unverifiable here).
   - *Paid Console chat (gateway-served):* possible via API key +
     balance, but out of scope until separately authorised and capped;
     never a fallback inside a free profile.
6. **Kill switches.** Respect `OPENCODE_DISABLE_FREE_MODELS` semantics
   in any native-client config we ship, and the gateway's existing
   daily-budget file + per-model breaker settings for every alias above.

## 8. Owner actions (key absent — nothing here is agent-fixable)

1. Create a Console API key and store it in the operator inventory under
   the name `OPENCODE_API_KEY` (name only in repo evidence; never commit
   the value, never source `secrets.env` from an agent shell).
2. Approve adding `OPENCODE_API_KEY` to `KNOWN_ENV_NAMES` and to exactly
   one new narrow scope (recommended: a dedicated `OPENCODE_CONSOLE`
   scope rather than widening `DIRECT_LLM`, so OpenCode credentials
   cannot leak into unrelated connectors and vice versa), with synthetic
   one-scope fail-closed tests mirroring the existing scope tests.
3. Decide on a Go subscription (Go vs Go Plus vs Teams) in the Console;
   presence cannot be verified from this side without the account. Note
   Go Teams does not cover service accounts.
4. Confirm region eligibility for `muse-ember-1.1-free` (Meta Geographic
   Use Policy) before depending on it.
5. Authorise the separate qualification slice: keyed
   `GET /inference/v1/models` + `GET /inference/go/v1/models` (entitlement
   lists), then one bounded SystemOne decision call proving
   `jev-1.13-free` callability and `billing_source` accounting. No chat
   inference is part of that slice either.

## 9. Verdict

- Public catalogue: 119 models, zero-price fields confirmed for the free
  chat set and `jev-1.13-free`; paid decision pricing confirmed.
- Entitlements are disjoint: free chat is native-client-only (403
  otherwise), Go chat expects genuine coding-agent traffic with the
  client's own identity/session, and decision/embedding traffic is the
  any-client surface. No client spoofing is proposed or needed for the
  SystemOne/Go-decision design.
- Blocked on owner actions §8.1–8.3 for any authenticated step. This
  probe spent $0 and made no inference call.

Related local evidence: `docs/plans/free-model-qual-matrix-2026-12-11.md`
(existing gateway free-route qualification on other providers),
`docs/plans/openrouter-free-diagnosis-2026-12-11.md`,
`src/advisorai/gateway/free_route.py` (canonical free-first adapter),
`src/advisorai/config/secrets.py` (`CredentialResolver`, one-scope
fail-closed).
