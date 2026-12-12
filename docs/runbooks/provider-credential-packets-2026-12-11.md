# Provider credential packets — Google AI Studio + OpenCode (2026-12-11)

Status: **owner-action packet. This document creates, rotates, and
authorizes nothing, and enables no billing.** It consolidates the three
provider-credential blockers from the Gemini/Gemma probe (#305,
`docs/plans/gemini-gemma-verification-2026-12-11.md`), the OpenCode
ecosystem probe (#309, `docs/plans/opencode-ecosystem-probe-2026-12-11.md`),
and the owner configuration packet (`docs/plans/owner-configuration-packet-2026-12-11.md`)
into one sitting's checklist. Code facts below were re-verified by name
in `src/advisorai/config/secrets.py` and `src/advisorai/gateway/gemini.py`
on this branch; no secret value appears here or is requested anywhere in
this packet. **Never paste a key into chat, a PR, a shell history, or a
commit.** Present/absent checks use §4 only.

| Provider | Label | Cost to unblock | Unlocks |
|---|---|---|---|
| Google AI Studio key (Gemini/Gemma direct) | **OPTIONAL** — needed only for the direct-Google route; nothing else is blocked on it | $0 (free tier, no billing linked) | Direct Gemini adapter + `TierRouter` L1/L3 gemma/flash profiles become *configurable* (still need live zero-price attestation) |
| OpenCode Console key | **OPTIONAL, two-step** — registry change first, key second (§2) | $0 to create; pay-as-you-go only if balance funded and calls made | The jev/SystemOne *candidate* qualification slice (#309 §7); no adapter is wired today |
| OpenCode Go subscription | **OPTIONAL decision** — manual Console check, not an env var (§3) | $0 to check; $10/mo Go / $40/mo Go Plus / $20/member/mo Teams if subscribed | Go-catalogue decision/embedding at list price; Go chat only from genuine coding-agent clients |

Standing rules for every section (from the owner packet §0 and
`docs/runbooks/credential-scopes.md`):

- `secrets.env` (the operator master inventory at
  `/mnt/c/projects/advisorai-v3/secrets.env`) is **parsed, never
  `source`d**. Values enter a process only through `CredentialResolver`,
  one scope per process, fail-closed; there is no "all secrets" mode.
- Agents verify interfaces with synthetic fixtures only. A key you add
  is proven present *by name* with §4, and proven valid only by that
  provider's own bounded smoke (§1.4/§2.4/§3.3), run behind its flag.
- Paper/testnet posture is unchanged; nothing here grants trading,
  live-capital, or paid-billing authority.

## 1. Google AI Studio key — Gemini / Gemma direct route

Label: **OPTIONAL.** The OpenRouter free Gemma ids remain a separate
route with their own terms; this packet covers only the direct Google
route probed in #305.

### 1.1 Exact steps

1. In Google AI Studio (<https://aistudio.google.com/apikey>) create an
   API key in a **Free-tier project**. **Do not enable Cloud Billing**
   for this route — billing changes the data terms (§1.3) and is a
   separate owner decision; $0 is the budget.
2. Scopes/permissions: an AI Studio key has no AWS-style scope grants.
   Containment is by project: use a dedicated free-tier project for
   this key alone, so revoking/rotating it in AI Studio cannot affect
   other Google projects, and its quota (§1.5) is readable at
   <https://aistudio.google.com/rate-limit>. If you ever create a key
   via Google Cloud Console instead, apply the Console-level API/key
   restrictions there before storing it — out of scope for this packet.
3. Store the value under **exactly one** name in
   `/mnt/c/projects/advisorai-v3/secrets.env` (never sourced, never in
   chat/.env copies/shell exports):

   ```text
   GOOGLE_API_KEY=<the new key>
   ```

   `GOOGLE_API_KEY` is preferred (#305 §5). The only other name the
   registry will carry is `GEMINI_API_KEY` — same `LITELLM` scope,
   `src/advisorai/config/secrets.py:241-242`. **Never duplicate the
   value into both names.** Naming caveat, verified in code:
   `GeminiGatewayAdapter.from_resolver` defaults to
   `credential_name="GEMINI_API_KEY"`
   (`src/advisorai/gateway/gemini.py:52,265`), so a caller using the
   adapter default must either store under `GEMINI_API_KEY` or pass
   `credential_name="GOOGLE_API_KEY"` explicitly. If both names end up
   populated with *different* values, treat that as a config error to
   fix by name, not by printing either value.

### 1.2 Where it is allowed to flow

- Scope: `CredentialScope.LITELLM` only. No other scope lists either
  Google name (`DIRECT_LLM` carries exactly `ADVISORAI_LLM_API_KEY`).
- In-process only: the adapter sends it as the `x-goog-api-key` header
  (`gemini.py:338,472`) — never in URLs, payloads, errors, metadata,
  or logs.
- A consumer process requests the single `LITELLM` scope and fails
  closed if the name is absent; there is intentionally no fallback to
  another provider's key.

### 1.3 Privacy classification (free tier)

Per the Gemini API Additional Terms (fetched in #305 §4): under the
**Unpaid Services** (free AI Studio / unpaid quota), Google may use
submitted content and responses to improve its products and human
reviewers may read input/output; the terms say explicitly not to submit
sensitive/confidential/personal information. Therefore:

- Free direct-Google routes are admissible **only** as
  `CONTRIBUTOR_PUBLIC` with `data_class=PUBLIC`, zero price cap, no
  silent fallback, `reproducible=False` whenever the actual model can
  vary (`docs/runbooks/model-gateway-policy.md`).
- `INTERNAL_SANITIZED`, `CONFIDENTIAL`, `UNCLASSIFIED`, and anything
  portfolio/risk/strategy/broker/execution-shaped stay off the free
  route regardless of quota. A paid Google route (billing linked,
  no-training/DPA terms) is a *separate* admission decision and is not
  granted here.
- Self-hosted Gemma weights are not the Gemini API: local inference
  sends prompts nowhere, but a local route still needs its own gateway
  admission before any non-public class.

### 1.4 Verification (name first, then one bounded catalogue call)

```bash
# 1) Name-only presence (prints names/scopes, never values):
PYTHONPATH=src .venv/bin/python scripts/check_provider_credentials.py
# Expected: google_ai_studio GOOGLE_API_KEY PRESENT scope=litellm registered=yes

# 2) Optional first-call smoke — catalogue only, no inference, double opt-in:
ADVISORAI_RUN_PROVIDER_SMOKE=1 PYTHONPATH=src .venv/bin/python \
  scripts/check_provider_credentials.py --smoke --provider google
# GET https://generativelanguage.googleapis.com/v1beta/models
# Prints HTTP status + gemini/gemma model ids only.
```

There is no `run_gemini_probe` script in the tree; §1.4 step 2 is the
first-call smoke. The existing lifecycle fetch
(`ADVISORAI_RUN_MODEL_LIFECYCLE_LIVE=1 ... scripts/run_model_lifecycle.py --live`)
is a *different* route: one `GET /models` through the `DIRECT_LLM`
scope (`ADVISORAI_LLM_API_KEY`), no inference — useful for the
OpenRouter/direct catalogue, not proof of a Google key. After the
smoke, compare the live catalogue ids/limits against #305 §2 and run
exactly one tiny `gemma-4-31b-it` completion only if listed (prompt
< 100 tokens, `maxOutputTokens=16`, temperature 0; record status,
latency, whitelisted rate-limit headers, `finishReason` only) before
claiming any quota.

### 1.5 Cost, billing triggers, guardrails

- Expected cost: **$0**. A free-tier project with no billing account
  linked cannot be billed. Billing triggers only if you (a) link a
  billing account / move the key to a paid-tier project, or (b) call
  paid-tier models under a billing-enabled project.
- Guardrails: keep billing unlinked for this route; the gateway admits
  it only with `zero_price_verified` from a live `GET models/{id}`
  pricing check (`verify_zero_price()`, `gemini.py:325`) and a zero
  price cap, so a priced resolution fails closed at L1–L4
  (`tier_router.py` price-attestation gate). If billing is ever linked
  for a separate paid decision, set a Cloud budget alert first.
- Quota claims (14,400 req/day, 16,000 TPM for Gemma-31B) remain
  **UNVERIFIED** owner-reported CONFIG defaults
  (`GEMMA31_QUOTA`, `tier_router.py:304`) until read from the AI Studio
  rate-limit dashboard or live response headers — do not size council
  traffic from them (#305 §3/§6).

### 1.6 What it unlocks

`GeminiGatewayAdapter` (direct REST, `models/{id}:generateContent`) and
the `TierRouter` gemini profile: L1 short-context
`gemma-4-31b-it`, L2 Gemma-31B quota choice, L3 Gemini Flash
(`GEMINI_FLASH_QUOTA`, 500/day CONFIG). All of it is wired but inert
today: without the key, no profile may claim direct-Google admission,
and even with the key, L1–L4 dispatch additionally requires the live
zero-price attestation above.

## 2. OpenCode Console key — personal / service-account

Label: **OPTIONAL, and two-step. Do not store the key first** (§2.1
step 1 is a code/registry decision; step 2 happens only after it
merges). No OpenCode adapter exists in `src/` today (grep-verified);
this unlocks a qualification slice, not a live route.
> **Addendum:** the registry PR registers `OPENCODE_API_KEY` in the isolated `CredentialScope.OPENCODE_CONSOLE` scope — after it merges, the owner MAY store the key in `secrets.env` (strict parse then passes).

### 2.1 Exact steps

1. **Approve the registry change (agent PR, owner merge decision).**
   Today `OPENCODE_API_KEY` is in neither `KNOWN_ENV_NAMES` nor any
   `CREDENTIAL_SCOPES` entry (#309 §2), so `CredentialResolver` rejects
   it fail-closed — and a strict inventory parse containing the name
   fails for the *whole file*. Adding it therefore needs a deliberate
   change: `KNOWN_ENV_NAMES` plus exactly one new narrow scope
   (recommended: a dedicated `OPENCODE_CONSOLE` scope, not widening
   `DIRECT_LLM`), with synthetic one-scope fail-closed tests mirroring
   `tests/config/test_secrets.py`. Until that merges, presence can be
   *detected by name* with §4 but the value must not be added to
   `secrets.env`.
2. Create the key in the OpenCode Console
   (<https://opencode.ai>, Console → API keys):
   - **Personal key** — the subscriber's own key; or
   - **Service-account key** — for unattended/agent use; grant it
     **Models › Read** or the keyed model lists return 403 (#309 §6).
   Key creation itself is $0 and charges nothing.
3. After step 1 has merged, store exactly one name in
   `/mnt/c/projects/advisorai-v3/secrets.env`:

   ```text
   OPENCODE_API_KEY=<the new key>
   ```

   Never source the file, never paste the value into chat/PRs/commits,
   never copy it into a second `.env`. Auth on the wire is
   `Authorization: Bearer <key>` (model-list endpoints also accept
   `x-api-key`), sent only in-process by the scoped consumer.

### 2.2 Cost, billing triggers, guardrails

- Creating the key: **$0**. Pay-as-you-go charges only if workspace
  balance is funded *and* paid models are actually called.
- Free-tier chat models are $0 but **native-client-only**: from any
  other client they return HTTP 403 even with a key (#309 §4). Do not
  fall back to paid models inside a free profile.
- Paid decision pricing observed (#309 §3/§6, re-verify before spend):
  `jev-1.14`/`jev-1.13` input $0.042/1M tokens, output free;
  `jev-1.13-free` listed $0 but keyed non-native callability is
  **unproven** until the §2.4 smoke runs.
- Guardrails: do not fund Console balance for the qualification slice;
  accept a "free" result only when the response reports
  `opencode.billing_source == "free"` and `cost == 0` (anything else,
  incl. `balance`, fails closed under a free profile — #309 §7);
  keep `OPENCODE_DISABLE_FREE_MODELS=1` semantics in any native-client
  config shipped (the preflight §4 reports this *non-secret* kill
  switch by name only).

### 2.3 Privacy classification

Hosted terms are per-model and partly unresolved (#309 §4): default
Console models are zero-retention/no-training with named exceptions
(e.g. some free chat models may be used for improvement during the
free period; `muse-ember-1.1-free` has 30-day retention/no-training
and a Meta geographic-use limit; NVIDIA `*-free` rows are trial-only —
no personal/confidential data; SubQ Savant free retains and may
review requests). Until the specific model's terms are cleared:

- Decision/`state` payloads and any chat: **PUBLIC/synthetic only** —
  the same public-only posture as §1.3, applied to this provider.
- Never submit confidential, portfolio, risk, strategy, broker, or
  execution material; never spoof a native client (no fabricated
  `x-opencode-session`/user-agent) to obtain free or Go chat (#309 §5).

### 2.4 Verification

```bash
# 1) Name-only (works today; expect registered=no until step 2.1 merges):
PYTHONPATH=src .venv/bin/python scripts/check_provider_credentials.py

# 2) After the registry merge + key stored, catalogue-only smoke:
ADVISORAI_RUN_PROVIDER_SMOKE=1 PYTHONPATH=src .venv/bin/python \
  scripts/check_provider_credentials.py --smoke --provider opencode
# GET /inference/v1/models (status + count), then Go list/usage status (§3).
```

Until the registry change merges, the opencode smoke deliberately
prints `NOT_RUN … not-registered` and makes **no** call — it will not
bypass `CredentialResolver` to read the raw value. The one
unauthenticated public catalogue GET in #309 §3 proves catalogue shape
only, never workspace entitlement.

### 2.5 What it unlocks

Only the candidate design in #309 §7: a gateway-served SystemOne
decision route (`jev-1.13-free` if the qualification slice proves
keyed callability + `billing_source` accounting, else paid
`jev-1.14` under an explicit per-call cap), with entitlement-named
aliases (`opencode-systemone/<id>`), never a bare model id. There is
no wired `jev`/opencode code path to enable today; approving the key
without the §2.1 registry PR changes nothing at runtime.

## 3. OpenCode Go subscription — status check (not an env var)

Label: **OPTIONAL decision; the check itself is $0.** Go is an account
entitlement, not a credential name: there is nothing to store in
`secrets.env` for Go beyond the §2 key, and no env var whose presence
proves a subscription.

### 3.1 Exact steps

1. In the OpenCode Console, open the Go subscription page and record
   which state applies: **none / Go ($10/mo) / Go Plus ($40/mo) /
   Go Teams ($20/member/mo)** (term discounts to −10% per #309 §4;
   re-confirm price at signup). Presence cannot be verified from this
   side without the account (#309 §2/§8.3) — this step is the check.
2. If subscribing: the same personal/service-account Console key (§2)
   covers Go. Teams note: any member's *personal* key works; service
   accounts are not covered for Teams (#309 §8.3).
3. Client rules (#309 §5): Go **chat** expects genuine coding-agent
   traffic with the client's own identity/session header — AdvisorAI's
   gateway is not a coding agent and must not impersonate one. Go
   **decision/embedding** traffic may be called by any client with a Go
   key, at list price (monthly limit = amount paid; no Go discount on
   decision/embedding models).

### 3.2 Cost and billing triggers

- Subscription fee above, charged by OpenCode whether or not it is
  used. Decision/embedding calls under Go still bill at list price
  against that monthly allowance — a Go subscription is not a $0
  decision route.
- Guardrail: verify post-response `opencode.billing_source` is
  `go`/`go-plus` with allowance recorded before treating any Go call
  as in-subscription (#309 §7.4); anything else fails closed.

### 3.3 Verification (after §2.1 + key stored)

```bash
ADVISORAI_RUN_PROVIDER_SMOKE=1 PYTHONPATH=src .venv/bin/python \
  scripts/check_provider_credentials.py --smoke --provider opencode
# go_models_status: 200 = enrolled for the key's workspace
# go_usage_status:  200 = usage meter readable; 403 EntitlementError = no Go plan
```

`GET /inference/go/v1/models` and `GET /inference/go/v1/usage` are
status-only in the smoke (no usage values are printed). A 403
`EntitlementError` ("OpenCode Go subscription required") is the
expected, fail-closed answer for a non-Go key — it proves the check
ran, not that anything is misconfigured.

### 3.4 Privacy

Same posture as §2.3 for any payload sent: PUBLIC/synthetic `state`
only until per-model retention/training terms are cleared; Go chat
traffic belongs to genuine native clients, not to gateway-served
free/Go profiles.

## 4. Preflight — name-only check for all of the above

`scripts/check_provider_credentials.py` (this packet) prints one
`PRESENT`/`ABSENT` line per env name with its scope and registration
state, plus the Go manual-check line and the non-secret
`OPENCODE_DISABLE_FREE_MODELS` kill-switch state. It never prints a
value, never sources `secrets.env`, and makes no network call unless
both `--smoke` and `ADVISORAI_RUN_PROVIDER_SMOKE=1` are given
(catalogue GETs only, §1.4/§2.4/§3.3). Exit `0` = check completed
(absent is a normal result); exit `1` = malformed/unreadable inventory
or a failed smoke. Contracts in
`tests/config/test_provider_credentials_preflight.py` prove with
synthetic values that (a) fake values never appear in output,
(b) an early-stored `OPENCODE_API_KEY` is reported `PRESENT
registered=no` without breaking the other lines, and (c) no smoke
call occurs without the double opt-in.

```bash
PYTHONPATH=src .venv/bin/python scripts/check_provider_credentials.py
PYTHONPATH=src .venv/bin/python scripts/check_provider_credentials.py \
  --secrets /mnt/c/projects/advisorai-v3/secrets.env
```

## 5. One-sitting order

1. (Optional) §1: create the free-tier AI Studio key, store under one
   Google name, confirm `PRESENT scope=litellm` in §4, run §1.4 smoke.
2. §2.1: approve/merge the `OPENCODE_API_KEY` registry PR
   (agent-authored, synthetic tests). Only then §2.1.2–3: create the
   Console key (service key ⇒ Models › Read), store it, confirm
   `PRESENT … registered=yes` in §4.
3. (Optional) §3.1: decide/record the Go plan state in the Console;
   run §3.3 statuses with the §2.4 smoke.
4. Re-run §4 after any change; fix failures by *name line*, never by
   exporting values or duplicating a key under a second name.

Sources: `docs/plans/gemini-gemma-verification-2026-12-11.md` (#305),
`docs/plans/opencode-ecosystem-probe-2026-12-11.md` (#309),
`docs/plans/owner-configuration-packet-2026-12-11.md` §0/§1,
`docs/runbooks/model-gateway-policy.md`,
`docs/runbooks/credential-scopes.md`,
`src/advisorai/config/secrets.py` (`KNOWN_ENV_NAMES`,
`CREDENTIAL_SCOPES`, `CredentialResolver`),
`src/advisorai/gateway/gemini.py` + `tier_router.py`,
`scripts/run_model_lifecycle.py`, `scripts/check_provider_credentials.py`.
