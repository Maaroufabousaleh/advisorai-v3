# Owner configuration + authorization packet — every external blocker (2026-12-11)

Status: **owner decision packet. This packet arms, creates, rotates, and
authorizes nothing.** It consolidates every external (non-code) blocker so
the owner can act in one sitting, in the order in §9. No secret value
appears in this document, in any linked doc, or in any command output
shown to an agent: presence checks are boolean / name-only (§10).

Base state: `origin/main@e59e0f1` (worktree branch `omp/owner-packet`).
Sources cross-checked 2026-12-11:

- `docs/plans/p06-owner-arming-packet.md` (authoritative P06 arm sequence)
- `docs/operations/credential-gaps-2026-12-10.md` packets P1–P14 (presence
  inventory 2026-12-10, re-checked by name 2026-12-11, §0)
- `docs/plans/native-first-integration-roadmap.md` I1–I9 evidence notes
  (I2 PydanticAI, I4 gateway, I6 Hermes, I7 TradingAgents/RD-Agent, I8 IBKR)
- `docs/plans/rdagent-spike-verdict-2026-12-10.md` §4 (bounded proposal)
- `docs/runbooks/external-hermes-review.md`, `model-gateway-policy.md`,
  `model-runtime-qualification.md`, `credential-scopes.md`
- Code: `src/advisorai/config/secrets.py`
  (`KNOWN_ENV_NAMES`, `SECRET_ENV_NAMES`, `CREDENTIAL_SCOPES`,
  `SecretSettings`), `src/advisorai/gateway/` (`PolicyGateway` /
  `ModelGateway`, adapters), `src/advisorai/integrations/factories.py`,
  `src/advisorai/agents/pydantic_council.py`,
  `src/advisorai/execution/ibkr_paper.py`, model registries in
  `configs/models/phase0_*_roster.json` +
  `src/advisorai/phase0/runtime_qualification.py`.

Standing rules (apply to every section):

- `secrets.env` is a master operator inventory, **never `source` it**.
  Values enter processes only through `CredentialResolver` /
  `CredentialScope`, one scope per process, fail-closed; there is no
  "all secrets" mode (`docs/plans/provider-credential-isolation.md`).
- The coding agent must not inherit provider secrets. Agents verify
  interfaces with synthetic fixtures only.
- Paper/testnet only. `SecretSettings` rejects live environment labels
  and production endpoints; venue adapters pin paper/testnet hosts.
  A live funded credential must never be placed in `secrets.env` for
  these paths. Phase 10 (live capital) stays **SEALED** (§8).
- Prices below marked `[ESTIMATE]` are public-pricing estimates checked
  2026-12-11 (OpenRouter/LiteLLM/IBKR public pages); confirm at signup.
  $0 items are $0 because they are free tiers, testnets, public data,
  or already-owned local compute.

## 0. Presence inventory (names only, re-checked 2026-12-11)

Boolean re-check of the owner's `secrets.env` by variable **name** only
(35 names SET in total). SET proves a non-empty assignment exists; it
does **not** prove validity, expiry, or that the value belongs to the
intended paper/testnet provider. Validity is proven only by each
packet's own verification command, run by the owner.

| Names (exact) | Status | Section |
|---|---|---|
| `ADVISORAI_LLM_API_KEY`, `ADVISORAI_LLM_PROVIDER`, `ADVISORAI_LLM_MODEL`, `ADVISORAI_LLM_BASE_URL` | SET / SET / SET / SET | §1 |
| `OPENROUTER_API_KEY` | SET | §1 |
| `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `GOOGLE_API_KEY`, `GEMINI_API_KEY`, `MISTRAL_API_KEY`, `GROQ_API_KEY`, `TOGETHER_API_KEY`, `COHERE_API_KEY`, `AZURE_OPENAI_API_KEY` | EMPTY | §1 (do not create — see §1.3) |
| `LITELLM_BASE_URL` EMPTY; `LITELLM_MASTER_KEY`, `LITELLM_SALT_KEY` SET | mixed | §1 |
| `OMNIROUTE_API_KEY`, `OMNIROUTE_BASE_URL` | EMPTY | §1 (optional challenger route) |
| `HF_TOKEN`, `HUGGINGFACE_HUB_TOKEN`, `PREFECT_API_KEY`, `PREFECT_API_URL`, `WANDB_API_KEY`, `MLFLOW_TRACKING_TOKEN` | EMPTY | §5, §7 (all optional) |
| `ADVISORAI_VENUE_API_KEY/SECRET/NAME/ENVIRONMENT/BASE_URL` SET; `ADVISORAI_VENUE_PASSPHRASE` EMPTY | SET (one pair only) | §3.1/§3.2 |
| `IBKR_PAPER_HOST/PORT/CLIENT_ID/MODE` | EMPTY (all four) | §3.3 |
| `DERIBIT_API_KEY/SECRET/CLIENT_ID/CLIENT_SECRET` EMPTY; `DERIBIT_TESTNET` SET | mixed | §3.4 |
| `SEC_USER_AGENT`, `OPENALEX_MAILTO` | EMPTY | §4 |
| `BLS_API_KEY`, `EIA_API_KEY` SET; `BEA_API_KEY` SET **but compromised — rotate** | §4 |
| `FRED_API_KEY`, `ALFRED_API_KEY` | EMPTY, resolve in **no scope** | §4 |
| `NATS_PASSWORD` SET; `NATS_URL/USER/NKEY/CREDS_FILE` EMPTY | unusable partial | §7 |
| `ADVISORAI_DASHBOARD_PASSWORD_HASH`, `ADVISORAI_DASHBOARD_TOTP_SECRET` EMPTY | §7 |
| `KALSHI_*`, `POLYMARKET_*` | EMPTY | §7 (not critical path) |
| Local tools on this host (checked 2026-12-11) | `bwrap` present, `docker` present; `ollama` binary absent, nothing listening on `127.0.0.1:11434` | §1.3, §6 |

Names-only check you can re-run at any time (prints scope → populated
*names*, never values):

```bash
PYTHONPATH=src .venv/bin/python -c "
from pathlib import Path
from advisorai.config import CredentialResolver, CredentialScope
r = CredentialResolver.from_env_file(Path('/mnt/c/projects/advisorai-v3/secrets.env'))
print({s.value: r.available_names(s) for s in CredentialScope})"
```

## 1. Shared ModelGateway — one route for PydanticAI, Hermes, RD-Agent, TradingAgents

**Recommendation: one shared route, no new provider accounts.** Every
LLM consumer below reuses the existing gateway in
`src/advisorai/gateway/` (`PolicyGateway`, exported as `ModelGateway`;
adapters `DirectProviderGatewayAdapter`, `LiteLLMGatewayAdapter`,
`OmniRouteGatewayAdapter`, plus `OpenAICompatibleGatewayAdapter` in
`integrations/llm.py`; composition via `build_direct_gateway` /
`build_policy_gateway` in `integrations/factories.py`). No consumer may
call a provider directly from portfolio/risk/OMS/execution code, and
no upstream tool (Hermes, RD-Agent, TradingAgents) receives a raw
provider key (§1.4).

### 1.1 Exact configuration names

| Scope (`CredentialScope`) | Names the process may receive | Status |
|---|---|---|
| `DIRECT_LLM` | `ADVISORAI_LLM_API_KEY` (exactly one name) | SET |
| `LITELLM` | `LITELLM_BASE_URL`, `LITELLM_MASTER_KEY`, `LITELLM_SALT_KEY`, `OPENROUTER_API_KEY`, `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `GOOGLE_API_KEY`, `GEMINI_API_KEY`, `MISTRAL_API_KEY`, `GROQ_API_KEY`, `TOGETHER_API_KEY`, `COHERE_API_KEY`, `AZURE_OPENAI_API_KEY`, `AZURE_OPENAI_API_VERSION`, `AZURE_OPENAI_DEPLOYMENT`, `AZURE_OPENAI_ENDPOINT` | base URL EMPTY; master/salt + `OPENROUTER_API_KEY` SET; all other provider keys EMPTY |
| `OMNIROUTE` | `OMNIROUTE_API_KEY`, `OMNIROUTE_BASE_URL` | EMPTY |

Non-secret route identity (read by `SecretSettings` fields
`llm_provider` / `llm_model` / `llm_base_url`; in **no** credential
scope by design): `ADVISORAI_LLM_PROVIDER`, `ADVISORAI_LLM_MODEL`,
`ADVISORAI_LLM_BASE_URL` — all SET. `build_direct_gateway` fail-closes
unless provider/model in settings match the route and a base URL +
key are present. The owner confirms locally which provider/model/URL
these name (`grep -E '^ADVISORAI_LLM_(PROVIDER|MODEL|BASE_URL)='` on
your own file; these are config, not secrets, but do not paste output
into chat/agent sessions).

Routing policy that the route must satisfy
(`docs/runbooks/model-gateway-policy.md`): every request declares
`data_class` + `decision_impact` + `task_kind` + `output_kind`
(default `UNCLASSIFIED` is blocked); `EXECUTION` is always `BLOCKED`;
contributor (public/free) routes are PUBLIC-only and `reproducible=False`
when the actual model can vary; private routes need verified
ZDR/no-training terms (`ProviderTerms(terms_verified=True, …)`) with
OpenRouter `only`/`order`/`allow_fallbacks`/`require_parameters`/
`data_collection`/`zdr`/`max_price` pinning and no silent fallback.
Gateway ledger records tier, actual provider/model, tokens, price,
latency, cost — never prompt text or credentials.

### 1.2 What this unlocks, per consumer

| Consumer | Blocker today | What the shared route changes | Mandatory? |
|---|---|---|---|
| **PydanticAI council (I2)** — `agents/pydantic_council.py`, 4 roles, real `pydantic_ai.Agent` 2.24.0 via deterministic local `FunctionModel` (`live_llm_call=False`) | I2.1 PASS needs **one credentialed live provider call** through the same `Agent` path, recorded with real token/cost (roadmap I2 evidence note) | Build the live provider `Model` from scope `DIRECT_LLM` at the already-SET route; rerun the same four-role council; assert `live_llm_call=True` | **Mandatory for I2 PASS** |
| **I4 gateway test** | "Verify a real, identified provider/model request through the selected gateway" (roadmap I4 test 4); a LiteLLM-labelled injected transport does not count | Same single live call, recorded through `PolicyGateway` with fallback/abstention behaviour | **Mandatory for I4 gateway PASS** |
| **Upstream Hermes Agent (I6)** — disposable review only (`v2026.8.3`/`0.20.0`, `docs/runbooks/external-hermes-review.md`); AdvisorAI's own `HermesIsolationRunner` is separate | A *real-model* upstream Hermes task has not run (I6 stays OPEN); the review used a synthetic loopback OpenAI-compatible endpoint + dummy key, no AdvisorAI secret mounted | Hermes child must **never** receive gateway/provider secrets (credential env is scrubbed by design). Real-model Hermes therefore needs a loopback OpenAI-compatible endpoint on the host side (local model, §1.3c), or stays synthetic-endpoint evidence. Do not "fix" this by handing Hermes `ADVISORAI_LLM_API_KEY` | Optional (bounded trial only) |
| **RD-Agent (I7)** — verdict **DEFER** (`rdagent-spike-verdict-2026-12-10.md`) | Core loop needs credentialed LiteLLM **chat + embedding**; $0 probe failed `Missing credentials` after 10 retries; no paid call made | §4 of that memo is the only sanctioned path: ≤20 proposals, ≤2 h, **≤$25 owner-set cap**, search window only, withheld final window, Nautilus replay of any finalist. Chat via the LiteLLM route (below); **embedding is a separate gap** (§1.4) | Optional (deferred challenger) |
| **TradingAgents (I7)** — sole initial external qualitative challenger (`equity-data-and-research-integrations.md`) | Bull/bear trial on the identical dated Equity Council packet has not run; no order authority | Same OpenAI-compatible route behind the gateway for its LLM calls; count verified corrections/latency/cost vs Council alone; retrieval restricted to the packet cutoff (upstream Yahoo/SEC-EDGAR defaults noted in the plan) | Optional (I7 demonstration) |

### 1.3 Cheapest / free options, given what is already SET

Already configured **by name-presence**: one direct-LLM key + route
(`ADVISORAI_LLM_API_KEY` + `ADVISORAI_LLM_PROVIDER/MODEL/BASE_URL`) and
one OpenRouter key (`OPENROUTER_API_KEY`, visible only inside the
`LITELLM` scope, plus the documented process-local alias
`CredentialAlias(target="OPENROUTER_API_KEY", source="ADVISORAI_LLM_API_KEY")`
— use the alias or the existing name, never duplicate the value into a
second file/name). No other provider key is SET. **Do not create new
paid provider accounts** (OpenAI/Anthropic/Google/etc.) for these
blockers; they are EMPTY and unnecessary while the OpenRouter-route
key can be confirmed valid.

| Option | Cost `[ESTIMATE]` | Fit / caveats |
|---|---|---|
| **(a) Existing route as-is** — direct OpenRouter-compatible route (`DIRECT_LLM`), or OpenRouter free model variants (`:free`) | Free variants **$0** (rate-limited, model/provider may vary → gateway marks `reproducible=False`, PUBLIC data only). Paid pay-as-you-go: provider per-token list price + ~5.5% OpenRouter credit fee `[ESTIMATE]` | **Recommended first step.** Owner confirms the SET key is live for the configured route and sets a provider-side spend limit (suggested ≤ US$1–5 for the I2/I4 qualification call). Cheapest possible: $0 if a free variant satisfies the route's terms checks — note free contributor routes cannot receive internal/confidential data |
| **(b) Self-hosted LiteLLM proxy** (`LITELLM` scope) | Proxy itself **$0** (local compute); upstream billing as (a) | `LITELLM_MASTER_KEY`/`SALT_KEY` are SET but `LITELLM_BASE_URL` is EMPTY: no proxy is running/configured yet. Only needed if RD-Agent/TradingAgents must consume an OpenAI-compatible HTTP endpoint rather than the in-process gateway. Caveat: on `main` the `LiteLLMGatewayAdapter` transport is injected in tests ("automatic routing is not used") — a real proxy run still needs its own wiring/evidence, not just env names |
| **(c) Local Ollama** | **$0** API cost (host electricity/compute only; models are local weights) | **Not configured today**: no `OLLAMA_*` names exist in `KNOWN_ENV_NAMES`/`CREDENTIAL_SCOPES`, the `ollama` binary is absent on this host, and nothing listens on `:11434` (checked 2026-12-11). Also `SecretSettings.llm_base_url` requires an `https://` URL, so a plain `http://127.0.0.1:11434` endpoint is rejected by the direct route — using Ollama is a small reviewed code change (loopback exception) + local install, not a config-only switch. Sensible only if the owner wants fully-local inference for the Hermes loopback endpoint (§1.2) |
| **(d) New direct provider keys** (`OPENAI_API_KEY` etc.) | Per-token billing, account-dependent `[ESTIMATE]` | **Not recommended**: every such name is EMPTY, no blocker above requires a second provider, and each new key widens the secret inventory |

### 1.4 The embedding gap (RD-Agent only)

RD-Agent's defaults are `chat_model=gpt-4-turbo`,
`embedding_model=text-embedding-3-small` via LiteLLM, and its loop
steps (hypothesis generation, CoSTEER coding, code/format/value/final
evaluators, summarizer) call chat **and** embedding completions. No
embedding route exists in AdvisorAI's scopes/gateway today, and
`OPENAI_API_KEY` is EMPTY. Cheapest paid embedding `[ESTIMATE]`:
`text-embedding-3-small` ≈ $0.02 per 1M input tokens (LiteLLM model
index, 2026-12-11) — negligible against the memo's ≤$25 experiment
cap, but it is a real second credential/route decision, not covered
by the chat key alone. Free alternative: a local embedding model,
which is likewise new wiring, not config. **RD-Agent stays DEFERRED
until the owner explicitly authorizes the §4 bounded trial** (chat
route + embedding route + cap + withheld window + `pandas==2.2.3` pin
in its isolated venv, `/tmp/rdagent-spike-venv`, 1.7 GiB — never the
shared venv).

### 1.5 Exact procedure + verification (owner-run)

1. Locally confirm the SET route names the intended provider/model
   (command in §1.1; do not paste values to an agent). If the SET key
   is not valid for that route, rotate it **in place under the same
   name** `ADVISORAI_LLM_API_KEY` (and/or `OPENROUTER_API_KEY` for the
   LiteLLM scope) — never create a parallel name.
2. Set a provider-side spend limit for the qualification budget
   (suggested ≤ US$1–5 `[ESTIMATE]` for one council run) and, for any
   paid route, pin `data_collection="deny"` / ZDR / `allow_fallbacks=False`
   / price caps per `model-gateway-policy.md` before the call.
3. Names-only dry check (§0 snippet): `available_names(DIRECT_LLM)`
   must list exactly `ADVISORAI_LLM_API_KEY`.
4. Live proof (the I2/I4 missing piece): rerun the four-role council
   (`tests/native_delivery/test_i2_pydanticai.py` harness) with a live
   provider `Model` built from `CredentialResolver` scope `DIRECT_LLM`
   through `build_direct_gateway`/`PolicyGateway`; assert
   `live_llm_call=True` and record provider/model, token counts, cost,
   latency in the `AgentRun` trace. No standalone live-council script
   exists on `main@e59e0f1` — this wiring is the deliverable, and it
   must be owner-authorized before any credentialed call. The
   credential-free regression stays:
   `PYTHONPATH=src .venv/bin/python -m pytest tests/native_delivery/test_i2_pydanticai.py -q`
   (must keep passing with `FunctionModel`; it loads no credentials).

Security precautions: one scope per process; never `source`
`secrets.env`; never print/paste/commit a key; contributor/free
routes receive PUBLIC data only; secrets, broker/account/order data,
and execution tools are `BLOCKED` at the gateway regardless of tier.

## 2. P06 BTCUSDT forward shadow window — time-gated, no credentials

Mandatory for any P06 verdict; **cost $0** (public repo, GitHub-hosted
runners, public Binance data; no `secrets.*` in either workflow);
**no credential of any kind is needed or permitted**. The
authoritative arm sequence is `docs/plans/p06-owner-arming-packet.md`
§2; summary here so this packet is self-contained:

- Live state re-checked 2026-12-11: `gh variable list` → **empty**
  (`SHADOW_LIVE_ARMED` unset); `btc-shadow-record.yml` and
  `btc-shadow-dry-run.yml` both `active`.
- Arm (owner only, exactly `"true"`):
  `gh variable set SHADOW_LIVE_ARMED --body "true"`, then one backfill
  dispatch with `fresh_start=true` for 2026-12-04..09 (true dispatch
  stamp, never future), then let the 01:30 UTC schedule run daily.
- Disarm: `gh variable delete SHADOW_LIVE_ARMED`. Every disarmed day
  is a permanently missing date unless explicitly placeholder-dispatched
  while armed; the scorer stays INCOMPLETE (exit 2, never ACCEPT).
- Window: 181 decisions, `2026-12-04..2027-06-02`, exclusive cutoff
  (D must record strictly before D+2 00:00 UTC), turnover cap 60,
  20 bps identical costs. Earliest guaranteed verdict run:
  **2027-06-05 01:30 UTC** (conditional 2027-06-03 only if the final
  bar does not trade). No backdating, no tuning, no window moves.
- Verification: `gh variable list`; `gh run list --workflow btc-shadow-record.yml --branch main`;
  downloaded `report.json` must show `"mode": "live"`; offline scorer
  `scripts/score_btc_forward.py` exit 0 = verdict, exit 2 = INCOMPLETE
  (full commands in the P06 packet §5 step 6).

Agents must not arm, dispatch live, set `--allow-live`, or supply a
guessed `recorded_at_ms` on the owner's behalf.

## 3. Paper venues

One `PAPER_VENUE` name-pair serves **one venue at a time** in
`secrets.env` (`ADVISORAI_VENUE_*`); swapping venues means replacing
the pair deliberately and re-running the names-only check.

### 3.1 Binance Spot Testnet (I8 crypto) — likely already satisfied

- Names: `ADVISORAI_VENUE_API_KEY`, `ADVISORAI_VENUE_API_SECRET`
  (+ non-secret `ADVISORAI_VENUE_NAME`, `ADVISORAI_VENUE_ENVIRONMENT`,
  `ADVISORAI_VENUE_BASE_URL`, `ADVISORAI_VENUE_WS_URL`,
  `ADVISORAI_VENUE_ACCOUNT_ID`), scope `PAPER_VENUE`.
- Status: SET. Owner action is **confirmation only**: are the SET
  values the Binance-testnet pair (adapter pins `testnet.binance.vision`,
  fail-closed otherwise)? Create a testnet key at testnet.binance.vision
  only if not. Permissions: spot read+trade on testnet only; never
  enable withdrawals. Cost $0.
- Verification (read-only, owner-run):
  `ADVISORAI_RUN_NETWORK_SMOKE=1 PYTHONPATH=src .venv/bin/python scripts/smoke_binance_spot_testnet.py --configuration-hash <64-hex digest from the zero-network config check>`
  — submits/cancels/transfers nothing.
- Mandatory for I1.5/I8 crypto paper lifecycle. Existing-credential
  sufficiency: yes, if the confirmation above passes.

### 3.2 Coinbase Exchange Sandbox (rehearsal venue) — shared names

Same `PAPER_VENUE` names as §3.1 (plus `ADVISORAI_VENUE_PASSPHRASE`,
currently EMPTY — required for this venue's HMAC+passphrase scheme;
adapter pins sandbox hosts). Cannot be live simultaneously with §3.1
from one file. Cost $0. Verification:
`PYTHONPATH=src .venv/bin/python scripts/smoke_coinbase_exchange_sandbox.py`
(env-gated, aggregate-only). Optional rehearsal venue; pursue only if
the owner wants the second sandbox profile.

### 3.3 IBKR Paper (I8 U.S. stocks/ETFs + listed options) — new paper account required

This is the one venue needing a **new account** (paper, $0). No secret
value is stored by AdvisorAI: the Gateway login stays inside IB
Gateway. Exact procedure (`docs/operations/credential-gaps-2026-12-10.md`
P4, code in `execution/ibkr_paper.py::IbkrPaperProfile`):

1. At interactivebrokers.com open a **separate paper trading account**
   (paper username/password + 2FA). Do not fund/enable any live account.
2. Install IB Gateway (stable) or TWS; log in with the **paper**
   credentials; confirm the session is paper before any API setting.
3. Gateway: `Configure → Settings → API → Settings` — enable socket
   EClient connections, port **4002 (IB Gateway paper)** or 7497 (TWS
   paper), add `127.0.0.1` to Trusted IPs. Live ports 4001/7496 are
   refused in code.
4. Choose the numeric client id (e.g. `7101`; unique per AdvisorAI
   process against that Gateway).
5. Market data: **delayed data for qualification ($0)**. Realtime
   bundles are separate paid monthly subscriptions — check current
   prices in Client Portal `[ESTIMATE]`; do not buy one for paper
   qualification.
6. In `secrets.env` add **only** the four non-secret names (all
   currently EMPTY): `IBKR_PAPER_HOST=127.0.0.1`,
   `IBKR_PAPER_PORT=4002`, `IBKR_PAPER_CLIENT_ID=<chosen integer>`,
   `IBKR_PAPER_MODE=paper` — scope `IBKR_PAPER`, nothing else.

Verification (owner-run, no network): names-only check lists exactly
the four `IBKR_PAPER_*` names under `ibkr_paper`, and

```bash
PYTHONPATH=src .venv/bin/python -c "
from pathlib import Path
from advisorai.config import CredentialResolver, CredentialScope
from advisorai.execution import IbkrPaperProfile
r = CredentialResolver.from_env_file(Path('/mnt/c/projects/advisorai-v3/secrets.env'))
p = IbkrPaperProfile.from_scoped_values(r.resolve(CredentialScope.IBKR_PAPER))
print(p.host, p.port, p.client_id, p.mode)"
# expect: 127.0.0.1 4002 <client_id> paper
```

First network proof still requires the pinned NautilusTrader IB
adapter qualification (read-only sync, then I8 profile proof). The
offline `OfflineIbkrPaperContractDouble` is a contract double only —
not an adapter, no order capability. Mandatory for I8 equities/
options; Alpaca Paper is the fallback only if IBKR stalls (no
scope/names exist for it yet — §7).

### 3.4 Deribit testnet (optional)

Scope `PAPER_VENUE_DERIBIT`: `DERIBIT_API_KEY`, `DERIBIT_API_SECRET`,
`DERIBIT_CLIENT_ID`, `DERIBIT_CLIENT_SECRET` all EMPTY
(`DERIBIT_TESTNET` SET under `DERIBIT_PUBLIC`). $0 testnet keys only
if a Deribit profile is admitted. Optional; not on the I8 critical path.

## 4. Data-provider credentials (I5)

| Provider | Exact name(s) / scope | Status → owner action | Cost | Verification (owner-run) |
|---|---|---|---|---|
| SEC EDGAR identity | `SEC_USER_AGENT` / `PUBLIC_DATA` (also `OPENALEX_MAILTO`, EMPTY) | EMPTY → set the non-secret fair-access string `AdvisorAI <owner contact email>`. Mandatory for qualified SEC evidence (declared UA required) | $0 | Names-only check lists `SEC_USER_AGENT` under `public_data`; one read-only EDGAR fetch returns rows |
| BLS | `BLS_API_KEY` / `BLS_PUBLIC_DATA` (one-name scope) | SET → verify **keyed** use; a silent public fallback counts as a failed keyed check | $0 | `scripts/smoke_official_providers.py --provider bls` (output labels `keyed` vs `public`) |
| EIA | `EIA_API_KEY` / `EIA_PUBLIC_DATA` (one-name scope) | SET → verify with its own one-scope smoke; never let BLS/EIA/BEA clients see each other's key | $0 | `scripts/smoke_official_providers.py --provider eia` |
| BEA | `BEA_API_KEY` / `BEA_PUBLIC_DATA` | SET **but the previously exposed key is compromised and must not be reused** (`credential-scopes.md`) → **rotation mandatory before any BEA use**: revoke at bea.gov, issue a fresh UserID key, replace the value in the same edit | $0 | `scripts/smoke_official_providers.py --provider bea` (fails closed when empty; sanitized output only) |
| FRED/ALFRED | `FRED_API_KEY`, `ALFRED_API_KEY` — known names, **no scope** | EMPTY + disabled pending **written authorization** → owner decision first, then a reviewed one-name scope (mirroring BLS/EIA), only then a free key from fredaccount.stlouisfed.org. Optional; do not provision before authorization | $0 | None until the scope exists |
| OpenAlex | `OPENALEX_MAILTO` / `PUBLIC_DATA` (non-secret polite-pool contact) | EMPTY → set owner contact mailto if polite-pool access is wanted | $0 | Names-only check |

All smoke commands: prefix with
`PYTHONPATH=src .venv/bin/python scripts/smoke_official_providers.py --secrets /mnt/c/projects/advisorai-v3/secrets.env --reviewed-host <provider host>`
per the existing script interface; output is sanitized one-line
metadata, never values.

## 5. Local model fabric (I4) — registry, not credentials

Registry: `configs/models/phase0_local_roster.json`,
`phase0_model_roster.json`, `phase0_remote_roster.json`; qualification
runbook `docs/runbooks/model-runtime-qualification.md`. Frozen
reference fabric: Chronos-2-small, TTM-R2, Kronos-small, LightGBM,
compact FinBERT-family, local typed Decision Model reference, plus the
§1 gateway route. Real inference on frozen SYNTHETIC inputs is already
demonstrated for LightGBM/Chronos-2-small/TTM-R2/Kronos-small/
FinBERT-minilm (I4 evidence notes, 2026-12-10); **promotion/admission
is not a credential blocker** — it needs exact qualification +
prospective evidence + owner review (`docs/plans/autonomous-development-blockers.md`:
"Model/source admission … pending; reference use only").

- `HF_TOKEN` / `HUGGINGFACE_HUB_TOKEN` (`MODEL_REGISTRY` scope):
  EMPTY, **optional** — public Apache-2.0/MIT checkpoints download
  anonymously (already cached locally for the roster above); a
  read-only token only raises rate limits / enables gated repos.
  $0. Verification: names-only check; acquisition via
  `uv run python scripts/acquire_model_artifacts.py <candidate>`
  (reads only `MODEL_REGISTRY`, never passes a Hub token to offline
  workers). Weights/caches stay outside the repo
  (`~/.cache/advisorai-v3/models/`).
- Challengers quarantined/deferred (no owner credential changes
  them): TimesFM3 (1.32 GB weights exceed the spike budget **and**
  Non-Commercial license — research only), TTM-R3/Kronos-base
  (pinned runtime + prospective evidence outstanding), ModernFinBERT
  vs finsentiment-deberta-v3 (benchmarked 2026-12-10: no measured
  gain over finbert-minilm; challenger/drop dispositions recorded).
- Costs: $0 marginal API cost (local CPU/GPU on the RTX 4060 8 GB
  host; one-model GPU lease). Storage is disk only (roster weights
  ~110 MB–1.3 GB per candidate `[ESTIMATE]` from registry sizes).

## 6. Hermes sandbox / host boundary (I6/Phase 8)

No credential and no purchase: on this host `bwrap` and `docker` are
already present (checked 2026-12-11). `HermesIsolationRunner` supports
an opt-in bubblewrap backend (`HermesSandboxPolicy(require_host_sandbox=True)`;
missing bwrap fails closed — never a silent downgrade), and the
ctypes-write escape probe is denied under it (I6 evidence,
2026-12-11). Docker boundary measured 2026-08-10; Kata VM boundary
measured 2026-11-12 (blockers doc). Still **not** formal Phase-8
admission, and I6 remains OPEN pending a real-model run (§1.2) plus
per-capability review. Owner action: none for the host tools; the
remaining gates are evidence/review, not configuration. Upstream
Hermes Agent remains disposable-review only — never an AdvisorAI
dependency, never with broker/order/secret access.

## 7. Optional subsystems (only when/if their subsystem is admitted)

| Subsystem | Exact names / scope | State → cheapest path | Cost `[ESTIMATE]` |
|---|---|---|---|
| Prefect Cloud (I3) | `PREFECT_API_KEY`, `PREFECT_API_URL` / `MODEL_REGISTRY` | EMPTY → **prefer self-hosted** Prefect server (already PASS (INTEGRATION) locally, no key); cloud free tier only if chosen | $0 free tier / self-host |
| W&B / MLflow | `WANDB_API_KEY`, `MLFLOW_TRACKING_TOKEN` / `MODEL_REGISTRY` | EMPTY → create only if those backends are chosen; local MLflow needs no token | $0 tiers |
| Event bus (NATS) | `NATS_URL`, `NATS_USER`, `NATS_NKEY`, `NATS_CREDS_FILE`, `NATS_PASSWORD` / `EVENT_BUS` | Only `NATS_PASSWORD` SET — an unusable partial set. Needs URL + user + auth together (NKey or creds file preferred over password) before any consumer starts | $0 self-host |
| Operator dashboard | `ADVISORAI_DASHBOARD_PASSWORD_HASH`, `ADVISORAI_DASHBOARD_TOTP_SECRET` (+ SET subject/cookie flags) / `INTERNAL_APP` | EMPTY → owner generates password hash + TOTP enrollment **locally**, stores only hash/secret; never a plaintext password anywhere | $0 |
| Kalshi / Polymarket | `KALSHI_API_KEY_ID`, `KALSHI_PRIVATE_KEY_PATH` / `PAPER_VENUE_KALSHI`; `POLYMARKET_API_KEY/SECRET/PASSPHRASE` / `PAPER_VENUE_POLYMARKET` | EMPTY → paper/testnet credentials only when a profile is admitted; **not on the I8 critical path** (Binance + IBKR first) | $0 paper |
| Alpaca Paper (IBKR fallback) | *no names/scope exist yet* | Only if IBKR qualification stalls; would need a reviewed scope first | $0 paper |
| Offsite archive | `ARCHIVE_AWS` (`AWS_*`), `ARCHIVE_AZURE` (`AZURE_STORAGE_*`), `ARCHIVE_GOOGLE` (`GOOGLE_APPLICATION_CREDENTIALS`), `ARCHIVE_OMNICLOUD` (`OMNICLOUD_*`) | EMPTY → least-privilege keys scoped to the archive bucket only, in their own scope, if admitted. `ARCHIVE_RCLONE` names are SET (partial; see credential-gaps P14) | Provider-dependent |
| OmniRoute challenger route | `OMNIROUTE_API_KEY`, `OMNIROUTE_BASE_URL` / `OMNIROUTE` | EMPTY → only if the OmniRoute challenger route is admitted; the §1 direct/OpenRouter route suffices for all mandatory items | Per-token `[ESTIMATE]` |

Verification for every row: the §0 names-only check for its scope.
Nothing in this section blocks independent work.

## 8. Non-credential external blockers (no config unblocks these)

| Blocker | Exact missing requirement | Owner action | Cost |
|---|---|---|---|
| P06 forward data (§2) | Elapsed authentic prospective collection (181 recorded dates) | Arm or explicitly decline; wait until 2027-06-05 | $0 |
| Fresh 5m PIT cases | No collection has started (`EXTERNALLY BLOCKED`, gate matrix) | Authorize a collection start when wanted; simulated time is not equivalence | $0 public feeds / provider-dependent |
| Phase 10 live capital | Explicit owner authorization + evidence (loss budget, instruments, rollback) | **SEALED — do nothing.** No live credential should be provisioned for this packet | — |
| Independent L7 review | External reviewers not scheduled | Schedule when a scope is otherwise ready | Reviewer-dependent `[ESTIMATE]` |
| Alpha E0–E7 | Inherits Phase 0–7 gates; plan-only | None now; do not build early | $0 |
| picomatch CVE (GHSA-fc5q-39xc-vjpf) | No patched upstream release exists (latest 4.0.7 still in advisory range; `docs/security/picomatch-ghsa-fc5q-39xc-vjpf.md`) | **None available** — gate intact, do not loop version bumps; revisit when upstream ships a fix | $0 |
| Licensed PIT/delisted equity universe | Yahoo/Nasdaq lack delisted coverage; current Qlib universe has HIGH survivorship bias (I7 evidence) | Procure a licensed PIT universe only with a quoted price; no purchase recommended by this packet | Quoted `[ESTIMATE]` |
| OpenBB | Evaluation only (2.0.1 probe: SEC values identical to direct collector; FRED route hard-blocked) | Deferred; direct SEC path is preferred. No keys needed for the probe paths used | $0 (probe) |

## 9. Owner decision checklist (in order)

1. **§1 LLM route (mandatory, cheapest first).** Confirm the SET
   `ADVISORAI_LLM_*` route + key validity locally; set a ≤US$1–5
   provider spend cap; authorize (or decline) the one live I2/I4
   qualification call. No new provider account. Free OpenRouter
   variants = $0 alternative for PUBLIC-only work.
2. **§2 P06 arming (mandatory for a verdict, $0, time-gated).** Arm
   `SHADOW_LIVE_ARMED=true` + one `fresh_start=true` backfill, or
   explicitly decline and accept P06 stays OPEN.
3. **§3.1 venue-pair ownership (mandatory confirmation, $0).** Are the
   SET `ADVISORAI_VENUE_*` values Binance-testnet (or Coinbase-sandbox
   + passphrase)? One pair only; swap deliberately if needed.
4. **§4 BEA rotation (mandatory before BEA use, $0)** and
   **§4 `SEC_USER_AGENT` (mandatory for qualified SEC, $0)**; verify
   BLS/EIA keyed smokes (already SET).
5. **§3.3 IBKR paper account (mandatory for I8 equities/options, $0
   delayed)** — create the paper account + four `IBKR_PAPER_*` names,
   or explicitly defer I8 equities/options.
6. **Optional authorizations (each needs its own explicit yes + cap):**
   RD-Agent bounded trial (§1.2/§1.4, ≤$25 cap incl. embeddings);
   TradingAgents bull/bear trial (same dated packet, cost counted);
   real-model Hermes trial (loopback local endpoint only, no secrets
   in sandbox); FRED/ALFRED written authorization + new scope;
   Deribit/Kalshi/Polymarket/Alpaca/OmniRoute/Prefect-Cloud/W&B/NATS/
   archive-cloud (§3.4, §7).
7. **Explicitly not authorized by anything above:** live capital
   (Phase 10 SEALED), live venue credentials in `secrets.env`, agents
   arming/dispatching/rotating on the owner's behalf, any secret
   value in chat/logs/git.

## 10. Verification commands (all safe, no secret output)

```bash
# Names-only inventory (scope -> populated names)
PYTHONPATH=src .venv/bin/python -c "
from pathlib import Path
from advisorai.config import CredentialResolver, CredentialScope
r = CredentialResolver.from_env_file(Path('/mnt/c/projects/advisorai-v3/secrets.env'))
print({s.value: r.available_names(s) for s in CredentialScope})"

# P06 pre-arm state (expect empty variable list; both workflows active)
gh variable list
gh workflow list | grep btc-shadow

# Official providers, one scope per run (sanitized output; BLS labels keyed/public)
PYTHONPATH=src .venv/bin/python scripts/smoke_official_providers.py --provider bls --secrets /mnt/c/projects/advisorai-v3/secrets.env --reviewed-host <bls host>
PYTHONPATH=src .venv/bin/python scripts/smoke_official_providers.py --provider eia --secrets /mnt/c/projects/advisorai-v3/secrets.env --reviewed-host <eia host>
PYTHONPATH=src .venv/bin/python scripts/smoke_official_providers.py --provider bea --secrets /mnt/c/projects/advisorai-v3/secrets.env --reviewed-host <bea host>   # only after rotation

# Paper venues (read-only, aggregate metadata only)
ADVISORAI_RUN_NETWORK_SMOKE=1 PYTHONPATH=src .venv/bin/python scripts/smoke_binance_spot_testnet.py --configuration-hash <64-hex digest>
PYTHONPATH=src .venv/bin/python scripts/smoke_coinbase_exchange_sandbox.py

# IBKR paper profile (no network; expect "127.0.0.1 4002 <client_id> paper")
# (command in §3.3)

# Credential-free regressions (load no credentials)
PYTHONPATH=src .venv/bin/python -m pytest tests/native_delivery/test_i2_pydanticai.py -q
PYTHONPATH=src .venv/bin/python -m pytest tests/security/test_credential_scopes.py -q
```

Standing rules restated: never `source secrets.env`; one scope per
process; rotate on any suspected exposure before reuse; evidence =
names-only diagnostics, sanitized smoke output, token/cost counts —
nothing else.
