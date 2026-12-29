# Roadmap gaps inventory — 2026-12-29 (docs-only, no status upgrades)

Base: `origin/main@1515e10` (branch `omp/roadmap-gaps`). Sources:
`docs/plans/native-first-integration-roadmap.md` (I1–I9 acceptance criteria + board),
`AdvisorAI_Paper_Readiness_Tracker.md` (PAPER-V1 P01–P10), `docs/paper-v1-work-log.md`
(work-log through ATT36), `docs/operations/credential-gaps-2026-12-10.md` (packets P1–P14),
`docs/evidence/tracker-claims-audit-2026-12-29.md`.

No roadmap/tracker status is changed by this inventory. Every item below is
**not yet satisfied** under the roadmap's own PASS definitions. Board statuses
at base: I1 IN PROGRESS, I2 PASS (INTEGRATION), I3 PASS (INTEGRATION),
I4 IN PROGRESS, I5 OPEN, I6 OPEN, I7 OPEN, I8 OPEN, I9 IN PROGRESS;
PAPER-V1 6/10 DONE (P01–P05, P07), NOT READY.

Blocker classes (exactly one primary per item):
`owner-only` · `GPU-hold` · `credential-key` · `upstream-quota` · `CPU-actionable-now`.
For `CPU-actionable-now` items the "next step" is one executable slice
(≤1 agent slice: one script/test/memo, offline or $0-public, no GPU, no secret,
no owner decision). For all other classes the next step is the unblock condition.

## Board snapshot (roadmap lines 54–90)

| Phase | Board status | Citation |
|---|---|---|
| I1 NautilusTrader | IN PROGRESS (I1.5 open) | roadmap L54, L138–139 |
| I2 PydanticAI | PASS (INTEGRATION) — no open I2 acceptance item | roadmap L55, L177 |
| I3 Prefect+Hamilton | PASS (INTEGRATION) — no open I3 item; I5 demo consumed via flow is I5's | roadmap L56, L214 |
| I4 Model fabric | IN PROGRESS | roadmap L57, L242 |
| I5 Data/event intelligence | OPEN | roadmap L58, L261–313 |
| I6 Hermes+Research Brain | OPEN | roadmap L59, L313–337 |
| I7 External quant tools | OPEN | roadmap L88, L339–500 |
| I8 Multi-asset paper | OPEN | roadmap L89, L502–520 |
| I9 Integrated workstation | IN PROGRESS | roadmap L90, L522–557 |
| PAPER-V1 P06/P08/P09/P10 | OPEN (6/10 DONE overall) | tracker rows P06–P10; audit note 2026-12-29 |

Corrections vs the roadmap's older "Still missing" notes (work-log is newer):
Kronos-mini CPU inference is **done** (#355, work-log ATT15) and two-family
council lineage is **done** (#358, ATT16) — both removed from I4 open items
below. finsentiment-deberta-v3 is DROP-dispositioned and TimesFM/TTM-R3/
Kronos-base are measured-rejected challengers (roadmap L245–257) — not open
items. The picomatch GHSA is withdrawn/historical (tracker audit note
2026-12-29; `docs/security/picomatch-ghsa-fc5q-39xc-vjpf.md`) — not a gap.

## I1 — NautilusTrader

| ID | Not-yet-satisfied item | Class | Evidence (path) | Next step (≤1 slice if CPU) |
|---|---|---|---|---|
| I1-ETH | ETHUSDT leg of I1.1: qualified ETHUSDT snapshot slice through `BacktestEngine` (BTC done; harness has `symbol="ETHUSDT"` branch) | CPU-actionable-now | roadmap L119, L137–138 | Inventory the PIT lake/catalog for a qualified ETHUSDT slice (hash/counts manifest); if absent, build it with the same public-source path as the qualified BTCUSDT snapshot (`bars_sha256=1ee07b5b…`, 3332 bars, L136) and run `scripts/run_i1_nautilus_backtest.py` twice on it. One slice = manifest + double-run reconciliation excerpt. |
| I1-VENUE | I1.5 authorized fake-funds paper-venue lifecycle through the native route: ≥1 venue fill, cash/position/fee reconciliation, cancel/reject handling (simulated-exchange slice only, L137) | credential-key | roadmap L125–129, L138–139; credential packet P3 (`docs/operations/credential-gaps-2026-12-10.md` P3) | Owner confirms SET `PAPER_VENUE` values are Binance Spot Testnet (packet P3 verification, read-only smoke first), then one bounded lifecycle run. No credentials → no venue claim. |
| I1-VRESTART | Venue-side restart/resubmission proof for I1.5 (restart persistence today is AdvisorAI-ledger-only; `BacktestEngine` ephemeral) | credential-key | roadmap L138 | Same authorized run as I1-VENUE: restart mid-lifecycle, assert zero resubmissions + zero unresolved discrepancies in the manifest. |

## I2 / I3 — PASS (INTEGRATION), no open acceptance items

I2.1–I2.5 all have live/offline evidence (attempt-4 council 4/4 live,
roadmap L55/L177); I3 ephemeral + persistent-server + combined SEC-snapshot
flow all pass (L56/L209–214). PASS (INTEGRATION) ≠ PAPER ADMITTED. Residual
*uses* of these components inside I9 (live council in the I9 harness,
qualified-panel accepted candidate) are inventoried under I9/I6 below, not
re-opened here.

## I4 — Model fabric + gateway

| ID | Not-yet-satisfied item | Class | Evidence (path) | Next step |
|---|---|---|---|---|
| I4-GATEWAY | I4 test 4: real identified provider/OpenAI route through ModelGateway with restricted tools, token/cost budget, recorded fallback (I2's free-first gateway run does not close the OpenAI route) | credential-key | roadmap L57, L228–229, L242–243; packets P1/P2 | Owner authorizes one scoped provider key/route (packet P1 DIRECT_LLM or P2 LiteLLM), then one capped identified call with typed validation + fallback recorded. Never faked. |
| I4-GPULEASE | I4 test 3: one-model-family GPU lease, lazy load/inference/unload, bounded residual memory across 3 cycles, deterministic fallback/ABSTAIN | GPU-hold | roadmap L227, L242, L257 ("GPU lease/lazy cycle still missing"); work-log ATT36: hold file `~/.config/advisorai/gpu-bench.disabled` | Owner clears the cooling/power check and removes the hold file; then run the 3-cycle lease proof. CPU Kronos extension was projected ~13.7h and discarded unscored (#403) — not a substitute. |
| I4-MFB-PROV | ModernFinBERT qualification prerequisites: training-data provenance/license audit (explicitly outstanding) and re-evaluation on real labeled headlines (only synthetic tie measured) | CPU-actionable-now | roadmap L245–254 (disposition table) | One memo slice: provenance/license audit of `tabularisai/ModernFinBERT@6c6de833…` from upstream repo/model-card facts only, with a keep/drop recommendation. No download, no promotion claim. |

## I5 — Data and event intelligence

Done already (not gaps): bounded SEC PIT snapshots for AAPL/MSFT/AMZN/NVDA/META
(company-facts `us-gaap/Assets` + submissions chains, 0 acceptance fallbacks;
roadmap L269–287, manifests `docs/evidence/i5-sec-{facts,edgar}-*-manifest.json`).

| ID | Not-yet-satisfied item | Class | Evidence (path) | Next step |
|---|---|---|---|---|
| I5-LINEAGE | BTC/ETH source lineage demo (exact-source provenance end-to-end for crypto) | CPU-actionable-now | roadmap L58, L265, L214 | One manifest slice: join existing lake/catalog hashes for BTCUSDT (+ETHUSDT from I1-ETH) into a lineage manifest (publisher, endpoint, entitlement, timestamps, raw hash) using existing catalog code. |
| I5-BARS | Qualified dated AAPL/SPY/TLT bars as known at a historical cutoff (SEC facts ≠ bars; SPY/TLT private snapshot exists, AAPL bars leg not pinned in the demo) | CPU-actionable-now | roadmap L265; tracker P05 (calendar/corporate-action checks) | One slice: assemble a hash-pinned bars manifest (counts, hash, `available_at` semantics) from existing qualified/private snapshots + an explicit gaps list; aggregates only leave the machine. |
| I5-AMEND | One SEC 10-K/10-Q amendment chain read as-of cutoff (submissions chains delivered; no amendment chain yet) | CPU-actionable-now | roadmap L265, L291; tracker-audit scope | One slice: fetch one bounded amendment chain (e.g. a `10-K/A`/`10-Q/A` accession + its original) via the existing public collectors/scripts (`scripts/fetch_sec_edgar_pit_snapshot.py` pattern, declared User-Agent, no key), hash-pin manifest, assert no backdating. |
| I5-SPLITFIX | Split/dividend/inactive-symbol fixture (I5 demo leg) | CPU-actionable-now | roadmap L265 | One offline test-fixture slice: synthetic split+dividend+renamed/inactive symbols through the existing PIT loaders, fail-closed on look-ahead. No market data needed. |
| I5-SRCFAULT | I5 fault exercises at demo level: source loss, gap detection, duplicate/revised-bar handling, bounded rate-limit fallback | CPU-actionable-now | roadmap L267 | One slice: fault-injection test over an existing pinned snapshot loader (drop/dup/revise/gap bars), assert fail-closed/quarantine, no silent fill-in. |
| I5-EDGARTOOLS | EdgarTools parser comparison (Tool choices leg; direct SEC path is authoritative, comparison outstanding) | CPU-actionable-now | roadmap L291–292, L573 | One isolated-venv slice: parse the already-pinned AAPL snapshot with EdgarTools, diff fields/cutoffs vs `docs/evidence/i5-sec-edgar-aapl-manifest.json`, record verdict memo. No keys. |
| I5-MACRO-FRED | Vintage-aware macro observation via FRED/ALFRED (incl. OpenBB FRED route, hard-blocked without key) | credential-key | roadmap L58, L289, L292; packet P11; work-log ATT24/32/36 "FRED/ALFRED key-blocked" | Owner written authorization + reviewed one-name scope for `FRED_API_KEY`/`ALFRED_API_KEY` (packet P11), then one vintage snapshot with revision-cutoff test. |
| I5-MACRO-BEA | BEA macro leg: key rotation required (previously exposed key compromised, must never be reused) | credential-key | packet P10; work-log L664/L759 | Owner issues a *new* BEA key into `BEA_PUBLIC_DATA` only and deletes the old value; only then a bounded BEA snapshot slice. |
| I5-SECONDARY | Secondary-feed comparison + Alpaca historical SIP qualification (entitled legs of Tool choices) | credential-key | roadmap L291–292 | Owner supplies entitled secondary/SIP access (packet P5 if Alpaca path chosen); then identical-field/cutoff comparison vs direct source. |
| I5-OPENBB | OpenBB V5 read-only integration for ≥1 approved endpoint (probe done: SEC/ECB keyless work, FRED hard-block, Cboe 403; use-case deferred) | credential-key | roadmap L289–299; `docs/evidence/openbb-probe-2026-12-11.json`, `openbb-reevaluation-2026-12-11.md` | Reopen only per memo triggers: one approved endpoint with entitlement (FRED key per I5-MACRO-FRED or entitled options per I5-OPTCHAIN), exercised through OpenBB vs direct on identical fields. |
| I5-OPTCHAIN | Entitled options-chain/quote history for options replay, with coverage/missing-data recording (Cboe 403 in probe on both paths) | credential-key | roadmap L293–299; L289 | Owner-provided entitled options data route; then coverage manifest (underlying/expiry/strike/right/multiplier/quotes/timestamps) + replay slice per I8-OPTIONS. |
| I5-INTAKE | Research intake readable from each of equity/options/crypto searches incl. paywalled/unavailable example + as-of revision test; full-text rights where display is unlicensed = link/summary only | credential-key | roadmap L301–311 | Publisher/entitlement access for one paywalled example (owner-supplied); the as-of revision leg can ride I5-AMEND. No unreviewed provider rights. |
| I5-OPVIEW | One real issuer/filings/news feed qualified through to the operator view (publication/availability times, permitted fields, source link, dedup, correction history) | CPU-actionable-now | roadmap L307–311 | One slice: push an existing pinned SEC snapshot (e.g. AAPL) through the operator-view path and record the field/dedup/correction evidence. Display-rights-limited fields stay link-only. |

## I6 — Hermes + Research Brain

Done already (not gaps): upstream Hermes smoke + paper→code demonstrator ran
for real ($0, REJECTED candidate persisted, roadmap L335–337) — but the I6
PASS line (reproducible *passing* candidate + durable good+bad pair + attested
denials) is not met, and the board still reads OPEN (L59).

| ID | Not-yet-satisfied item | Class | Evidence (path) | Next step |
|---|---|---|---|---|
| I6-HERMESCAND | I6 PASS core: upstream-Hermes-emitted candidate scored on a qualified snapshot, with accepted+rejected pair retrievable after restart (demonstrator outcome was REJECTED-only; bounded cycles used synthetic fixtures) | CPU-actionable-now | roadmap L317–337; `scripts/run_paper_code_demonstrator.py` | One bounded slice: rerun the demonstrator pattern on a qualified panel (reuse I1-ETH/I5-BARS outputs) with a preregistered gate; persist whichever outcome obtains (accept *or* reject is evidence; PASS needs the pair across runs). $0/free route only; stop on quota. |
| I6-QUALREPLAY | Qualified-snapshot replay in the bounded I6 cycle (`research.replay` momentum exposures for market snapshots) | CPU-actionable-now | roadmap L327 | One slice: score the existing bounded-cycle candidates on a qualified snapshot panel instead of the labeled synthetic fixture; registry assert both outcomes. |
| I6-NETDENY | Network-egress denial attestation for the real-model upstream Hermes run (smoke ran `--share-net` via loopback proxy; egress denial explicitly NOT attested) | upstream-quota | roadmap L335 | One quota-bounded run: bwrap backend with only the loopback-proxy exception, arbitrary-egress probes denied, parent-side ground truth. Requires live-model calls — stop on 429, record honestly. |
| I6-VMADMIN | Host-qualified VM/OS sandbox backend admission (bwrap host evidence exists; VM backend admission outstanding) | owner-only | roadmap L329–333 | Owner admission decision on the backend profile (exact host boundary + rollback), recorded in the runbook; no silent downgrade. |
| I6-FULLTEXT | Full-text paper intake (demonstrator: abstract-only fallback, ScienceDirect PDF 403) | credential-key | roadmap L337 | Owner/publisher access path for full text of one permitted paper; until then abstract+link-with-gap labeling stands. |
| I6-PITUNIV | PIT universe + untouched forward holdout for Hermes/demonstrator candidates (Yahoo universe carries HIGH survivorship bias, 0 delisted) | credential-key | roadmap L337; I7 universe evidence L424–437 (`qlib-universe-source-evaluation-2026-12-10.md`) | Licensed PIT/delisted universe (same unblock as I7-QLIBUNIV). Forward holdout additionally requires preregistration before any tuning reads — time, not backfill. |

## I7 — External quant tools

| ID | Not-yet-satisfied item | Class | Evidence (path) | Next step |
|---|---|---|---|---|
| I7-QLIBUNIV | Qlib strategy evidence beyond the 2-asset spike: wide universe, compounded next-open accounting, walk-forward purging, fresh forward holdout (framework PASS ≠ strategy; tested strategy REJECTED) | credential-key | roadmap L346, L498; `qlib-corrected-experiment-results-2026-12-10.md` | Licensed PIT/delisted universe (owner procurement); prior corrected-accounting runs stay the preconditions, 2023–2025 remains VIEWED. |
| I7-NAUTREPLAY | NautilusTrader independent replay of a Qlib finalist (+ fast-screening Polars/VectorBT finalists through the same replay) — no finalist promoted yet | CPU-actionable-now | roadmap L346–350, L410 | One plumbing slice: replay existing Top20-LGBM signals (`qlib-cvxpy-experiment-results-2026-12-11.md` inputs) through `BacktestEngine` with the I1 reconciliation asserts. Evidence only — no promotion implied. |
| I7-OPTUNA | Bounded real Optuna study on preregistered train/validation only, all trials/seeds/budget retained, holdout untouched | CPU-actionable-now | roadmap L348, L483 | One slice: preregistration memo (search space, budget, seeds, untouched-holdout statement) — no runs in this slice. Execution is a second slice gated on beating recorded baselines. |
| I7-RDAGENT | RD-Agent discovery-quality bounded search with withheld final window + finalist replay (plumbing $0 trial done; discovery did not beat manual; DEFER stands) | credential-key | roadmap L88, L445–472; `rdagent-trial-verdict-2026-12-11.md` | Owner-capped spend authorization for credentialed LiteLLM chat+embedding (≤ memo bounds: ≤20 proposals tightened, withheld window, Nautilus replay). $0 free-route rerun only if owner re-authorizes. |
| I7-TRADINGAGENTS | TradingAgents on the identical dated Equity-Council packet with corrections counted (synthetic slot-mapped trial done; egress denial not attested, `asset_type`/slots disclosed) | upstream-quota | roadmap L347, L474–477; `docs/evidence/tradingagents-trial-2026-12-11.json` | One quota-bounded rerun on the real council packet via loopback proxy; stop on 429 (GLM/intellect/super-vl skeptic retries persisted 429 per work-log ATT25/ATT31). No order authority. |
| I7-VENPIN | Shared-venv Qlib pin (clean-venv proof exists; shared venv deliberately not mutated) | CPU-actionable-now | roadmap L397–410 | One slice: when the shared venv is quiescent, install the recorded pinned set and rerun `scripts/run_i7_qlib_benchmark.py`; record hashes. Verify current venv state first — may already be satisfied. |

Scoped-candidate evaluations beyond the five mandatory demos
(Trading-R1, ai-hedge-fund, skfolio, LEAN, Freqtrade, QuantaAlpha…) are
explicit one-component evaluations under roadmap L479, not separate PASS
items; none is silently promoted by this inventory.

## I8 — Multi-asset paper trading

| ID | Not-yet-satisfied item | Class | Evidence (path) | Next step |
|---|---|---|---|---|
| I8-CRYPTO | Crypto spot profile PASS: BTC+ETH testnet acknowledgement+fill, fees/precision, partial-fill/outage/restart reconciliation | credential-key | roadmap L506, L514; packet P3 | Same owner-confirmed Binance testnet credentials as I1-VENUE, then bounded BTC/ETH lifecycle. |
| I8-IBKR-ACCT | IBKR Paper account + Gateway/TWS setup (code-side profile exists; no account, no network call) | owner-only | roadmap L89, L520; packet P4; `src/advisorai/execution/ibkr_paper.py` | Owner creates the paper login + Gateway session (never in `secrets.env`); agents only ever resolve the four non-secret `IBKR_PAPER` names. |
| I8-IBADAPTER | Pinned NautilusTrader IB adapter qualification (offline contract double exists, transport fails closed by design) | CPU-actionable-now | roadmap L89, L510–520 | One offline slice: qualify the pinned adapter surface against `OfflineIbkrPaperContractDouble` semantics (profile validation, identity mapping, fail-closed edges) with no network. Live qualification waits on I8-IBKR-ACCT. |
| I8-EQUITY | U.S. stock/ETF profile PASS: AAPL/SPY/TLT routing, fill, fees, reconciliation, corporate-action + calendar handling | credential-key | roadmap L510–514 | After I8-IBKR-ACCT + I8-IBADAPTER: one bounded paper lifecycle per symbol class with corporate-action accounting. |
| I8-OPTIONS | Listed equity/ETF options profile PASS: single-leg long defined-risk contract, chain/quote entitlement, expiry/strike/multiplier/tick math, close-or-manage path demonstrated | credential-key | roadmap L512–514; I5-OPTCHAIN | After IBKR paper + entitled chain data (I5-OPTCHAIN): qualify one contract end-to-end incl. expiration/exercise/assignment replay records. |
| I8-KRAKEN | Kraken rehearsal/qualification path (alternate crypto route; derivatives demo ≠ spot fake-funds proof) | credential-key | roadmap L506 | Owner verifies a supported Kraken spot fake-funds endpoint + account exist; local CLI simulated fills stay rehearsal-only. |

## I9 — Integrated workstation (+ PAPER-V1 P06/P08–P10 via I9 test 6)

Done already (not gaps): stage-4/5 smoke + virtual-clock session
(`SYNTHETIC_VIRTUAL_CLOCK_NOT_REAL_DURATION`, roadmap L547–557) — preparation
only, explicitly not I9 test 1, not PAPER ADMITTED.

| ID | Not-yet-satisfied item | Class | Evidence (path) | Next step |
|---|---|---|---|---|
| I9-OSKILL | I9 test 3 remainder: OS-level kill/restart (worker death, unclean shutdown), venue outage, ambiguous ACK, duplicate venue fill, stale-source injection (only in-process interrupt + T+3h data fault proven) | CPU-actionable-now | roadmap L550–551, L556–557 | One slice: subprocess `kill -9` leg over the stage-5 virtual session harness (`tests/native_delivery/test_i9_stage5_virtual_session.py`), assert resume-from-checkpoint, zero duplicate submissions/fills. |
| I9-REALDATA | Accepted candidate on real data: Hermes-builder-emitted (not hand-built synthetic fixture), scored on a qualified market panel, driven gate→Nautilus | CPU-actionable-now | roadmap L550–551 | One slice joining I6-HERMESCAND output into `scripts/run_i9_e2e.py`'s accepted path on the qualified panel; persisted accept *or* reject both count as this slice's evidence. |
| I9-LIVELLM | Live-LLM council leg inside I9 (harness still FunctionModel; non-SEC packet sources still the I2 frozen packet) | upstream-quota | roadmap L550 | One quota-bounded run wiring the existing live council path into the I9 script; stop on 429, keep FunctionModel legs labeled. Deterministic dissent fill (#364/#367) already covers surfacing. |
| I9-DASHSEQ | I9 test 7: dashboard acceptance sequence with real source/paper artifacts (portfolio/P&L, execution, risk, news, research drill-down, Markets & OpenBB) | CPU-actionable-now | roadmap L534, L550 | One slice: run the dashboard acceptance checklist against existing I9 smoke artifacts (SEC PIT + fills); record per-screen PASS/FAIL with artifact links. Real venue profiles remain I8's. |
| I9-SESSION | I9 test 1: pinned release/config, real-duration 5–8h owner-started session, source-to-outcome trace, clean stop | owner-only | roadmap L529, L556 | Owner starts the pinned session when an admitted strategy/profile exists (needs I9-REALDATA/P06). Virtual-clock rehearsal does not substitute. |
| I9-GPUCLEAN | I9 test 4: model/GPU cleanup across repeated sessions, no leaked locks/leases/credentials | GPU-hold | roadmap L532; I4-GPULEASE | After I4-GPULEASE unblocked: repeated-session cleanup proof inside I9-SESSION. |
| I9-AGENTDENY | I9 test 8 profile legs: same workflow for admitted crypto + equity/ETF + options profiles; agent direct-submit/scope-expansion/risk-change requests denied with no venue call | credential-key | roadmap L535 | Denial legs are CPU-testable once profiles exist; profile legs wait on I8-CRYPTO/EQUITY/OPTIONS credentials+accounts. |
| P06 | Validate+approve one venue-compatible strategy: preregistered, beats baselines after costs, forward shadow on ≥2026-12-04 observations (181 decisions; earliest verdict 2027-06-05), owner records limited paper approval | owner-only | tracker P06 row; roadmap L543–545; `docs/plans/p06-owner-arming-packet.md`; work-log ATT31 (#397 rehearsal fixture only) | Owner arming decision per packet (set `SHADOW_LIVE_ARMED`, backfill rules as audited). No backdating, no tuning on the forward window, no self-approval. Nothing armed today. |
| P08 | One pinned commit/config: P06-approved strategy through data→decision/abstain→RiskKernel→OMS→sandbox→reconciliation→outcome memory, operator-visible | owner-only | tracker P08 row; work-log P08 prep (row OPEN) | Runs only on the P06-approved strategy; prep/gapmap evidence does not close it. Next executable step is P06 arming (above). |
| P09 | Integrated-release fault proof: stale/missing data, venue/network interruption, ambiguous state, mismatch, restart, emergency stop, rehearsed rollback — from the integrated release, not unit tests alone | owner-only | tracker P09 row | P08-gated. Offline fault legs (I9-OSKILL) are preparation; P09 PASS needs the integrated non-fixture run. |
| P10 | Qualification campaign + owner sign-off (20–30 sessions / 100–150h are planning targets, not automatic pass) | owner-only | tracker P10 row; roadmap L533 | P08+P09-gated. Owner/reviewer sign-off on recorded campaign evidence. |

## Ranked CPU-actionable queue (each ≤1 agent slice, do in this order)

Rationale: unblocks the most downstream evidence first; all are offline or
keyless-public, no GPU hold, no secret, no owner decision. Quota-dependent
items are deliberately last.

| Rank | ID | Slice (exact next step) | Downstream unblock |
|---|---|---|---|
| 1 | I9-OSKILL | `kill -9` subprocess leg over stage-5 virtual-session harness; resume + zero-duplicate asserts | I9 test 3, P09 prep |
| 2 | I5-SPLITFIX | Offline split/dividend/inactive fixture through PIT loaders | I5 demo, I8-EQUITY prep |
| 3 | I5-AMEND | One bounded SEC amendment chain via existing public collectors; hash-pinned manifest | I5 demo, I5-INTAKE as-of leg |
| 4 | I1-ETH | ETHUSDT qualified-slice inventory/build + double-run `BacktestEngine` reconciliation | I1.1 completion, I8-CRYPTO prep |
| 5 | I5-EDGARTOOLS | EdgarTools parse of pinned AAPL snapshot; field/cutoff diff memo (isolated venv) | I5 Tool choices |
| 6 | I4-MFB-PROV | ModernFinBERT provenance/license audit memo (upstream facts only) | I4 roster decision |
| 7 | I5-BARS | Hash-pinned AAPL/SPY/TLT bars manifest from existing snapshots + gaps list | I5 demo, I6-QUALREPLAY panel |
| 8 | I7-OPTUNA | Preregistration memo only (space/budget/seeds/holdout-untouched) | I7.3 execution slice |
| 9 | I8-IBADAPTER | Offline pinned-adapter qualification vs contract-double semantics | I8 equity/options (post-account) |
| 10 | I7-NAUTREPLAY | `BacktestEngine` replay of existing Qlib Top20 signals (plumbing evidence) | I7.1/I7.4 replay leg |
| 11 | I6-QUALREPLAY | Bounded I6 cycle rescored on qualified panel (needs #7 panel output) | I6 PASS pair prep |
| 12 | I5-LINEAGE | BTC/ETH lineage manifest from catalog hashes (needs #4 ETH slice) | I5 demo |
| 13 | I9-DASHSEQ | Dashboard acceptance checklist vs existing I9 artifacts | I9 test 7 prep |
| 14 | I5-OPVIEW | Existing SEC snapshot through operator-view path; field/dedup evidence | I5 operator leg |
| 15 | I5-SRCFAULT | Fault-injection slice (loss/gap/dup/revise) on pinned loader | I5 test exercises |
| 16 | I7-VENPIN | Verify shared venv; install pinned Qlib set if quiescent; rerun benchmark | I7 reproducibility |
| 17 | I9-REALDATA | Hermes-emitted candidate → I9 accepted path on qualified panel (needs #11) | I9 test 1/5 prep |
| 18 | I6-HERMESCAND | Bounded upstream-Hermes candidate on qualified panel, persist either outcome | I6 PASS line |

## Counts

Open items inventoried: **48** — CPU-actionable-now 18 (I1-ETH, I4-MFB-PROV,
I5-LINEAGE, I5-BARS, I5-AMEND, I5-SPLITFIX, I5-SRCFAULT, I5-EDGARTOOLS,
I5-OPVIEW, I6-HERMESCAND, I6-QUALREPLAY, I7-NAUTREPLAY, I7-OPTUNA, I7-VENPIN,
I8-IBADAPTER, I9-OSKILL, I9-REALDATA, I9-DASHSEQ) · owner-only 7
(I6-VMADMIN, I8-IBKR-ACCT, I9-SESSION, P06, P08, P09, P10) · credential-key 18 ·
GPU-hold 2 · upstream-quota 3. (Machine-readable copy:
`roadmap-gaps-inventory-2026-12-29.json` mirrors these tables item-for-item.)

Explicitly **not** gaps (closed or dispositioned, to stop re-litigation):
I2 PASS (INTEGRATION); I3 PASS (INTEGRATION); Kronos-mini CPU inference (#355);
two-family council lineage (#358); finsentiment DROP; TimesFM/TTM-R3/
Kronos-base measured rejections; RD-Agent/TradingAgents plumbing trials at $0
(DEFER verdicts stand); Qlib framework-spike PASS; hero SEC snapshots for
5 issuers; picomatch advisory (withdrawn 2026-11-18, gate intact, no patched
release — locked 4.0.5, per tracker audit note).

No live orders, no credentials were read for this inventory, and no item here
is DONE, PASS, or PAPER ADMITTED by virtue of being listed.
