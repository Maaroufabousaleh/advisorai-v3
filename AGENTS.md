# Instructions for AI agents

## Workstation delivery

- Use [I1–I9](docs/plans/native-first-integration-roadmap.md) for implementation order and acceptance. Start with a runnable NautilusTrader replay, then build real PydanticAI agent execution on the existing Evidence Council boundary. Use [PAPER-V1](AdvisorAI_Paper_Readiness_Tracker.md) for first-release crypto admission. The full workstation also includes U.S. stocks, ETFs and listed options.
- For a selected upstream tool, inspect the locked version and existing integration, then invoke the upstream engine or library through its supported interface. Reuse AdvisorAI's data, account, RiskKernel, OMS and reconciliation owners. Use test doubles for fault coverage and the simulator for labeled rehearsals. A new stand-in engine, a successful import, or a fixture alone cannot satisfy a native milestone.
- Ship a runnable operator path with each milestone. Record the exact command, upstream invocation, input and revision pins, expected and actual results, and remaining blockers. If a native route is missing or blocked, record the failing step and keep working on the runnable portion. Replacing a selected engine or changing scope requires a reviewed roadmap decision.
- Keep strategy, venue, data and account approval separate from integration. Research and dashboard code have no direct venue write authority. Approved paper execution must route through the deterministic controls and preserve the evidence-to-fill trace. Require a real fake-funds venue fill, exact reconciliation and restart without duplicate orders before claiming paper qualification.

## Private-use licensing policy

AdvisorAI is an owner-operated private research and trading workstation, not a
third-party product or commercial service. Do not block an integration or
research experiment solely because an upstream license is copyleft,
research-only, or non-commercial when the specific intended private use is
permitted. Evaluate technical merit, safety, performance, and resource cost
first; record the pinned terms and intended scope once, and defer
distribution-only clearance until distribution is actually proposed.

Private use does not waive actual use restrictions, access entitlements, or
provider terms, and profit-seeking trading or paid services are not
automatically "non-commercial." Check the real terms for the intended activity,
preserve applicable notices, and escalate only genuine conflicts or material
uncertainty. Keep restricted code, weights, data, and shared bundles out of
GitHub, and do not weaken security, data, or trading admission gates.

See the [private-use policy in the licensing audit](docs/compliance/license-audit.md#current-private-use-development-policy) and [roadmap scope](docs/plans/native-first-integration-roadmap.md#private-use-licensing-scope).

## Required security review before any push

Before running `git push`, review the exact commits and files that will reach
the destination branch. A clean working tree or a passing test suite does not
replace this review.

1. Identify the push destination and outgoing commit range. Review the complete
   commit diffs, staged files, and any untracked files intended for the push;
   confirm the range contains only the requested work.
2. Run an available secret scanner against the outgoing history and files. Scan
   for API keys, provider tokens, passwords, private keys, authenticated URLs,
   cookies, connection strings, `.env` contents, and other credentials. Also
   check that local secret files and runtime state are not tracked or staged.
   If no scanner is available, perform and record an explicit manual review;
   never silently skip the check.
3. Do not print or copy secret values into tool output, logs, commits, or
   reports. When documenting a finding, give its path and line or commit, plus
   the credential type, with the value redacted.
4. Review security-sensitive code and configuration changes, including
   authentication and authorization, input validation, file and process
   boundaries, network access, permissions, logging, and dependency changes.
   Run the applicable security checks and focused tests for those changes.
5. Fix confirmed vulnerabilities before pushing. If a credential appears in
   any outgoing commit, remove it from the entire outgoing history, not only
   the latest file state, and arrange to revoke or rotate it. Do not push while
   a suspected credential leak remains unresolved. Removing a credential from
   Git does not invalidate it. Do not rewrite already-published history without
   explicit authorization from the repository owner.
6. Recheck the final outgoing diff and repository status after fixes. Push only
   the reviewed branch and commit range; do not force-push as a shortcut.

Avoid broad staging commands when local secrets, generated files, or runtime
evidence may be present. Stage reviewed paths explicitly.

## Free-first inference policy (default for all agents and sessions)

- All LLM inference MUST go through the canonical ModelGateway
  (`free_first` RouteProfile / `build_free_first_gateway`) unless a task
  explicitly requires another audited route. Never create competing
  gateways, ad-hoc provider clients, extra accounts, or extra API keys.
- Zero-cost enforcement is fail-closed: only models whose catalogue
  pricing is verified $0 (all pricing fields) may be dispatched on the
  free route. A priced or unverifiable model must NEVER be reached by
  fallback; fail closed with a typed error instead. Never consume the
  OpenRouter paid balance without explicit owner authorization.
- Programme base model (primary/base route; owner's "Level 1" shorthand
  denotes fallback-chain position only, NOT the TierLevel L1 capability
  class - super-vl is TierLevel L2):
  `nvidia/nemotron-3.5-super-vl:free` via OpenRouter — pin it first for
  council, smoke, and research tasks; fall back only across explicitly
  listed zero-price models on 429/breaker, recording every attempt.
  (The former primary `meta/muse-ember-1.1:free` was retired upstream
  and must fail closed, never fall back to its paid slug.)
- Respect shared scheduling: concurrency 1 on the free route, global
  ~10 req/min budget (account ceiling 20/min, 1000 free req/day),
  honor Retry-After uncapped within deadline, exponential backoff
  (60s/180s/490s classes) with jitter, per-model circuit breakers.
  Coordinate through the gateway's file-backed daily budget; do not
  parallelize around it.
- Prefer local/free computation first: local embeddings
  (`research/local_embeddings.py`, BGE-small), cached artifacts, and
  deterministic code before any model call. Duplicate requests must be
  eliminated via cache where the task allows.
- Paid inference is a last resort and requires presenting measured
  free-route failure evidence, the exact unmet requirement, and an
  estimated cost for owner authorization first.

## Hybrid architecture reconciliation (2026-12-11, dated addendum)

This addendum supersedes conflicting earlier assignments on model routing
where they differ; history above is preserved. Status words below are
load-bearing: **verified** = evidence on `main`; **implemented** = code and
tests on `main`; **qualified** = bounded benchmark evidence only;
**owner-reported** = claim not independently verified; **planned /
adopted-design** = decision recorded, not built; **draft** = branch-only.
Tier routing (#306) is implemented on `main` (merged; fake-transport tests
only, no live qualification, quota numbers owner-reported CONFIG);
draft PRs #307/#308 remain branch-only.

- **Logical tiers L0-L6 (`TierLevel` capability classes, implemented on
  `main` via merged #306; fake-transport-tested only, no live network
  qualification):** callers request a tier/alias, never a concrete
  provider model. L0 = local deterministic callable (never an LLM);
  L1 = short-context free model; L2 = free frontier/chat by quota
  (Gemma-31B/muse choice); L3/L4 = free-chain delegates (e.g. Gemini
  Flash free route, OpenRouter free chain); L5/L6 = paid only with
  explicit budget approval. Disambiguation: any "L1 base model" wording
  elsewhere is fallback-chain position (primary/base route), never the
  TierLevel L1 class above.
- **Routing modes:** `fixed` (pinned model/alias), `session` (one alias for
  a session), `role` (alias per council/agent role), `adaptive` (tier
  router selects under quota/privacy/budget gates). `fixed`/`session` by
  hand is the current verified practice; `adaptive` selection is
  implemented on `main` (#306 TierRouter, opt-in; fake-transport tests
  only, no live qualification).
- **Logical alias principle (implemented in part, verified #290/#291):**
  callers name a logical alias (e.g. the primary/base route
  `nvidia/nemotron-3.5-super-vl:free`, TierLevel L2);
  the gateway resolves the dated snapshot, and `actual_model` is recorded
  per call. Aliases never bypass price/terms verification.
- **Prompt levels P0-P4 (adopted-design, planned):** P0 minimal context is
  the **default for external agents**; P1 standard, P2 detailed, P3 full
  evidence packet, P4 maximum/debug only. Raise the level only with a
  recorded reason; prompt compilation/caching to support this is draft-only
  and opt-in (#307, default off). No semantic rewriting of prompts.
- **Lifecycle manager principle (adopted-design, planned):** one manager
  owns model/provider lifecycle - lazy load, GPU lease (one GPU family
  resident), unload, quota/breaker state, and fail-closed shutdown.
  Partial primitives exist on `main` (GPU lease, per-model breakers,
  file-backed daily budget); a unified lifecycle-manager service is
  **planned, not implemented**.
- **Resource notes (concise):** GPU-first is measured only as a bounded
  single-window synthetic benchmark (#308 draft; no promotion claims -
  Kronos-base fits VRAM but must not replace small; Chronos-2-small stays
  CPU-resident; BGE-small wins when GPU-resident). Gemini/Gemma direct
  free route: keys verified absent (`docs/plans/gemini-gemma-verification-2026-12-11.md`,
  #305 merged), so quotas are owner-reported and **unverified**; any free
  Google route is `CONTRIBUTOR_PUBLIC`/`PUBLIC`-only. OpenCode is
  **evaluating, owner-reported** - no verified local integration; a
  canonical local endpoint is **planned**, not implemented (the #303
  loopback relay is Hermes network isolation, not a model endpoint).
  Cross-references: #285-#308.
