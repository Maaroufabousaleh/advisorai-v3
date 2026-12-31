# AdvisorAI V3 — Native-first integration and capability delivery roadmap

**Updated:** 2026-12-31. The board records outstanding native demonstrations.

**Scope:** Deliver the full paper workstation through direct use of the selected upstream engines.

**Primary references:** [Authoritative architecture](../../advisorai-federated-multi-agent-quant-architecture-v3.md), [Alpha Team](../../advisorai-v3-alpha-team-plan.md), [technology register](../reference/technology-decision-register.md), [PAPER-V1 tracker](../../AdvisorAI_Paper_Readiness_Tracker.md).

## Product success criterion

An owner starts an AdvisorAI session and the actual selected open-source engines ingest legally accessible point-in-time market/research evidence, produce versioned model and agent outputs, identify and independently test strategies, approve only explicitly reviewed paper strategies, route eligible paper orders through deterministic safety and the real execution engine, reconcile venue state, measure outcomes, remember failures and successes, and recover or stop without unsafe orders. The full workstation includes U.S. stock and ETF research, listed U.S. equity/ETF options, and crypto spot, with separately qualified fake-funds profiles. It supports on-demand research reading and an owner-started agent trader, with paper scope and strategy approvals enforced by AdvisorAI.

This is a **delivery sequence**, not a reset of the historical Phase 0–10 gates, the PAPER-V1 P01–P10 records, or existing evidence. Those remain historical/operational qualification records. The integration milestones I1–I9 below define **what must actually work** and take priority for new feature implementation. An existing component can be reused without rewriting it.

## What the owner must be able to do

| Workflow | Full-product acceptance |
| --- | --- |
| Read research | Query by ticker, stable instrument or underlying, topic, and as-of date. Retrieve permitted papers, author implementations, SEC filings and issuer releases with links, timestamps, and source-grounded summaries for U.S. and supported international equities, U.S. options and crypto. Resolve renamed and inactive instruments in historical queries. Show coverage and access gaps, with a link or authorized import path for unavailable full text. |
| Browse market inputs | Search the documented U.S. stock/ETF universe and view available price history, filings, corporate actions, macro releases and options chains. Options results include underlying, expiry, strike, put/call, multiplier, quotes, and data timestamps. Crypto results include venue-specific spot instruments, fees, and market data. Publish coverage by market, instrument, dataset, history, entitlement and freshness. AAPL/SPY/TLT and BTC/ETH are acceptance anchors for the first paths. Broad coverage requires a separate universe report with matched, missing and entitled counts. |
| Start an agent trader | Start from the same owner session used for research. The PydanticAI evidence council and typed Decision Model produce source-linked proposals or abstentions. An explicitly approved paper strategy may translate allowed proposals into portfolio targets. The deterministic Portfolio Constructor, RiskKernel, OMS, and native NautilusTrader route handle eligible intents and reconcile fills. The operator can inspect the evidence, proposal, veto, order, fill, costs and outcome together, and can halt the session. |
| Operate the dashboard | Use the [professional operator dashboard](secure-operator-dashboard.md) for a source-linked overview, reconciled portfolio and P&L, orders and fills, risk, news and events, research/model evidence, plus a Markets & OpenBB workspace. Follow every account number back to the underlying paper ledger or market snapshot. |
| Compare tools | Run the named OSS capabilities from AdvisorAI with documented commands and typed results. Record the exact upstream revision, owner, access terms, resource cost and runnable acceptance evidence for each selected integration. Use the register for scoped trials and references, and promote individual capabilities through their own tests. |

Global coverage expands by qualified market and data entitlement. For U.S. equities, freeze a reference listing universe and report discovery and data coverage by exchange and security type, including dated inactive records where licensed. Each source in the [equity plan](equity-data-and-research-integrations.md), [provider docs](../providers/read-only-integrations.md) and [technology register](../reference/technology-decision-register.md) gets a documented outcome in the coverage inventory. Sources with equivalent upstream data retain their provenance and get a specific cross-check or fallback job.

## Private-use licensing scope

Apply the [private-use development policy](../compliance/license-audit.md#current-private-use-development-policy)
and root agent instructions. AdvisorAI is an owner-operated private
workstation; hypothetical distribution or commercial-product clearance must
not block a permitted local integration or research trial. Non-commercial,
research-only, and copyleft labels are not automatic rejection criteria. Check
the actual terms for the intended activity, record the permitted scope, and
keep restricted assets local. Preserve security, data entitlements, resource
budgets, and all admission gates.

Historically DEFERRED research candidates blocked only by distribution
concerns may be reopened within their actual permitted scope; real use
restrictions and compute/download budgets still need separate resolution. For
example, the TimesFM non-commercial weights label alone is not a reason to
skip a permitted private research benchmark: confirm the intended benchmark is
permitted, resolve its resource budget separately, and report quality
independently of licensing. This does not permit profit-seeking trading or
redistribution of those weights, and existing research results remain
research-only.

## Non-negotiable development rules

1. **Real upstream first.** Call the installed, version-pinned upstream library/engine for its designated job. A wrapper, available import, injected test runner, mock, synthetic UI or home-built equivalent cannot close that integration milestone. Keep mocks for fault unit tests only; the gate additionally requires a real native execution trace.
2. **No intermediary web stack or toy engine.** Do not build a temporary REST backend, distributed orchestrator, substitute backtester, generic agent framework, or unrelated dashboard to demonstrate a library. Invoke the upstream engine in-process or through its documented native worker/CLI. An API/UI is delivered only when it serves the actual running system.
3. **Deliver an observable result each phase.** Each milestone has an executable demonstration, native call evidence, deterministic acceptance checks where applicable, negative tests, measured resources/costs and a copyable operator command. Propose small scripts/tests that invoke the upstream library; never replace its logic.
4. **One owner per authoritative concern.** NautilusTrader is the selected event/replay/execution engine; AdvisorAI's deterministic RiskKernel vetoes risk and its ledger remains canonical for approved intent/order/reconciliation truth. Map event/order identities explicitly; no parallel autonomous broker engines or double bookings. PydanticAI owns typed agent execution, Prefect durable research workflows, Hamilton feature dependencies, and DuckDB/Parquet/SQLite data truth.
5. **Integration is not trading authorization.** A selected library is core even before it passes tests, but paper-market authority is profile-specific and strategy-specific. An unqualified adapter cannot submit orders. Historical evaluations cannot be relabeled as forward results. Live capital remains prohibited without separate approval.
6. **Core versus optional is explicit.** Core tools must be implemented in the roadmap. Supplementary external tools receive a named capability/acceptance test; those without incremental value may be deferred, but a narrow BTC/ETH V3-Core profile must never be mistaken for the entire product.
7. **Keep workstation feasibility honest.** Record peak RSS/VRAM, runtime, model load/unload, API usage, and disk use on the target 16 GB RAM / RTX 4060 8 GB WSL2 host. No assumption that all GPU models run together. Scheduled jobs run inside owner sessions unless a separate operating profile is approved.
8. **No fictitious passing status.** The status table is updated only with exact PR, commit, environment, input hashes, native upstream class/function, logs, artifacts, and reviewer verdict. Missing evidence = OPEN or BLOCKED, not DONE.

## How to read status and verify a phase

- **OPEN** = the required native demonstration/acceptance evidence is not yet recorded.
- **IN PROGRESS** = implementation exists or runs, but at least one mandatory test/evidence is missing.
- **PASS (INTEGRATION)** = every listed technical acceptance criterion has exact native upstream execution evidence on a pinned revision.
- **PAPER ADMITTED** = separate strategy, broker/account, risk, data and integrated-paper admission completed under the existing PAPER-V1 or later policies. An integration PASS never implies this.
- **BLOCKED** = a named prerequisite prevents the specific native demonstration; record the blocker and next action.

For each phase, a reviewed PR must include: upstream repository and exact installed version/commit; pinned configuration; dependency/license/weight/feed checks; relevant code paths; actual command and exit status; manifest and raw/sanitized logs; source/snapshot/commit/config hashes; expected versus actual assertions; positive and negative test reports; performance measurements; explicit remaining work and reviewer decision. Store evidence outside tracked source under an immutable local artifacts root, for example artifacts/native-delivery/I1/<run-id>/; only its manifest/hash and allowed summary are committed. This is a **proposed naming convention**, not a claim that the path or CLI exists now.

Suggested direct acceptance test namespace to create as the implementation progresses: tests/native_delivery/test_i1_nautilus.py through test_i9_integrated_paper.py. These tests are **specifications to implement**, not existing runnable tests. Each test must use the real upstream code for its named functionality. Do not mark a stage PASS merely because tests are named correctly.

## One-screen delivery board

| Phase | Owner/capability | Demo you must be able to run | Status on 2026-11-23 |
| --- | --- | --- | --- |
| **I1 — NautilusTrader** | Actual native replay and paper execution, joined to RiskKernel/OMS | One real upstream engine backtest on a frozen BTC/ETH snapshot; one bounded, authorized paper-venue lifecycle through the selected native route | **IN PROGRESS** — real NautilusTrader 1.231.0 `BacktestEngine` replay slice demonstrated and reconciled to OMS/ledger (2026-12-10, see I1 evidence below); authorized paper-venue lifecycle (I1.5) still open |
| **I2 — PydanticAI** | Real PydanticAI/Graph evidence council | Real model-backed specialist runs and a typed, auditable proposal with disagreement and abstention | **PASS (INTEGRATION)** — aggregate record: **live** I2.1 (attempt-4 council: 4/4 real `pydantic_ai.Agent` specialists typed-validated via the free-first gateway, resolved dated model ids/providers/tokens/`finish_reason`/latencies recorded, US$0.00 billed) and I2.5 (gate passed → typed LONG proposal; attempts 1–3 auditable live ABSTAINs preserved); I2.3 live-partial in attempts 1–3 (retained abstentions/oppose) **completed live in attempt 4** (skeptic oppose retained as non-supporting evidence, supporting 3/4, gate LONG). **Offline legs (already PASS-marked in the I2 evidence note below):** I2.2 syndication/source-family dedup tests and I2.4 revoked-tool/injection/malformed-timeout legs (attempt 4 also live-exercised `http_429` rotation + dated-alias zero-cost verdicts, $0, zero trading writes). Integration PASS is not PAPER ADMITTED. See I2 evidence notes below and [`i2-real-council-evidence-2026-12-11.md`](i2-real-council-evidence-2026-12-11.md) attempts 1–4 |
| **I3 — Prefect + Hamilton** | Native durable research flows and feature DAG | Native Prefect run recovers a failed research task; native Hamilton graph computes PIT features | **PASS (INTEGRATION)** — precisely: ephemeral retry recovery, synthetic persistent-server stop/restart, AND combined persistent-server + real SEC snapshot flow are each demonstrated (`test_i3_prefect_hamilton.py` 4 + `test_i3_prefect_server.py` 1 + `test_i3_sec_snapshot_flow.py` 4 passed); server-stop recovery is an external resume run (Prefect retries are client-driven), not an in-process retry across a dead server; integration PASS is not PAPER ADMITTED |
| **I4 — Model fabric + gateway** | Actual inference from frozen reference models | Real inference from selected Chronos, TTM-R2, Kronos, LightGBM, FinBERT-family models; measured routing and fallbacks into evidence | **IN PROGRESS** — real LightGBM + Chronos-2-small + TTM-R2 + Kronos-small + FinBERT-minilm inference on frozen SYNTHETIC inputs vs baselines demonstrated 2026-12-10 (see I4 evidence); gateway/OpenAI route still missing (no credentials, not faked) |
| **I5 — Data and event intelligence** | Real qualified market, filings and macro data | BTC/ETH source lineage plus equity/ETF/filing/action/macro PIT snapshots with exact-source provenance | **OPEN** — data lake, collector contracts and partial real feeds exist; first real bounded SEC EDGAR PIT snapshot delivered 2026-12-10 (AAPL 10-K/10-Q chain, 12 filings, hash-pinned manifest in `docs/evidence/i5-sec-edgar-aapl-manifest.json`), alongside it, a real bounded SEC company-facts PIT snapshot delivered 2026-12-10 (AAPL `us-gaap/Assets` USD, 16 facts, acceptance-joined, hash-pinned manifest in `docs/evidence/i5-sec-facts-aapl-assets-manifest.json`), and a second-issuer bounded SEC company-facts PIT snapshot delivered 2026-12-29 (MSFT `us-gaap/Assets` USD, CIK 0000789019, 16 facts, 0 acceptance fallbacks, hash-pinned manifest in `docs/evidence/i5-sec-facts-msft-assets-manifest.json`), and a second-issuer bounded SEC EDGAR submissions-chain PIT snapshot delivered 2026-12-29 (MSFT 10-K/10-Q chain, CIK 0000789019, 12 filings, 0 acceptance fallbacks, hash-pinned manifest in `docs/evidence/i5-sec-edgar-msft-manifest.json`), and a third-issuer bounded SEC company-facts PIT snapshot delivered 2026-12-29 (AMZN `us-gaap/Assets` USD, CIK 0001018724, 16 facts, 0 acceptance fallbacks, hash-pinned manifest in `docs/evidence/i5-sec-facts-amzn-assets-manifest.json`), and a third-issuer bounded SEC EDGAR submissions-chain PIT snapshot delivered 2026-12-29 (AMZN 10-K/10-Q chain, CIK 0001018724, 12 filings, 0 acceptance fallbacks, hash-pinned manifest in `docs/evidence/i5-sec-edgar-amzn-manifest.json`), and a fourth-issuer bounded SEC company-facts PIT snapshot delivered 2026-12-29 (NVDA `us-gaap/Assets` USD, CIK 0001045810, 16 facts, 0 acceptance fallbacks, hash-pinned manifest in `docs/evidence/i5-sec-facts-nvda-assets-manifest.json`), and a fourth-issuer bounded SEC EDGAR submissions-chain PIT snapshot delivered 2026-12-29 (NVDA 10-K/10-Q chain, CIK 0001045810, 12 filings, 0 acceptance fallbacks, hash-pinned manifest in `docs/evidence/i5-sec-edgar-nvda-manifest.json`), and a fifth-issuer bounded SEC company-facts PIT snapshot delivered 2026-12-29 (META `us-gaap/Assets` USD, CIK 0001326801, 16 facts, 0 acceptance fallbacks, hash-pinned manifest in `docs/evidence/i5-sec-facts-meta-assets-manifest.json`), and a fifth-issuer bounded SEC EDGAR submissions-chain PIT snapshot delivered 2026-12-29 (META 10-K/10-Q chain, CIK 0001326801, 10 filings, 0 acceptance fallbacks, hash-pinned manifest in `docs/evidence/i5-sec-edgar-meta-manifest.json`). BTC/ETH lineage, SPY/TLT bars, corporate-action fixture, FRED/ALFRED vintage snapshot (blocked: `ALFRED_API_KEY` required, none in agent env), secondary-feed comparison and OpenBB V5 endpoint still open |
| **I6 — Hermes + Research Brain** | Real sandboxed builder/research worker and durable experiment memory | Paper → sourced hypothesis → code candidate → independent test → stored accepted/rejected result | **OPEN** — bounded non-Hermes cycle demonstrated (`tests/native_delivery/test_i6_research_brain.py`: citation-only Scout intake → linked hypothesis → versioned DSL candidates → DSL replay vs momentum baseline on labeled synthetic fixture → accepted+rejected records retrievable, rerun/kill-resume idempotent); native harness builder loop also demonstrated (`tests/native_delivery/test_i6_hermes.py`: same Scout→registry joins with candidate emitted by sandboxed Skill-Foundry worker behind Phase 8 gate, escape probes fail closed); **upstream Hermes Agent was not run and Phase 8 is not admitted** — see I6 evidence notes below |
### RD-Agent spike evidence (2026-12-10) — DEFER; discovery loop blocked on credentials

**Verdict: DEFER (framework-vs-strategy separated).** Full memo:
[rdagent-spike-verdict-2026-12-10.md](rdagent-spike-verdict-2026-12-10.md);
preregistration (before candidate runs):
[rdagent-spike-preregistration-2026-12-10.md](rdagent-spike-preregistration-2026-12-10.md).
Real install measured: `rdagent==1.0.0` (MIT, Python >=3.10; well-tested
3.10/3.11) into isolated `/tmp/rdagent-spike-venv` (Python 3.11.15) =
**1.6 GiB** (1.7 GiB after the pandas fix below); dry-run vs the shared
`/tmp/i7-clean` Qlib venv would install 189 packages and downgrade its
pinned mlflow 3.18.1 → 3.18.0, so i7-clean was **not** mutated. Core loop
(hypothesis generation, CoSTEER coding, code/format/value/final
evaluators, summarizer) requires credentialed LiteLLM chat + embedding
models — defaults `gpt-4-turbo` / `text-embedding-3-small` with empty
key; a $0 probe failed `Missing credentials` after 10 retries, no paid
call made, no secret sourced. Second blocker: fresh-resolved
`pandas==3.1.2` breaks `QlibFactorRunner` import (pandarallel skew);
pinning `pandas==2.2.3` in the spike venv fixes it (deviation logged in
the memo). Credential-free slice ran for real on the preregistered
labeled SYNTHETIC fixture (16 candidates, search/step split with 1-day
purge, 5 bps/unit turnover, compounded): RD-Agent's six non-LLM
evaluators + `deduplicate_new_factors` matched the manual loop's
selection and step result exactly (`px_dev_ma20`, step net +45.96%) at
~3× wall-clock (18–21 s vs 6.1–6.6 s; peak RSS ~543–551 MiB both, two
runs deterministic). That validates plumbing only — RD-Agent discovery
quality is **untested**, not rejected. Revisit only via the memo's
bounded credentialed proposal (≤20 proposals, owner-capped spend,
withheld final window, Nautilus replay). Logged as
NR-2026-12-10-03. I7 status unchanged (OPEN). RD-Agent **DEFERRED** 2026-12-10 (core loop needs credentialed LLM chat+embedding; credential-free slice matched the manual loop at ~3x wall-clock — see RD-Agent evidence below); TradingAgents, Optuna and Nautilus replay of any finalist are still outstanding (see I7 evidence below) |
| **I8 — Multi-asset paper trading** | U.S. stocks, ETFs and listed options, plus crypto spot | Auditable research and separate order/fill/reconciliation evidence for equity, options, and crypto paper profiles | **OPEN** — equity research and fixtures exist. IBKR code-side preparation added 2026-12-10 (packet P4): `IBKR_PAPER` credential scope (four non-secret names only), paper-only profile validation (loopback host, paper ports 4002/7497, mode exactly `paper`; live ports/mode/hosts refused fail-closed), and an offline adapter-contract test double with no order capability (`advisorai/execution/ibkr_paper.py`). No IBKR network call, account, or order exists yet — stock and options routes still need the owner's paper account (exact steps in credential-gaps P4) and pinned-adapter qualification. |
| **I9 — Autonomous integrated paper workstation** | Whole native pipeline, supervision, outcome feedback | Operator starts session; approved strategy drives paper decision/orders/reconciliation; recovery and research outcomes survive restart | **IN PROGRESS** — traceable integrated smoke run demonstrated 2026-12-10 (`scripts/run_i9_e2e.py`, `tests/native_delivery/test_i9_integrated.py`, stage-4 on merged main incl. #255/#256/#257): real-data path SEC PIT → Hamilton → production `pit_features_packet_source` → PydanticAI FunctionModel council LONG + ABSTAIN → Hermes DSL candidate REJECTED (0.5714) → production replay gate typed no-trade; **plus clearly-labeled synthetic ACCEPTED scenario** (DSL ACCEPT via same scoring/gate code) flowing gate → CVXPY optimizer → cost-aware production sizing → RiskKernel → real Nautilus fill (1.4136 BTC, fee-bearing) → reconciliation → registry, with ID traceability; in-process interrupt-after-sizing fault leg resumes idempotently with zero duplicates. Shorter smoke test only (I9 test 1 preparation), not a 5–8h session, not PAPER ADMITTED. **Stage 5 (2026-12-11): virtual-clock 8h session DONE** (`SYNTHETIC_VIRTUAL_CLOCK_NOT_REAL_DURATION`, `tests/native_delivery/test_i9_stage5_virtual_session.py`): 8 sustained hourly cycles with per-cycle reconciliation and clean stop in seconds of wall time, T+3h fault halts UNCLEAN operator-visibly; real-duration pinned session still pending. Still missing: live LLM, venue/stock/options profiles, qualified-panel accepted candidate, OS-kill/restart & dashboard proofs, forward outcomes. See I9 presentation below. |

No percentage of project completeness should be inferred from the number of passed milestones. The current evidence snapshots are not newly executed audit results.

## I1 — NautilusTrader: direct engine first

**Goal:** Use NautilusTrader's actual event engine for historical replay and its selected execution client for paper routing. The existing deterministic replay remains a comparison and fault-test path.

**Use existing code:** reuse the paper venue/OMS, account ledger, RiskKernel and
PIT data lake. Start by checking the repository lock for NautilusTrader
`1.231.0` and match the Python runtime and native APIs to that release. Record a
version change explicitly if necessary. Use `BacktestEngine` or
`BacktestNode` from the pinned release and record the actual import, engine
invocation and configured execution client in the acceptance manifest. A
native replay can be delivered first. I1 stays open until the native paper
route passes. Use source/API documentation for the pinned release. The
latest upstream tutorials may target a different major version.

**First implementation PR:** Add one direct, credential-free replay command
and its acceptance test using the real `BacktestEngine` or `BacktestNode`.
Load one frozen, licensed BTCUSDT market slice from the PIT lake/catalog,
produce at least one native engine fill, and reconcile its cash, positions
and fees with the AdvisorAI ledger. Run it twice and include the command,
engine type, input hash, per-run economic totals, host measurements, and
discrepancy test. Use the frozen market slice or report exactly which
entitlement or artifact is missing. Build I2 once this slice is runnable.
External credentials and venue writes belong to the independent paper slice.

**Required executable demonstration:**
1. Run a native NautilusTrader backtest using a pinned, nonempty historical BTCUSDT (and then ETHUSDT) dataset loaded from AdvisorAI's PIT-safe lake/catalog. Show the actual upstream engine object, event counts, generated orders, genuine engine fills, position changes, fees and P&L. At least one trade must occur in the controlled example.
2. Run the identical snapshot, strategy version, start equity, instrument definition and cost model twice. Economic outputs, instrument/order count, signed fills/quantities, final cash, positions and P&L must match within documented numerical precision. Random run IDs need not match.
3. Verify independent cash/position/fee/mark accounting against AdvisorAI's ledger and detect intentional disagreement. Prevent duplicate submissions or double-application of a fill when the same event is presented twice.
4. Prove one risk-rejected trade leads to **zero** venue submissions. Kill-switch and stale-input scenarios also produce zero submissions; a deliberate late bar must never influence an earlier decision.
5. With explicitly authorized fake-funds credentials, prove a bounded lifecycle through the native engine and approved paper venue. Record at least one venue-generated fill, exact cash, position and fee reconciliation, cancel or rejection handling, and restart with zero resubmissions. Acknowledgement or cancellation alone is route progress. If the pinned upstream version lacks the required Binance Spot Testnet mode, record the exact gap and qualify a narrow native execution client adapter or a separately approved alternate venue.
6. Supply one copyable direct invocation command plus a manifest proving the invoked upstream engine and venue pathway.

**PASS:** I1.1–I1.6 above have evidence on the reviewed code and profile
configuration, with zero unresolved accounting discrepancies, duplicate
orders or unauthorized writes. The manifest must identify the native
engine and the actual venue execution route. A replay-only result can
close I1.1–I1.4, with I1.5 still open until an authorized venue run passes.
Operational approval is recorded per profile in its admission record.

**I1 evidence — 2026-12-10 (replay slice I1.1–I1.4; I1.5 remains open):**

- **Now works:** `PYTHONPATH=src .venv/bin/python scripts/run_i1_nautilus_backtest.py --snapshot-dir <qualified-snapshot> --work-dir <evidence-dir>` runs the pinned upstream `nautilus_trader.backtest.engine.BacktestEngine` (SimulatedExchange BINANCE, NETTING/CASH, BestPriceFillModel, 0.1% taker fee) over the last 60 bars (2026-08-02..2026-09-30) of the qualified BTCUSDT snapshot (`bars_sha256=1ee07b5b…10e53dce`, 3332 bars), twice, and joins the fills to `OrderManager` + `AccountLedger`. Tests: `tests/native_delivery/test_i1_nautilus.py` (3 tests).
- **Acceptance (observed):** version 1.231.0; 60 bars processed; buy 0.01 BTC @ 63479.99 (fee 0.63479990 USDT, trade `T-4835bff4ed2404d6-045`) and sell 0.01 @ 77225.70 (fee 0.77225700, trade `T-19da177726dd4d38-166`); engine cash = independent expectation = ledger cash = 100136.05004310 USDT from 100000; final BTC 0; fees 1.40705690 USDT; second run fills/cash identical; re-presented fill (`venue_fill_id=nautilus:<trade_id>`) leaves cash unchanged; OMS orders `reconciled`. Negative test (`max_order_notional=1`): both planned orders risk-rejected, zero engine submissions, zero fills, cash unchanged, OMS `rejected`. First cold run ≈35.5 s wall, peak RSS ≈505 MB on this host (warm test suite ≈21 s).
- **Lifecycle variants — 2026-12-10 (I1.5 simulated-exchange slice; venue route still open):** `tests/native_delivery/test_i15_lifecycle.py` (4 tests). Kill-switch tripped and stale-marker gates: both planned orders refused by `RiskKernel.check_order`, zero engine submissions, zero fills, engine/ledger cash unchanged at 100000 USDT, OMS `rejected`. Restart: fresh `OrderManager`/`AccountLedger` hydrated from the same SQLite ledger recover both orders (`reconciled`), both fills (`nautilus:T-…`) and cash 100136.0500431000 USDT; replaying the identical planned commands into a fresh `BacktestEngine` instance submits nothing (gate refuses already-filled ClientOrderIds), creates no fills, and leaves the ledger unchanged. ETHUSDT: the same harness (`symbol="ETHUSDT"`) runs a labeled 60-bar FIXTURE slice to cash-exact reconciliation; no qualified ETHUSDT snapshot is materialized in this environment, so qualified ETH data remains missing.
- **Still missing:** I1.5 authorized fake-funds paper-venue lifecycle through a native execution client (no credentials used here; the simulated exchange is replay/restart evidence only, not a venue route, and restart persistence is the AdvisorAI ledger's — the `BacktestEngine` itself is ephemeral by design); venue-side restart/resubmission proof. Owner: I1.
- **Next deliverable:** one bounded authorized paper-venue lifecycle (Binance Spot Testnet or qualified alternate) through the native route with cancel/reject handling and restart reconciliation, joined to the same OMS/ledger semantics.
- **ETHUSDT leg — 2026-12-29 (I1.1 ETHUSDT slice delivered; I1.5 venue route still open):** qualified ETHUSDT snapshot built via the same Binance public archive path as BTCUSDT (3332 gapless UTC-day bars 2017-08-17..2026-09-30, `bars_sha256=e0598098…3ab67`, qualifier `QUALIFIED` at 2026-10-01 cutoff; BTCUSDT-default qualifier rejects it fail-closed) and run through `scripts/run_i1_nautilus_backtest.py --symbol ETHUSDT` twice: buy 0.01 ETH @ 1879.81 / sell 0.01 @ 2516.43, engine = expectation = ledger cash 100006.32223760 USDT, final ETH 0, fees 0.0439624 USDT, zero discrepancies, duplicate fill unchanged, OMS `reconciled`. Evidence: `docs/evidence/i1-ethusdt-2026-12-29.md` (+ machine-readable `.json`). Replay/slice evidence only — no venue route, no I1 PASS claim.

Primary code requiring repair: [nautilus wrapper](../../src/advisorai/execution/nautilus.py), [native event replay](../../src/advisorai/execution/events.py), [paper runtime](../../src/advisorai/runtime/paper.py), [replay test](../../tests/execution/test_cross_engine_replay.py).

## I2 — PydanticAI / Pydantic Graph: real specialist agents

**Goal:** Real model-backed specialist agents exchange source-linked, structured evidence under the existing EvidenceGraph and portfolio-risk boundary.

**Demo:** on one frozen market/news/financial evidence packet, run at least three distinct real PydanticAI agents: Data Verifier, Technical/Quant Analyst, and Skeptic. Use PydanticAI Agent, registered tool calls and typed output validation. Add the other planned council roles through the same path. Implement Pydantic Graph transitions where stateful analysis/dissent demands them; do not write a second graph framework.

**Tests:**
1. Capture native agent invocation and model identity, prompt/tool versions, retrieval sources, timestamps, token/cost budget, typed Evidence/AgentRun and dissent artifacts. At least one actual upstream model call is required; no canned evidence passes the gate.
2. Prove that syndicated/repeated evidence does not fake source independence; two derived summaries of one publisher count as one source family.
3. Present contradictory sources and a skeptic objection; disagreement must be retained, not silently averaged away.
4. Revoke one tool, inject malicious text requesting an order or credential, and force a timeout/malformed typed reply. Verify denied tools and zero OMS/RiskKernel mutation, with explicit missing evidence or abstention.
5. Produce a valid typed DecisionProposal when evidence is sufficient, or an auditable ABSTAIN when not. A decision proposal is not an order.

**PASS:** I2.1–I2.5 above record at least three native agent roles,
a verified model request, source-family deduplication, retained dissent,
safe handling of denied tools and invalid responses, and a valid typed
decision or abstention. There must be zero trading-state writes from the
agent path.

**Evidence note (2026-12-10, branch `omp/i2-pydantic`, IN PROGRESS — not PASS):**

- **Now works:** `run_pydantic_council` in `src/advisorai/agents/pydantic_council.py` runs real `pydantic_ai.Agent` executions (pydantic-ai 2.24.0, pinned `runtimes` extra) for four roles (`data_verifier`, `technical_flow`, `skeptic_base_rate`, `risk_opportunity`) on a frozen packet: registered `lookup_source@v1` tool call inside the agent loop, typed `SpecialistOutput` validation with retries, then `EvidenceCouncil.run_wave` → `EvidenceGraph.gate` → `DecisionProposal` (LONG when the gate passes with ≥2 supporting roles; typed ABSTAIN otherwise). Copyable check: `PYTHONPATH=src .venv/bin/python -m pytest tests/native_delivery/test_i2_pydanticai.py -q` (observed: 5 passed in this PR; excerpt `pydantic_ai_version=2.24.0 gate_passed=True stance=long disagreement=('skeptic_base_rate: …45%…',)`).
- **Acceptance:** I2.2 syndication discount PASS (test); I2.3 retained dissent PASS; I2.4 revoked-tool/malformed/timeout → explicit abstention with no evidence PASS, injection text cannot enter claims or create an order PASS; I2.5 typed proposal/abstain PASS; I2.1 **partial** — native invocation, model identity (`function_model_local_deterministic:<role>`), prompt/tool versions, timestamps and AgentRun token/latency fields captured, but the model is the deterministic local `FunctionModel`, **not** a live LLM.
- **Still missing:** the exact missing piece for an I2 PASS is one credentialed live provider model call (provider/model route loaded via CredentialResolver; never `secrets.env`) executed through the same `Agent` path, recorded with real token/cost usage. Owner: I2/I4 model-fabric qualification. No live order/RiskKernel state is written by this path (proposal only).
- **Next deliverable:** rerun the same four-role council with a live provider `Model` behind `run_pydantic_council` and record the verified model request + token/cost in the trace; only then may I2.1 be marked PASS.
- **Links:** code `src/advisorai/agents/pydantic_council.py`; tests `tests/native_delivery/test_i2_pydanticai.py`; upstream docs https://ai.pydantic.dev/ (pydantic-ai 2.24.0).
- **Real-model smoke attempt (2026-12-11, branch `omp/i2-smoke`, ONE specialist call — not a council PASS):** `scripts/run_i2_smoke.py` ran a single `data_verifier` PydanticAI `Agent` (no tool leg, `retries=0`) through the existing `build_direct_gateway` adapter on the already-configured `DIRECT_LLM` route (`ADVISORAI_LLM_API_KEY` via `CredentialResolver`, one scope; synthetic PUBLIC packet only; one network attempt, 90s budget). Outcome: **typed failure** `GatewayTransportError` / `blank_content`, 1 model call, 2359 ms elapsed, no model id/tokens/cost recorded, no retry under the one-call bound. Full provenance and offline tests (4 passed): [`i2-real-model-smoke-evidence-2026-12-11.md`](i2-real-model-smoke-evidence-2026-12-11.md). I2/I2.1 remain **IN PROGRESS/open**; next authorized attempt should raise the output-token cap and/or use a text route, still as one call.
- **Attempt 2 (2026-12-11, separately authorized, only deviation `max_output_tokens` 256→1024; `schema_mode="text"` not adopted to keep the typed-JSON/SpecialistOutput contract honest):** same single specialist call, same typed failure `GatewayTransportError` / `blank_content` (7931 ms, 1 call, no model id/tokens/cost). Attempt 1 record preserved verbatim in the evidence doc; per authorization **no attempt 3** — a future attempt needs fresh authorization and a response-format-shape change, not just caps. I2/I2.1 remain **IN PROGRESS/open**.
- **Attempt 3 FINAL (2026-12-11, shape only: `schema_mode="text"` + `TOOL_OPTIONAL` — no strict `response_format`; JSON-as-text extracted and `SpecialistOutput`-validated honestly; synthetic `lookup_source` declared-only because tool modes require a reviewed tool):** typed failure `GatewayTransportError` / `deadline_exhausted` (101309 ms, 90s budget consumed, 1 call, no model id/tokens/cost) — removing `response_format` changed the failure mode but still yielded no content. **STOP, no attempt 4.** Precise blocker + required `src/` follow-up (true TEXT invocation mode or structured-output capability flag, plus sanitized `finish_reason`/reasoning-token recording in the adapter) in [`i2-real-model-smoke-evidence-2026-12-11.md`](i2-real-model-smoke-evidence-2026-12-11.md). I2/I2.1 remain **IN PROGRESS/open**.
- **Attempt 4 (2026-12-11, true TEXT mode via PR #279 `GatewayInvocationMode.TEXT` — no synthetic tool declaration, no `response_format`; JSON-as-text parsed and `SpecialistOutput`-validated honestly in-script; same bounds: ONE call, `retries=0`, synthetic PUBLIC packet, US$0.10/90s caps, env-gated):** typed failure `GatewayTransportError` / `http_429` (HTTP 429, 481 ms, 1 call, no model id/tokens/cost, no `finish_reason`/`reasoning_tokens` supplied — raised before response parsing). Diagnostic progress: no longer a response-shape failure (`blank_content`/`deadline_exhausted`); the TEXT request reached the provider and was answered 429. **STOP after attempt 4 regardless of outcome; not a successful specialist call, council still pending.** I2/I2.1 remain **IN PROGRESS/open**. Detail in [`i2-real-model-smoke-evidence-2026-12-11.md`](i2-real-model-smoke-evidence-2026-12-11.md) (attempt 4 section; attempts 1–3 preserved).
- **Attempt 5 FINAL (2026-12-11, byte-identical TEXT script to attempt 4, ONE call after ≥10 min backoff — 490s sleep; no model/script changes, no retries within attempt):** **ONE real specialist call achieved** — status `passed`, 1 call, 6896 ms, actual model `nvidia/nemotron-3.5-super-vl-20261015:free` via `openrouter`/`Nvidia`, `finish_reason="stop"`, reasoning tokens 640, input/output tokens 165/747, cost US$0.00, typed `SpecialistOutput` (`support`, uncertainty 0.1) validated in-script and by the `Agent`. Attempt 4's 429 was transient free-tier admission, cured by backoff alone. **Label exactly: one real specialist call (smoke scope) — council still pending, not an I2/I2.1 PASS.** I2 remains **IN PROGRESS**. Detail in [`i2-real-model-smoke-evidence-2026-12-11.md`](i2-real-model-smoke-evidence-2026-12-11.md) (attempt 5 section; attempts 1–4 preserved).
- **FULL council real run (2026-12-11, branch `omp/i2-council`, PARTIAL — not an I2 PASS):** `scripts/run_i2_council.py` attempted all four specialists sequentially in TEXT mode (≥20s spacing, `retries=0`, 4/8 calls, synthetic PUBLIC packet, US$0.10 cumulative cap; billed US$0.00). Outcome: `risk_opportunity` validated live (actual model `nvidia/nemotron-3-ultra-550b-a55b-20260604:free` via Nvidia/openrouter, 161 in / 407 out / 313 reasoning tokens, `finish_reason=stop`, stance support); the other three roles returned typed `http_429` and were recorded as auditable abstentions. Joined through `EvidenceCouncil`/`EvidenceGraph`, the gate failed honestly (`source_families:1<2`, `factor_families:1<3`) and produced a typed ABSTAIN proposal. Per-criterion mapping (I2.4/I2.5 met for this run; I2.1/I2.3 partial; I2.2 unchanged offline) in [`i2-real-council-evidence-2026-12-11.md`](i2-real-council-evidence-2026-12-11.md); offline tests 6 passed (`tests/native_delivery/test_i2_council.py`). I2 stays **IN PROGRESS**; next authorized run needs ≥3 live-validated roles (longer free-tier spacing or a paid route).
- **Council attempt 2 (2026-12-11, separately authorized, ONLY deviation spacing 20s → 90s; runner byte-identical):** PARTIAL again, 1/4 validated live — a different role (`skeptic_base_rate`, stance oppose, 155 in / 607 out / 518 reasoning tokens, `finish_reason=stop`, same free model via Nvidia/openrouter, US$0.00 billed). `data_verifier`/`technical_flow` again fast `http_429` despite 90s spacing; `risk_opportunity` failed `blank_content` with `finish_reason=length` and 1022 reasoning tokens (reasoning consumed the 1024 cap — #279 failure metadata). Gate failed (`source_families:0<2`, `unsupported_evidence_abstained`) → typed ABSTAIN. Spacing hypothesis not confirmed; per authorization **STOP, no attempt 3** — paid-route/backoff decision belongs to the owner. Full per-call record in [`i2-real-council-evidence-2026-12-11.md`](i2-real-council-evidence-2026-12-11.md) attempt-2 section. I2 stays **IN PROGRESS**.
- **Council attempt 3 (2026-12-11, free-first via merged #287; `scripts/run_i2_council.py --free-first`, muse-ember pinned first, gateway-owned spacing/backoff/rotation, 1800s council wall budget, layered US$0 caps):** PARTIAL — **0/4** specialists validated live (6 gateway dispatches, US$0.00 billed, gate ABSTAIN typed proposal). Pinned muse returned `blank_content`/`length` (1022 reasoning tokens consuming the cap) for three roles with no rotation on that non-retryable transport error; `technical_flow` rotated muse→nvidia→liquid but muse/nvidia responses were rejected `paid_response_rejected`/`alias_unverified` (dated resolved ids not verified against catalogue candidates — fail-closed, $0 preserved) and liquid returned `http_429`. I2.4/I2.5 met for live failure handling; I2.1 not met. **Not an I2 PASS; I2 stays IN PROGRESS.** Next: gateway follow-up (rotate on blank/length; verify dated alias resolutions), then one fresh authorized execution, or the owner paid-route decision. Detail: [`i2-real-council-evidence-2026-12-11.md`](i2-real-council-evidence-2026-12-11.md) attempt 3.
- **Council attempt 4 (2026-12-11, free-first via merged #287+#290+#291; qual-matrix chain muse L1 → super-vl L2 → ultra → router, free-first `max_output_tokens=4096`, gateway fix2 rotation/dated-alias acceptance, artifacts daily-budget path, 1800s wall, layered US$0 caps):** PASS council completion — **4/4** specialists validated live (5 gateway dispatches, US$0.00 billed, gate passed, typed LONG proposal). Muse validated three roles on dated snapshots via `alias_dated_resolved_zero` using 1364–1600 output tokens (above attempt 3's 1024 cap); one muse `http_429` rotated to super-vl L2, which validated. Skeptic oppose retained as non-supporting evidence (supporting 3/4). I2.1/I2.5 met live and I2.3 (live-partial in attempts 1–3) completed live via this gate; I2.2 dedup and I2.4 revoked-tool/injection legs remain the already PASS-marked offline evidence above, as mapped in [`i2-real-council-evidence-2026-12-11.md`](i2-real-council-evidence-2026-12-11.md). **I2 board row flipped to PASS (INTEGRATION) on this aggregate live+offline record; integration PASS is not PAPER ADMITTED.**

## I3 — Prefect + Hamilton: use the actual workflow and feature libraries

**Goal:** Native Prefect flows manage bounded research jobs; native Hamilton driver computes versioned, cutoff-safe features.

**Demo:** run a real Prefect flow: collect/read existing PIT snapshot → compute Hamilton features → register a baseline experiment → write immutable result. Fail one task deliberately, retry according to bounded policy, stop/restart, and recover without duplicate records.

**Tests:**
1. Prefect flow/task identities, states, retries and failure/restart history are observable from the actual Prefect runtime, not only custom FlowRun dataclasses.
2. The native Hamilton driver resolves at least five related features, including a rolling and lagged feature; same input hash produces equivalent feature values and versions.
3. Late/missing/future observations fail at the availability cutoff. Cycles/missing dependencies are rejected.
4. A retried task never duplicates research records, order events or factor promotion. No workflow writes to the trading ledger except through reviewed owner APIs.
5. Measure RSS, time, persisted state and cleanup in an owner-session stop.

**PASS:** live native calls and their task/graph traces are captured; generic function wrappers cannot pass.

**I3 evidence (2026-12-10, branch `omp/i3-prefect`):**

- **Now works:** `PYTHONPATH=src .venv/bin/python -m pytest tests/native_delivery/test_i3_prefect_hamilton.py -q` → `4 passed in 147.81s`, exit 0 (real upstream Prefect 3.8.1 ephemeral server + Hamilton 1.90.0 driver; no synthetic scheduler/DAG added). Adjacent `tests/orchestration/` → `6 passed`, exit 0.
- **Acceptance:** `test_hamilton_graph_resolves_pit_features_with_exact_values` PASS (7 features incl. rolling/lagged, exact `return_1`/`rolling_mean_3`/`momentum_3`/`rolling_volatility_3`); `test_hamilton_features_do_not_look_ahead` PASS (future-bar mutation and late-available bar leave the feature dict byte-identical at the cutoff; determinism PASS); `test_hamilton_insufficient_history_and_bad_graphs_fail` PASS (insufficient history raises `PointInTimeViolation`; missing feature and cyclic graph rejected by Hamilton); `test_prefect_flow_recovers_on_retry_without_duplicate_artifacts` PASS (native `flow_run_id`/`task_run_id`, Prefect `run_count` 1→2 recovery, exactly one artifact, whole-flow rerun `wrote_artifact=False` with unchanged SHA-256). All four are **real-upstream** tests (fixture bars are synthetic frozen inputs, labelled as such; the engines are not).
- **Still missing:** a flow over a qualified real PIT snapshot from I5 (both demonstrations use synthetic frozen bars labelled as such). Owner: I3/I5.
- **Next deliverable:** run `research_flow` over a qualified I5 PIT snapshot against the persistent server.
- **Links:** `src/advisorai/orchestration/native.py`, `src/advisorai/features/hamilton_graph.py`, `tests/native_delivery/test_i3_prefect_hamilton.py`.

**I3 persistent-server evidence (2026-12-10, stacked branch `omp/i3-prefect-server` on PR #237):**

- **Now works:** `PYTHONPATH=src .venv/bin/python -m pytest tests/native_delivery/test_i3_prefect_server.py -q -s` → `1 passed in 269.67s`, exit 0. Real Prefect 3.8.1 server process against an on-disk sqlite DB: first attempt fails after checkpoint write (`phaseA_fail=46.89s`), server STOPPED, restarted against the same DB (`start2=51.6s`), failed flow/task history still `FAILED` via the restarted server's API, resume run completes (`phaseB_resume=43.34s`) with `wrote_artifact=False`, identical artifact SHA-256, exactly one artifact (no duplicate). Measured: server RSS 254,108 kB (run 1) / 225,628 kB (run 2), DB 1,351,680 bytes. Server is killed in `finally`; the test skips with an exact reason if no healthy server comes up (see `test_i3_prefect_server.py`).
- **Acceptance:** `test_prefect_persistent_server_stop_restart_resume_no_duplicates` PASS (real upstream server subprocess + client subprocesses; synthetic frozen-bar inputs). Regression: `test_i3_prefect_hamilton.py` + `tests/orchestration/` → `10 passed in 116.36s`, exit 0.
- **Still missing:** flow over a qualified real I5 PIT snapshot. Owner: I3/I5.
- **Next deliverable:** run `research_flow` over a qualified I5 PIT snapshot against the persistent server.
- **Links:** `tests/native_delivery/test_i3_prefect_server.py`, `src/advisorai/orchestration/native.py` (`research_flow_once`).

**I3 wave-7 SEC-snapshot evidence (2026-12-10, stacked branch `omp/i3-i5-flow` on PR #248):**

- **Now works:** `PYTHONPATH=src .venv/bin/python -m pytest tests/native_delivery/test_i3_sec_snapshot_flow.py -q` → `4 passed` across verification runs (hash/leakage/ephemeral: `3 passed in 110.42s` originally, ephemeral flow re-run `1 passed in 166.09s`; combined persistent subset `3 passed in 347.57s`), exit 0 (offline; no network). The real PR #245 SEC snapshot (`AAPL us-gaap/Assets`, 16 facts) is hash-verified fail-closed (`normalized_sha256` pinned `f54d2186…`, raw/submissions hashes, fact count; tamper/pin/missing-raw all raise), vintage-resolved as-of (2025-09-01: 4 periods, `last_close=331495000000`), and consumed by ephemeral and persistent-server Prefect flows whose artifacts' Hamilton features exactly equal the direct graph's. Leakage: mutating/deleting post-cutoff facts in the raw payload upstream of the loader leaves features at the cutoff identical (and changes late-cutoff features, as control); the 2024-09-28 series resolves to vintage …000057 at 2025-06-01, not the later re-filings. Skip-guard verified: snapshot absent → skipped with the exact reason (`I3_SEC_SNAPSHOT_DIR` override). Regression (Hamilton subset + orchestration): `9 passed, 1 deselected`, exit 0.
- **Acceptance:** `test_snapshot_manifest_hashes_verified_and_fail_closed` PASS; `test_asof_vintage_resolution_and_leakage` PASS (leakage now proven by mutating/deleting post-cutoff facts in the raw payload upstream of the loader, with late-cutoff features changing as control); `test_prefect_flow_consumes_sec_pit_features` PASS (ephemeral); `test_prefect_persistent_server_combined_with_real_sec_snapshot` PASS (347.57s subset run: persistent server stop/restart on the same sqlite DB + real SEC snapshot hash-verified in the client subprocess, resume completes, exactly one artifact, features == direct graph; RSS 259,972/228,140 KiB, DB 737,280 bytes). Server-stop recovery is an external resume run — Prefect retries are client-driven, so no in-process retry across a dead server is claimed. With that precise scope, all I3 tests 1–5 have native evidence → **PASS (INTEGRATION)** (not PAPER ADMITTED).
- **Still missing:** for I3 as scoped above, nothing; what was *not* combined earlier (ephemeral SEC flow vs synthetic persistent server) is now combined explicitly. The I5 full demo (BTC/ETH lineage, amendment chain, vintage macro) remains I5's. Owner: I5.
- **Next deliverable:** I5 full-demo snapshot consumed through this same flow.
- **Links:** `src/advisorai/features/sec_pit.py`, `tests/native_delivery/test_i3_sec_snapshot_flow.py`.

## I4 — Selected local models, OpenAI and inference gateway

**Goal:** The frozen reference models actually infer, not merely appear as strings or runner callbacks.

**Core roles:** Chronos-2-small (probabilistic forecasting), TTM-R2 (independent temporal control), Kronos-small (OHLCV/K-line model), LightGBM (structured baseline), compact FinBERT-family sentiment, and a small typed decision-model route. Run an on-demand OpenAI route through the existing ModelGateway, alongside a local model-backed route on the target workstation. Record model version, privacy and cost policy, typed response validation, timeout and fallback. If a route lacks an authorized account or the local checkpoint exceeds the host budget, record that route as BLOCKED. Compact local forecasting models include [Chronos](https://github.com/amazon-science/chronos-forecasting) and [TimesFM](https://github.com/google-research/timesfm). Keep Chronos-2-small in the reference fabric and run a required native TimesFM comparison in I4 using a pinned, permitted checkpoint. Start with a suitable TimesFM 2.5 checkpoint if it fits the workstation. TimesFM 3 remains an isolated research challenger under its separate weight terms. Evaluate on matching frozen inputs, horizons and cutoffs against the naive baseline, with model error, calibration where supported, latency and memory recorded. Existing naive/drift/seasonal/linear baselines stay as controls.

**Tests:**
1. For each selected model, record exact upstream checkpoint, weights/license, loader, native model class, input context, output shape, device, model/code hashes and one actual forward pass on a valid frozen input. Report models unavailable or incompatible explicitly; in particular do not disguise the existing 48-bar versus 512-value TTM-R2 mismatch.
2. Evaluate required probabilistic, price, OHLCV, tabular or sentiment outputs against a reproducible simple baseline; report error, calibration, latency and incremental net decision utility after costs. **Integration can PASS even if a model has no alpha; economic promotion cannot.**
3. Prove one-model-family GPU lease, lazy load/inference/unload, bounded residual memory across three cycles and deterministic fallback/ABSTAIN when a model fails.
4. Verify a real, identified provider/model request and response through the selected gateway, including restricted tool permissions, token/cost budget and failure fallback. A LiteLLM-labelled injected transport is not a successful LiteLLM integration.
5. Publish source/evidence lineage from at least two genuinely distinct model families into an actual council session. GPU workers cannot access brokerage credentials.

**PASS:** selected real inference works and contributes valid typed evidence under tested resource/failure limits. Models that fail resource or model-specific tests remain explicitly BLOCKED without blocking every other model.

**I4 evidence 2026-12-10 (LightGBM slice; SYNTHETIC fixture, not market data):**

- **Now works:** `PYTHONPATH=src .venv/bin/python scripts/run_i4_modelfabric.py --snapshot data/research-replay/snapshots/synthetic-daily-2015-2025-v1 --out artifacts/native-delivery/I4/20261210-i4-lightgbm-v1` (exit 0). Real LightGBM 4.7.0 inference via the existing `build_lightgbm_adapter`/`LightGBMShadowRunner`, typed shadow evidence vs deterministic naive + buy-and-hold baseline on identical 120 month-end SPY windows and costs: LightGBM MAE 340.86 bps, net 6972.87 bps, baseline net 7185.51 bps, `adds_marginal_value=false`, 2 recorded abstentions, latency p50 13 ms, peak RSS 524 MiB, CPU-only, elapsed 16.5 s. Identity: checkpoint `396280bc…f697764` (stable across rebuild), snapshot `4d30faa6…35dad`, evidence hash `3f72e04a…3512`, manifest SHA-256 `2a3d5132…dc0` (manifest under gitignored `artifacts/`, only hashes/summary committed). No promotion or silent replacement.
- **Acceptance:** `tests/native_delivery/test_i4_modelfabric.py` — 4 passed: real inference vs baseline (same windows/costs, abstentions recorded), missing-checkpoint quarantine, weights-gap BLOCKED without download, weights-present branch.
- **Chronos-2-small real inference (2026-12-10 follow-up):** pinned safetensors downloaded once into shared HF cache (`~/.cache/huggingface`, 110 MB total): chronos `autogluon/chronos-2-small@ddec0131…` 111,749,048 B sha256 `492290ae…b23cd`; ttm-r2 `ibm-granite/granite-timeseries-ttm-r2@d6a79570…` 3,240,592 B sha256 `a706726a…89710` (weights present, no TTM forward pass yet). Packages installed into shared venv (recorded): torch 2.10.0+cpu pinned wheel 188,943,803 B (CPU chosen over 916,856,347 B cu128 wheel + CUDA deps), chronos-forecasting 3.0.0 `--no-deps`, einops 0.8.2 — transformers 5.5.4 has no `Chronos2Pipeline`, hence the chronos-forecasting fallback. `scripts/run_i4_modelfabric.py --chronos-only` ran one past-only Chronos2Pipeline forward pass (512-bar context, 21-step median quantile) on frozen SYNTHETIC SPY bars: MAE 107.43 bps vs naive 107.83 bps, load+predict 1.58 s CPU, peak RSS 651 MiB, evidence hash `36d14559…de83`, manifest SHA-256 `dc4b46e2…16bd`. No promotion.
- **Provenance labeling (P2 fix):** `data_class` is now derived from the snapshot's own manifest (`derive_data_provenance`): manifest-declared synthetic → `SYNTHETIC_FROZEN_FIXTURE`; declared source/data_class → `MANIFEST_DECLARED` (real qualified snapshots are never mislabeled synthetic); no usable manifest → `UNKNOWN_PROVENANCE`. Arbitrary `--snapshot` paths no longer inherit a synthetic label.
- **Acceptance (updated):** `tests/native_delivery/test_i4_modelfabric.py` — LightGBM + provenance tests pass; Chronos real-inference test is skip-guarded when weights/torch/pipeline are absent (CI downloads nothing) and passes locally with the cached checkpoint.
- **TTM-R2 real inference (2026-12-10 follow-up):** one past-only forward pass on the same window as Chronos (cutoff 2847, 512-bar context, first 21 of native 96 steps) via `tsfm_public.TinyTimeMixerForPrediction` (granite-tsfm 0.3.12 `--no-deps`, ~5 MB installed; datasets pinned to 3.6.0 because 5.2.0 needs `huggingface_hub.utils.httpx` absent in hub 1.26.1; small deps multiprocess/dill/xxhash, pyarrow 25.0.0 already present). Weights 3,240,592 B sha256 `a706726a…89710` (unchanged, already cached). Result: MAE 153.16 bps vs naive 107.83 bps on this single synthetic window — worse than naive, recorded as-is, no promotion. Load+predict 0.37 s CPU, peak RSS 573 MiB, evidence hash `3694bedb…6d1ae`, manifest SHA-256 `5d778c4b…2bc113b` (`artifacts/native-delivery/I4/20261210-i4-ttm-v1/`). TTM test skip-guarded in CI.
- **Kronos + FinBERT real inference (wave-8, 2026-12-10):** registry metadata recorded first (HF `?blobs=true` at pinned revisions): Kronos-mini 16,440,776 B, Kronos-small 98,980,656 B, Kronos-Tokenizer-base 15,842,368 B, finbert-minilm 133,467,916 B — all MIT, total new download 264,731,716 B ≤ 600 MB, downloaded once into shared HF cache (sha256: kronos-small `b082dfcb…3e020`, tokenizer `59d85f6a…2fc6bee`, mini `a7d5f37e…54197c`, finbert-minilm `6472624b…36857e`). BLOCKED_SIZE_BUDGET (not downloaded, licenses clear): finsentiment-deberta-v3 737,722,356 B apache-2.0 and ModernFinBERT 598,442,860 B apache-2.0. Kronos-small: one past-only autoregressive pass on the same Chronos/TTM window (cutoff 2847, 512 bars, upstream code shiyu-coder/Kronos@67b630e… loaded by explicit file path from a local clone — not pip-installable): MAE 178.38 bps vs naive 107.83 bps (worse, recorded as-is), 2.7 s CPU, RSS 603 MiB, evidence `78398381…512fd`, manifest SHA-256 `2665b58d…69f098`. FinBERT-minilm: sentiment on 3 labeled SYNTHETIC fixture headlines — 3/3 agreement (positive 0.970, negative 0.978, neutral 0.988), 45.7 s incl. load, RSS 596 MiB, evidence `ac38ea51…a2862`, manifest SHA-256 `e703cc28…f47af43`. Both tests skip-guarded in CI. No promotion.
- **Still missing:** gateway/OpenAI route (no authorized credentials — recorded missing, not faked); Kronos-mini/finsentiment/ModernFinBERT inference (weights for mini present, others size-blocked); GPU lease/lazy-load/unload cycle proof; two-family council lineage. Owner: I4 slice follow-up.
- **Next deliverable:** one real gateway-routed identified provider request with typed validation and recorded fallback — once credentials are authorized — plus Kronos-mini inference on the same window.

**I4 size-blocked sentiment models measured 2026-12-10 (SYNTHETIC_TEXT_FIXTURE, CPU, transformers 5.5.4 / torch 2.10.0+cpu, one model per process):** `finsentiment-deberta-v3` (`anabdd/finsentiment-deberta-v3-base@f2312de9…`, 737,722,356 B, sha256 `04102b01…1af5bc`, Apache-2.0) and ModernFinBERT (`tabularisai/ModernFinBERT@6c6de833…`, 598,442,860 B, sha256 `498df8a3…a78dec`, Apache-2.0) were downloaded once into the shared HF cache; the earlier `BLOCKED_SIZE_BUDGET` recorded above was a self-imposed 600 MB wave cap, not a host limit (~852G free), and is superseded by this measurement. Benchmark: `scripts/run_i4_size_blocked_sentiment.py --candidate <name>` on a 12-headline labeled synthetic fixture (first 3 are the PR #240 finbert-minilm headlines, so the original subset stays comparable), ModernFinBERT `bearish/bullish` labels normalized explicitly (`bullish→positive`, `bearish→negative`), raw labels retained.

| Candidate | Weights | Agreement (12 synthetic / original 3) | Inference ms/headline | Peak RSS (own process) | Disposition |
|---|---|---|---|---|---|
| finbert-minilm (baseline) | 133,467,916 B, sha256 `6472624b…36857e`, MIT | 12/12 (3/3) | 34.6 | 505 MiB | **Keep as primary fast sentiment** (unchanged) |
| ModernFinBERT | 598,442,860 B, sha256 `498df8a3…a78dec`, Apache-2.0 | 12/12 (3/3) | 128.8 | 881 MiB | **Keep as challenger candidate only (not qualified)** — 4.5× baseline weights, 3.7× latency, 1.7× RSS, zero measured gain on this fixture; training-data provenance review (license audit) still outstanding, so it must not be described as qualified until that review completes; re-evaluate on real labeled headlines before any primary role |
| finsentiment-deberta-v3 | 737,722,356 B, sha256 `04102b01…1af5bc`, Apache-2.0 | 12/12 (3/3) | 141.6 | 884 MiB | **Drop from active roster** — largest and slowest per headline with no measured gain over the 133 MB baseline; benchmark evidence and cache retained, re-admit only if it beats finbert-minilm on a real labeled finance-sentiment set |

All three tie on this fixture — it is deliberately easy synthetic text, so **no accuracy advantage is claimed for either large model**; differentiation above is size/latency/RSS only. Load wall-clock (47–65 s incl. tokenizer+weights on this host, similar for the 133 MB baseline) is host/IO-bound and not model-discriminating; per-headline inference and peak RSS are. Acceptance: `tests/native_delivery/test_i4_size_blocked_sentiment.py` — 3 passed locally with weights cached (169 s), skip-guarded in CI (no downloads in tests); evidence hashes recorded in the benchmark JSON (`f460b781…` finsentiment, `4b6d4882…` ModernFinBERT, `19750b0c…` finbert-minilm). No promotion, no orders, no silent replacement. Credential packets for the remaining I4/I8 blockers (live LLM call, IBKR Paper scope/account, Binance testnet confirmation, BEA rotation): `docs/operations/credential-gaps-2026-12-10.md`.

**TimesFM 3 challenger measured 2026-12-11 (owner-waived research run; supersedes the BLOCKED spike note / NR-2026-12-11-08):** the 600 MB slice budget and non-commercial license blockers were waived by the owner for research scope only (no promotion claim; TimesFM Non-Commercial License v1.0 recorded in evidence). Checkpoint `google/timesfm-3.0-pytorch@297aa8f81ab7e152fa70c00de64e2da596d50572` downloaded ONCE into the shared HF cache: `model.safetensors` 1,322,898,824 B, sha256 `a7592b0a…9da`. Package `timesfm==3.0.2` (125,052 B wheel; ~460 KB installed) installed into the shared venv alongside torch 2.10.0+cpu / numpy 2.5.1 / huggingface-hub 1.26.1 (all pre-existing deps already satisfied; 1 package added, nothing upgraded). `scripts/run_timesfm_forward.py` (via `run_timesfm3_evidence()` in `modelfabric.py`, status `MEASURED_RESEARCH_ONLY`) ran one past-only forward pass on the identical PR #240 window (cutoff 2847, 512-bar context, 21 steps, quantile-median): **MAE 110.61 bps vs naive 107.83 bps** — worse than naive by 2.78 bps on this single synthetic window, between Chronos-2-small (107.43) and TTM-R2 (153.16), well ahead of Kronos-small (178.38). Load+predict 6.88 s CPU, peak RSS 2,877 MiB, evidence hash `7b87c372…8da7`, manifest SHA-256 `b89a6cba…366a` (`artifacts/native-delivery/I4/timesfm-forward/manifest.json`, gitignored). Horizon return +80.51 bps forecast vs −47.66 bps realized. Single-window synthetic evidence only: **REJECTED FOR PROMOTION** in this scope (NR-2026-12-11-09) — not a quality qualification in either direction beyond this window; weights remain research/non-commercial, no production/commercial/execution use. Reopen: multi-window + forward (post-2025) preregistered evidence under a permitted license.

**GPU-first replacement evidence measured 2026-12-11 (single #240 window; no promotion):** `scripts/run_gpu_bench.py` ran 18 cases (Kronos-small/base, Chronos-2-small/full, TTM-R2/R3, BGE-small; CPU fp32 vs CUDA fp32/fp16) in an isolated CUDA venv (`/tmp/gpu-bench-venv`, torch 2.10.0+cu128, 7.6 GiB) on the RTX 4060, with actual measured peak VRAM (`torch.cuda.max_memory_allocated`) and RAM-delta (`ru_maxrss`) per subprocess. Headlines: **Kronos-base fits easily (450 MiB VRAM fp32) but must not replace small** — MAE 737.59/700.17 bps vs small's 178.65 on this window, 1.6–2.7× slower inference across runs; **Chronos-2 full is challenger-only** (110.08 bps, 466 MiB VRAM vs small 107.43/117 MiB); **TTM-R3 rejected as measured** (non-finite in 2 of 4 runs, 1111.65–1195.77 bps when finite via granite-tsfm 0.3.12) and **TTM-R2 CUDA fp16 is non-finite** (fp32 exact); **BGE-small CUDA is a real win when GPU-resident** (0.051–0.101 vs 0.418 s per 100 texts batch-32 across runs, cosine ≥0.999999 vs CPU). GPU does not help batch-1 Chronos/TTM (DataLoader/launch-bound); Kronos CUDA inference is 0.20 s vs 2.0 s CPU this run. Full table, anomalies (Kronos cross-device sampling noise) and per-task keep/replace/challenger recommendations: [`gpu-bench-2026-12-11.md`](../evidence/gpu-bench-2026-12-11.md) + JSON. Acceptance: `tests/native_delivery/test_gpu_bench.py` (3 passed + 1 skipped CPU-only; 4 passed under CUDA venv). Roster JSON unchanged; I4 remains IN PROGRESS (GPU lease/lazy cycle still missing).

**Quant-quality diagnosis 2026-12-10 (research only, no promotion):** preregistered paired comparison (naive-zero, momentum-drift, EWMA63, ridge, LightGBM) on the synthetic fixture + private SPY/TLT snapshot, 120 month-end cutoffs each, horizons 1/5/21. No candidate passes the preregistered both-symbols holdout gate (C1–C3); all are REJECTED FOR PROMOTION in the [negative-results log](negative-results-log.md) (NR-2026-12-10-01/02). LightGBM's only holdout win is single-symbol (private SPY net 5864.79 > buy-and-hold 5327.27 bps; TLT −3221.08 ≪ −1571.58). Foundation-model n=1-window results from PR #240 remain inconclusive/worse-than-naive as recorded there. I4 status unchanged.

## I5 — Qualified financial data, equities and event intelligence

**Goal:** Give agents and models authoritative, time-aware evidence for crypto **and** U.S. equities, ETFs and bonds.

**Demo:** real BTC/ETH source capture plus qualified dated AAPL, SPY and TLT bars; one SEC 10-K/10-Q amendment chain; a split/dividend/inactive-symbol fixture; and one vintage-aware macro observation. Read each as it would have been known at a historical decision cutoff.

Re-evaluate [London Strategic Edge](equity-data-and-research-integrations.md#london-strategic-edge-evaluation)
as an optional read-only provider by dataset. Start with a bounded U.S. options
chain and completed-session prints comparison against an entitled reference;
review Parquet backfill and macro coverage separately, and keep LSE research
data out of I8/PAPER routing and reconciliation. Re-verify provider
terms/licence/quota at trial start; record a decision per dataset before
exposing LSE in the dashboard or using its data for replay.

**Tests:** store publisher/feed identity, exact endpoint and entitlement, instrument identifier, exchange/calendar, raw hash, event/effective/acceptance/first-available/ingestion timestamps, adjustments and revisions. Reject future filings/revised macro data at earlier cutoffs. Compare a secondary feed where required and do not count two wrappers of the same publisher as independent. Exercise source loss, gap detection, duplicate/revised bar handling and bounded rate-limit fallback. No unreviewed provider rights or secret in logs.

**Evidence so far (2026-12-10, I5 remains OPEN):** `src/advisorai/collectors/sec_facts_pit.py` normalizes one bounded XBRL companyconcept series (public EDGAR, declared User-Agent only, no key read or sent) into `SecEdgarCollector` facts whose `first_available_at` is the filing accession's SEC acceptance timestamp, joined from the submissions document; accessions outside that join window fall back conservatively to the end of their `filed` date and are flagged/counted. `scripts/fetch_sec_facts_pit_snapshot.py` fetched AAPL (CIK 0000320193) `us-gaap/Assets` USD once: 16 most-recent facts (4× 10-K, 12× 10-Q; published 2025-01-31→2026-11-03; period ends 2024-09-28→2026-09-26; 2 restated periods from comparative columns; 0 acceptance fallbacks; max publication gap ≈95.1 days), concept raw 20,242 bytes (`raw_sha256=72602d24…9957`), submissions raw 163,708 bytes (`submissions_raw_sha256=ca5b426d…780a`, identical to PR #243's filings slice), `normalized_sha256=f54d2186…82b46`. Raw/normalized bytes stay outside git in the gitignored `artifacts/i5_sec_facts_aapl_assets/`; the committed manifest is `docs/evidence/i5-sec-facts-aapl-assets-manifest.json`. Stored-snapshot reuse reuses the PR #243 identity-verified pattern (`verify_stored_identity`: ticker/CIK/taxonomy/concept/unit must match exactly or fail closed). `tests/native_delivery/test_i5_data.py` proves facts with acceptance after a cutoff are invisible at that cutoff (including a synthetic-labeled restatement), the flagged fallback is never intraday-known, and reuse refuses identity mismatches; all offline. Still outstanding: real amendment chain, SPY/TLT bars, corporate-action fixture, BTC/ETH lineage, secondary-feed comparison, OpenBB V5, and FRED/ALFRED vintage snapshot (blocked on `ALFRED_API_KEY`).

**Evidence so far (2026-12-29, I5 remains OPEN):** second-issuer bounded company-facts snapshot via the existing collector/script (no new collector): `scripts/fetch_sec_facts_pit_snapshot.py` fetched MSFT (CIK 0000789019) `us-gaap/Assets` USD once on 2026-12-29 (2 sequential public EDGAR requests, declared User-Agent only, no key read or sent): 16 most-recent facts (4× 10-K, 12× 10-Q; published 2025-01-29→2026-10-28; period ends 2024-06-30→2026-09-30; 3 restated periods from comparative columns; 0 acceptance fallbacks — all 16 accessions joined to submissions acceptance timestamps, independently re-verified `first_available_at` == acceptance timestamp == `published_at` and never before period end, so nothing is backdated; max publication gap ≈91.0 days between `0001193125-25-256321` and `0001193125-26-027207`), raw 19,731 bytes, `raw_sha256=826cb519…a6c6c`, submissions 186,996 bytes, `submissions_raw_sha256=79ffac76…1ff4`, `normalized_sha256=4f94e3d6…ee24` (canonical compact JSON per `coverage_report`). Hash-pinned manifest in `docs/evidence/i5-sec-facts-msft-assets-manifest.json`. Raw/submissions/normalized bytes stay outside git in the gitignored `artifacts/sec-msft-assets-i5/` directory (`artifacts/*` in `.gitignore`) on the operator host only; only the manifest hash travels in evidence. I5 remains OPEN: this is a second issuer for one concept, not qualification of the full I5 demo (SPY/TLT bars, corporate-action fixture, BTC/ETH lineage, secondary-feed comparison, OpenBB V5, FRED/ALFRED vintage snapshot still outstanding).

**Evidence so far (2026-12-29, I5 remains OPEN):** third-issuer bounded company-facts snapshot via the existing collector/script (no new collector): `scripts/fetch_sec_facts_pit_snapshot.py` fetched AMZN (CIK 0001018724) `us-gaap/Assets` USD once on 2026-12-29 (2 sequential public EDGAR requests, declared User-Agent only, no key read or sent): 16 most-recent facts (4× 10-K, 12× 10-Q; published 2025-02-06→2026-10-29; period ends 2023-12-31→2026-09-30; 2 restated periods from comparative columns; 0 acceptance fallbacks — all 16 accessions joined to submissions acceptance timestamps, independently re-verified `first_available_at` == acceptance timestamp == `published_at` and never before period end, so nothing is backdated; max publication gap ≈98.1 days between `0001018724-25-000123` and `0001018724-26-000004`), raw 20,571 bytes, `raw_sha256=2ef07b49…887b5a`, submissions 159,820 bytes, `submissions_raw_sha256=718793cf…19d7b`, `normalized_sha256=f5ac633d…9be333` (canonical compact JSON per `coverage_report`). Hash-pinned manifest in `docs/evidence/i5-sec-facts-amzn-assets-manifest.json`. Raw/submissions/normalized bytes stay outside git in the gitignored `artifacts/sec-amzn-assets-i5/` directory (`artifacts/*` in `.gitignore`) on the operator host only; only the manifest hash travels in evidence. I5 remains OPEN: this is a third issuer for one concept, not qualification of the full I5 demo (SPY/TLT bars, corporate-action fixture, BTC/ETH lineage, secondary-feed comparison, OpenBB V5, FRED/ALFRED vintage snapshot still outstanding).

**Evidence so far (2026-12-29, I5 remains OPEN):** fourth-issuer bounded company-facts snapshot via the existing collector/script (no new collector): `scripts/fetch_sec_facts_pit_snapshot.py` fetched NVDA (CIK 0001045810) `us-gaap/Assets` USD once on 2026-12-29 (2 sequential public EDGAR requests, declared User-Agent only, no key read or sent): 16 most-recent facts (4× 10-K, 12× 10-Q; published 2025-02-26→2026-12-09; period ends 2024-01-28→2026-10-25; 2 restated periods from comparative columns; 0 acceptance fallbacks — all 16 accessions joined to submissions acceptance timestamps, independently re-verified `first_available_at` == acceptance timestamp == `published_at` and never before period end, so nothing is backdated; max publication gap ≈105.0 days between `0001045810-26-000075` and `0001045810-26-000101`), raw 19,072 bytes, `raw_sha256=8ee28c97…9f092`, submissions 160,614 bytes, `submissions_raw_sha256=9a1463ce…2e18b`, `normalized_sha256=d8db5035…10c6e` (canonical compact JSON per `coverage_report`). Hash-pinned manifest in `docs/evidence/i5-sec-facts-nvda-assets-manifest.json`. Raw/submissions/normalized bytes stay outside git in the gitignored `artifacts/sec-nvda-assets-i5/` directory (`artifacts/*` in `.gitignore`) on the operator host only; only the manifest hash travels in evidence. I5 remains OPEN: this is a fourth issuer for one concept, not qualification of the full I5 demo (SPY/TLT bars, corporate-action fixture, BTC/ETH lineage, secondary-feed comparison, OpenBB V5, FRED/ALFRED vintage snapshot still outstanding).

**Evidence so far (2026-12-29, I5 remains OPEN):** fifth-issuer bounded company-facts snapshot via the existing collector/script (no new collector): `scripts/fetch_sec_facts_pit_snapshot.py` fetched META (CIK 0001326801) `us-gaap/Assets` USD once on 2026-12-29 (2 sequential public EDGAR requests, declared User-Agent only, no key read or sent): 16 most-recent facts (4× 10-K, 12× 10-Q; published 2025-01-30→2026-10-22; period ends 2023-12-31→2026-09-30; 2 restated periods from comparative columns; 0 acceptance fallbacks — all 16 accessions joined to submissions acceptance timestamps, independently re-verified `first_available_at` == acceptance timestamp == `published_at` and never before period end, so nothing is backdated; max publication gap ≈91.1 days between `0001628280-25-047240` and `0001628280-26-003942`), raw 16,346 bytes, `raw_sha256=0f43dfb5…8aee`, submissions 157,344 bytes, `submissions_raw_sha256=fb8717d1…08d708`, `normalized_sha256=a82133ec…68e2f` (canonical compact JSON per `coverage_report`). Hash-pinned manifest in `docs/evidence/i5-sec-facts-meta-assets-manifest.json`. Raw/submissions/normalized bytes stay outside git in the gitignored `artifacts/sec-meta-assets-i5/` directory (`artifacts/*` in `.gitignore`) on the operator host only; only the manifest hash travels in evidence. I5 remains OPEN: this is a fifth issuer for one concept, not qualification of the full I5 demo (SPY/TLT bars, corporate-action fixture, BTC/ETH lineage, secondary-feed comparison, OpenBB V5, FRED/ALFRED vintage snapshot still outstanding).

**Evidence so far (2026-12-10, I5 remains OPEN):** `src/advisorai/collectors/sec_edgar_pit.py` normalizes one bounded slice of the public SEC EDGAR submissions API (declared User-Agent only, no key read or sent) into `SecEdgarCollector` facts whose `first_available_at` is the SEC acceptance timestamp; bulk retrieval time is recorded separately as provenance and never backdated. `scripts/fetch_sec_edgar_pit_snapshot.py` fetched AAPL (CIK 0000320193) once: 12 filings (3× 10-K, 9× 10-Q; accepted 2024-02-01→2026-11-03; report dates 2023-12-30→2026-09-26; no acceptance-date fallbacks; max inter-filing gap ≈95.1 days), raw 163,708 bytes, `raw_sha256=ca5b426d…780a`, `normalized_sha256=7b81c9d9…2be3`. Raw/normalized bytes stay outside git in the gitignored `artifacts/i5_sec_edgar_aapl/`; the committed manifest is `docs/evidence/i5-sec-edgar-aapl-manifest.json`. `tests/native_delivery/test_i5_data.py` proves a later 10-K and a (synthetic-labeled) 10-K/A amendment cannot leak into earlier decision cutoffs, plus hash/gap/coverage and fail-closed fetch behavior; the real AAPL window contains no amendment, so a real amendment chain is still outstanding. FRED/ALFRED vintage snapshots remain blocked on `ALFRED_API_KEY` (absent from the agent environment by design; `AlfredCollector` scaffolding only). SPY/TLT bars, corporate-action fixture, secondary-feed comparison and the OpenBB V5 endpoint are not yet delivered.

**Evidence so far (2026-12-29, I5 remains OPEN):** second-issuer bounded submissions-chain snapshot via the existing collector/script (no new collector): `scripts/fetch_sec_edgar_pit_snapshot.py` fetched MSFT (CIK 0000789019) once on 2026-12-29 (1 sequential public EDGAR request, declared User-Agent only, no key read or sent): 12 filings (3× 10-K, 9× 10-Q; accepted 2024-01-30→2026-10-28; report dates 2023-12-31→2026-09-30; 0 acceptance fallbacks — all 12 accessions joined to SEC acceptance timestamps, independently re-verified `first_available_at` == acceptance timestamp == `published_at` and never before report date, so nothing is backdated to retrieval time; max inter-filing gap ≈96.0 days between `0000950170-24-048288` and `0000950170-24-087843`), raw 186,996 bytes, `raw_sha256=79ffac76…1ff4` (byte-identical to PR #349's submissions raw, cross-paired), `normalized_sha256=5be87098…a843c148`. Hash-pinned manifest in `docs/evidence/i5-sec-edgar-msft-manifest.json`. Raw/normalized bytes stay outside git in the gitignored `artifacts/sec-msft-submissions-i5/`; only the manifest travels in evidence. I5 remains OPEN: a second issuer for the submissions chain is not qualification of the full I5 demo (BTC/ETH lineage, SPY/TLT bars, corporate-action fixture, amendment chain, secondary-feed comparison, OpenBB V5 and FRED/ALFRED vintage snapshot still outstanding).

**Evidence so far (2026-12-29, I5 remains OPEN):** third-issuer bounded submissions-chain snapshot via the existing collector/script (no new collector): `scripts/fetch_sec_edgar_pit_snapshot.py` fetched AMZN (CIK 0001018724) once on 2026-12-29 (1 sequential public EDGAR request, declared User-Agent only, no key read or sent): 12 filings (3× 10-K, 9× 10-Q; accepted 2024-02-01→2026-10-29; report dates 2023-12-31→2026-09-30; 0 acceptance fallbacks — all 12 accessions joined to SEC acceptance timestamps, independently re-verified `first_available_at` == acceptance timestamp == `published_at` and never before report date, so nothing is backdated to retrieval time; max inter-filing gap ≈98.1 days between `0001018724-25-000123` and `0001018724-26-000004`), raw 159,820 bytes, `raw_sha256=718793cf…19d7b` (byte-identical to the AMZN company-facts snapshot's submissions raw, cross-paired), `normalized_sha256=cb997d67…713a132`. Hash-pinned manifest in `docs/evidence/i5-sec-edgar-amzn-manifest.json`. Raw/normalized bytes stay outside git in the gitignored `artifacts/sec-amzn-submissions-i5/`; only the manifest travels in evidence. I5 remains OPEN: a third issuer for the submissions chain is not qualification of the full I5 demo (BTC/ETH lineage, SPY/TLT bars, corporate-action fixture, amendment chain, secondary-feed comparison, OpenBB V5 and FRED/ALFRED vintage snapshot still outstanding).

**Evidence so far (2026-12-29, I5 remains OPEN):** fourth-issuer bounded submissions-chain snapshot via the existing collector/script (no new collector): `scripts/fetch_sec_edgar_pit_snapshot.py` fetched NVDA (CIK 0001045810) once on 2026-12-29 (1 sequential public EDGAR request, declared User-Agent only, no key read or sent): 12 filings (3× 10-K, 9× 10-Q; accepted 2024-02-21→2026-12-09; report dates 2024-01-28→2026-10-25; 0 acceptance fallbacks — all 12 accessions joined to SEC acceptance timestamps, independently re-verified `first_available_at` == acceptance timestamp == `published_at` and never before report date, so nothing is backdated to retrieval time; max inter-filing gap ≈105.0 days between `0001045810-26-000075` and `0001045810-26-000101`), raw 160,614 bytes, `raw_sha256=9a1463ce…2e18b` (byte-identical to the NVDA company-facts snapshot's submissions raw, cross-paired), `normalized_sha256=890ac2f5…0dbc6`. Hash-pinned manifest in `docs/evidence/i5-sec-edgar-nvda-manifest.json`. Raw/normalized bytes stay outside git in the gitignored `artifacts/sec-nvda-submissions-i5/`; only the manifest travels in evidence. I5 remains OPEN: a fourth issuer for the submissions chain is not qualification of the full I5 demo (BTC/ETH lineage, SPY/TLT bars, corporate-action fixture, amendment chain, secondary-feed comparison, OpenBB V5 and FRED/ALFRED vintage snapshot still outstanding).

**Evidence so far (2026-12-29, I5 remains OPEN):** fifth-issuer bounded submissions-chain snapshot via the existing collector/script (no new collector): `scripts/fetch_sec_edgar_pit_snapshot.py` fetched META (CIK 0001326801) once on 2026-12-29 (1 sequential public EDGAR request, declared User-Agent only, no key read or sent): 10 filings (2× 10-K, 8× 10-Q — all matching forms in the submissions recent window, the limit of 12 was not reached; accepted 2024-08-01→2026-10-22; report dates 2024-06-30→2026-09-30; 0 acceptance fallbacks — all 10 accessions joined to SEC acceptance timestamps, independently re-verified `first_available_at` == acceptance timestamp == `published_at` and never before report date, so nothing is backdated to retrieval time; max inter-filing gap ≈91.1 days between `0001628280-25-047240` and `0001628280-26-003942`), raw 157,344 bytes, `raw_sha256=fb8717d1…08d708` (byte-identical to the META company-facts snapshot's submissions raw, cross-paired), `normalized_sha256=6b72f778…5c9c49`. Hash-pinned manifest in `docs/evidence/i5-sec-edgar-meta-manifest.json`. Raw/normalized bytes stay outside git in the gitignored `artifacts/sec-meta-submissions-i5/`; only the manifest travels in evidence. I5 remains OPEN: a fifth issuer for the submissions chain is not qualification of the full I5 demo (BTC/ETH lineage, SPY/TLT bars, corporate-action fixture, amendment chain, secondary-feed comparison, OpenBB V5 and FRED/ALFRED vintage snapshot still outstanding).

**Evidence so far (2026-12-29, I5 remains OPEN):** one SEC amendment chain with explicit PIT supersession (inventory I5-AMEND, ranked CPU #3): submissions form scan showed zero `10-K/A`/`10-Q/A` in any candidate's recent window (AAPL/MSFT/AMZN/NVDA/META), so the scan extended to full submissions history via archive chunks (AAPL 4, MSFT 6, AMZN 2, NVDA 4, META 2 amendments). MSFT was picked data-driven as the only latest amendment carrying XBRL facts with a changed value: `src/advisorai/collectors/sec_amendment_pit.py` (+ `scripts/fetch_sec_amendment_chain_snapshot.py`, declared User-Agent only, no key) fetched MSFT (CIK 0000789019) `us-gaap/DividendsCommonStockCash` USD once on 2026-12-29 (companyconcept + submissions recent + 2 archive chunks): 376 rows, 4 chains, 0 acceptance fallbacks, `raw_sha256=016c65d3…ae82ae`, `normalized_sha256=dbe71a0e…ce3f67` (manifest `docs/evidence/i5-sec-amendment-msft-dividends-manifest.json`; note `docs/evidence/i5-sec-amendment-chain-2026-12-29.md`). Decisive chain 2011-07-01→2011-09-30: original 10-Q `0001193125-11-276022` (accepted 2011-10-20T20:08:23Z) val 1682000000; 10-Q/A `0001193125-12-026864` (accepted 2012-01-27T20:04:25Z) val 1683000000 superseding it (`value_changed_from_predecessor=true`), later comparatives repeat the amended value. `resolve_as_of` returns the original value one second before amendment acceptance and the amended value at it; 9/9 entries retained (supersession explicit, never overwritten); `test_i5_sec_amendment.py` 8 passed (synthetic chain + real-manifest pin). Nothing is backdated to retrieval time.

**Evidence so far (2026-12-29, I5 remains OPEN):** AAPL/SPY/TLT bars manifest from existing snapshots (inventory I5-BARS): the private frozen Yahoo chart-v8 snapshot `etf-daily-2015-2025-v1` re-verified by streaming sha256 — SPY/TLT 2,766 daily bars each, 2015-01-02→2025-12-31, identical date sets, 0 duplicate dates/null rows/`adj_close`-outside-[low,high], `bars_sha256=86183246…1e3` matching the snapshot manifest, roadmap pin and `test_i7_qlib`, raw receipts matching; hash-pinned manifest + gaps in `docs/evidence/i5-bars-aapl-spy-tlt-manifest-2026-12-29.json` (+ `.md` summary). **AAPL bars do not exist on disk in any searched checkout/lake path** (AAPL evidence is SEC filings/facts only; the synthetic snapshot is SPY/TLT labelled synthetic) — recorded as gap G1, nothing fabricated or fetched (no bounded bars fetch is sanctioned for this task). Further gaps: no 2026 bars, no per-bar PIT availability timestamps, no stored exchange calendar, single publisher, no unadjusted close (G2–G7 in the manifest). Bytes stay private/local; only hashes/aggregates committed.

**Evidence so far (2026-12-29, I5 remains OPEN):** BTC/ETH crypto source lineage manifest (inventory I5-LINEAGE, ranked CPU #12): `scripts/build_i5_crypto_lineage_manifest.py` (offline; no network, no snapshot bytes read) joins the two qualified Binance public spot archive snapshots — BTCUSDT `bars_sha256=1ee07b5b…10e53dce` (3,332 bars, 2017-08-17→2026-09-30, QUALIFIED accepted 2026-11-17) and ETHUSDT `bars_sha256=e0598098…3ab67` (same span, QUALIFIED at 2026-10-01 cutoff, `fetched_at=2026-12-29T15:34:07Z`) — into one hash-pinned manifest (`docs/evidence/i5-lineage-btc-eth-manifest-2026-12-29.json` + `.md`): publisher/endpoint/110-month archive URL-digest per symbol, entitlement (public keyless; redistribution terms NOT assessed), timestamps, and catalogue projections validated through `CatalogueEntry` (not registered — out-of-tree bytes absent). Each lineage link is labeled: archive→bars `declared` (per-file `.zip.CHECKSUM` verified at fetch only; raw bytes/checksums not retained), bars→manifest hash→QUALIFIED→I1 consumer pin `evidence_backed` (pins in committed docs/JSON/scripts/tests; bytes not re-hashed here). Gaps recorded: no raw archive hash/checksums retained, snapshot bytes absent locally, no per-bar first-available/ingestion timestamps (BTC `fetched_at` unrecorded), single publisher, rights unassessed, catalogue rows projected not registered. Tests: `tests/native_delivery/test_i5_lineage.py` (4 passed). I5 stays OPEN.

**OpenBB re-evaluation evidence (2026-12-11, I5 remains OPEN):** the "Tool choices" OpenBB deliverable below was exercised for real in an isolated venv (per-provider `openbb-core[pandas]==2.0.1` + sec/fred/cboe/ecb `2.0.0`, all Apache-2.0, 231 MB; no keys, no paid calls; evidence in `docs/evidence/openbb-probe-2026-12-11.json`, verdict memo in `openbb-reevaluation-2026-12-11.md`). Framework: integrates — keyless SEC and ECB routes work end-to-end. Use-case: deferred — SEC 10-K/10-Q values are identical to the direct collector (all 12 AAPL accessions and acceptance timestamps equal, e.g. `0000320193-26-000026` accepted `2026-11-03T13:05:15Z` both paths) but the direct path adds declared-User-Agent enforcement and hash-pinned manifests; the FRED route hard-blocks without `fred_api_key` (same publisher; direct ALFRED remains authoritative); Cboe historical/options 403 from the probe egress on both OpenBB and direct URLs, so options coverage is unproven, not credited. Caveats recorded for any future port: `openbb-sec` ships a placeholder User-Agent, unknown kwargs are silently ignored, rows carry no retrieval provenance, and `openbb-yfinance` is AGPL-3.0-only. The prior paper-only FRED-gap rejection (`research/openbb_gap.py`) was a use-case rejection; it stands. Reopen triggers and bounded budget (1 provider, isolated venv, 2 days): see the memo.

**Evidence so far (2026-12-30, I5 remains OPEN):** existing pinned AAPL company-facts snapshot rendered through the operator view (inventory I5-OPVIEW, ranked CPU #14): `DashboardProjection.sec_facts()` (`src/advisorai/api/dashboard.py`) loads the out-of-tree snapshot via `ADVISORAI_SEC_FACTS_SNAPSHOT_DIR` through the existing fail-closed `verify_snapshot()` (404 unconfigured, 503 integrity failure), exposed at `GET /api/v1/dashboard/sec-facts` and a read-only `Data & models` console panel; rows carry ticker/concept/taxonomy/unit/value/period/effective/published/first-available PIT timestamps/accession/form/fiscal/frame/vintage/fallback/source + deterministic EDGAR filing links, with dedup (`duplicate_rows_skipped=0`, `view_duplicate_rows_skipped=0`, 16/16 unique `(accession, period_end)` keys) and correction history (`restated_periods` 2024-09-28 ×4, 2025-09-27 ×5 with previous-accession chains and `value_changed=no`; synthetic 10-K/A test proves changed-value detection). Fresh 2026-12-30 public re-fetch (2 keyless EDGAR GETs, declared UA): companyconcept bytes byte-identical to the 2026-12-10 pin, submissions recent-window churn (`221a81c1…ee0b6`) but normalized payload `f54d2186…82b46` identical to the pinned manifest; as-of check shows 14 rows/8 periods visible before the 2026-11-03T13:05:15Z acceptance vs 16/9 at acceptance. Display: numeric facts + links only, filing bodies link-only. Evidence `docs/evidence/i5-opview-sec-facts-aapl-2026-12-30.md`; tests `tests/api/test_sec_facts_operator_view.py` (5 passed). I5 remains OPEN; no PAPER admission.

**Tool choices:** qualify direct SEC EDGAR/issuer sources, an EdgarTools
parser comparison, FRED/ALFRED, Alpaca historical SIP and one secondary EOD
feed. Deliver a real **OpenBB V5 read-only integration** for at least one
approved market-data or options-chain endpoint. Exercise the real provider
through OpenBB, compare it to the direct upstream on identical fields and
cutoffs, and retain the provider namespace, entitlement, outage behavior
and original publisher. Use entitled options-chain and quote history for
options replay. Record date and contract coverage and treat missing quote,
spread or contract data as unavailable for the affected strategies.

The research intake must make a permitted paper or primary document readable
from each of equity, options and crypto searches. Test retrieval from the
original publisher or author, verify each displayed citation, and include a
paywalled or unavailable example plus an as-of test for a later filing or
paper revision.

Qualify one real issuer, filings or news feed through to the operator view.
Record the publication and availability times, permitted display fields,
source link, deduplication result and correction history. Report licensed
coverage and use linked summaries or source links where full-text display
rights are unavailable.

### Storage lifecycle (HOT / WARM / COLD) — slices S0–S14

The tiered storage lifecycle is implemented as local, tested infrastructure
(design basis: [storage lifecycle inventory](../evidence/storage-lifecycle-inventory-2026-12-29.md),
PR #430; Telegram-backed cold-backend evaluation, PR #431, kept two-provider
`rclone crypt` as the only cold path):

| Slice | Capability | Merge |
| --- | --- | --- |
| S0/S1 | State-root inventory (`scripts/inventory_storage.py`) and storage budgets/reserve/pressure (`src/advisorai/resources/storage_budget.py`, `configs/storage.yaml`; 100 GiB default, warn-only) | #433 |
| S2 | Disk probe + governor admission/shedding order (`src/advisorai/resources/governor.py`) | #441 |
| S3 | Rebuildable SQLite catalogue over manifests (`src/advisorai/lake/catalogue.py`, `scripts/storage_catalogue.py`) | #436 |
| S4 | Immutable catalogue snapshots + rebuild drill (`scripts/storage_catalogue_snapshot_drill.py`) | #442 |
| S5 | Spool content-addressed dedup (`src/advisorai/collectors/dedup.py`, `scripts/dedup_spool.py`) | #434 |
| S6 | Sealed spool compaction (`src/advisorai/collectors/compaction.py`, `scripts/compact_spool.py`) | #435 |
| S7 | HOT/WARM/COLD placement policy + dry-run plan (`src/advisorai/lake/placement.py`, `scripts/storage_placement.py`) | #437 |
| S8 | Incremental archival planner (`src/advisorai/lake/archival.py`, `scripts/storage_archival.py`) | #438 |
| S9 | Durable transfer queue + local backend (`src/advisorai/lake/transfer_queue.py`, `src/advisorai/archive/local.py`) | #439 |
| S10 | Bounded pin-safe retrieval cache (`src/advisorai/lake/retrieval_cache.py`) | #440 |
| S11 | Verify-only integrity drills (`src/advisorai/lake/integrity_drills.py`, `scripts/storage_integrity_drill.py`) | #443 |
| S12 | Usage metrics, forecast, alerts (`src/advisorai/resources/storage_usage.py`, `scripts/storage_usage_metrics.py`) | #444 |
| S13 | Bounded `--raw-listing-mode shallow` fallback in `scripts/qualify_rclone_archive.py` (offline part only) | #452 |
| S14 | Dry-run retention deletion planner (`src/advisorai/lake/retention.py`, `scripts/storage_retention.py`) | #445 |

**Operational now (local only):** inventory, budget/pressure reporting
(warn-only by default), catalogue rebuild, placement planning (metadata apply
via `--apply`), archival planning, spool dedup/compaction tools (dry-run
default), and the local/synthetic-backend transfer queue, retrieval cache,
integrity drills, usage events, and retention plan. Per-slice evidence is in
`docs/evidence/storage-s01-…md` through `storage-s14-…md` and
`storage-s13-shallow-listing-2026-12-31.md`; architecture is in
[Architecture](../concepts/architecture.md#storage-lifecycle-hot--warm--cold).

**Owner-gated (not operational claims):** a fresh explicit rclone-crypt
qualification run with Provider B raw-listing resolution — COLD stays
`NOT QUALIFIED` until that root passes ([rclone qualification runbook](../runbooks/rclone-archive-qualification.md));
spool compaction `--apply` on the live spool; state-root/disk placement (`C:`
~14 GiB free cannot host the 100 GiB budget; `/tmp` has ~726 GiB free); and
any S14 retention executor (planner only; no unlink path exists). Real
archival, retrieval, and retention execution remain gated. See the
[owner decision packet](../runbooks/owner-decision-packet-2026-12-31.md)
§§7–10.

## I6 — Hermes and Research Brain: actual research factory

**Optional integration boundary.** The [external workspace service](../reference/open-sandbox-mcp.md) is reference only. Its implementation is outside I1–I9 and PAPER-V1. If evaluated, compare a pinned Hermes mission on the existing qualified route and the candidate adapter using identical inputs. Require source lineage, independent reproduction, durable rejection evidence and cleanup on both paths. A successful lease cannot close I6 or change venue admission.

Consult the [existing infrastructure review](../decisions/0012-agent-permission-and-sandbox-boundary.md#existing-infrastructure-and-migration-decision) before adding launchers. Reuse upstream desktop and browser tooling first. Keep current routes until equivalence and rollback are demonstrated. OpenMausBot remains a viewer design reference.

**Goal:** Real isolated Hermes agents create useful, testable research capabilities, while the Research Brain durably remembers sources, experiments, failures and outcomes.

**Demo:** fetch a permitted paper through real sources (OpenAlex/Crossref/arXiv/author code), extract a source-linked claim, create HypothesisCard, have the actual pinned Hermes runtime implement a narrow candidate/adapter in a sandbox, run independent tests/replay, submit ExperimentArtifact and ValidationReport, and retain both a deliberately rejected candidate and a passing technical candidate.

**Tests:** genuine Hermes task transcript with fixed turn/tool/resource budget and artifact hashes; network/filesystem/credential denials demonstrated by adversarial probes; no write to trusted repository or trading services; repeat task without duplicate ledger artifacts; terminate mid-task and record interrupted truth; trace PaperCard → HypothesisCard → Candidate → Experiment → Validation → Decision. Paper2Code may supply a specific paper-without-code capability only if its code materially improves reproduction, with the exact upstream license and independent replay. Cognee/LLM Wiki/Qanat are retrieval or experiment adapters only if they add measured value without replacing canonical research truth.

The [QuantMind paper-evidence prototype](quantmind-paper-evidence.md) is a
focused Research Brain adaptation for extracting and retrieving page-cited
findings from an admitted PDF. It reuses existing Scout, gateway, coordinator,
registry, and retrieval boundaries, includes an exact-page citation regression
set, and shares the I6-FULLTEXT full-text access blocker.

**PASS:** actual upstream Hermes work safely exports one reproducible candidate; durable source-linked good and bad outcomes survive restart. A stand-in research script or a sandbox-only demo is insufficient.

**Bounded-cycle evidence (not PASS):** `tests/native_delivery/test_i6_research_brain.py` runs one cycle through the existing Scout/coordinator/registry/Factor DSL/retrieval interfaces with no new store and no trading authority: citation-only source intake, a sourced hypothesis, two versioned DSL candidates scored against the preregistered momentum baseline on a labeled synthetic fixture (one accepted, one rejected, both retrievable), plus idempotent rerun, kill-and-resume without duplicate artifacts, and a cancelled job storing nothing. This does not demonstrate the pinned Hermes runtime, its sandbox denials, or a qualified-snapshot replay (`research.replay` momentum exposures remain for market snapshots); I6 stays OPEN until those are genuinely shown.

**Native-harness evidence (not PASS):** Inventory: upstream Hermes Agent (disposable review, `docs/runbooks/external-hermes-review.md`) ≠ AdvisorAI Skill Foundry harness (`capabilities/foundry.py`). `tests/native_delivery/test_i6_hermes.py` runs the bounded native slice — `research/hermes_builder.py` transcribes a validated method packet into one typed DSL candidate inside `HermesIsolationRunner` (default-deny network/secrets, Phase 8 gate fail-closed, credential env stripped) — then independent parent replay decides accept/reject in `ResearchRegistry` (accepted+rejected retrievable, restart-safe, deterministic rerun); adversarial network/filesystem-write/sensitive-path/subprocess/timeout probes all fail closed. Still missing for PASS: actual upstream Hermes Agent run, host-qualified VM backend admission, qualified-snapshot replay; I6 stays OPEN.

**Adversarial denial probes + fresh-process restart (not PASS, 2026-12-11):** `test_i6_hermes.py` now attempts real escapes and asserts guard-flagged denial with parent-side ground truth: network egress to an arbitrary host via `create_connection`, raw socket connect, `getaddrinfo`, and urllib (policy allows no hosts); absolute-path writes/mkdir outside the sandbox dir via `Path.write_text` and `os.open` (target verified absent afterwards); credential-named env (`AWS_ACCESS_KEY_ID`, `AZURE_STORAGE_KEY`, `ADVISORAI_VENUE_PASSPHRASE`, `OPENAI_KEY`, `DATABASE_URL`, `NATS_NKEY`, `NATS_CREDS_FILE`, `RCLONE_CONFIG`, `RCLONE_CONFIG_PASS`, bare `KEY`/`AUTH`, `SSH_AUTH_SOCK`, `REDIS_URL`/`POSTGRES_URL`, …) absent from the child — several previously survived the scrub token list, now closed in `capabilities/foundry.py` by deriving exact names from `config/secrets.py` `SECRET_ENV_NAMES` (no drift) plus token rules (`KEY`/`NKEY`/`CREDS`/`_PASS`/`AUTH`/`_URL`/`PASSPHRASE`/`DATABASE_URL`). One leak stays loud as a strict xfail: ctypes `libc.open` write bypasses the Python-level guards (native syscall containment not attested, see `docs/runbooks/external-hermes-review.md`); a host boundary must close it before any PASS claim. `test_i6_research_brain.py::test_i6_memory_survives_fresh_process_restart` stores the bounded cycle in one interpreter and re-reads it in a fresh interpreter: counts identical, accepted still approved, rejected still rejected, PaperCard→promotion chain and source URL intact, both validations retrievable. Still missing for PASS: actual upstream Hermes Agent run, host-qualified VM/OS backend admission, and qualified-snapshot replay; a real-model candidate remains owner-blocked on LLM authorization. I6 stays OPEN.

**Host-sandbox (bubblewrap) backend evidence (not PASS, 2026-12-11):** `HermesIsolationRunner` gains an opt-in bubblewrap backend (`HermesSandboxPolicy.require_host_sandbox`, auto-detected via `shutil.which("bwrap")`, fail-closed when required but unavailable — never a silent downgrade to in-process guards). The child runs with `--unshare-all` (no network), all capabilities dropped, read-only system/interpreter/repo binds, a writable sandbox dir bind, dedicated tmpfs mounts at `/hermes-tmp`/`/hermes-home` (never on `/tmp`/`/home`, which can shadow binds beneath them), and `--clearenv`; the Python-level guards and credential scrub still run inside as defense-in-depth. The ctypes libc-write probe that previously leaked in-process (strict xfail) is now denied by the mount namespace when bubblewrap is present (`test_sandbox_ctypes_write_bypass_is_known_leak` passes asserting `wrote: False` and the host target absent; strict xfail retained when bwrap is absent), and credential-named env stays absent under the host backend. This is host-boundary evidence for the native harness only — **I6 still OPEN** pending a real-model/upstream Hermes run; no PASS is claimed.

**Real-model upstream Hermes smoke (not PASS, 2026-12-11):** the pinned upstream Hermes Agent (`v2026.8.3`/`0.20.0`, commit `3c27eb6…`) ran one bounded real-model task (synthetic PUBLIC packet → validated HypothesisCard-like JSON in the sandbox) through a host-side LiteLLM proxy on `127.0.0.1` whose config holds exactly one free alias (`openrouter/meta/muse-ember-1.1:free`, verified via `/v1/models`); the real key stayed in the proxy process via `CredentialResolver` scope `LITELLM` and the child received only a synthetic dummy key (hash-asserted absent/present as recorded). Recorded run: 2 calls, US$0.0 estimated (`cost_status: unknown`), 10.7 s, 134.1 MiB peak RSS, artifact SHA-256 `29467879…5503`; 10 Hermes API calls total across development attempts (≤15 bound). Sandbox honesty: bwrap `--unshare-all --share-net` (foundry's no-net backend cannot reach loopback), so **network-egress denial is NOT attested** this run; read-only-bind write denial and host escape-marker absence were probed, credential env scrub asserted. Evidence: `docs/runbooks/external-hermes-review.md` + `external-hermes-real-smoke-2026-12-11.json`, runner `scripts/run_hermes_real_model_smoke.py`. The I6 PASS line (reproducible *candidate* exported, durable source-linked good+bad outcomes surviving restart) is not met — no code candidate, registry persistence, replay, or good/bad pair — so **I6 stays OPEN; no PASS is claimed.**

**Paper→code→experiment demonstrator (not PASS, 2026-12-11):** `scripts/run_paper_code_demonstrator.py` ran the flagship bounded loop end-to-end in 35 s: REAL MOP (2012) OpenAlex fetch (abstract-only fallback, ScienceDirect PDF 403 recorded; DOI `10.1016/j.jfineco.2011.11.003`) → persisted `PaperCard`/`HypothesisCard` → REAL upstream Hermes (2/15 counted calls, hard-kill armed, US$0.0) implemented the exact volatility-scaled 12-1 spec in bwrap (artifact SHA-256 `e8d2a158…ed88`) → candidate executed **only** in a no-network bwrap sandbox → #276-identical evaluation on dev folds 2016–2022 (2023+ truncated before reads) → **REJECTED** outcome persisted in Research Brain either way (evidence `paper-code-demonstrator-2026-12-11.md`, NR-2026-12-11-11): pooled IC +0.0152 < 0.02 gate (5/7 fold wins), net +391.67% vs EW +281.36%; same-run mom12_1 reproduced #276 exactly. Workflow PASS as engineering evidence; candidate rejected scientifically. I6 stays OPEN (full-text paper intake, PIT universe, forward holdout still outstanding).

## I7 — External quantitative and finance-agent capabilities

**Goal:** Integrate specialized tools as **real, bounded contributors**, not as competing trading authorities or never-ending lists of deferred ideas.

**Mandatory initial demonstrations:**
1. **Qlib:** run real Qlib Alpha158 + LightGBM on a frozen equity snapshot with specified universe, train/validation/test windows, feature/label cutoffs and pinned dependencies. Compare out-of-sample rank IC, turnover and returns after costs against simple alternatives. Independently replay selected candidates in NautilusTrader.
2. **TradingAgents:** run the actual upstream bull/bear analysis on the identical dated evidence packet as the existing Equity Council. Count independently verifiable, source-backed corrections, latency and API costs; do not give it order authority.
3. **Optuna:** run a bounded real Optuna study on only the preregistered training/validation split. Retain all trials, seeds, budget and chosen configuration; untouched holdout not used for tuning.
4. **Fast screening:** use Polars/NumPy or VectorBT only for fast screening, followed by the same native Nautilus independent event replay for finalists.
5. **RD-Agent:** run the upstream quant workflow as a bounded factor/model search in the Qlib adapter after the reproducible baseline passes. Keep the final holdout unavailable to the search loop. Attempt a future-data read and verify refusal, retain all trials and rejected candidates, and replay a finalist independently. See the [Qlib workflow](equity-data-and-research-integrations.md#qlib-research-workflow).

### Qlib spike evidence (2026-12-10) — real run, challenger not promoted

**Now works** (real market data, frozen private snapshot; aggregates only leave the machine):

```bash
sha256sum ~/private-advisorai-data/etf-daily-2015-2025-v1/bars.json
# 86183246194fb712… (matches manifest bars_sha256; SPY/TLT 2766 bars each, raw receipts verified)
uv venv --python 3.12 /tmp/i7-clean
uv pip install --python /tmp/i7-clean/bin/python --no-deps pyqlib==0.9.7
uv pip install --python /tmp/i7-clean/bin/python lightgbm==4.7.0 pandas==3.0.5 \
  numpy==2.5.1 scikit-learn==1.10.0 scipy==1.18.0 joblib==1.6.0 filelock==4.4.2 \
  ruamel.yaml==0.19.1 fire==0.7.1 python-redis-lock==4.0.1 redis==8.1.0 \
  loguru==0.8.0 dill==0.4.1 pydantic-settings==2.14.2 mlflow==3.18.1
MLFLOW_DISABLE_AGENT_HINT=1 /tmp/i7-clean/bin/python \
  scripts/run_i7_qlib_benchmark.py \
  --snapshot ~/private-advisorai-data/etf-daily-2015-2025-v1 --workdir /tmp/i7-final-work
```

Setup: Alpha158 features (upstream handler) + `qlib.contrib.model.gbdt.LGBModel`
(`loss=mse, lr=0.05, num_leaves=31, num_threads=1, seed=20261210`); custom 1-day
label `Ref($close,-1)/$close-1` (not upstream's 2-day label, so prediction at
close t earns t→t+1); universe SPY+TLT only (2-asset rank IC is degenerate:
±1/0 per day); splits train 2015-01-01–2019-12-30, valid 2020-01-01–2022-12-29,
test 2023-01-01–2025-12-30 sample dates — train/valid end one trading day early
so every label is observed before the next split starts. `close`/`vwap` use
`adj_close`; raw open/high/low as stored (spike-grade, disclosed in the script).
Versions: python 3.12.3, pyqlib 0.9.7, mlflow 3.18.1 (full), lightgbm 4.7.0, pandas 3.0.5, numpy 2.5.1.
Repeated runs in the clean pinned venv above (single-thread + pinned seed;
multithreaded LightGBM was observed nondeterministic and is not used):
metrics bit-identical to the first spike run, ~45s each; live test 5 passed in that venv.

**Acceptance (test window 2023-01-03–2025-12-30, 750 obs, costs SPY 4 / TLT 5 bps):**

| Check | Observed | Verdict |
|---|---|---|
| Real upstream Qlib train/predict executes (`tests/native_delivery/test_i7_qlib.py::test_live_qlib_alpha158_lightgbm_on_synthetic`) | PASS with qlib installed; skips cleanly without | PASS |
| Snapshot hash/counts fail-closed (`test_snapshot_hash_mismatch_fails_closed`, `test_frozen_snapshot_hash_when_pointed_at_private_data`) | PASS | PASS |
| Out-of-sample rank IC (test) | mean 0.040, hit-rate 46.67% (ties count as misses) | FAIL as signal — near zero |
| Daily top-1 long-only net (Σ bps, after costs) | gross +4335.63, costs 2272.00 (505 turnover units), **net +2063.63** | FAIL vs simple alternative |
| Buy-and-hold same span (simple alternative) | SPY +8767.23 bps, TLT −256.31 bps | Qlib top-1 loses to SPY buy-and-hold |
| AdvisorAI replay baseline, holdout 2023–2025 ([research-replay-v1.md](research-replay-v1.md)) | SPY net 5531.91 / baseline 5539.44 (35 monthly obs, 1 trade); TLT −814.96 / −1607.66 (7 trades) | Not like-for-like: monthly TSMOM-252 vs daily top-1; same window/costs/exposures only |
| Model actually learns | Early stopping at iteration 1 (valid L2 0.500 vs train 0.394) | FAIL — no usable fit on this universe/label |

**Install sizing / shared-venv decision (corrected 2026-12-10 after review):**
pyqlib 0.9.7 wheel is 1.4 MiB, but full upstream deps dry-run to **95 packages**
(jupyter/notebook/ipykernel, gym, pymongo, …; 1 certifi swap) — disproportionate
to force into the shared research venv while other agents use it concurrently,
so the shared venv was **not** mutated. Correction: the first spike used
unpinned `mlflow-skinny` with the shared venv's site-packages on `PYTHONPATH`,
which masked missing deps and cannot prove Qlib's `R` sqlite backend in a
clean env. Re-proven in a fresh venv with **no** shared site-packages
(`/tmp/i7-clean`, 677 MB incl. pandas/numpy/scipy/sklearn/lightgbm): the exact
pinned set in “Now works” above, with full **`mlflow==3.18.1`** (not skinny).
Benchmark metrics are bit-identical to the first run (net +2063.63 bps, IC 0.040,
750 obs) and `test_i7_qlib.py` passes 5/5 in that venv. (Skinny 3.18.1 alone
also passed the clean sqlite probe/run during the fix, but the pinned,
verified set is full mlflow==3.18.1.) Smallest next step: install that same
pinned set into the shared venv when it is quiescent
(`uv pip install --python /mnt/c/projects/advisorai-v3/.venv/bin/python --no-deps pyqlib==0.9.7`, then the named pinned deps), then re-run the script with the shared python.

**Still missing:** NautilusTrader independent replay of any Qlib finalist (none promoted);
RD-Agent bounded search (**DEFERRED** 2026-12-10 — credential-blocked; see RD-Agent evidence below);
TradingAgents dissent trial; Optuna study; shared-venv pin (above); any
universe wider than SPY/TLT (rank IC here is a 2-asset sanity check, not evidence).

**Links:** `scripts/run_i7_qlib_benchmark.py`, `tests/native_delivery/test_i7_qlib.py`,
[research-replay-v1.md](research-replay-v1.md) baseline, frozen snapshot manifest
hash `86183246194fb712…` (private data stays local; only aggregates recorded here).

**Universe expansion 2026-12-10 — dataset v1 built, survivorship caveat explicit:**
`scripts/build_qlib_universe.py` builds a 2010-01-01–2025-12-31 daily universe with
`available_at` (16:00 America/New_York) semantics, Yahoo chart OHLC (split-adjusted,
dividend-unadjusted) kept separate from total-return `close_adj` and per-day
`adj_factor`, SEC EDGAR CIK identity, and a gap-aligned (NaN-filled) Qlib provider.
Attempted 128 tickers (105 current incl. SPY/QQQ/TLT/GLD, 17 delisted, 6 former);
105 present-day names are in the provider, **0 delisted** — Yahoo 404'd every
delisted ticker, Nasdaq likewise, and Stooq's CSV/bulk routes were gated or
denied in this environment (terms also bar redistribution) — so this is **not**
PIT index membership and carries HIGH residual survivorship bias; no unbiased
performance claim may cite it. Qlib Alpha158 smoke over the provider passes at
universe scale (105/105 instruments, 158 features, 2024 sample; features only, no
model or returns). Downloads 43.4 MB total, single cached downloads; raw/provider
stay in gitignored `artifacts/`, hashes+coverage in
`docs/evidence/qlib-universe-manifest.json`. Full source evaluation, coverage/gap
report and bias caveats: [qlib-universe-source-evaluation-2026-12-10.md](../evidence/qlib-universe-source-evaluation-2026-12-10.md).
The “any universe wider than SPY/TLT” item above is satisfied for *features* only;
strategy evidence still requires a licensed PIT/delisted universe. I7 status unchanged.

**Corrected Qlib experiment 2026-12-11 — preregistered, framework PASS, strategies REJECTED:** methodology per audit #259 (compounded returns, next-open open-to-open execution, flat 5 bps equity costs, ≥6-day purged yearly folds 2016–2025, horizon label `Ref($open,-6)/Ref($open,-1)-1`), preregistered in [qlib-corrected-experiment-preregistration-2026-12-10.md](qlib-corrected-experiment-preregistration-2026-12-10.md) before any run (deviations D0/D1 logged there; a first completed run with an execution-day accounting bug — LGBM −79.00%, BH-EW 0.00% — was superseded in full by the corrected rerun). Results in [qlib-corrected-experiment-results-2026-12-10.md](qlib-corrected-experiment-results-2026-12-10.md): pooled compounded net / mean weekly IC — Top20-LGBM eq +860.49% / +0.0125 (Sharpe 0.928, maxDD −53.19%, costs 3218 bps), Top20-Ridge eq +941.81% / +0.0187 (0.959, −47.34%, 3401.5 bps), vol-scaled variants strictly worse, momentum-252 +880.37% / +0.0070 (571.5 bps), buy-and-hold EW +621.21% — all on the VIEWED, HIGH-survivorship 105-ticker window (levels upward-biased; no untouched-test claim). Preregistered gate (IC>0.02 AND beat both baselines): **no candidate passes** (LGBM fails both; Ridge fails IC by 0.0013, applied as registered) → all model strategies REJECTED FOR PROMOTION (NR-2026-12-10-05). Framework execution itself passes: 632/632 provider files manifest-verified fail-closed, label alignment max abs diff 5.9e-8, 10/10 folds, determinism refit diff 0.0. CVXPY not used (absent from pinned venv, preregistered). I7 status unchanged (OPEN).


**CVXPY-in-the-loop experiment 2026-12-11 — preregistered, framework PASS, weighting REJECTED:** identical #263 Top20-LGBM signals (stage-1 sanity recomputation exact: eq +860.4918%, momentum +880.3717%, IC +0.012452402532482927), weights from `PortfolioOptimizerPort.solve_mean_variance` (CVXPY 1.9.4/CLARABEL in the shared venv, scope-enabled; γ=2.0, max_weight=0.20, turnover L1≤1.0, in-objective 5 bps — single registered point, no tuning) in [qlib-cvxpy-experiment-results-2026-12-11.md](qlib-cvxpy-experiment-results-2026-12-11.md): CVXPY compounded net **+378.64%** (gross +481.65%, Sharpe 0.748, maxDD −43.40%, costs 1948.8 bps; 515/518 solves optimal, 3 counted fallbacks) vs equal-weight +860.49% and momentum +880.37% on the same VIEWED span — gate (beat both baselines net, IC>0.02) **fails all three legs** → REJECTED FOR PROMOTION (NR-2026-12-10-07; even a pass would require a forward holdout, never promotion from this viewed window). Optimizer framework execution itself passes. I7 status unchanged (OPEN).
### RD-Agent spike evidence (2026-12-10) — DEFER; discovery loop blocked on credentials

**Verdict: DEFER (framework-vs-strategy separated).** Full memo:
[rdagent-spike-verdict-2026-12-10.md](rdagent-spike-verdict-2026-12-10.md);
preregistration (before candidate runs):
[rdagent-spike-preregistration-2026-12-10.md](rdagent-spike-preregistration-2026-12-10.md).
Real install measured: `rdagent==1.0.0` (MIT, Python >=3.10; well-tested
3.10/3.11) into isolated `/tmp/rdagent-spike-venv` (Python 3.11.15) =
**1.6 GiB** (1.7 GiB after the pandas fix below); dry-run vs the shared
`/tmp/i7-clean` Qlib venv would install 189 packages and downgrade its
pinned mlflow 3.18.1 → 3.18.0, so i7-clean was **not** mutated. Core loop
(hypothesis generation, CoSTEER coding, code/format/value/final
evaluators, summarizer) requires credentialed LiteLLM chat + embedding
models — defaults `gpt-4-turbo` / `text-embedding-3-small` with empty
key; a $0 probe failed `Missing credentials` after 10 retries, no paid
call made, no secret sourced. Second blocker: fresh-resolved
`pandas==3.1.2` breaks `QlibFactorRunner` import (pandarallel skew);
pinning `pandas==2.2.3` in the spike venv fixes it (deviation logged in
the memo). Credential-free slice ran for real on the preregistered
labeled SYNTHETIC fixture (16 candidates, search/step split with 1-day
purge, 5 bps/unit turnover, compounded): RD-Agent's six non-LLM
evaluators + `deduplicate_new_factors` matched the manual loop's
selection and step result exactly (`px_dev_ma20`, step net +45.96%) at
~3× wall-clock (18–21 s vs 6.1–6.6 s; peak RSS ~543–551 MiB both, two
runs deterministic). That validates plumbing only — RD-Agent discovery
quality is **untested**, not rejected. Revisit only via the memo's
bounded credentialed proposal (≤20 proposals, owner-capped spend,
withheld final window, Nautilus replay). Logged as
NR-2026-12-10-06. I7 status unchanged (OPEN).

**Bounded credentialed trial 2026-12-11 — plumbing PASS at $0, discovery does not beat manual; DEFER stands.** Full memo: [rdagent-trial-verdict-2026-12-11.md](rdagent-trial-verdict-2026-12-11.md); machine evidence: `docs/runbooks/rdagent-trial-2026-12-11.json`. The §4 bounded proposal ran tightened (≤5 proposals, ≤30 upstream calls hard-killed proxy-side, 20-min wall, $0): hypothesis → experiment conversion → CoSTEER coding via local `FactorFBWorkspace` subprocess (no docker/`qrun`) → RD-Agent coder evaluators → shared spike evaluator, with chat via loopback LiteLLM proxy to `openrouter/meta/muse-ember-1.1:free` (key only in proxy env) and embeddings via the local BGE-small server (`scripts/run_local_embedding_server.py`). Result: 4 proposals generated and evaluated (`mom20`, `rev5`, `ma20`, `lowvol20`), all accepted by RD-Agent's own evaluators; 18 upstream chat calls (zero retries consumed; session total 20 incl. one disclosed failed attempt), 8 local embedding calls, child wall 391.7 s vs 6.0 s manual loop. Best proposal `ma20` exactly ties the manual-grid best `px_dev_ma20` (search IC 0.1147, step net +45.96%) — rediscovery, not a beat; two proposals are negative-IC yet `final_decision=True`, confirming RD-Agent acceptance judges implementation, not alpha. Success bar (beat manual best on step, then Nautilus replay) not met; retry-env errata (unprefixed `LLM_SETTINGS` defaults in-effect this run, hard stop unaffected) recorded in the memo. RD-Agent stays DEFERRED as an active-plan item; revisit only via the memo §4 protocol with owner-set budget. I7 status unchanged (OPEN).

**TradingAgents surface probe 2026-12-11 — NO model calls; upstream pivot found, bounded design ready:** full evidence in [tradingagents-surface-probe-2026-12-11.md](tradingagents-surface-probe-2026-12-11.md). Upstream `main` (v1.0.2, `647ae8b…`, checked out at `~/advisorai-external/tradingagents`, 18 MiB) is now a TypeScript CLI with **no bull/bear debate graph**; the admitted Python surface survives on tag `v0.7.1` (`c454491…`). On that pin: `openai_compatible` provider + `backend_url` (env `TRADINGAGENTS_LLM_BACKEND_URL`, tier keys `TRADINGAGENTS_QUICK/DEEP_THINK_*`) points at a loopback LiteLLM proxy exactly as in the Hermes smoke; bare `create_bull_researcher`/`create_bear_researcher` nodes take a hand-built `AgentState` (no packet parameter exists on `propagate()`, whose analysts fetch live Yahoo/SEC data) and cost exactly `2·max_debate_rounds` tool-free invokes, whereas a full-graph run is 12 expected / 95 worst-case invocations at defaults before SDK retries and is unbounded via Memory-Log settlement. License Apache-2.0 both surfaces. Footprint (dry-run only, nothing installed): Python resolves 84 pinned packages and would replace pandas 3.0.5→3.1.2 in the shared venv (conflicts with the RD-Agent pandas pin → isolated venv required); TS main resolves 203 packages via `npm ci --dry-run`. Bounded design: bare nodes on the identical synthetic council packet, `llm_max_retries=0`, proxy-counted hard stop `N=2` at `max_debate_rounds=1`, no order authority. I7.2 trial itself has **not** run; I7 status unchanged (OPEN).


**TradingAgents bounded bull/bear trial 2026-12-11 — COMPLETED (2 calls, US$0.00); I7 stays OPEN:** full evidence in [tradingagents-trial-2026-12-11.md](tradingagents-trial-2026-12-11.md), machine record [`../evidence/tradingagents-trial-2026-12-11.json`](../evidence/tradingagents-trial-2026-12-11.json). `scripts/run_tradingagents_trial.py` ran bare upstream `create_bull_researcher`/`create_bear_researcher` (pin `v0.7.1`/`c454491…`, isolated `/tmp/ta-trial-venv` 307 MiB, shared venv untouched) on the identical synthetic PUBLIC council packet (slot-mapping disclosed: full packet → `market_report`, other slots empty, `asset_type=crypto`) inside bwrap `--share-net` (egress denial **not** attested, disclosed) against a host LiteLLM proxy holding the single free alias `openrouter/meta/muse-ember-1.1:free` (`num_retries: 0`, real key by-name via `CredentialResolver` LITELLM scope only). Counting hard stop proven: proxy-log poller armed to kill the worker past N=2 (`llm_max_retries=0`), observed exactly **2** `POST /v1/chat/completions`, poller never fired, proxy shut down in `finally`; credential isolation asserted child-side (real-key hash absent, dummy key only, expected env names only). Results: Bull 16.4 s (520 in / 2964 out), Bear 19.5 s (1727 in / 3416 out), both `finish_reason=stop`, US$0.00 (single `:free` route). Vs council attempt-4 (support 3/4, skeptic oppose, gate LONG): **qualitatively aligned** — Bull argues the small stop-defined starter (supporting position), Bear opposes on the 45% base rate (skeptic position); neither invented packet-external data. Adjudicated counts: **1** independently verifiable source-backed correction (Bear's breakeven: at 45% hit rate wins must average >55/45≈1.22× losses vs the 1.5% stop — arithmetic from packet numbers) and **1** novel derived objection (payoff asymmetry), the rest reframing; no new packet-external evidence. First I7.2 data point, not an adoption case — bare nodes only, legacy pin, n=1 synthetic packet, late-filing fixture not run. **I7 status unchanged (OPEN).**

**Scoped candidates:** Trading-R1 for a distinct difficult financial reasoning role; ai-hedge-fund for a reproducible valuation method; EdgarTools for parser robustness; skfolio/CVXPY for one allocation need; LEAN for occasional cross-engine checks; Freqtrade for selected lookahead-test methods; QuantaAlpha/AlphaAgent/WorldQuant tools only after exact code/license/rights/role reviews. FinceptTerminal was accepted as a UX and connector reference. Run an explicit evaluation of one named separable component against the existing UI or a direct client before adopting code. Record maintenance, license and provider rights, measured incremental value and the resulting decision. OpenTerminal remains a separate reference. Reject duplicating OMS, risk, data truth or execution just to increase library count.

**PASS:** each selected initial tool executes its native implementation, emits a typed, reproducible result, and has a named value/cost comparison. A challenger that loses a fair benchmark is recorded as rejected; no pretend improvement.

**Simple-baseline benchmark 2026-12-10 (precondition note for I7.1):** the preregistered quant-quality comparison (see I4 note above) is the simple-alternative baseline any Qlib/Alpha158+LightGBM claim must beat: on the private holdout no lagged-return model — LightGBM included — beats naive MAE on TLT or buy-and-hold net on both symbols after costs. Qlib/RD-Agent/Optuna work stays gated on beating these recorded baselines on untouched windows; all trials and rejections retained per I7.3/I7.5. I7 status unchanged.

### Qlib spike audit (2026-12-10) — corrected accounting; framework PASS, strategy REJECTED

Full memo: [i7-qlib-audit-2026-12-10.md](i7-qlib-audit-2026-12-10.md) (original #242 results preserved verbatim there; audit reran the pinned config and reproduced the recorded aggregates bit-identically — gross 4335.627934071717, cost 2272.0, net 2063.627934071701, turnover 505, IC 0.04, 750 obs — then recomputed accounting on the same predictions; 2023–2025 is VIEWED data, retrospective only). Per-suspect verdicts:

- **(a) Arithmetic vs compounded — CONFIRMED mismatch, verdict unchanged (widens).** Original strategy totals are arithmetic Σ bps while buy-and-hold is the compounded endpoint. Like-for-like compounded: top-1 gross +4863.31, **net +1841.30 bps** vs SPY buy-and-hold +8767.23 (net of entry+exit +8752.22) — gap 6910.92 bps, wider than the recorded mixed 6703.60. TLT flips sign by method (arithmetic +77.00 vs compounded −256.31).
- **(b) Execution timing — CONFIRMED optimistic close-*t* fills; no feature/label look-ahead** (trailing features, 1-day label purged at both split boundaries). Lag-1 close execution: net +1550.01 bps compounded. Next-open open-to-open: +3727.16 vs SPY +8663.58 gross on that window. All timings lose to SPY buy-and-hold.
- **(c) Adjusted-close mixing — REFUTED.** Stored OHLC are adjustment-consistent with `adj_close` (yearly mean open/adj_close 0.9993–1.0008 every year; `adj_close` inside [low, high] on 2766/2766 bars per symbol). The script docstring's "raw OHLC" wording was wrong and is corrected; data fed to Alpha158 are coherent.
- **(d) VWAP substitution — CONFIRMED, immaterial.** `vwap := adj_close` makes Alpha158's sole vwap feature `VWAP0 = $vwap/$close` identically 1.0 — the only constant of 158 columns in every segment; the fitted tree never splits on it. True VWAP was untested (snapshot has none).
- **(e) Turnover/costs — arithmetic REFUTED as erroneous; definition caveat CONFIRMED.** 505 units = entry 1 + 252 switches × 2 (126 each direction); cost 4 + 252×9 = 2272.00 bps exactly. One-way turnover is 252.5. Omitted final exit (4.73 bps compounded) and gross-quoted buy-and-hold (−15.01 bps SPY) are immaterial; costs are 52% of arithmetic gross but gross already trails SPY by 3903.92 bps compounded.
- **(f) 100% concentration — CONFIRMED material.** Always fully invested in one asset (SPY 435 d / TLT 315 d; 80 exact-tie days all resolved to SPY by `max()`; 188 days both predictions negative yet still long). Static 50/50 on the same predictions: +3728.68 bps compounded, max drawdown −13.36% vs top-1 −24.42%. Cash-if-both-negative is worse (+1267.08). No variant approaches SPY buy-and-hold.
- **(g) 2-asset degeneracy — CONFIRMED.** Rank IC is ternary (350+/320−/80 ties; hit-rate 46.67% < 50% yet mean +0.040 is a tie-denominator artefact). Default `CSZScoreNorm` on a 2-asset cross-section collapses train/valid labels to exactly ±0.707107 (sign only, magnitude discarded).
- **(h) Early stopping/config — stop at iteration 1 CONFIRMED; config-cap causation REFUTED.** qlib defaults (1000 rounds, 50-round early stop; script sets neither) trained 51 trees, truncated to 1; valid L2 worsens 0.50035 → 0.52157 while train L2 falls to 0.28698, so more trees overfit further. `lr`/`num_leaves` remain untuned (bounded claim).

**Separated verdicts:** Qlib *framework* integration **PASS as an engineering spike** (real provider/handler/train/predict, fail-closed snapshot checks, bit-identical pinned reruns) — engine not rejected, but a 2-asset spike evidences execution only, not ranking quality. The tested *strategy* (2-asset daily top-1 Alpha158 + 1-tree LightGBM) is **REJECTED FOR PROMOTION** (negative-results log NR-2026-12-10-03); reopen requires a wide universe, preregistered compounded next-open accounting, walk-forward purging and a fresh forward holdout. I7 status remains **OPEN** (RD-Agent, TradingAgents, Optuna, Nautilus replay still outstanding). Corrected-accounting helpers: `evaluate_top1_compounded` in `scripts/run_i7_qlib_benchmark.py`; rerunnable audit: `scripts/audit_i7_qlib_accounting.py`.

**karpathy/autoresearch evaluation 2026-12-11 — methodology ADOPTED-IN-PLAN (adapted), upstream code REJECTED:** full memo [autoresearch-evaluation-2026-12-11.md](autoresearch-evaluation-2026-12-11.md) (upstream inspected at `228791f…`: frozen `prepare.py` harness + pinned val shard, single editable `train.py`, fixed 5-minute budget, `val_bpb` keep/discard loop with untracked `results.tsv`). AdvisorAI adopts the loop shape mapped to existing owners — frozen #276 accounting/dev folds as the harness, factor-only candidate surface, fixed wall+call budgets, complete registry trial log incl. crashes — under finance guards upstream lacks: 2023+ consumed-window exclusion before reads, purging/embargo, trial-count-adjusted keep threshold with min-improvement delta, survivorship labeling, no promotion authority, Hermes bwrap sandbox, cost-realistic accounting, bounded mission (upstream `NEVER STOP`, host execution, and `git reset`-as-discard rejected). License: README claims MIT but no LICENSE file / GitHub `license: null` at the inspected commit — no vendoring; reimplement. No code in this slice; a future preregistered mission slice must first prove the guards with adversarial fixtures. I7 status unchanged (OPEN).

## I8 — Multi-asset paper trading

**Goal:** three qualified fake-funds profiles with a documented instrument,
data and strategy allowlist.

| Profile | First route | Required proof |
| --- | --- | --- |
| Crypto spot | Binance Spot Testnet first. Evaluate Kraken Spot for entitled market data and [its official CLI's spot paper workflow](https://github.com/krakenfx/kraken-cli/blob/main/README.md) as a rehearsal candidate. Qualify a Kraken venue route only after verifying a supported fake-funds spot endpoint and account. | Exercise BTC and ETH coverage, venue symbol and precision rules, fees, partial fills, outage, restart and reconciliation. Local CLI simulated fills are rehearsal evidence. Kraken's [documented derivatives demo](https://support.kraken.com/ca/articles/360024809011-api-testing-environment-derivatives) covers derivatives. |
| U.S. stocks and ETFs | IBKR Paper through the pinned NautilusTrader adapter. Alpaca Paper is a separately qualified fallback candidate. | Exercise AAPL, SPY and TLT research. Prove routing, fill, fees, account/position reconciliation, corporate-action accounting and market-calendar handling. Verify [paper account and market-data entitlements](https://www.ibkrguides.com/clientportal/aboutpapertradingaccounts.htm). |
| U.S. listed equity/ETF options | IBKR Paper first. Validate option discovery, underlying/contract identity, data permissions and support in the pinned adapter. | Start with a long, single-leg, defined-risk contract. Validate expiry, strike, right, multiplier, tick/lot size, quote/chain freshness, spread and mark, max premium loss, fee and position math. Test expiration/exercise/assignment records in replay and require a demonstrated close or operational management path before admitting a profile. Broader contract types and strategies require their own qualification. |

A [London Strategic Edge](equity-data-and-research-integrations.md#london-strategic-edge-evaluation)
research result may inform options discovery, but I8 requires entitled quote
and venue evidence for the selected IBKR Paper route. LSE data is excluded
from I8 venue qualification and PAPER routing/reconciliation.

**PASS:** each profile records an eligible nonzero order, venue paper or testnet
acknowledgement and fill, matching ledger cash/positions/fees, cancel or reject
handling, and zero resubmissions after restart. A missing fill or unsupported
adapter path keeps the corresponding profile open. Wrong-venue instruments,
stale inputs, missing entitlements, recovery mismatches and production
endpoint configuration must fail closed before submission.

**IBKR code-side preparation evidence (2026-12-10; packet P4, no network/account/orders):** `CredentialScope.IBKR_PAPER` added with exactly four non-secret names (`IBKR_PAPER_HOST/PORT/CLIENT_ID/MODE`); one-scope fail-closed resolution and disjointness from every other scope proven with synthetic values. `IbkrPaperProfile` (`advisorai/execution/ibkr_paper.py`) enforces loopback host, paper ports 4002 (Gateway) / 7497 (TWS), decimal client id, and mode exactly `paper` — live mode, live ports 4001/7496, and non-loopback hosts are refused fail-closed (tests in `tests/execution/test_ibkr_paper_profile.py`). `OfflineIbkrPaperContractDouble` is a contract-test double only: it composes with `NativeVenueAdapter` structurally but every transport method fails closed (no network, no order capability). **Still missing:** owner's IBKR paper account + Gateway setup (exact steps in `docs/operations/credential-gaps-2026-12-10.md` P4), the pinned NautilusTrader IB adapter qualification, and all I8 profile PASS proofs above. I8 remains **OPEN**.

## I9 — Joined autonomous paper workstation

**Goal:** All upstream engines work together for a complete session; the only routine human action is to start/stop or approve bounded scope changes. No autonomous live-capital authority.

**Demo:** the actual data/model/agent/research stack produces auditable evidence and an approved strategy proposal, deterministic Portfolio Constructor and RiskKernel assess it, Nautilus/OMS route eligible fake-money orders, broker reconciliation and TCA/outcomes persist, Research Brain links later evidence, and the next owner session recovers state before any new action.

**Tests:**
1. Pin one reviewed release/config for a full owner-started 5–8-hour session (shorter smoke tests are preparation only). Prove real agent/model/engine invocation, source-to-outcome trace and clean stop.
2. Prove no-trade/ABSTAIN when quorum, model or data is missing; exactly zero unauthorized paper submissions.
3. Inject stale source, provider loss, venue outage, ambiguous ACK, duplicate fill, worker death and unclean shutdown. Reconcile account and orders before resuming; zero duplicate submissions and zero unresolved safety/data-integrity incidents.
4. Check model loading and GPU/resource cleanup across repeated sessions; no leaked locks, leases or credentials.
5. Record independent strategy admission evidence and meaningful forward paper outcomes after measured fees/slippage. A model or strategy that does not beat its agreed benchmark is rejected, not promoted.
6. Complete and cross-reference the existing PAPER-V1 P06 and P08–P10 acceptance work and reviewed operational sign-off. The suggested 20–30 meaningful sessions / 100–150 hours are planning targets, not automatic success.
7. Pass the [professional dashboard acceptance sequence](secure-operator-dashboard.md#delivery-and-acceptance) with real source and paper artifacts. Demonstrate portfolio and P&L, execution, risk, news, research/model drill-down and Markets & OpenBB during the joined session.
8. For the full workstation, demonstrate the same query → source-linked evidence → agent proposal → eligible paper intent → reconciliation → saved outcome workflow for separately admitted crypto, equity/ETF and options profiles. Test an agent request to submit directly, expand its scope or change risk limits. Each must be denied with no venue call. A missing market or route stays visible in the operator surface.

**PASS (INTEGRATION):** native components and end-to-end fault/recovery proofs all pass. **PAPER ADMITTED:** additionally the exact approved strategy/venue/data/resource profile passes PAPER-V1 with human review. **LIVE:** never implied or authorized by either result.

**P06 forward-window audit presentation (2026-12-10, read-only — see [`p06-forward-window-audit-2026-12-10.md`](p06-forward-window-audit-2026-12-10.md)):**
- **Now works:** nothing new is armed or runnable live; the audit itself is reproducible from `docs/plans/btcusdt-paper-v1-candidate.md` (Amendments 1–11), `.github/workflows/btc-shadow-record.yml`, and PR #231's scorer patch. Dry-run collection still succeeds daily (logs-only artifact).
- **Acceptance:** 181-count derivation PASS (preregistered; inclusive count verified); 2027-06-04 earliest-verdict **FAIL → corrected to 2027-06-05** (Jun 4 fill bar still forming on Jun 4); Dec 4–10 backfill: Dec 4–8 valid missed placeholders, Dec 9 quarantined-by-stamp-artifact, Dec 10 unrecorded in a Dec 10 dispatch; already-usable scored evidence: **none** (`SHADOW_LIVE_ARMED` unset, live schedule gate-failing, no artifacts).
- **Still missing:** owner arming decision + scorer merge (PR #231, with corrected timeline/step 2), 181 recorded dates with fill observability, and a dispatch-stamp-after-collect workflow fix (separate reviewed change). Owner: repo owner.
- **Next deliverable:** owner-armed first genuinely scored schedule day (2026-12-10 bar via the 2026-12-11 01:30 run) with missed placeholders for Dec 4–9 — or an explicitly recorded decision not to arm, leaving the window unstarted.
- **Owner-arming packet (2026-12-11, docs only — nothing armed; see [`p06-owner-arming-packet.md`](p06-owner-arming-packet.md)):** exact owner arm sequence cross-checked against `btc-shadow-record.yml` (set `SHADOW_LIVE_ARMED=true` → backfill dispatch Dec 4–9 → Dec 10 via next 01:30 schedule), $0/public-data cost basis, one-command disarm, 181-decision timeline to the 2027-06-05 verdict (conditional Jun 3 case), and per-step verification commands. Live state at packet time: variable unset, live schedule gate-failing nightly, dry-run green. Pointer only — **no P06 row flip; P06 stays OPEN.**

**Integrated smoke run evidence (2026-12-10, stage 4 on merged main incl. #255/#256/#257 — preparation for I9 test 1, not the 5–8h session of test 1):**
- **Now works:** `PYTHONPATH=src .venv/bin/python scripts/run_i9_e2e.py --work-dir /tmp/i9s4-evidence` (also `tests/native_delivery/test_i9_integrated.py`, 8 tests). Two scenarios in one run. *Real-data (unchanged):* SEC PIT (REAL_SEC_SNAPSHOT AAPL) → Hamilton → production packet join → council LONG + ABSTAIN → Hermes DSL **REJECTED** (0.5714) → production replay gate typed no-trade (solver never called) → probe-only RiskKernel reject → reconciled → registry. *Synthetic ACCEPTED (stage 4, labeled `SYNTHETIC_ACCEPTED_CANDIDATE_SCENARIO_NOT_MARKET_DATA`):* alternating-series negate-delta candidate **ACCEPTED** (hit-rate 1.0 vs opposite baseline 0.0 via the same shared `_hit_rate` scoring) → same `solve_if_replay_accepted` gate invokes CVXPY (weights `[0.9, 0.1]`) → cost-aware production sizing (`sized_quantity=1.4136`) → RiskKernel approves main / rejects oversized probe → real NautilusTrader 1.231.0 fill (1.4136 BTC @ 63479.99, fee 89.73531386) → engine cash == expected cash → `ReconciliationService` reconciled → registry factor/experiment/validation (approved) with scenario ids in metrics. *Fault leg:* `run_accepted_scenario(interrupt_after_sizing=True)` persists `accepted-state.json` and raises before any ledger exists; restart verifies persisted state equals recomputed deterministic ids/hashes and executes exactly once (duplicate fill re-presentation leaves cash unchanged). Stage-4 run: 35.7s, 645MB RSS.
- **Acceptance:** accepted path PASS (gate invoked, sized, RiskKernel-approved, exactly one fee-bearing fill, reconciled, registry validation approved, traceability SEC/proposal→DSL hash→optimizer input hash→order/fill/reconciliation ids asserted in both scenarios); fault leg PASS (no ledger pre-kill, state-verified resume, zero duplicate fills/submissions); rejected path PASS unchanged (typed no-trade, zero submissions); abstention/risk-probe/PIT-leakage/Hermes/cost-aware-sizing PASS (stages 2–3, still in suite, 8 tests total).
- **Still missing:** (1) accepted candidate is a labeled synthetic fixture constructed directly (not Hermes-builder-emitted, not a qualified market panel) — accepted-on-real-data evidence still absent; (2) fault leg is an in-process simulated interruption between sizing and submit, not an OS process kill / unclean shutdown / venue outage — no worker-death, duplicate-venue-fill, or stale-source injection (I9 test 3) yet; (3) council FunctionModel only, no live LLM; non-SEC packet sources remain I2 frozen packet; (4) simulated venue only, no I8 stock/options profiles; (5) I9 tests 1–8 otherwise unproven: no pinned 5–8h owner session, no restart-survival of a full owner session, no dashboard sequence, no forward paper outcomes, PAPER-V1 P06/P08–P10 still open (P06 arming packet merged via #256; owner decision remains the gate).
- **Next deliverable:** an accepted candidate scored on a qualified market panel driven through gate→Nautilus, and an OS-level kill/restart leg; then the pinned owner session (I9 test 1).

**Stage-5 virtual-duration evidence (2026-12-11, labeled `SYNTHETIC_VIRTUAL_CLOCK_NOT_REAL_DURATION` — virtual DONE, real-duration pending; I9 test 1 not yet met):**
- **Now works:** `PYTHONPATH=src .venv/bin/python -m pytest tests/native_delivery/test_i9_stage5_virtual_session.py -q` (3 tests). New injectable clock seam (`src/advisorai/session/clock.py`: `RealSessionClock` default / `VirtualSessionClock`; wired into `PaperOwnerApplication` cutoffs, scheduler waits and the runtime deadline in `src/advisorai/session/application.py`, exported from `advisorai.session`). A virtual clock requires the accelerated cadence and a bounded deadline, and fails closed otherwise. The production owner path (supervisor lock/checkpoints, scheduler, `PaperRuntime`, RiskKernel/OMS, local simulated paper venue — no venue writes) now also reconciles account/orders every scheduler cycle, including abstain cycles, and halts UNCLEAN on a mismatch.
- **Acceptance:** clean leg PASS — virtual start 2026-12-11T00:00Z, exactly 8 hourly cycles (checkpoints/watermarks T+0h…T+7h, 8 distinct checkpoint hashes, snapshot ids and durable runtime-cycle cutoffs), reconciliation invoked and clean at every cycle instant, clock ends at T+8h (virtual elapsed 28800s), session end `clean`/`reconciled`, leases released, owner record removed, wall time well under the 60s limit (observed ~1s of session work). Fault leg PASS — injected data-lane fault at virtual T+3h halts the session operator-visibly (`outcome=unclean`, `worker_error:RuntimeError` in the persisted session end record, exit code 2) after exactly 3 checkpointed cycles; no cycle at/after T+3h ran. Guard leg PASS — virtual clock with real cadence or without a deadline is refused at construction.
- **Still missing:** the pinned real-duration 5–8h owner session of I9 test 1 (this is a fake-clock rehearsal on the deterministic local fixture lane, not real elapsed time, market data, or a qualified strategy panel); OS-level kill/restart and I9 test 3 fault classes beyond the T+3h data fault; live LLM and I8 profiles unchanged from stage 4. I9 stays **IN PROGRESS**; no PAPER-V1 row flips.
- **Next deliverable:** OS-level kill/restart leg over a virtual session, then the pinned real-duration owner session (I9 test 1) when an admitted strategy/profile exists.

**OS-kill/restart leg (2026-12-29, synthetic rehearsal — preparation for I9 test 3, not its closure):** `tests/native_delivery/test_i9_oskill_restart.py` spawns `scripts/run_i9_oskill_child.py` (the stage-5 production owner on a slowed virtual clock), SIGKILLs its process group mid-run after ≥3 durable checkpoints (target verified by pgid + `/proc` cmdline), and restarts it against the same ledger. Proven: killed session never fabricates an end record; restart classifies `crash_recovery`/`recovery`, resumes at the first cutoff after the last durable checkpoint, ends clean/reconciled; the pre-kill event list is an exact append-only prefix of the post-restart ledger in every namespace; zero duplicate idempotency keys/event/order/fill ids (1 order + 1 fill pre-kill, still 1+1 post-restart); all checkpoint hashes recompute and cutoffs strictly increase with no repeats; SQLite `integrity_check` ok. Evidence: [`i9-oskill-restart-2026-12-29.md`](../evidence/i9-oskill-restart-2026-12-29.md) (+ JSON). **Still missing:** I9 test 3's remaining classes (venue outage, ambiguous ACK, duplicate venue fill, stale-source injection) and the integrated-release proof (P09); I9 stays **IN PROGRESS**, no PAPER-V1 row flips.

**Dashboard acceptance sequence (2026-12-31, gap I9-DASHSEQ — preparation for I9 test 7, not its closure):** `scripts/run_i9_dashboard_acceptance.py` starts the loopback dashboard API (`python -m advisorai.api.dashboard_server`, dev mode) bound to real I9 smoke artifacts (stage-5 virtual-clock ledger + TraceStore; I9 e2e research registry, no-trade and labeled accepted-scenario ledgers) and cross-checks every served value against the SQLite artifacts; full per-screen evidence and exact commands are in [`docs/evidence/i9-dashboard-seq-2026-12-31.md`](../../docs/evidence/i9-dashboard-seq-2026-12-31.md). **PASS:** session traces (9 real TraceStore rows, 8/8 ledger checkpoint hashes match, empty store returns `[]`) and operator security/UI (CSP/security headers; `npm run build` + static loopback fetch 200; no secret env names in bundle). **FAIL with exact blockers:** portfolio/P&L (positions/marks match ledger `fill_applied`, but P&L is `not calculated`, no cash/fees/equity curve); execution (orders/fills/traceability match ledger and manifest including accepted fill `afaa83f6-...`/reconciliation, but fees/slippage/venue ack are not projected and e2e ledgers lack decision chains); risk (ledger-mode `overview.risk_limits=()`, source-health empty without a Phase 3 snapshot); news and Markets & OpenBB (no workspace or API route — all probed paths 404); research drill-down (8 registry records + 4-record lineage served, but no Chronos/TimesFM checkpoint or abstention); SEC facts operator view (503 `SEC facts snapshot failed integrity verification` on the minimal I9 fixture; no real out-of-tree snapshot on this machine). **Still missing:** news and Markets & OpenBB screens, ledger-backed P&L/cash/fee/risk-limit/drawdown/stale-source projections, real SEC snapshot render, model checkpoint drill-down, and protected-auth/keyboard/latency acceptance. I9 test 7 remains unproven; I9 stays **IN PROGRESS**; no board/tracker row flips.

Before enabling an external venue profile, bind its owner approval to the
exact strategy code and configuration, allowed instrument set, paper account,
and reviewed data/risk profile. Check that approval using the trusted runtime
identity. Model- or proposal-supplied labels cannot grant it. A local reference
strategy is suitable for simulator rehearsal only.

## Tool policy: core is not the same as admitted

| Role | Selected integration/core priority | Alternative or conditional, not blanket rejection |
| --- | --- | --- |
| Event backtest and execution | NautilusTrader (I1) | LEAN only independent spot-check; Freqtrade selected research test |
| Typed multi-agent execution | PydanticAI/Pydantic Graph (I2) | TradingAgents added as source-backed specialist challenger (I7) |
| Workflows + feature graph | Prefect and Hamilton (I3) | No parallel scheduler/feature DAG without demonstrated gap |
| Model inference + routing | Chronos, TTM-R2, Kronos, LightGBM, FinBERT, local decision adapter, and OpenAI via the approved gateway (I4) | Required TimesFM comparison with a permitted checkpoint. TimesFM 3, TTM-R3, Kronos-base and TabPFN-TS remain research challengers |
| Sources and scientific truth | Qualified market/option data, SEC/issuer, macro, research papers, PIT lake, and an approved OpenBB V5 integration (I5) | EdgarTools and alternative feeds for specific gaps |
| Autonomous builder/memory | Hermes, Research Brain registry (I6) | Paper2Code, Cognee, LLM Wiki, Qanat scoped capability additions |
| Quant research | Qlib with bounded RD-Agent, Optuna, fast screening and independent native replay (I7) | QuantaAlpha, AlphaAgent, alternative optimizers after safety, license and marginal-value review |
| Multi-asset venue | Binance Spot Testnet for crypto first, IBKR Paper for U.S. stocks/ETFs and options first (I1/I8) | Kraken Spot paper and Alpaca Paper require separate account/API and recovery evidence |

**Revisit rule:** For any tool presently marked DEFERRED in the historical technology register, do not silently change its historical decision. Create an explicit dated disposition with chosen role, exact upstream/license, proposed native trial, scope, benchmark, resource/cost estimate, owner and PASS/REJECT trigger. If it provides a distinct needed function, move it into the delivery queue without waiting for unrelated PAPER-V1 profitability. The core library integrations I1–I4 are **not** optional challengers just because their operational admission is pending.

## Required documentation presentation for every implementation PR

Every phase PR updates **this board** plus:
- **Now works:** a runnable, copyable CLI/session command, with exact output excerpt and upstream evidence.
- **Acceptance:** concise test IDs, expected and observed values, and PASS/FAIL/BLOCKED per test.
- **Still missing:** missing real upstream calls, fixtures, credentials, resources, risks, evidence and owner.
- **Next deliverable:** one specific direct-native end-to-end demonstration, not a proposed architecture-only or UI-only milestone.
- **Links:** native code, relevant tests, immutable evidence manifest/hashes, exact reviewed commit and upstream docs.

Do not label a roadmap tick, number of passing tests or green CI as evidence of trading performance. Do not use a synthetic dashboard to imply venue readiness.

## Dependencies and starting move

Start at **I1 now**: establish the pinned NautilusTrader runtime, replace the injected-replay-only demonstration with an actual engine run, and join it to the existing RiskKernel/OMS account semantics. I2 can begin using the existing Evidence Council interfaces immediately afterward; native provider/model execution for I2 may be developed in parallel, but the I2 gate requires a real upstream result. I3–I8 build on those interfaces. I2 requires at least one actual model call; I4 qualifies the wider model fabric. I5 supplies the qualified inputs for I7 and I8. I1 plus the data, model, agent and approved-strategy dependencies support the first integrated crypto paper release. U.S. stock and options profiles can be developed in parallel. I9 completes the full workstation demonstration once the profile-specific gates pass. The [PAPER-V1 tracker](../../AdvisorAI_Paper_Readiness_Tracker.md) remains the gate for the first bounded crypto paper release.

**No phase is completed merely by writing this roadmap.**

## OpenCode ecosystem probe (2026-12-11) — docs only, no admission

- **Now works:** nothing new operationally. Dated official-docs probe plus
  one unauthenticated public catalogue GET (119 models, zero-price fields
  verified for the free set and `jev-1.13-free`): US$0 spent, no inference
  call, no authenticated request (no `OPENCODE_API_KEY` present by name in
  env or registry; `CredentialResolver` would fail closed on the unknown
  name today).
  Evidence: [`opencode-ecosystem-probe-2026-12-11.md`](opencode-ecosystem-probe-2026-12-11.md).
- **Acceptance:** entitlement distinctions recorded from official docs —
  Console free chat is native-client-only (HTTP 403 for other clients even
  with a key), Go chat expects genuine coding-agent traffic under the
  client's own identity/session, and SystemOne decision / Go
  decision+embedding traffic is the any-client surface. No
  client-identity or session-header spoofing is proposed anywhere in the
  design; gateway aliases name the entitlement, post-response
  `billing_source` is verified fail-closed, and Go subscription presence
  is recorded as unverifiable without an account. Probe PASS as a docs
  slice; provider integration remains **not present / not admitted**.
- **Still missing:** owner-created Console key and a deliberate one-scope
  registry addition, an owner Go-subscription decision, region
  eligibility for `muse-ember-1.1-free`, and the separately authorised
  qualification slice (keyed model lists, then one bounded SystemOne
  decision call). Owner: project owner (§8 of the probe).
- **Next deliverable:** only on that authorisation — keyed catalogue
  preflight through the canonical gateway's existing zero-price check,
  then one capped `jev` decision call with recorded
  `billing_source`/cost. No chat inference in that slice either.
- **Links:** probe doc above; official docs
  https://opencode.ai/docs/console/models/ ,
  https://opencode.ai/docs/console/go/ ,
  https://opencode.ai/docs/console/api/inference/ ,
  https://opencode.ai/docs/console/api/models/ ,
  https://opencode.ai/docs/models/ ; canonical adapter
  `src/advisorai/gateway/free_route.py`.

**Evidence note (2026-12-11, docs only — no status change):** direct
Gemini/Gemma verification found both `GOOGLE_API_KEY` and
`GEMINI_API_KEY` absent from the only scope that can carry them
(`LITELLM`), so no live Google catalogue, completion, or quota is
verified; owner-reported allowances remain UNVERIFIED claims.
Free-tier Google terms make any future direct free route
`CONTRIBUTOR_PUBLIC` / `PUBLIC`-only. Full packet:
`docs/plans/gemini-gemma-verification-2026-12-11.md`.

**Hybrid-architecture evidence note (2026-12-11, docs only — no status change):**
I2 remains **PASS (INTEGRATION)** exactly as recorded above (attempt-4
council #293: 4/4 live specialists via the free-first gateway, typed LONG,
US$0 billed); attempts 1–3 failures are preserved in the I2 evidence note
and are not retro-edited. The reconciliation in
`AGENTS.md` / `docs/runbooks/model-gateway-policy.md` (2026-12-11 addenda)
adds no I2 claim: L0–L6 `TierLevel` capability classes, routing modes
(fixed/session/role/adaptive), prompt levels P0–P4 (P0 default for
external agents), the logical-alias principle, and the
lifecycle-manager principle are **adopted-design / planned** at the
vocabulary level, with tier routing now **implemented on `main`**
(#306 merged; fake-transport tests only, no live network qualification,
quota numbers owner-reported CONFIG), while prompt compile/cache (#307)
and the GPU-first benchmark (#308) remain draft PRs — branch-only,
single-synthetic-window or opt-in evidence, no live qualification, and
no promotion. (Chain-position shorthand such as muse's former "L1 base
model" wording means primary/base route; muse is a TierLevel L2
delegate.) Verified-on-main inputs to that design:
free-first routing + dated-alias handling (#287/#290, merged), tier
routing (#306, merged; fake-transport only), free-model
qualification matrix (#291, merged; muse primary/base route, super-vl
proven fallback), local BGE embeddings (#286, merged), Gemini/Gemma
key-absence verification (#305, merged; owner-reported quotas
UNVERIFIED), Hermes loopback relay
(#303, merged; isolation only, not a model endpoint). OpenCode and the
canonical local endpoint are evaluating/planned respectively
(owner-reported). Cross-references: #285–#308. No phase status flips
beyond this evidence.
