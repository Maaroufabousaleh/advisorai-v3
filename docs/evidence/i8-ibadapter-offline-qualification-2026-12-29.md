# I8-IBADAPTER offline qualification — evidence memo (2026-12-29)

Roadmap item `I8-IBADAPTER` (`docs/evidence/roadmap-gaps-inventory-2026-12-29.json`):

> Pinned NautilusTrader IB adapter qualification (offline contract double
> exists, transport fails closed by design) — next step: "One offline slice:
> qualify the pinned adapter surface against `OfflineIbkrPaperContractDouble`
> semantics (profile validation, identity mapping, fail-closed edges) with no
> network. Live qualification waits on I8-IBKR-ACCT."

Base: `origin/main` @ `672262d90f04ed10c9a8c224ef4f67bbe7272a34`, branch
`omp/i8-ibadapter`. Harness: `tests/execution/test_ibkr_adapter_qualification.py`.
No IBKR network connection, no credentials, no paper/live orders were used.

## Environment and pins

- Core layer: repo venv interpreter, `PYTHONPATH=<worktree>/src:<worktree>`.
- Pinned layer: sidecar venv `/tmp/omp-i8-ibsidecar` (outside the repo, not
  committed) installed from the package index only — no IBKR connection:

  | Package | Version | Source |
  |---|---|---|
  | `nautilus-trader` | `1.231.0` | `uv.lock` pin (pyproject `runtimes` extra `nautilus-trader>=1.231,<2`) |
  | `nautilus_ibapi` | `10.45.1` | pinned by nautilus-trader 1.231.0's `[ib]` extra metadata |
  | `defusedxml` | `0.7.1` | same `[ib]` extra |
  | `protobuf` | `5.29.6` | same `[ib]` extra |

Run: `pytest tests/execution/test_ibkr_adapter_qualification.py`
(with sidecar site-packages on `PYTHONPATH` for the pinned layer).

## Results

- With pinned `[ib]` extra: **14 passed** (8 core + 6 pinned).
- Core-CI simulation (no `[ib]` extra): **8 passed, 6 skipped** — the pinned
  tests skip-guard on `ibapi` absence and on any non-`1.231.0` nautilus version.
- Existing `tests/execution/test_ibkr_paper_profile.py` still passes unchanged.

## Contract points proven offline

Core layer (AdvisorAI OMS/venue contract doubles):

1. `OfflineIbkrPaperContractDouble` structurally satisfies `NativeTransport`
   and every transport method (`submit_order`, `query_order`,
   `list_open_orders`, `cancel_order`, `fetch_account_snapshot`) fails closed
   with `IbkrPaperContractDoubleError`; `network_enabled=False`,
   `order_capability=False`.
2. `NativeVenueAdapter(environment="live")` is refused; strict-venue mismatch
   and `max_submissions=0` are refused **before** any transport call
   (payloads empty, submission count 0).
3. Native payload identity mapping for an equity order is exact:
   `client_order_id` = OMS idempotency key, plus `order_id`, `symbol`
   (venue symbol), `side`, `quantity`, `order_type`, `price`, `time_in_force`.
   Rebasing the same idempotency key onto a different local order is refused.
4. Reconnect/open-order resolution: venue records resolve only via a bound
   `client_order_id`; orders absent from the latest venue snapshot are dropped
   (not retained); unknown client ids raise `NativeVenueProjectionError`
   instead of being guessed into local authority.
5. Ambiguous-ack semantics (OMS contract): injected ambiguous ack parks the
   order in `ambiguous_orders`, blocks re-route, and
   `reconcile_ambiguous` resolves to the single venue acknowledgement with no
   duplicate order; partial fills then record idempotently.
6. Contract-double failure through the OMS leaves the order `ROUTED` (never
   `ACKNOWLEDGED`), blocks resubmission, and stays blocked after an OMS
   restart over the same ledgers — zero resubmissions.
7. `PaperVenueAdapter` idempotent retry with the identical order returns the
   same acknowledgement; reusing the key for a changed order is refused.

Pinned layer (nautilus-trader 1.231.0 `[ib]`, pure surface only):

8. `IbkrPaperProfile` (4002 Gateway / 7497 TWS paper ports, loopback host,
   client id) maps verbatim onto both
   `InteractiveBrokersDataClientConfig` and `InteractiveBrokersExecClientConfig`
   (`ibg_host`/`ibg_port`/`ibg_client_id`).
9. Live port 4001 and live mode are refused by `IbkrPaperProfile` before any
   nautilus config is constructed (see gap G1 for why this gate is load-bearing).
10. Exec-config defaults: `fetch_all_open_orders=False` (open-order visibility
    scoped to the configured client id), `account_id=None`.
11. Equity identity (AAPL/SPY/TLT): `IBContract(localSymbol)` →
    `InstrumentId` simplified `AAPL.IBKR` / raw `AAPL=STK.IBKR`; back-conversion
    preserves `secType`+`localSymbol`. Option identity: OCC-style
    `localSymbol` encodes expiry/strike/right in the InstrumentId string.
12. Venue order id anchoring: with a permId, `get_venue_order_id` returns
    `PERM-<permId>` stably across local order ids; with permId 0 it falls back
    to the session-local order id.

## Gaps found in the pinned surface (characterized, not waived)

- **G1 — nautilus config accepts live ports.** `InteractiveBrokersExecClientConfig(ibg_port=4001)`
  constructs fine. The only live-port/live-mode refusal is AdvisorAI's
  `IbkrPaperProfile`. Any future IB wiring MUST construct nautilus configs
  exclusively from a validated profile (the harness's `_ib_configs` pattern).
- **G2 — identity round-trip is lossy.** Simplified back-conversion returns
  blank `symbol` for equities and does not restore option `strike`/`right`/
  expiry into `IBContract` fields (they survive only inside the encoded
  `localSymbol`) unless contract details are supplied (an entitled Gateway
  call — residual R5). A transport must not assume lossless round-trip.
- **G3 — ambiguous defaults.** Bare pinned configs carry `ibg_port=None`
  ("paper/live defaults" resolved elsewhere) and `account_id=None`
  (falls back to `TWS_ACCOUNT`/Gateway login). Neither may be inherited
  silently.
- **G4 — lockfile gap.** The locked environment cannot import the IB adapter
  at all: `nautilus_trader.adapters.interactive_brokers.config` raises
  `ModuleNotFoundError: ibapi`. `pyproject.toml` declares `nautilus-trader`
  without the `[ib]` extra and `uv.lock` therefore lacks `nautilus-ibapi`,
  `defusedxml`, `protobuf` ib pins. Required follow-up (separate slice):
  declare `nautilus-trader[ib]>=1.231,<2` in `runtimes` and relock, after
  which the 6 pinned tests run in CI instead of skip-guarding.

## Residuals requiring the owner paper account (I8-IBKR-ACCT / I8-EQUITY / I8-OPTIONS)

Everything below is **not** proven offline and must not be read as qualified:

- **R1** IB Gateway/TWS paper login + 2FA session (owner-only; never in
  `secrets.env`); socket connect to 127.0.0.1:4002/7497 with the four
  non-secret `IBKR_PAPER_*` values.
- **R2** `account_id`/`TWS_ACCOUNT` alignment with the logged-in Gateway account.
- **R3** Client-id collision handling on reconnect (IB error 326 fallback band
  described in pinned config docs) and its open-order visibility consequences.
- **R4** Market-data entitlement: pinned default `REALTIME` vs paid/delayed
  (`DELAYED_FROZEN`) subscriptions for the paper account.
- **R5** Contract-details discovery for AAPL/SPY/TLT and listed options
  (strike/right/multiplier/tick, expiry) — also the missing input for G2.
- **R6** Real order lifecycle in the pinned exec client: submit → ack → fill /
  partial fill → cancel/reject, and mapping transport "response lost" onto
  AdvisorAI `AmbiguousAcknowledgement` (the OMS only reconciles that type;
  other transport errors propagate and leave the order `ROUTED`, proven in #6).
- **R7** permId stability across actual Gateway reconnects (only the pure
  `get_venue_order_id` function is proven, #12).
- **R8** Fees/commissions, account/position reconciliation against ledger,
  corporate-action accounting, market-calendar handling (`I8-EQUITY`).
- **R9** Options expiry/exercise/assignment records and a demonstrated
  close-or-manage path (`I8-OPTIONS`).

## Verdict

The offline slice passes for the twelve enumerated contract points. The
pinned IB adapter is **not** qualified for paper trading: I8 remains OPEN
pending G4's lockfile follow-up and the owner-account residuals R1–R9.
