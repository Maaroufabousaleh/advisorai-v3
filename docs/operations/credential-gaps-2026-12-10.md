# Credential gaps — owner action packets (2026-12-10)

Presence-only inventory of what the owner must create, rotate, or confirm so
each roadmap gate can run a real, credentialed path. This document contains
**provider names, scope names, and SET/EMPTY status only — no secret values**.

Method (2026-12-10): `secrets-inventory.md` in the main checkout (presence
only; credentials were not validated), `advisorai.config.secrets`
(`KNOWN_ENV_NAMES`, `CREDENTIAL_SCOPES`, `CredentialResolver`), the I2
missing-piece note in PR #241, and roadmap I8 in
`docs/plans/native-first-integration-roadmap.md`. No values were read for
this document beyond SET/EMPTY status in that inventory. **SET means a
non-empty assignment exists in the owner's `secrets.env`; it does not prove
the credential is valid, unexpired, or pointed at the right (paper/testnet)
provider.** Validity is proven only by the per-packet verification command,
run by the owner (or an authorized operator session) — never by printing a
value into chat, logs, or a commit.

Secure-location rule for every packet: the value goes in the owner's local
`secrets.env` under the exact name listed, and only the named
`CredentialScope` may resolve it (`CredentialResolver` is one-scope,
fail-closed; there is no "all secrets" mode). Never `source` that file. Never
paste a value into an issue, PR, terminal scrollback transcript committed to
git, or chat.

Names-only check you can run at any time (prints scope → populated *names*,
never values):

```bash
PYTHONPATH=src .venv/bin/python -c "
from pathlib import Path
from advisorai.config import CredentialResolver, CredentialScope
r = CredentialResolver.from_env_file(Path('/mnt/c/projects/advisorai-v3/secrets.env'))
print({s.value: r.available_names(s) for s in CredentialScope})"
```

## Summary

| # | Packet (roadmap) | Scope / `secrets.env` names | Inventory status | New secret needed? | Cost |
|---|---|---|---|---|---|
| P1 | Live LLM provider call (I2 PASS piece, I4 gateway) | `DIRECT_LLM` / `ADVISORAI_LLM_API_KEY` (+ non-secret `ADVISORAI_LLM_PROVIDER`, `ADVISORAI_LLM_MODEL`, `ADVISORAI_LLM_BASE_URL`) | SET / SET | No new key if the SET key is live for the configured route — owner confirms validity; rotate if not | Per-token provider billing only; cap the test call |
| P2 | LiteLLM gateway route (I4 alternative) | `LITELLM` / `LITELLM_BASE_URL`, `LITELLM_MASTER_KEY`, `LITELLM_SALT_KEY`, provider keys | `LITELLM_BASE_URL` EMPTY, master/salt SET, `OPENROUTER_API_KEY` SET, other provider keys EMPTY | Only if the LiteLLM route is chosen over the direct route | $0 self-hosted proxy; provider per-token billing |
| P3 | Binance Spot Testnet paper venue (I8 crypto) | `PAPER_VENUE` / `ADVISORAI_VENUE_*` | SET | No, if the SET values are Binance-testnet values — owner confirms which venue they belong to | $0 (testnet) |
| P4 | IBKR Paper venue (I8 U.S. stocks/ETFs + options) | `IBKR_PAPER` / `IBKR_PAPER_HOST`, `IBKR_PAPER_PORT`, `IBKR_PAPER_CLIENT_ID`, `IBKR_PAPER_MODE` (non-secret names only; added in code 2026-12-10) | absent (no values stored yet) | No secret value: new **paper account** + the four non-secret names below. Gateway login never enters `secrets.env` | Paper account $0; realtime API market-data bundles are separate paid subscriptions (delayed data is the $0 choice) |
| P5 | Alpaca Paper fallback (I8) | **No scope and no names exist yet** | absent | Yes, only if IBKR stalls | $0 (paper) |
| P6 | Coinbase Exchange sandbox (rehearsal venue) | `PAPER_VENUE` / `ADVISORAI_VENUE_*` (shared names) | SET | Only if P3's SET values turn out to be Binance, not Coinbase | $0 (sandbox) |
| P7 | Deribit testnet (existing scope) | `PAPER_VENUE_DERIBIT` / `DERIBIT_API_KEY`, `DERIBIT_API_SECRET`, `DERIBIT_CLIENT_ID`, `DERIBIT_CLIENT_SECRET`; `DERIBIT_PUBLIC` / `DERIBIT_TESTNET` | keys EMPTY, `DERIBIT_TESTNET` SET | Yes, if a Deribit profile is admitted | $0 (testnet) |
| P8 | SEC EDGAR identity (I5) | `PUBLIC_DATA` / `SEC_USER_AGENT` | EMPTY | Yes (non-secret identity string, still owner-supplied) | $0 |
| P9 | BLS / EIA keys (I5) | `BLS_PUBLIC_DATA` / `BLS_API_KEY`; `EIA_PUBLIC_DATA` / `EIA_API_KEY` | SET / SET | No — verify each with its own one-scope smoke | $0 |
| P10 | BEA key replacement (I5) | `BEA_PUBLIC_DATA` / `BEA_API_KEY` | SET, but see below | **Yes — rotation required** | $0 |
| P11 | FRED/ALFRED (I5, optional) | **No scope** (names known, resolve in no scope) | EMPTY | Yes + a reviewed scope + written authorization | $0 |
| P12 | Hugging Face token (I4 downloads) | `MODEL_REGISTRY` / `HF_TOKEN` or `HUGGINGFACE_HUB_TOKEN` | EMPTY | Optional (public repos download anonymously; token raises rate limits) | $0 |
| P13 | Prefect Cloud key (I3, if cloud chosen) | `MODEL_REGISTRY` / `PREFECT_API_KEY`, `PREFECT_API_URL` | EMPTY | Only for Prefect Cloud; self-hosted Prefect needs none | $0 free tier / self-host |
| P14 | Event bus (NATS), archive backends, dashboard login, Kalshi/Polymarket | `EVENT_BUS`, `ARCHIVE_*`, `INTERNAL_APP`, `PAPER_VENUE_KALSHI`, `PAPER_VENUE_POLYMARKET` | mostly EMPTY (see packet) | Yes, per sub-packet, only when that subsystem is admitted | $0–provider dependent |

## P1 — Live LLM provider call (I2 PASS piece; I4 gateway route)

- **Credential/account type:** one API key for the provider named by
  `ADVISORAI_LLM_PROVIDER` at `ADVISORAI_LLM_BASE_URL` serving
  `ADVISORAI_LLM_MODEL` (e.g. an OpenRouter key, per the direct gateway in
  `advisorai/integrations/factories.py::build_direct_gateway`, which
  fail-closes unless provider/model in settings match the route).
- **Permissions:** chat-completions on exactly that one model; set the
  provider-side spend limit to a small test budget. No other tools.
- **Secure location:** `secrets.env` name `ADVISORAI_LLM_API_KEY`, resolved
  only via `CredentialScope.DIRECT_LLM` (the scope contains exactly that one
  name). `ADVISORAI_LLM_PROVIDER` / `ADVISORAI_LLM_MODEL` /
  `ADVISORAI_LLM_BASE_URL` are non-secret config read by `SecretSettings`;
  they are in no scope by design.
- **Why this is the I2 missing piece:** PR #241 proved the real PydanticAI
  loop with a deterministic local `FunctionModel` (`live_llm_call=False`, no
  credentials loaded). I2 PASS still requires one credentialed live provider
  call through the same Agent path with real token/cost recorded. Inventory
  shows the key and route config are SET, so the blocker is an
  owner-authorized live run (and confirming the SET key is valid for that
  route), not necessarily a new key.
- **Verification (synthetic packet, owner-run, no values printed):** after
  PR #241 lands, rerun the four-role council
  (`tests/native_delivery/test_i2_pydanticai.py` harness) with a live
  provider `Model` built from `CredentialResolver` scope `DIRECT_LLM`;
  assert `live_llm_call=True` and record provider/model, token counts, cost,
  and latency in the `AgentRun` trace. Dry names-only check first:
  `available_names(CredentialScope.DIRECT_LLM)` must list exactly
  `ADVISORAI_LLM_API_KEY`.
- **Cost:** provider per-token billing for one small council run; set a
  provider-side cap (suggested ≤ US$1–5 for the qualification call).

## P2 — LiteLLM gateway route (I4 alternative to P1)

- **Credential/account type:** a running LiteLLM proxy (`LITELLM_BASE_URL`,
  currently EMPTY) plus its master/salt keys (SET) and one upstream provider
  key inside the proxy's own store — not duplicated into `secrets.env` under
  provider names unless the proxy runs with env passthrough.
- **Permissions:** proxy-issued virtual key scoped to the one qualified
  model; no admin scope for the council process.
- **Secure location:** `CredentialScope.LITELLM` names in `secrets.env`
  (`LITELLM_BASE_URL`, `LITELLM_MASTER_KEY`, `LITELLM_SALT_KEY`). The
  documented alias path avoids duplicating values:
  `CredentialAlias(target="OPENROUTER_API_KEY", source="ADVISORAI_LLM_API_KEY")`
  inside a `LITELLM` resolve (see `docs/runbooks/credential-scopes.md`).
- **Verification:** names-only `available_names(CredentialScope.LITELLM)`,
  then one proxied live call recorded like P1 (a LiteLLM-labelled injected
  transport does **not** count as LiteLLM integration — roadmap I4 test 4).
- **Cost:** $0 for a self-hosted proxy; upstream per-token billing as in P1.

## P3 — Binance Spot Testnet paper venue (I8 crypto spot)

- **Credential/account type:** API key + secret from a Spot Testnet account
  at testnet.binance.vision (log in with GitHub; create the API key in the
  testnet UI). The adapter pins `testnet.binance.vision` hosts in code and
  fail-closes on any other base URL (`advisorai/integrations/binance_spot.py`).
- **Permissions:** spot trading on testnet only; withdrawals are not a
  testnet feature — do not enable withdrawal permission anywhere. Read +
  trade for BTCUSDT/ETHUSDT testnet balances.
- **Secure location:** `secrets.env` names `ADVISORAI_VENUE_API_KEY`,
  `ADVISORAI_VENUE_API_SECRET` (plus `ADVISORAI_VENUE_NAME`,
  `ADVISORAI_VENUE_ENVIRONMENT`, `ADVISORAI_VENUE_BASE_URL`,
  `ADVISORAI_VENUE_WS_URL`, `ADVISORAI_VENUE_ACCOUNT_ID`), resolved only via
  `CredentialScope.PAPER_VENUE`. Inventory shows these SET — owner action is
  to confirm the SET values are the Binance-testnet pair (the same names are
  shared with P6, so one `secrets.env` serves one venue at a time).
- **Verification (read-only, owner-run):**
  `ADVISORAI_RUN_NETWORK_SMOKE=1 PYTHONPATH=src .venv/bin/python scripts/smoke_binance_spot_testnet.py --configuration-hash <64-hex digest from the zero-network config check>`
  — resolves only `PAPER_VENUE`, submits/cancels/transfers nothing, and
  persists aggregate metadata only.
- **Cost:** $0.

## P4 — IBKR Paper venue (I8 U.S. stocks/ETFs and listed options) — NEW PAPER ACCOUNT; SCOPE NOW ADDED IN CODE

- **Credential/account type:** an Interactive Brokers **paper trading
  account** (separate paper username; every IBKR client may open one) with
  API access enabled in IB Gateway/TWS-paper. The Gateway login itself
  (username, password, 2FA) stays **inside IB Gateway** — it is never
  written to `secrets.env` and never resolved by AdvisorAI code (the
  `IBKR_PAPER` scope deliberately contains no secret name).
- **Exact owner steps:**
  1. At interactivebrokers.com, create/login to the client account and open
     a **paper trading account** (Client Portal: paper account application;
     choose the separate paper username/password and complete registration).
     Do not fund or enable any live account for this packet.
  2. Install **IB Gateway** (stable) or TWS, and log in with the **paper**
     username/password + 2FA. Confirm the session is the paper account
     before touching any API setting.
  3. In Gateway: `Configure → Settings → API → Settings` — enable
     "ActiveX and Socket EClient connection", set the socket port to the
     paper port (**4002 for IB Gateway paper**; 7497 is TWS paper), and add
     `127.0.0.1` to Trusted IPs. AdvisorAI will validate loopback +
     paper-port only; live ports 4001/7496 are refused in code.
  4. Pick the numeric **client id** AdvisorAI will use (e.g. `7101`; must be
     unique per running AdvisorAI process against that Gateway).
  5. Market data: take **delayed** data for qualification ($0). Do not buy a
     realtime bundle for paper qualification; any bundle is a separate,
     explicit Client Portal subscription decision later.
  6. In the owner's `secrets.env`, add **only** the four non-secret names:
     `IBKR_PAPER_HOST=127.0.0.1`, `IBKR_PAPER_PORT=4002`,
     `IBKR_PAPER_CLIENT_ID=<chosen integer>`, `IBKR_PAPER_MODE=paper`.
     Never add the paper username, password, 2FA seed, or any live-account
     value.
- **Secure location (added 2026-12-10):** `CredentialScope.IBKR_PAPER` =
  `{IBKR_PAPER_HOST, IBKR_PAPER_PORT, IBKR_PAPER_CLIENT_ID, IBKR_PAPER_MODE}`
  in `advisorai/config/secrets.py` (`KNOWN_ENV_NAMES` + `CREDENTIAL_SCOPES`),
  resolved one-scope fail-closed like every other scope. Validation lives in
  `advisorai/execution/ibkr_paper.py::IbkrPaperProfile`: loopback host only,
  paper ports 4002/7497 only (live 4001/7496 refused), decimal client id,
  mode exactly `paper`. The offline
  `OfflineIbkrPaperContractDouble` in the same module is a contract-test
  double only (no network, no order capability) — it is not an IBKR adapter.
- **Verification (owner-run, names/profile only, no network in this step):**
  names-only check above must list exactly the four `IBKR_PAPER_*` names
  under `ibkr_paper` (and no other scope may gain them), then
  `PYTHONPATH=src .venv/bin/python -c "
  from pathlib import Path
  from advisorai.config import CredentialResolver, CredentialScope
  from advisorai.execution import IbkrPaperProfile
  r = CredentialResolver.from_env_file(Path('/mnt/c/projects/advisorai-v3/secrets.env'))
  p = IbkrPaperProfile.from_scoped_values(r.resolve(CredentialScope.IBKR_PAPER))
  print(p.host, p.port, p.client_id, p.mode)"`
  must print `127.0.0.1 4002 <client_id> paper`. First *network* proof still
  requires the pinned NautilusTrader IB adapter qualification: read-only
  account/position sync against the paper Gateway, then the I8 profile proof
  (routing, fill, fees, reconciliation, cancel/reject, restart with zero
  resubmissions). No such network proof exists yet.
- **Permissions:** paper account only; API read + paper trading for the
  admitted symbols (AAPL/SPY/TLT research set, then one long single-leg
  defined-risk option per the I8 options profile).
- **Cost:** paper account $0; optional realtime market-data subscriptions
  billed monthly if the owner elects them (check current bundle prices in
  Client Portal at signup; delayed-data qualification is $0).

## P5 — Alpaca Paper fallback (I8 alternative)

- **Credential/account type:** paper API key + secret from the Alpaca paper
  dashboard (separate from any live key).
- **Permissions:** paper trading + paper data only; no live account access.
- **Secure location:** **no names/scope exist yet** (same code-owned gap as
  P4; would need a reviewed `PAPER_VENUE_ALPACA`-style scope). Only pursue if
  IBKR qualification stalls — Alpaca research-feed access alone establishes
  no venue evidence (roadmap I8).
- **Verification:** none today; would be the I8 profile proof on Alpaca Paper.
- **Cost:** $0 (paper).

## P6 — Coinbase Exchange sandbox (rehearsal venue)

- **Credential/account type:** sandbox API key/secret for the Coinbase
  Exchange sandbox; adapter pins sandbox hosts and resolves
  `CredentialScope.PAPER_VENUE` (same shared names as P3).
- **Secure location:** `ADVISORAI_VENUE_*` in `secrets.env`, `PAPER_VENUE`
  scope — meaning P3 and P6 cannot both be live from one file at once;
  swap the pair deliberately per campaign and re-run the names-only check.
- **Verification (read-only, owner-run):**
  `scripts/smoke_coinbase_exchange_sandbox.py` (same env-gated,
  aggregate-only pattern as P3).
- **Cost:** $0.

## P7 — Deribit testnet (existing scope, empty keys)

- **Credential/account type:** Deribit testnet API key/secret + client id/secret.
- **Secure location:** `DERIBIT_API_KEY`, `DERIBIT_API_SECRET`,
  `DERIBIT_CLIENT_ID`, `DERIBIT_CLIENT_SECRET` under
  `PAPER_VENUE_DERIBIT`; `DERIBIT_TESTNET` under `DERIBIT_PUBLIC` (SET).
- **Verification:** names-only `available_names` for both scopes, then the
  connector's read-only smoke once a Deribit profile is admitted.
- **Cost:** $0 (testnet).

## P8 — SEC EDGAR identity (I5)

- **Credential/account type:** non-secret `SEC_USER_AGENT` string in SEC
  fair-access form (`AdvisorAI <owner contact email>`). Currently EMPTY, so
  `PUBLIC_DATA` resolves nothing.
- **Secure location:** `secrets.env` name `SEC_USER_AGENT`, scope
  `PUBLIC_DATA` (also carries `OPENALEX_MAILTO`, EMPTY).
- **Verification:** names-only check lists `SEC_USER_AGENT` under
  `public_data`; one read-only EDGAR submission fetch returns rows.
- **Cost:** $0.

## P9 — BLS / EIA keys (I5) — present, verify per provider

- **Credential/account type:** free registered API keys (BLS raises rate
  limits without one; EIA key required for its API).
- **Secure location:** `BLS_API_KEY` only in `BLS_PUBLIC_DATA`;
  `EIA_API_KEY` only in `EIA_PUBLIC_DATA` (one key per scope, so one
  provider's client can never see another's key). Both SET per inventory.
- **Verification (owner-run, one scope per run, sanitized one-line output):**
  `PYTHONPATH=src .venv/bin/python scripts/smoke_official_providers.py --provider bls --secrets /mnt/c/projects/advisorai-v3/secrets.env --reviewed-host <provider host>`
  and the same with `--provider eia`. BLS output always labels `keyed` vs
  `public` — a silent public fallback counts as a failed keyed check.
- **Cost:** $0.

## P10 — BEA key replacement (I5) — ROTATION REQUIRED

- **Finding:** `BEA_API_KEY` shows SET in the inventory, but the runbook
  (`docs/runbooks/credential-scopes.md`) records that a previously exposed
  BEA key is compromised and **must not be reused**; only an owner-issued
  replacement may be used after secure transfer. Treat the SET value as
  unusable until the owner confirms it is a freshly issued replacement —
  presence proves nothing here.
- **Owner action:** revoke/rotate the compromised key at bea.gov, issue a
  new BEA UserID key, and place it securely (below). Delete the old value
  from `secrets.env` in the same edit.
- **Secure location:** `BEA_API_KEY` under `BEA_PUBLIC_DATA` only.
- **Verification:** `scripts/smoke_official_providers.py --provider bea`
  (fails closed when the scope is empty; sanitized output only).
- **Cost:** $0.

## P11 — FRED/ALFRED (I5, optional) — authorization + scope gap

- `FRED_API_KEY` / `ALFRED_API_KEY` are known names but intentionally
  resolve in **no scope** ("disabled pending written authorization" —
  `advisorai/config/secrets.py`). EMPTY in inventory.
- **Owner action if FRED is required:** written authorization naming the
  FRED/ALFRED use, then a reviewed one-name scope (mirroring P9) before any
  free key (fredaccount.stlouisfed.org) is stored.
- **Cost:** $0. **Verification:** none until the scope exists.

## P12 — Hugging Face token (I4 model downloads)

- **Credential/account type:** read-only HF token (Settings → Access
  Tokens). Public Apache-2.0/MIT checkpoints download anonymously (the
  2026-12-10 size-blocked downloads did); a token only raises rate limits
  and is required for gated/private repos.
- **Secure location:** `HF_TOKEN` or `HUGGINGFACE_HUB_TOKEN` under
  `MODEL_REGISTRY`.
- **Verification:** names-only check, then a cached `snapshot_download`
  with `local_files_only` thereafter; never commit a token.
- **Cost:** $0.

## P13 — Prefect (I3) — only if Prefect Cloud is chosen

- **Credential/account type:** Prefect Cloud API key + workspace URL, or
  none for a self-hosted Prefect server.
- **Secure location:** `PREFECT_API_KEY`, `PREFECT_API_URL` under
  `MODEL_REGISTRY` (both EMPTY).
- **Verification:** names-only check; a durable research flow run recovers a
  failed task without duplicating records (roadmap I3).
- **Cost:** $0 free tier / self-host.

## P14 — Remaining scopes (only when their subsystem is admitted)

- **Event bus (`EVENT_BUS`):** `NATS_URL`, `NATS_USER`, `NATS_NKEY`,
  `NATS_CREDS_FILE` EMPTY; only `NATS_PASSWORD` SET — an unusable partial
  set. Needs the URL + user + auth method together (NKey or creds file
  preferred over password) before any consumer starts.
- **Archive (`ARCHIVE_RCLONE` SET partially; `ARCHIVE_AWS`, `ARCHIVE_AZURE`,
  `ARCHIVE_GOOGLE`, `ARCHIVE_OMNICLOUD` EMPTY):** rclone names are SET; the
  cloud backends need their own least-privilege keys scoped to the archive
  bucket only, in their own scope, if offsite archive is admitted.
- **Internal app (`INTERNAL_APP`):** `ADVISORAI_DASHBOARD_PASSWORD_HASH` and
  `ADVISORAI_DASHBOARD_TOTP_SECRET` EMPTY (subject/cookie flags SET). Owner
  generates the password hash + TOTP enrollment locally and stores only the
  resulting hash/secret — never a plaintext password anywhere.
- **Kalshi / Polymarket (`PAPER_VENUE_KALSHI`, `PAPER_VENUE_POLYMARKET`):**
  all EMPTY. Not on the I8 critical path (Binance + IBKR first); create
  paper/testnet credentials only when a profile is admitted.
- **W&B / MLflow (`MODEL_REGISTRY`):** `WANDB_API_KEY`,
  `MLFLOW_TRACKING_TOKEN` EMPTY — optional experiment-tracking destinations,
  $0 tiers; only if those backends are chosen.

## Not credentials — config the owner confirms alongside P1/P3

`ADVISORAI_LLM_PROVIDER` / `ADVISORAI_LLM_MODEL` / `ADVISORAI_LLM_BASE_URL`
and the `ADVISORAI_VENUE_*` identity names are SET per inventory. They are
non-secret but route-defining: the owner should confirm each names the
intended paper/testnet provider and model before any live/testnet run, since
the adapters fail closed on mismatches (`build_direct_gateway`,
`build_binance_spot_testnet_transport`) but cannot know intent.

## Standing rules

- One scope per process; never resolve `all` (the resolver rejects it).
- Rotation on any suspected exposure before reuse (see P10).
- Paper/testnet only: `SecretSettings` rejects live environment labels, and
  venue adapters pin paper/testnet hosts. A live credential must never be
  placed in `secrets.env` for these paths.
- Evidence never includes values: names-only diagnostics, sanitized smoke
  output, token/cost counts — nothing else.
