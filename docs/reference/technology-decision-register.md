# Technology and integration decision register

**Evaluation snapshots:** 2026-11-11 for the base register, 2026-11-17
for the equity and paper-to-code follow-up, and 2026-11-21 for the optional
portfolio optimizer/OSS comparison. This register records planning
decisions. Installation and operational admission require separate evidence.

The accepted near-term milestone remains **AdvisorAI Integrated Alpha**: a
safe owner session that recovers and reconciles state, processes point-in-time
evidence through the frozen reference fabric, passes a typed proposal through
deterministic portfolio construction, RiskKernel, OMS, and paper/testnet
execution, records outcomes, then stops and resumes safely. No entry here
changes that milestone, the frozen model fabric, or the live-capital gate.

## Native delivery decisions (2026-11-23)

The [I1–I9 roadmap](../plans/native-first-integration-roadmap.md) records
implementation priority and acceptance evidence. NautilusTrader,
PydanticAI/Graph, Prefect/Hamilton, selected local models and an OpenAI
gateway route, read-only OpenBB V5, and Hermes are selected for the full
paper workstation. Qlib with RD-Agent, TradingAgents and Optuna have
bounded research roles and native evaluation gates. I4 covers compact
local forecasting models, including Chronos and a required TimesFM native
comparison with permitted weights. The roadmap also records the initial
Binance and IBKR Paper venue priorities. Dated implementation and admission evidence
below applies to the exact scope reviewed.

## Free-first intelligence review (2026-11-27)

**ADOPTED-IN-PLAN / PLAN ONLY:** shared acquisition, rapid parallel event
intelligence, adaptive ModelGateway routing, privacy/rights and quota
policy, and research-led champion/challenger optimization. See the
[extension specification and provider inventory](../plans/free-first-live-intelligence.md)
for the authoritative new candidate matrix, source links, price assumptions,
acceptance tests and work-package binding. Existing admitted scopes and
the frozen native reference fabric are unchanged.

- **Priority prototypes:** LSE historical/live corroboration (not exchange
  truth), native streams, official RSS/releases, Alpaca, targeted permitted
  feed adapters, Groq/Gemma/OpenRouter and direct OpenAI Sol effort routing.
- **Scoped prototypes:** OpenNews MCP, World Monitor, on-chain/prediction
  feeds, OpenCode Go through eligible Hermes coding harnesses, Muse Spark
  Contributor for training-permitted isolated data only, Muse Ember,
  DeepSeek/Luna/Haiku challengers, optional Jev decision endpoint.
- **Deferred paid sources:** licensed real-time broker/news feeds only when
  a measured gap justifies cost; historical subscriptions only for verified
  missing data. Black Friday offers and free quotas are not entitlements.
- **Rejected:** account/trial circumvention, paywall bypass, unlicensed
  retention/training, consumer news subscriptions as automatic AI feeds,
  unofficial consumer LLM sessions as runtime dependencies, unconditional
  multi-agent calls or always-on GPU/browser swarms.

## Decision and evidence vocabulary

| Decision | Meaning |
|---|---|
| ADOPTED-IN-PLAN | A durable architecture or roadmap boundary is accepted. It does not assert code or admission. |
| PROTOTYPE/EXPERIMENT | One bounded, removable, quarantined experiment may be proposed behind the named port. |
| DEFERRED | No work until the stated trigger occurs. |
| REJECTED | Do not add this project to the current architecture; reopen only on the stated evidence. |
| REQUIRES-MORE-INFORMATION | Do not integrate until the missing upstream, rights, privacy, or operating facts are authoritative. |

Implementation and admission are separate axes:

| Axis | Values used here |
|---|---|
| Implementation | NOT PRESENT; PLAN ONLY; BRANCH ONLY; MAIN; TESTED |
| Admission | NOT APPLICABLE; RESEARCH ONLY; SHADOW; PAPER; BOUNDED CANARY; ADMITTED |

“Tested” describes evidence for an exact version and scope. It does not imply
promotion. Current operational evidence remains in the
[status dossier](../plans/status.md) and [gate matrix](../plans/gate-matrix.md).

## Common qualification contract

Every prototype must identify its exact repository or provider, pinned version
or revision, code license, separate model/weight/data terms, upstream activity
signal, dependencies, and removal path. Review its marginal value against the
existing owner before adding it. The target workstation is 16 GB RAM, an RTX
4060 with 8 GB VRAM, and WSL2; resource fit must be measured on the actual host.
No hosted service may receive private data or credentials until its terms,
retention, training-on-input, region, rate, cost, and failure behavior are
reviewed.

The evaluation checked current upstream identity, license metadata, and
repository activity where available on 2026-11-11. It does not pin a candidate
revision. Recheck and record the exact release/commit and last-push signal when
a prototype is approved; a recent commit or release is not evidence of value,
rights, or admission.

Every data or model experiment must preserve source identity, content hash
where practical, publication/effective and retrieval timestamps, point-in-time
cutoff, revision history, transformation lineage, exact code/model/environment
identity, and all failed trials. The test must use an immutable snapshot,
known-failure fixtures, bounded resources, and a reproducible output artifact.
Results enter AdvisorAI through typed artifacts and independent validation.
No external tool may write canonical market history, decisions, orders, fills,
reconciliation, RiskKernel policy, or outcomes.

## Durable architecture decisions

| Area | Decision and owner boundary | Implementation / admission |
|---|---|---|
| Research Brain truth boundary | **ADOPTED-IN-PLAN.** Parquet, DuckDB, and SQLite/WAL ledgers remain empirical truth. Papers, filings, methods, citations, hypotheses, and prior work form a source-linked knowledge layer. Graph, embedding, wiki, and generated-summary indexes are derived, rebuildable retrieval only. See [ADR 0010](../decisions/0010-research-brain-truth-boundary.md). | Existing storage is MAIN; the Research Brain workflow is PLAN ONLY. Retrieval packages are NOT PRESENT / RESEARCH ONLY. |
| Provider/source authority | **ADOPTED-IN-PLAN.** Every feed is classified as OFFICIAL PRIMARY, QUALIFIED SECONDARY, DISCOVERY / CONTEXT ONLY, or UNQUALIFIED. Authority, licensing, freshness, and point-in-time suitability are reviewed per provider and feed, not inherited from an SDK. See [ADR 0011](../decisions/0011-provider-source-authority-and-pit.md). | Registry/policy is PLAN ONLY; source admission remains per-source and scope-specific. |
| Agent permission model | **ADOPTED-IN-PLAN.** Trust classes and permissions are independent of Docker, gVisor, Kata, or Firecracker. Backend presence is not a security qualification. See [ADR 0012](../decisions/0012-agent-permission-and-sandbox-boundary.md). | Policy is PLAN ONLY. PR #207 is open and draft; Kata runtime and sandbox security evidence are not admitted. |
| Human governance | **ADOPTED-IN-PLAN.** Higher-risk scope changes require an explicit human decision, bounded scope, expiry, revocation, and immutable audit record. Documentation does not grant approval. PRs #196–#198 remain open drafts; see the dated status below. | Governance feature code is BRANCH ONLY in stacked draft PRs; not current-main implementation or authorization. |
| Workstation security and release lifecycle | **ADOPTED-IN-PLAN.** Define practical threat, secret, dependency/model provenance, backup/restore, rollback, and incident procedures for the owner workstation. See [Security](../../SECURITY.md) and [ADR 0007](../decisions/0007-session-oriented-operating-model.md). | Security controls exist in part on MAIN; end-to-end release and recovery lifecycle remains PLAN ONLY. |

## Research memory and experiment tools

| Candidate and upstream | Decision, role, and boundary | Rights, PIT, resources, and go/no-go | Current state |
|---|---|---|---|
| [Cognee](https://github.com/topoteretes/cognee) | **PROTOTYPE/EXPERIMENT.** Compare as an optional source-linked knowledge graph/index behind a Research Brain retrieval port. It does not own empirical truth or write to canonical stores. | Upstream Python project declares Apache-2.0. Optional graph/vector services and model/provider calls can exceed the workstation budget or disclose content; test a local minimal setup, source-linked retrieval, index deletion/rebuild, and removal. Reject if it requires an always-on graph service or cannot preserve citation lineage. | NOT PRESENT; RESEARCH ONLY. |
| Karpathy's [LLM Wiki method](https://gist.github.com/karpathy/442a6bf555914893e9891c11519de94f); example implementation [lucasastorian/llmwiki](https://github.com/lucasastorian/llmwiki) | **PROTOTYPE/EXPERIMENT, method only.** Evaluate source-linked pages and revision history as a retrieval interface. There is no single canonical LLM Wiki product upstream selected for AdvisorAI. | The linked implementation declares Apache-2.0 and supports remote-model/MCP workflows; another repository using the name, [CinderZhang/Karpathy_llm_wiki](https://github.com/CinderZhang/Karpathy_llm_wiki), has no license assertion in GitHub metadata. Review exact code and provider terms, retention, and credentials before any isolated trial. Test source URL/hash, citation anchors, generated-model identity, and rebuild from original documents. | NOT PRESENT; RESEARCH ONLY. |
| [Mem0](https://github.com/mem0ai/mem0) | **DEFERRED.** Its personalized agent-memory role overlaps conversational memory and does not fill a distinct empirical Research Brain need. Reconsider only if a measured use case remains after the source-linked knowledge layer. | Upstream declares Apache-2.0. Hosted and self-hosted configurations have different data flows and infrastructure. Any reconsideration requires a local/offline path, retention and deletion rules, and proof that records remain non-authoritative. | NOT PRESENT; NOT ADMITTED. |
| [Qanat](https://github.com/fidetolabs/qanat) | **PROTOTYPE/EXPERIMENT.** Optional Hermes MCP research adapter that emits AdvisorAI-native ExperimentArtifact and ValidationReport records. It is not a canonical data source, backtester, portfolio/risk owner, broker adapter, or execution path. | Upstream declares MIT. Its README documents limits in sealing the ideation agent from future information. Require known-future and timestamp-window fixtures, deterministic seed/replay where supported, fee/slippage parity, input/output hashes, independent validation, and failed/aborted trial accounting. No credentials or canonical writes. | NOT PRESENT; RESEARCH ONLY; Phase 8/9. |
| FlockMTL (current upstream [dais-labo/flock](https://github.com/dais-labo/flock)) | **PROTOTYPE/EXPERIMENT, read-only only.** Evaluate SQL-native LLM/RAG exploration only on disposable research copies. Never use model calls in canonical transforms, ledgers, risk, or execution queries. | Current upstream source declares MIT; remote model providers and data retain their own terms. Require no writes, explicit model/provider/cost metadata, read-only credentials, and reproducible results. Reject if inference is implicit in a canonical query or needs secrets in a research process. | NOT PRESENT; RESEARCH ONLY; Phase 9. |

## Provider, source, and event intelligence

The source registry uses these tiers:

| Tier | Use |
|---|---|
| OFFICIAL PRIMARY | The issuer, regulator, exchange, or data owner publishes the source. This does not waive feed terms, rate limits, or point-in-time checks. |
| QUALIFIED SECONDARY | A reviewed intermediary with documented provenance, rights, latency, revisions, and quality checks. |
| DISCOVERY / CONTEXT ONLY | Useful for finding events or leads; cannot establish issuer facts or empirical truth. |
| UNQUALIFIED | Default-deny until identity, rights, timestamps, quality, and operating conditions are established. |

“Free-first” means choosing the lowest-cost source that satisfies rights,
provenance, latency, and quality requirements. It does not mean using an
unofficial source because it is free. A provider registration must record the
provider and source owner; data category and tier; exact API/feed; authentication
scope; rate and delay; cost/free-tier limits; access, retention, and
redistribution rights; publication, effective, retrieval, and first-available
timestamps; revision/vintage model; identity keys; fallback; quality checks;
failure policy; and last review date.

| Candidate and upstream | Decision, role, and boundary | Requirements and go/no-go | Current state |
|---|---|---|---|
| [OpenBB Open Data Platform](https://github.com/openbq-org/OpenBB) | **ADOPTED-IN-PLAN** for one entitled V5 read-only market-data or options-chain endpoint behind AdvisorAI provider ports. It does not supply canonical data, portfolio state, operator control, or execution authority. | V5 upstream reports Apache-2.0; older V4 releases were AGPL-3.0-only, so pin the exact release. Each provider/feed needs separate rights, timestamp/PIT, rate-limit, quality, privacy, cost, and fallback review. Reject if it creates another data lake or source trust is inferred from the client library. | PLAN ONLY; RESEARCH ONLY; I5. Re-evaluated 2026-12-11 ([memo](../plans/openbb-reevaluation-2026-12-11.md), [evidence](../evidence/openbb-probe-2026-12-11.json)): framework integrates (per-provider Apache-2.0 packages, SEC/ECB keyless routes work, SEC values identical to direct collector) but use-case deferred — FRED route hard-blocks without `fred_api_key` (same publisher, direct ALFRED already PIT-correct), Cboe 403s on both paths from probe egress, `openbb-sec` ships a placeholder User-Agent that a port must override, and `openbb-yfinance` is AGPL-3.0-only. Reopen per memo triggers; bounded budget 1 provider / isolated venv / 2 days. |
| SEC EDGAR APIs and public filings ([data.sec.gov](https://data.sec.gov/), [access policy](https://www.sec.gov/search-filings/edgar-search-assistance/accessing-edgar-data)) | **ADOPTED-IN-PLAN as an OFFICIAL PRIMARY candidate** for U.S. issuer filings and structured disclosures, outside the current BTC/ETH Phase 3 scope. | SEC says public filing content is freely accessible and reusable and documents fair-access limits and a declared User-Agent. Retain accession, issuer identity, filing/acceptance time, retrieval time, form, source document, and content hash. Recheck endpoint policy and document-specific rights on implementation. | NOT PRESENT as an integrated equity source; NOT ADMITTED; later Phase 9. |
| FRED / ALFRED ([API documentation](https://fred.stlouisfed.org/docs/api/fred/overview.html)) | **ADOPTED-IN-PLAN as an OFFICIAL PRIMARY candidate** for macro series and vintage-aware research. | Preserve series identity, release date, ALFRED real-time/vintage fields, retrieval time, and revision history. API credentials and data-use/attribution terms are scoped; check terms per series and endpoint. Reject any feed lacking vintage-aware replay where the research question requires it. | NOT PRESENT as an integrated source; NOT ADMITTED; later Phase 9. |
| [GDELT](https://www.gdeltproject.org/data.html) | **ADOPTED-IN-PLAN as DISCOVERY / CONTEXT ONLY.** It can surface broad event/news leads; its derived event interpretation is not issuer truth. | Feeds have their own publication/update cadence, and a 15-minute batch cadence is not event-time truth. Preserve article/source URL and all source, publication, ingestion, and extraction timestamps. Verify redistribution and source-content rights per underlying item. Cross-check material claims against official sources. | Current docs name GDELT in Phase 3; no authority beyond discovery/context is implied. |
| Official exchange feeds | **ADOPTED-IN-PLAN as OFFICIAL PRIMARY per qualified venue/feed.** | “Official” does not mean free or redistributable. Qualify each feed's entitlement, delay, rate, price, retention, redistribution, timestamp, sequence/gap, and fallback terms. No venue-wide blanket approval. | Existing venue-specific candidates remain separately gated; not globally admitted. |
| Issuer investor-relations pages, releases, and RSS | **ADOPTED-IN-PLAN as OFFICIAL PRIMARY per issuer/source.** | Record issuer identity, canonical URL, publication/effective and retrieval times, revisions, and rights. Deduplicate against filings and releases; do not treat webpage scrape time as publication time. | NOT PRESENT as a generalized source registry; later Phase 9. |
| [tvscreener](https://github.com/deepentropy/tvscreener) | **DEFERRED / DISCOVERY ONLY.** The upstream describes this as an unofficial third-party TradingView interface, not an official TradingView source or canonical PIT provider. | Upstream declares Apache-2.0, but that does not grant rights to the underlying TradingView data. No use in canonical collection until usage rights, permitted retention/redistribution, provenance, rate policy, and PIT coverage are explicitly cleared. | NOT PRESENT; NOT ADMITTED. |
| OpenTerminal ([JamievanRiel/OpenTerminal](https://github.com/JamievanRiel/openterminal)); OpenTerminalUI candidates [Hitheshkaranth/OpenTerminalUI](https://github.com/Hitheshkaranth/OpenTerminalUI) and [laanito/OpenTerminalUI](https://github.com/laanito/OpenTerminalUI) | **REJECTED as runtime or operator-console replacements.** Existing React/FastAPI console, provider ports, portfolio, and execution owners already cover those responsibilities. | The linked repositories currently declare MIT. No second portfolio store, operator control plane, canonical cache, alert authority, or execution path. UX and provider ideas may be reviewed without importing a runtime. Revisit only for a named, non-duplicative component with exact upstream and license. | NOT PRESENT; NOT ADMITTED. |
| Official-text-first event intelligence | **PROTOTYPE/EXPERIMENT after Integrated Alpha.** Add an EventEvidencePort or existing equivalent for SEC filings, issuer earnings releases, official statements, and IR event metadata. | Every item carries source identity, publication/retrieval time, extraction model/version, confidence, and deduplication identity. Verify numerical claims against filings or official structured releases. Third-party transcripts/audio require source-specific rights to access, record, store, transform, and redistribute, plus latency/retention review. Only afterward consider [OpenAI Whisper](https://github.com/openai/whisper), whose code repository declares MIT; review checkpoint/model assets separately. No event-to-order path. | NOT PRESENT; RESEARCH ONLY; Phase 9. |

### Equity and ETF follow-up

The [equity integration plan](../plans/equity-data-and-research-integrations.md)
records endpoint selection, source lineage, qualification tests, and the
external-project evaluation. All entries below are unadmitted.

| Candidate | Decision and initial role |
|---|---|
| Alpaca historical SIP | **PROTOTYPE/EXPERIMENT.** First U.S. daily research-bar candidate, subject to account, feed and rights checks. Keep IEX and consolidated SIP observations distinct. |
| Massive / Tiingo | **PROTOTYPE/EXPERIMENT.** Candidates for one secondary daily-bar check. Trial Massive Basic first and consider Tiingo where history, coverage or action fields justify it. Shared exchange/SIP lineage can limit source independence. |
| EdgarTools / TradingAgents SEC connector | **PROTOTYPE/EXPERIMENT.** Compare parser approaches behind the existing provider port. SEC EDGAR and issuer documents own the facts. |
| Financial Datasets / FMP | **DEFERRED enrichment.** Revisit a named gap in normalized metrics with exact terms and point-in-time evidence. |
| Databento corporate actions | **DEFERRED coverage upgrade.** Revisit if split, dividend, inactive-symbol or delisting history has an established gap. |
| IBKR via NautilusTrader / Alpaca Paper | **DEFERRED venue qualification.** Evaluate IBKR first if account entitlements and integration fit. Keep market-data and order/reconciliation evidence separate. |
| Awesome Quant | **DISCOVERY ONLY.** Review the linked upstream provider directly. Canli PIT Lake is a test-design reference, and Yahoo-derived tools share source lineage. |

## Decision models and forecast challengers

ADR 0009 remains the vendor-neutral authority for DecisionModelPort. The
reference forecast fabric remains Chronos-2-small, TTM-R2, Kronos-small,
LightGBM, compact financial sentiment/FinBERT, a local typed Decision Model
reference, and an on-demand reasoning LLM. ADR 0008 owns that roster.

| Candidate | Decision and boundary | Qualification and revisit trigger | Current state |
|---|---|---|---|
| Laya | **PROTOTYPE/EXPERIMENT** behind DecisionModelPort, local and shadow-only. | Pin exact upstream/checkpoint and license; measure within the 8 GB VRAM/16 GB RAM envelope; validate schema, timeout, abstention, malformed output, calibration, privacy, fallback, replay, and zero authority. | Existing planning reference only; no admission implied. Phase 5. |
| Kev | **PROTOTYPE/EXPERIMENT** with the smallest feasible local checkpoint only. | Same typed-port checks as Laya. Measure exact peak RAM/VRAM, load latency, and failure rate; do not infer large-checkpoint feasibility. | NOT PRESENT or admitted unless separately evidenced. Phase 5. |
| Jev | **REQUIRES-MORE-INFORMATION.** No official API is assumed. | Require authoritative provider identity, current API/model docs, pricing, terms, data retention, privacy/training-on-input, region, rate limits, availability, and commercial-use rights before any adapter plan. Third-party compatibility servers do not establish provider terms. | NOT PRESENT; NOT ADMITTED. |
| TimesFM 2.5 | **ADOPTED-IN-PLAN** for a required I4 native forecast comparison alongside Chronos and simple baselines. | Pin and verify the checkpoint and weight terms. Report forecast error, calibration where available, peak RAM/VRAM and wall time on the same frozen data and horizons. Use independent admission evidence for any strategy use. | PLAN ONLY; I4 comparison. |
| TimesFM 3 | **DEFERRED isolated challenger.** Do not reopen the core bake-off or duplicate PR #205. | Google source code is Apache-2.0, while TimesFM 3 pretrained weights use a separate non-commercial license. Require permitted intended use, exact weight revision, a preregistered forecast deficiency, PIT snapshot, baseline, latency/RAM/VRAM/load/failure measurements, and positive incremental system value. | PR #205 is OPEN, non-draft, against main; BRANCH ONLY and research-only. No core roster change. |
| TTM-R3 | **DEFERRED challenger.** Keep TTM-R2 in the frozen reference fabric. | The existing license audit treats checkpoint/model-card rights separately and says exact artifact and revision must be reviewed before use or bundling. Reopen only for a measured roster deficiency and an exact rights-cleared checkpoint. | Existing historical research remains research-only; no promotion from this entry. |
| [Kronos-base](https://github.com/NeoQuasar/Kronos) | **DEFERRED challenger.** Keep Kronos-small in the reference fabric. | Require exact upstream/checkpoint/license review, a measured deficiency, same-snapshot comparison, resource profile, and positive marginal value after costs. | NOT PRESENT in the admitted roster; Phase 9 only if triggered. |
| [TabPFN-TS](https://huggingface.co/PriorLabs/tabpfn-time-series) | **DEFERRED / REQUIRES-MORE-INFORMATION.** | The current license audit says the checkpoint is gated and was not acquired. Before access, review local/cloud terms, privacy, checkpoint license, hardware, commercial use, PIT behavior, and data retention. | NOT ACQUIRED; NOT ADMITTED. |

No candidate is promoted because of release novelty. A challenger sheet must
name the deficiency, PIT dataset, horizon, baseline, preregistered metrics,
system-level incrementality, latency, peak RAM/VRAM, load time, failure rate,
license, reproducibility, and rollback.

## Portfolio optimization: optional OSS selection

**Planning only, not an installed feature:** The deterministic `TargetPortfolioBuilder` on main validates allocations, cash/costs and hard construction constraints; no skfolio/CVXPY/HiGHS/CP-SAT integration is asserted on main. The [full evaluation and test protocol](../plans/portfolio-optimization-evaluation.md) defines the single `PortfolioOptimizerPort`, PIT input and solver identity, independent feasibility checks, no-trade fallback, baselines, measured resource fit and promotion gates. Disabled-by-default CVXPY (problem #1, CLARABEL/OSQP, SYNTHETIC fixture, behind `require_optimizer_scope`) and skfolio challenger (MeanRisk MAXIMIZE_UTILITY on a seeded SYNTHETIC panel vs the CVXPY-leg reference, behind `require_skfolio_scope`) trials are implemented in-branch only; see the branch PRs for the bake-off manifests. Existing Portfolio Constructor, RiskKernel, OMS and NautilusTrader remain authoritative. Neither V3-Core nor PAPER-V1 depends on this extension; `multiple_optimizers` remains excluded from the current release.

| Candidate and upstream | Decision, scope and owner | Qualification and overlap guard | Current state |
|---|---|---|---|
| [skfolio](https://github.com/skfolio/skfolio) | **PROTOTYPE/EXPERIMENT; first portfolio-framework research challenger.** Test mean-risk, robust/tail-risk, risk-budgeting and cross-validation on frozen AdvisorAI snapshots. | Compare net OOS value after costs vs no-trade/equal/inverse-volatility/simple-risk-budget/prior-champion; preserve PIT, return periodicity and covariance provenance. It does not become canonical data, OMS, or replay engine. | BRANCH ONLY; RESEARCH ONLY; disabled-by-default challenger behind `require_skfolio_scope` with bake-off evidence (AGREE vs CVXPY leg within tolerance) in the branch PR. |
| [CVXPY](https://github.com/cvxpy/cvxpy) + [Clarabel](https://github.com/oxfordcontrol/Clarabel.rs) / [OSQP](https://github.com/osqp/OSQP) | **PROTOTYPE/EXPERIMENT; first native convex portfolio formulation/backends.** CVXPY is modeling, not numerical solving. | Benchmark solver-specific supported formulations, residuals, error/timeout behavior and feasible rounded quantities; use one selected optimizer implementation, not several production owners. | BRANCH ONLY; RESEARCH ONLY; disabled-by-default trial behind `PortfolioOptimizerPort` with CLARABEL/OSQP bake-off evidence in the branch PR. |
| [HiGHS](https://github.com/ERGO-Code/HiGHS) | **PROTOTYPE/EXPERIMENT, conditional.** LP/MILP and native convex QP where the selected interface supports it; useful for discrete lots/cardinality. | A measurable need for MILP or LP; audit numerical tolerance, gap, price/lot/cash conversion and timeout. Do not infer that CVXPY exposes every native HiGHS capability. | NOT PRESENT as an AdvisorAI optimizer integration; RESEARCH ONLY. |
| [Riskfolio-Lib](https://github.com/dcajasn/Riskfolio-Lib) | **DEFERRED** specialist risk-method challenger, not a second permanent portfolio framework. | Revisit for a named risk formulation or deficiency not handled satisfactorily by skfolio/native convex candidate; compare like-for-like. | NOT PRESENT; NOT ADMITTED. |
| [cvxportfolio](https://github.com/cvxgrp/cvxportfolio) | **DEFERRED** isolated multi-period formulation reference; never replaces NautilusTrader. | GPLv3 license/distribution review, exact dependency and PIT/cost/replay parity, and proven multi-period incremental benefit. | NOT PRESENT; RESEARCH ONLY if separately approved. |
| [OR-Tools CP-SAT](https://github.com/google/or-tools) | **DEFERRED** integer/logic solver for bounded discrete selection or resource scheduling. | Real hard combinatorial case, integer scaling correctness and demonstrable improvement over HiGHS for allocations or Prefect/Resource Governor for jobs. No live hot-path scheduling service. | NOT PRESENT; NOT ADMITTED. |
| [OR-Tools MathOpt](https://developers.google.com/optimization/math_opt), [SciPy optimize](https://docs.scipy.org/doc/scipy/reference/optimize.html), [SCIP/PySCIPOpt](https://github.com/scipopt/PySCIPOpt) | **DEFERRED** alternative model/API or advanced mixed-integer solver choices. | Add only for a proved unsupported formulation or materially simpler integration. Validate backend coverage, license and resource fit. | NOT PRESENT; NOT ADMITTED. |
| [PyPortfolioOpt](https://github.com/PyPortfolio/PyPortfolioOpt), [pymoo](https://github.com/anyoptimization/pymoo) | **REFERENCE ONLY** for classical/multi-objective experiments. | Avoid duplicate allocation engines or duplicated Optuna/DEAP research-search roles. | NOT PRESENT; NOT ADMITTED. |

The existing [Optuna](https://github.com/optuna/optuna) Phase-9 decision below is unchanged: it is a **bounded Alpha Team experiment/hyperparameter search tool, not a mathematical portfolio solver**. All third-party code still requires exact repository/revision/license/dependency assessment and an isolated reproducible trial before admission.

## Agent sandbox and research frameworks

| Candidate and upstream | Decision, role, and boundary | Rights, security, resource fit, and acceptance | Current state |
|---|---|---|---|
| Hardened Docker | **ADOPTED-IN-PLAN as a baseline backend**, not as a VM-equivalent trust claim. | Pin image digests, default-deny network, scoped read-only mounts, no implicit host secrets, explicit export directory, CPU/RAM/time limits, audit identity, crash cleanup, and adversarial tests. | Main contains prior local Docker evidence; not Phase 8 admission. |
| [gVisor](https://gvisor.dev/docs/) ([code](https://github.com/google/gvisor)) | **PROTOTYPE/EXPERIMENT** as an alternative backend after host compatibility checks. | Upstream declares Apache-2.0. Measure syscall/application compatibility, resource use, adversarial behavior, filesystem/network policy, and cleanup. It narrows host-kernel exposure but does not replace AdvisorAI's permission policy. | NOT PRESENT as admitted backend; Phase 8. |
| [Kata Containers](https://github.com/kata-containers/kata-containers) | **PROTOTYPE/EXPERIMENT** only for higher-isolation untrusted native work after host qualification. | Upstream declares Apache-2.0 and requires supported virtualization. Require guest startup, filesystem/network/secret adversarial probes, resource-exhaustion, crash cleanup, sandbox identity, and no broker/RiskKernel/OMS authority. | PR #207 is OPEN DRAFT. Its description records no Kata runtime installed, no guest or adversarial runtime probes, and no Phase 8 admission. |
| [Firecracker](https://github.com/firecracker-microvm/firecracker) | **DEFERRED.** Upstream declares Apache-2.0. Consider only if a concrete native workload needs a microVM and no simpler qualified backend meets its threat model. | Additional KVM, image, orchestration, lifecycle, and operator cost must be measured against the workload. | NOT PRESENT; NOT ADMITTED. |
| [elizaOS](https://github.com/elizaOS/eliza) | **REJECTED as a second agent runtime** for the current roadmap. Hermes/Skill Foundry remains the agent boundary. | Upstream declares MIT. Revisit only for an essential capability Hermes cannot expose through a narrow adapter, with exact revision, permission, provenance, resource, and authority review. | NOT PRESENT; NOT ADMITTED. |
| [Optuna](https://github.com/optuna/optuna) | **ADOPTED-IN-PLAN** for bounded hyperparameter/experiment search inside the Alpha Team, if the existing workflow has no equivalent. | Upstream declares MIT and documents a lightweight search framework. Require preregistered search space, trial budget, seed/snapshot, no test-set optimization, immutable trial ledger, pruning/cost limits, and predeclared best-trial rule. It emits AdvisorAI-native artifacts only. | NOT PRESENT as a dependency; PLAN ONLY; Phase 9. |
| [karpathy/autoresearch](https://github.com/karpathy/autoresearch) | **PROTOTYPE/EXPERIMENT, method only.** Adopt the autonomous experiment-loop methodology (frozen harness, single editable candidate surface, fixed per-trial budget, keep/discard log incl. crashes) reimplemented in AdvisorAI idiom; reject the upstream code/runtime and LM workload. See [evaluation 2026-12-11](../plans/autoresearch-evaluation-2026-12-11.md). | Upstream commit `228791fb499afffb54b46200aca536f79142f117` inspected 2026-12-11. `README.md:90-92` claims MIT, but the tree has no LICENSE file and GitHub API reports `license: null` — treat as MIT-claimed/text-absent: no vendoring or import; reimplement the method. Finance guards required beyond upstream: sealed/consumed windows (2023+ excluded before reads), purging/embargo, trial-count-adjusted keep threshold with min-improvement delta, survivorship labeling, no promotion authority, Hermes bwrap candidate sandbox, cost-realistic (#276) accounting, bounded mission (upstream `NEVER STOP` and host execution with permissions disabled rejected). | NOT PRESENT; RESEARCH ONLY; I7/Alpha Team. |
| [Qlib](https://github.com/microsoft/qlib) | **ADOPTED-IN-PLAN** as the first external quantitative equity benchmark. Deliver a bounded RD-Agent quant workflow within the same adapter after the baseline passes. | Establish Alpha158 + LightGBM on a frozen AdvisorAI snapshot before enabling bounded factor and model search. Reproduce finalists independently in the canonical Nautilus pipeline. See the [equity integration plan](../plans/equity-data-and-research-integrations.md). | NOT PRESENT; RESEARCH ONLY; Phase 9. |
| [TradingAgents](https://github.com/TauricResearch/TradingAgents) | **ADOPTED-IN-PLAN** as the first external qualitative equity challenger, scoped to the bull/bear research stage. | Use the same dated evidence packet as the Council. Measure verified corrections and novel objections against cost. Exercise a late-filing fixture. | NOT PRESENT; RESEARCH ONLY; Phase 9. |
| [Trading-R1](https://github.com/TauricResearch/Trading-R1) and [ai-hedge-fund](https://github.com/virattt/ai-hedge-fund) | **REFERENCE / MANUAL TRIAL.** Trading-R1 for missing primary evidence and ai-hedge-fund for a separate valuation calculation. | Require source provenance and sync/retention review for Trading-R1. Reuse only a specific valuation method if it adds value. | NOT PRESENT; RESEARCH ONLY. |
| FinceptTerminal, daily_stock_analysis, bbfamily/abu, myhhub/stock | **REFERENCE or DEFERRED.** Use named connector/UX or methods references. Regional collectors and CYQ require a qualified regional use case. | The [equity integration plan](../plans/equity-data-and-research-integrations.md) defines the separate triggers. | NOT PRESENT; NOT ADMITTED. |
| [Paper2Code](https://github.com/going-doer/Paper2Code) | **PROTOTYPE/EXPERIMENT.** Adapt a bounded, AdvisorAI-owned paper-to-code component for Hermes Builder. | Pin Apache-2.0 upstream provenance and notices, reuse ModelGateway and Skill Foundry boundaries, and compare with plain Hermes and a withheld reference. See the [prototype plan](../plans/paper-to-code-prototype.md). | NOT PRESENT; RESEARCH ONLY; Phase 8/9. |
| [QuantaAlpha](https://github.com/QuantaAlpha/QuantaAlpha) | **DEFERRED / quarantined benchmark only.** Its factor-mining role overlaps Alpha Team. | GitHub reported no SPDX license assertion and a last-push date of 2026-06-29 on the evaluation date. Do not import or depend on it until an explicit license, exact revision, remote model/provider dependencies, credential flow, data lineage, PIT behavior, and resource use are reviewed. | NOT PRESENT; NOT ADMITTED. |
| [AlphaAgent](https://arxiv.org/abs/2502.16789) and related repositories | **RESEARCHED as a methods reference; no framework adoption.** Multiple repositories use the AlphaAgent name, so no single code upstream is selected. | Use published concepts only until the exact paper-linked upstream, license, data rights, dependencies, and marginal value are verified. Any trial must emit AdvisorAI-native artifacts and pass the same PIT/red-team review. | NOT PRESENT; RESEARCH ONLY. |
| [WorldQuant BRAIN](https://www.worldquant.com/terms-and-conditions/) / referenced WorldQuant Miner workflow | **REQUIRES-MORE-INFORMATION / DEFERRED.** Treat as an external platform, not an SDK or canonical validator. | Obtain authoritative BRAIN product/API terms, account permissions, data and submission rights. Do not scrape, automate submissions, put credentials in agents, or treat platform scores as independent validation. | NOT PRESENT; NOT ADMITTED. |
| [DEAP](https://github.com/DEAP/deap) | **DEFERRED.** Add only for a defined evolutionary-search need that current bounded search cannot meet. | Upstream is LGPL-3.0; release and distribution obligations need review. Its evolutionary-search role overlaps Optuna and Alpha Team. | NOT PRESENT; NOT ADMITTED. |
| [Google Colab](https://colab.research.google.com/), [Kaggle Notebooks](https://www.kaggle.com/code), or other cloud workers | **DEFERRED optional escape hatch.** Local-first remains canonical. | Never a runtime dependency, secrets store, live worker, or canonical artifact store. Review the selected service's terms, quotas, retention, region, and data handling before a job. If later used, send an immutable job bundle and appropriately redacted data, with pinned code/environment/seed; verify and register outputs locally. Trigger only when a measured job exceeds local capacity. | NOT PRESENT; NOT ADMITTED. |

## Other evaluated ideas

| Candidate | Decision and reason | Revisit trigger |
|---|---|---|
| [PYNQ-Z2](https://www.pynq.io/boards.html) | **REJECTED for the current hardware roadmap.** No measured workload establishes an FPGA advantage over the RTX 4060 workstation. | Profiling identifies a stable, FPGA-suitable bottleneck with a measured benefit. |
| [OctoBot](https://github.com/Drakkar-Software/OctoBot) | **REJECTED as a runtime.** It duplicates exchange, strategy, portfolio, and execution responsibilities held by NautilusTrader, OMS, and RiskKernel. Its GPL-3.0 license is an additional distribution consideration. | No current trigger; a future review must identify a separable non-trading component and license fit. |
| [OpenNews](https://github.com/IUnlimit/opennews) and the previously identified nivalume/open-news-mcp candidate | **REJECTED as additional runtime stacks.** They duplicate the planned Research Brain/event pipeline and add another store/graph/queue surface. | IUnlimit/opennews declares MIT and was last pushed 2026-04-09 in the checked repository metadata; the nivalume/open-news-mcp repository was not resolvable through GitHub's repository API on the evaluation date, so its current license/status is unverified. Revisit a narrowly reusable parser only after exact license, source rights, provenance, and incremental value are verified. |
| Broad Rust rewrite | **REJECTED.** No repository profile demonstrates a broad Python bottleneck worth the rewrite and FFI/service cost. | A measured hot path has a narrowly scoped performance or safety gain. |
| Autonomous development VM | **DEFERRED developer tooling, not trading architecture.** | A concrete development isolation need with separate credentials/workspace, controlled mounts, and auditable artifact export. |

## Dated GitHub review snapshot

Live pull-request state was checked on 2026-11-11. These statuses are a dated
record, not a guarantee of future state. “Open” and “draft” work is not merged
into main; a branch implementation is not current-main implementation or
operational admission.

| PR | State and base | Scope represented here |
|---|---|---|
| [#196](https://github.com/Maaroufabousaleh/advisorai-v3/pull/196) | OPEN, DRAFT, base main | Human governance/live-risk policy; BRANCH ONLY. |
| [#197](https://github.com/Maaroufabousaleh/advisorai-v3/pull/197) | OPEN, DRAFT, stacked on #196's branch | Trading scope/authority; BRANCH ONLY. |
| [#198](https://github.com/Maaroufabousaleh/advisorai-v3/pull/198) | OPEN, DRAFT, stacked on #197's branch | Human notifications/approval; BRANCH ONLY. |
| [#205](https://github.com/Maaroufabousaleh/advisorai-v3/pull/205) | OPEN, non-draft, base main | Isolated TimesFM 3 challenger; no core roster change. |
| [#207](https://github.com/Maaroufabousaleh/advisorai-v3/pull/207) | OPEN, DRAFT, base main | Kata implementation only; PR states runtime unattested and Phase 8 not admitted. |
| [#208](https://github.com/Maaroufabousaleh/advisorai-v3/pull/208) | OPEN, DRAFT, stacked on a launch-fix branch | Optional Chronos stability profile; not a new workstation prerequisite. |
| [#209](https://github.com/Maaroufabousaleh/advisorai-v3/pull/209) | MERGED to main | Session-oriented roadmap rebaseline; accepted planning authority. |

Live-capital authorization remains disabled until Phase 10's separate explicit
human-approved gate. No documentation or open PR listed above grants it.

## Hybrid-architecture reconciliation (2026-12-11)

Dated addendum; it supersedes conflicting earlier entries by scope below
and preserves their history. Labels: **verified/implemented** = on
`main`; **qualified** = bounded benchmark only; **owner-reported** =
unverified; **planned** = decided, not built; **draft** = branch-only.
No entry here grants admission, credentials, or spend.

| Candidate / decision | Decision and boundary | Evidence state |
|---|---|---|
| Canonical local endpoint | **PLANNED.** One gateway-owned local model endpoint (loopback, lifecycle-managed) behind the logical-alias principle; callers never address a concrete local snapshot directly. | NOT IMPLEMENTED. Partial primitives on main: free-first gateway (#287), dated-alias resolution (#290), tier router + quota buckets (#306, merged; fake-transport only), GPU lease. The #303 loopback relay is Hermes network isolation under `--unshare-all`, **not** a model endpoint — do not cite it as one. |
| [OpenCode](https://opencode.ai/) | **EVALUATING (owner-reported).** Candidate local agent/model surface to assess against the canonical endpoint and gateway policy before any adoption. | UNVERIFIED. No live local integration, terms, or resource measurement is recorded on main; free chat models via native clients only is owner-reported. Revisit only with pinned version, license/terms review, and a bounded gateway-mediated trial. |
| Jev / SystemOne | **CANDIDATE (owner-reported), superseding the older REQUIRES-MORE-INFORMATION row above for evaluation priority only.** SystemOne access is the reported route to Jev models. | UNVERIFIED. Provider identity, pricing, retention/training, region, and commercial-use terms are still not verified from authoritative docs; third-party compatibility does not establish terms. NOT PRESENT; NOT ADMITTED. The prior row's evidence bar stands in full. |
| RouteLLM | **DEFERRED-EVALUATE.** Preference-model routing could inform `adaptive` tier selection later. | NOT PRESENT. Tier router on `main` (#306, merged) uses deterministic rules only; no learned router. Revisit after #306 routing is live-verified (currently fake-transport tests only) and a preference-data source is rights-cleared. |
| LLMLingua | **DEFERRED-EVALUATE.** Lossless/lossy prompt compression candidate for P-level budgets. | NOT PRESENT. Draft prompt compiler (#307) does exact-dedup/order only, no semantic compression. Revisit only with measured fidelity on typed-evidence prompts. |
| DSPy | **DEFERRED-EVALUATE.** Programmatic prompt/chain optimization candidate for council roles. | NOT PRESENT. Council runs pinned PydanticAI prompts (#293 verified). Revisit only behind the gateway with per-role qualification and frozen prompts. |
| Promptfoo | **DEFERRED-EVALUATE.** Eval-harness candidate for prompt/model regression suites. | NOT PRESENT. Existing gateway/qual harnesses (#291) cover current needs. Revisit if suite breadth outgrows them; outputs remain non-authoritative evidence. |
| Lifecycle manager | **ADOPTED-DESIGN.** Single owner for lazy load/unload, one-GPU-family lease, quota/breaker state, and fail-closed shutdown across local and remote routes. | PLANNED, not implemented as a service. Primitives on main: `GpuModelLease`, per-model breakers, file-backed daily budget, and quota buckets/scheduler merged in #306 (a primitive, not the manager). |
| L0-L6 tier routing + Gemini adapter + quota buckets | **ADOPTED-DESIGN vocabulary; implemented on `main`.** | IMPLEMENTED ON MAIN (#306, merged): fake-transport tests only, no live network qualification, default profiles unchanged (opt-in); quota numbers owner-reported CONFIG, unverified live; Google keys verified absent (#305, merged). "L1 base model" in older wording is chain position (primary/base route), not TierLevel L1; muse is TierLevel L2. |
| PromptCompiler + exact-response cache | **ADOPTED-DESIGN; implementation DRAFT, opt-in.** | BRANCH ONLY (#307, draft, default off). Restricted classes never cached; not enabled on any profile. |
| GPU-first local benchmarks | **MEASURED, no promotion.** | DRAFT evidence (#308, draft): single synthetic SPY window; Kronos-base fits VRAM but must not replace small, Chronos-2 full challenger-only, TTM-R3 rejected as measured, BGE-small CUDA win. Roster unchanged. |

Cross-references: #285-#308 (see roadmap hybrid-architecture evidence note).

## Review sources

Project identities and mutable license/terms claims were checked against
upstream repositories or provider documentation on the evaluation date.
Recheck the exact revision before installation or distribution:

- [Cognee](https://github.com/topoteretes/cognee), [Mem0](https://github.com/mem0ai/mem0), [Qanat](https://github.com/fidetolabs/qanat), and [OpenBB V5](https://github.com/openbq-org/OpenBB).
- [OpenBB V4 and V5 licensing FAQ](https://github.com/OpenBB-finance/openbb-docs/blob/main/content-odp/python/faqs/license.mdx).
- [SEC EDGAR fair access](https://www.sec.gov/search-filings/edgar-search-assistance/accessing-edgar-data), [SEC reuse FAQ](https://www.sec.gov/about/webmaster-frequently-asked-questions), [FRED/ALFRED API](https://fred.stlouisfed.org/docs/api/fred/overview.html), and [GDELT data](https://www.gdeltproject.org/data.html).
- [TimesFM code and weight terms](https://github.com/google-research/timesfm), [IBM TTM-R3 model card](https://huggingface.co/ibm-granite/granite-timeseries-ttm-r3), and the repository's [model/data license audit](../compliance/license-audit.md).
- [Optuna](https://github.com/optuna/optuna), [Qlib](https://github.com/microsoft/qlib), [QuantaAlpha](https://github.com/QuantaAlpha/QuantaAlpha), [DEAP](https://github.com/DEAP/deap), and [WorldQuant terms](https://www.worldquant.com/terms-and-conditions/).
- [Kata Containers](https://github.com/kata-containers/kata-containers), [gVisor](https://gvisor.dev/docs/), [NIST SSDF](https://csrc.nist.gov/projects/ssdf), and the [OWASP Secrets Management Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/Secrets_Management_Cheat_Sheet).

## OpenCode ecosystem — dated docs probe (2026-12-11)

Disposition: **PROTOTYPE/EXPERIMENT candidate only, behind the canonical
gateway; no adoption or admission.** Evidence:
[`opencode-ecosystem-probe-2026-12-11.md`](../plans/opencode-ecosystem-probe-2026-12-11.md).
Official docs fetched 2026-12-11 show three disjoint entitlements:
Console pay-as-you-go (balance), Console free chat models (native
OpenCode client only — other clients get HTTP 403 even with a key), and
OpenCode Go (subscription; chat expects genuine coding-agent traffic with
the client's own user agent and session header, while decision/embedding
traffic is any-client at list price). SystemOne decision models
(`jev-1.13-free` free limited-time; `jev-1.14`/`jev-1.13` $0.042/1M input)
are the only surface proposed for gateway serving, and only after a
separately authorised qualification slice proves keyed callability and
`billing_source` accounting. No client-identity or session-header spoofing
is proposed. No `OPENCODE_API_KEY` is present by name in the environment
or the checked-in credential registry, so authenticated probing and any
Go-subscription claim are blocked on owner actions recorded in the probe
(§8). Implementation: NOT PRESENT for this provider. Admission: NOT
APPLICABLE. Revisit only on the §8 evidence; historical decisions above
are unchanged.

## ATT12 wave addendum (2026-12-11)

Dated addendum; supersedes conflicting earlier wording by scope below and
preserves history. Labels: **implemented** = on `main`; **live-proven** =
measured against a live upstream; **CONFIG-only** = declared, unverified
live. No entry here grants admission, credentials, or spend.

| Candidate / decision | Decision and boundary | Evidence state |
|---|---|---|
| TTM-R3 correction (cross-ref #320) | **CORRECTION to the #308/#315 record.** The #308 failure was PROVEN harness class error: `TinyTimeMixerForPrediction` was used for a `decompose=true` checkpoint — 0/468 tensors matched, randomly-initialised weights evaluated. Correct class `TinyTimeMixerForDecomposedPrediction` loads 468/468, finite 9/9, native h30 only, worse than TTM-R2-h30 in 3/3 windows. **Status unchanged: rejected-as-measured** — but the cause was the wrong-class load, not the model; the earlier "non-finite / ~10× naive model failure" rationale is superseded. | IMPLEMENTED evidence on main (#320, merged `59bd0da`): 3 windows × 3 seeds, h32/h64. Kronos-base > small relatively (bar met) but neither beats naive-flat reliably → no champion. Roster correction in `docs/runbooks/model-runtime-qualification.md`. |
| Laya trial | **IDENTIFIED + sidecar trial; NOT adopted, NOT wired.** Upstream = Convai Innovations Laya (`convaiinnovations/laya-typed-decisions` @ `4d97aac`, Apache-2.0, #318 `a0e50a9`); `vegaml`→`transformers>=5.17` conflict forces sidecar isolation. Isolated loopback sidecar + `LayaSidecarAdapter` exist (#323 `f9642a1`), shadow-only, unwired into any default profile; `ReferenceDecisionAdapter` remains the qualified default. | LIVE-MEASURED trial (#323): 24-packet bench — schema-valid 14/18, label acc 7/18, gate-fail abstain 1.0. Verdict **more-data, leaning reject** (below FLAT baseline, long-biased, confidences uncalibrated). Retrial only with ±2e-4 probability-sum tolerance + larger packets, if pursued. |
| Lifecycle schedules (§24.3) | **ACTIVE-SPEC, owner-armed via script — not a daemon.** `LifecycleSchedule` specs (daily catalogue, weekly discovery+report, monthly stub) + owner-run `scripts/serve_model_lifecycle.py` (`flow.serve`; nothing arms on import, no daemon in CI). Monthly stub emits docs/planned-benchmark triggers only. | IMPLEMENTED + first live weekly report run once (#319 `a620f22`): 437 entries, 14 verified-free, 0 added/removed, no flips, quarantine empty. Candidate screening list-only — no auto-benchmark, spend, or promotion. |
| Canonical local endpoint streaming | **BUFFERED SSE implemented; true token-streaming NOT implemented.** Delegate completes first, then pre-rendered SSE (role → content chunks → single tool_calls chunk → finish → optional usage → `[DONE]`); first byte arrives after completion. All dispatch errors stay typed JSON before the first chunk, never SSE. `AliasProfile.allows_streaming=false` (surfaced in `/v1/models`) keeps typed 400 `stream_not_supported`, never dispatched. | IMPLEMENTED (#326 `ce38732`, 46 offline tests, fake delegates) + LIVE-PROVEN buffered path (#327 `d39b76f`: Hermes round 1 schema-valid, validator PASS, 2/4 calls, $0; call-2 provider-side HTTP 400 caveat, Meta via openrouter, attributed provider/model-side not endpoint). #322 E2E pieces (auth/cache/quota/fallback/paid-fail-closed/isolation) live-proven earlier. True-streaming delegate is a future task only if ever needed. |

Cross-references: #318–#327 (see work-log ATT12 entry). Earlier rows for
Laya (placeholder), lifecycle (planned/ADOPTED-DESIGN), and the endpoint
(PLANNED) are superseded in the scopes above by this dated addendum;
their history is preserved, not rewritten.
