# Alpha Team extension

## Status and authority

This is the integrated implementation/admission plan for the governed Alpha
Team, queued research intake, alpha discovery, and local Research Brain described
in [`advisorai-v3-alpha-team-plan.md`](../../advisorai-v3-alpha-team-plan.md).
It supplements the authoritative
[`advisorai-federated-multi-agent-quant-architecture-v3.md`](../../advisorai-federated-multi-agent-quant-architecture-v3.md)
and the existing Phase 0-10 plans; it does not create a second roadmap, replace
their owners, or weaken any gate.

This document is a target plan, not implementation, admission, paper-result,
or live-readiness evidence. Research Brain and Alpha Team foundations may be
implemented before Phase 7 if they remain quarantined and cannot grant
themselves admission. E stages govern capability/operating-scope evidence, not
permission to build safe infrastructure.

## Boundary and invariants

The Alpha Team is a bounded scientific-research factory. It may collect and
structure permitted research, propose hypotheses, create replayable candidates,
run experiments, and produce validation evidence. It may not create an order,
change a risk limit, access broker credentials, promote itself, or become a
second data, portfolio, risk, OMS, backtest, or execution authority.

The base architecture remains authoritative:

| V3 owner | Alpha Team integration boundary |
|---|---|
| Bronze/Silver/Gold data plane | Read-only, frozen, point-in-time snapshots through `ResearchDataPort`; no untracked store or availability bypass |
| Hamilton feature graph | Versioned `FeatureCandidatePort` proposals only; active features remain under the base owner |
| Market Structure and Regime Engine | Consume `MarketStateArtifact` and report regime slices; never replace deterministic regime calculation |
| ModelGateway and typed councils | Policy-routed, typed research work only; models are never risk, promotion, or order authority |
| Prefect and resource governance | Bounded, cancellable research workflows; no unbounded agent loop in Trade/Fast mode |
| Hermes Skill Foundry | Quarantined adapter/test/research capabilities only; no credentials, production mutation, or self-activation |
| Portfolio Constructor, RiskKernel, OMS, NautilusTrader | Receive only independently approved candidates for replay and bounded paper routing; their authority remains exclusive |
| Dashboard | Read-only inspection and guarded research workflow views; never another live-trading control surface |

The following rules apply to every stage:

1. Existing V3 paper/testnet and live-capital gates remain unchanged.
2. Research is a lead, not an approved alpha: an LLM idea, chart, in-sample
   statistic, or third-party result is insufficient evidence.
3. Data, features, candidates, environments, seeds, results, approvals, and
   rejections must be versioned, immutable, and replayable.
4. Generation, evaluation, and promotion use separate processes and
   permissions. Early promotion also requires recorded human approval.
5. Mining, training, embedding, Hermes, and large backtests are queued jobs;
   they run within active owner sessions or separately admitted deployment
   profiles, yield their GPU lease and resource budget to trading health, and
   need not continue while AdvisorAI is shut down.
6. An Alpha Team recommendation may tighten or recommend no-trade. It may
   never relax a RiskKernel limit.

### TimesFM 3 challenger boundary

TimesFM 3 is a `PRIORITY_CHALLENGER` and remains
`RESEARCH_ONLY`/`NON_PRODUCTION` with `NON_COMMERCIAL_WEIGHTS`. It is a new
post-design research candidate, not a V3-Core production/runtime dependency.
Its separate Phase-4B-style track starts only after the current Phase-4
evidence is sealed and ends in admit, narrow-role, or reject. It cannot change
the frozen Chronos Phase-4 experiment and cannot block the core roadmap unless
it finds a shared-contract correctness defect.

The adapter uses the existing forecast/evaluation abstractions and a typed
point-in-time contract with `TARGET_VARIATE`, `PAST_ONLY_COVARIATE`, and
`KNOWN_FUTURE_COVARIATE`. Every value preserves `as_of`, `first_available_at`,
event/effective time, ingestion time, and source lineage. Future values are
accepted only for explicitly classified schedules/calendars known at the
cutoff; future CPI/FOMC/earnings results, prices, and revised observations are
rejected. Model acquisition is explicit and isolated, with no startup import,
test download, or permanent GPU residency.

TimesFM 3 never receives order, OMS, RiskKernel, credential, execution, or
self-promotion authority. It remains outside the deterministic execution path
(`TimesFM3 -> research Forecast artifact -> evaluation evidence`, never
`TimesFM3 -> orders`).

## Research-led intelligence improvement (target)

Extend the existing Alpha Team and Hermes roles to discover, replicate,
enhance, combine, falsify, adapt and retire not only strategies/factors but
also collectors, source choices, model routes and resource optimizations.
Use the shared laboratory and champion/challenger scorecards in the
[free-first intelligence plan](free-first-live-intelligence.md). Compare
prospective time-to-event, unique coverage, rights, reliability, latency,
cost per validated task and incremental net utility; preserve negative
results in existing Research Brain registries. A researcher may propose a
new capability but cannot buy subscriptions, grant credentials, relax policy,
mutate production or activate itself. Keep independent evaluation and owner
approval. This extension changes no E-stage, PAPER-V1 or live gate.

## Typed research boundary

E1 introduces typed artifacts and registries without changing canonical trading
artifacts. The minimum contracts are:

| Artifact | Required evidence |
|---|---|
| `PaperCard` | source URL/hash, authors, publication/version date, license, claimed result, limitations, relevance |
| `HypothesisCard` | economic rationale, universe/horizon, point-in-time inputs and lags, baseline, preregistered plan, failure modes, owner, budget, expiry |
| `CandidateFactorArtifact` | restricted DSL AST/hash, lineage, feature versions, lookbacks, universe, neutralization intent, duplicate/complexity score |
| `ExperimentArtifact` | candidate/code/environment/data-snapshot hashes, seeds, windows, all metrics, costs/capacity, exposures, regime slices, complete trial count |
| `ValidationReport` | leakage, temporal validation, multiple-testing, independent replay, stability, portfolio incrementality, approval/rejection rationale |
| `PromotionDecision` | versioned policy, human approver where required, scope, expiry, rollback condition |

Use Parquet/DuckDB for analytical history and SQLite WAL for transactional
registries. A vector index is retrieval only, never source of truth. The
evidence graph preserves `PaperCard -> ClaimCard -> HypothesisCard -> Candidate
-> Experiment -> Decision`, including failed and rejected work.

Research roles are elastic jobs, not permanently chatting agents: Scout,
Librarian, Quant Research Lead, Factor Miner, Strategy Engineer, Experiment
Conductor, Statistical Red Team, Portfolio/Risk Reviewer, and Hermes Capability
Engineer. On the target laptop, begin with one coordinator and at most two
research workers; the coordinator serializes GPU work and caps API fan-out.

Keep Research Brain layers separate:

- **Knowledge/literature brain:** source-linked papers, concepts, equations,
  methods, relationships, contradictions, citations, licenses, and versions.
  LLM Wiki is a candidate retrieval interface; Qanat is a candidate isolated
  research/experiment adapter.
- **Empirical/scientific brain:** canonical AdvisorAI truth in DuckDB/Parquet/
  SQLite and immutable registries for hypotheses, candidates, experiments,
  validation, promotion, outcomes, and exact code/data/model/environment
  hashes. Vector/wiki systems, including Cognee and Mem0, are optional
  retrieval infrastructure only. Every material claim links to its source.

The future custom Decision Model data pipeline is design-only. An eligible
paper cycle stores immutable decision-time inputs, exact model/evidence
identities, ancestry, disagreement, uncertainty, portfolio state, costs, and
typed model outputs. Optional Laya/Kev/Jev/frontier-model teachers and human
annotations have separate provenance. Later labels attach by immutable links:
`DecisionRecord -> OutcomeResolution -> TrainingExample`. Realized returns,
MAE/MFE, volatility, drawdown, fees/slippage, fills, incremental utility,
decision/abstention quality, and regime are not added to the pre-decision
record. No training is started by this plan.

## Research and experiment policy

The Scout uses only allow-listed sources such as arXiv/OpenAlex/Crossref,
official market and issuer sources, existing V3 adapters, and reviewed OSS
release feeds. It stores permitted source material, hashes, license and version
metadata. It does not indiscriminately scrape paywalled sites, social networks,
or arbitrary repositories. Preprints remain leads, with peer-review status
recorded separately.

The Miner searches a restricted, typed factor DSL: approved arithmetic, ranks,
rolling statistics, robust transforms, lags, cross-sectional operators, and
safe domain functions. Operators declare input types, warm-up, units,
look-ahead rules, and cost. Arbitrary Python, `eval`, imports, network and
filesystem access, future data, hidden model weights, and unconstrained code
generation are prohibited.

Every candidate follows this recorded pipeline:

```text
proposed -> screened -> validated -> shadow -> paper -> promoted -> retired
                 \-> rejected      \-> rejected              \-> retired
```

The gate requires point-in-time truth; preregistered simple baselines; purged
and embargoed walk-forward or equivalent temporal validation; untouched final
holdouts; all-trial multiple-testing accounting; realistic cost, capacity and
failure assumptions; neighbourhood, period, regime and exposure robustness;
independent NautilusTrader replay; portfolio incrementality; and preregistered
shadow/paper evidence. A failed or unreplayable result blocks promotion.

Fast screening may use Polars/NumPy or VectorBT. Finalists require an
independent NautilusTrader replay using the canonical event, cost, and latency
model. Qlib, QuantaAlpha, external benchmarks, and other frameworks are
challengers only; they cannot become a V3 truth source or execution authority.

## Implementation and operational admission sequence

The stages refine the existing Phase 8/9 research scope. Safe implementation
may start early; each gate controls operational admission or promotion only.

| Stage | Integration point and deliverable | Gate to proceed |
|---|---|---|
| E0 - Authority/artifact contract | Define ports, permissions, versioned artifacts, and replay boundary; no Phase-7 prerequisite for implementation | Contracts preserve canonical owners; quarantined results cannot acquire authority |
| E1 - Research Brain foundations | Typed artifacts, DuckDB/SQLite registries, evidence graph, source policy, session-bounded Scout, provenance and license checks | One source claim, one failed experiment, and one outcome trace/replay with no provenance gaps |
| E2 - Controlled Alpha Lab | Inside Phase 9: DSL, feature catalog, baseline suite, fast screen, manifests, validation/red-team workflow, dashboard views | Deliberately leaky/overfit candidates are rejected and a known baseline reproduces |
| E3 - First V3 strategy challenger | Small BTC/ETH research-only candidate set using `MarketStateArtifact` and independent Nautilus replay | Incremental net value over the V3 baseline across preregistered regimes; eligible only for paper shadow |
| E4 - Optional capability adapters | Use the decision register: bounded Optuna search may be adopted in-plan; Qlib is the selected quarantined equity benchmark with bounded RD-Agent research in the same adapter; QuantaAlpha and DEAP are deferred; AlphaAgent concepts are reference-only until an exact upstream/license is selected | Removable adapter cannot escape its sandbox, has a reviewed license and source boundary, and emits a replayable AdvisorAI-native artifact |
| E5 - Equity and long-horizon extension | [Qualified research bars, SEC/IR and corporate-action snapshots, equity factor and thesis challengers](equity-data-and-research-integrations.md) | Clean point-in-time history, a qualified secondary check where needed, and separate evidence for broker-paper execution |
| E6 - Controlled candidate expansion | Limited approved-paper candidates, decay monitoring, and allocation research | Accumulated evidence across independent sessions and relevant market states; no unresolved safety/reconciliation/data-quality incident. A provisional 20–30 meaningful sessions / 100–150 operating hours may inform review, not act as a calendar-time pass rule |
| E7 - Optional bounded-live scope | No new architecture: use the existing Phase 10 credential enclave, caps, approvals, and emergency controls | Separate explicit go-live review, operational parity, and tested immediate paper rollback |

Stages are evidence-driven, not calendar-driven. Research Brain implementation
is not optional and does not wait for Phase 7. E2-E6 remain challenger work
under Phase 9 ownership; E7 does not reduce the Phase 10 gate. Historical
24-hour/60-day requirements remain facts about prior plans/evidence but are
superseded as primary workstation readiness criteria. Optional server profiles
may retain duration-specific gates.

For papers without usable author code, the Strategy Engineer can request a
Hermes Builder job through the [paper-to-code prototype](paper-to-code-prototype.md).
The Experiment Conductor and Statistical Red Team verify the candidate through
the existing artifact and replay workflow.

## Capability and dependency admission

No external repository enters the trusted codebase due to an autonomous or
agentic label. Each candidate follows: pin commit, SCA/license review, isolated
install, frozen-snapshot reproducibility test, security and tool-permission
review, benchmark, `CapabilityCard`, then quarantine or read-only activation.

Optuna is limited to preregistered search spaces and trial budgets, immutable
trial records, fixed seeds and snapshot IDs, explicit pruning and cost limits,
and no test-set optimization. Qlib is an external comparison environment with
bounded RD-Agent automation under the same adapter. Finalists must replay
through the canonical AdvisorAI/Nautilus path.

karpathy/autoresearch (evaluated 2026-12-11, commit `228791f…`; see
[autoresearch-evaluation-2026-12-11.md](autoresearch-evaluation-2026-12-11.md))
contributes a *method* for the Experiment Conductor role — frozen harness,
single editable candidate surface, fixed per-trial budget, keep/discard trial
log including crashes — adopted here only in adapted form: candidate surface
is the restricted factor DSL, harness is the frozen preregistered evaluation
(dev folds; consumed windows excluded before reads, purged/embargoed), keep
requires a trial-count-adjusted threshold with min-improvement delta, trials
are immutable registry records (not upstream's untracked `results.tsv` or
`git reset`-as-discard), and "keep" confers no promotion authority. Upstream
`NEVER STOP` operation, host execution with permissions disabled, and the LM
training workload/codebase are rejected; upstream code is not vendored (README
claims MIT but no LICENSE file exists at the inspected commit). No capability
admission follows from this note.

QuantaAlpha is deferred because its autonomous factor-mining role overlaps the
Alpha Team; an isolated comparison requires exact revision, license, remote
model/provider, data-rights, and leakage review. DEAP is deferred unless a
specific evolutionary-search workload is not covered by the current bounded
search. AlphaAgent is a methods reference only until its exact upstream and
license are established. WorldQuant BRAIN requires authoritative product/API
terms and explicit account permission; scraping, automatic submission,
credential sharing, and platform scores as independent validation are
prohibited. `awesome-quant` is discovery input, not an approved dependency
list. See the [technology decision register](../reference/technology-decision-register.md).

## Operations and first delivery slice

Research dashboard views expose an inbox, hypothesis/factor lineage, experiment
inspector, promotion board, market-state/portfolio overlay, and resource/security
operations. They trace a paper outcome back through candidate version, decision
snapshot, market state, factor/forecast evidence, RiskKernel result, order/fill,
TCA, and attribution. The existing `advisor-api` and lightweight local views are
the default; no permanent Grafana/Prometheus stack is introduced without need.

The first implementation slice is deliberately narrow and may begin while
earlier model or session admission remains pending:

1. Add the six artifacts and SQLite/DuckDB registries.
2. Implement an allow-listed arXiv/OpenAlex/GitHub Scout with provenance.
3. Define the factor DSL and feature-availability contract; register ten simple
   BTC/ETH factors with unit tests.
4. Add a baseline suite and deliberately leaky factor to prove Red Team
   rejection.
5. Export one `ExperimentArtifact` from a screen and reproduce it in Nautilus.
6. Add the Research Inbox, Factor Registry, and Experiment Inspector.
7. Before any candidate-mining mission, verify the full-system session loop and
   immutable experiment/outcome lineage. Early Research Brain implementation
   may use existing/historical or synthetic fixtures for contract development;
   do not start a new model experiment or broad challenger search as part of
   the infrastructure workstream.

No stage authorizes a live order, live credential, withdrawal permission, or
automatic live-capital increase.
