# PR reconciliation — #226, #227, #228, #229, #274 vs `main` (2026-12-29)

**Disposition update (2026-12-31).** The requirements below for #226, #227,
#274, and #228 are carried by a re-anchored documentation slice on current
`main`: the
[London Strategic Edge evaluation](../plans/equity-data-and-research-integrations.md#london-strategic-edge-evaluation),
the [QuantMind paper-evidence plan](../plans/quantmind-paper-evidence.md), the
[private-use licensing policy](../compliance/license-audit.md#current-private-use-development-policy),
and the [live-intelligence backlog](../plans/live-intelligence-backlog.md).
That slice supersedes #226/#227/#274 and close-supersedes #228's remaining LI
items; closures are not applied in the slice itself. #229 remains open as
recommended. The reconciliation findings below are preserved as dated
evidence.

**Scope.** Read-only reconciliation of five stale documentation PRs against
current `main` (pin `396dbf8d57e309517f1d9a0087dbf5b25bda92b0`, merge of
#431, 2026-12-29). Evidence: PR bodies/files/commits via `gh`,
`git merge-tree --write-tree origin/main <head>` per PR, and grep of `main`
for equivalent files/symbols. No comments, closes, reviews, or edits were
made on #226/#227/#228/#229/#274 — recommendations only, in this memo.

**Common facts.** All five are docs-only (no runtime, dependencies,
credentials, or evidence records), all target `main`, all have 0 comments
and 0 reviews, all show SUCCESS checks — but those checks ran against
their creation-time bases, not current `main`; do not read them as
current-green. All five merge *textually clean* against `main` today
(`git merge-tree` exit 0, no conflicted paths). Textual cleanliness is
not semantic currency: #226/#227/#228/#229 sit 556 commits behind their
merge-base (`072e7c7`, merge of #225) and #274 sits 386 behind
(`e59e0f1`, merge of #270), so every touched file has since been edited
around the graft points ("changed in both" on 2–7 files per PR).
None of the five was merged elsewhere under another number (no matching
commits/branch merges on `main`; `mergedAt`/`mergeCommit` null for all).

## Summary

| PR | Title (short) | State | Ahead / behind | Recommendation |
|---|---|---|---|---|
| #226 | London Strategic Edge evaluation by phase | OPEN, draft | 1 / 556 | **Salvage-rebase-as-new-slice** (R226-1…4) |
| #227 | QuantMind adaptation in Research Brain | OPEN, draft | 1 / 556 | **Salvage-rebase-as-new-slice** (R227-1…4) |
| #228 | Free-first live intelligence & adaptive AI routing | OPEN | 11 / 556 | **Close-as-superseded** (partial; salvage R228-1…4 to backlog) |
| #229 | Future AWS Amplify Gen 3 deployment | OPEN | 5 / 556 | **Keep-open** with reason (explicitly deferred) |
| #274 | Prioritize permitted private use (licensing) | OPEN | 4 / 386 | **Salvage-rebase-as-new-slice** (R274-1…3) |

## #226 — Document the London Strategic Edge evaluation by phase

- **Branch/head:** `docs/lse-provider-evaluation` @ `61a1d96` (2026-11-25),
  1 commit, 5 files, +65/−3. **State:** OPEN draft, no reviews/comments.
- **Intent:** Queue a read-only I5 pilot for a provider labelled "London
  Strategic Edge" (LSE): SPY/AAPL options chains and completed-session
  prints first; equity/ETF Parquet backfill and macro/reference series as
  separate candidates; one separable LSE Terminal component revisited in
  I9 (Markets & OpenBB). LSE research data stays outside paper routing,
  reconciliation, and I8 venue qualification.
- **On `main`:** Only the pre-PR one-liner survives —
  `docs/plans/equity-data-and-research-integrations.md:38` still reads
  "London Strategic Edge remains optional corroboration pending
  provenance and rights review" (the exact sentence #226 replaces).
  No pilot, no evidence record, no provider code, and no LSE entry in
  `technology-decision-register.md`, `phase-09-controlled-expansion.md`,
  `secure-operator-dashboard.md`, or the native roadmap beyond that line.
  The related roadmap gaps (`docs/evidence/roadmap-gaps-inventory-2026-12-29.md`:
  I5-OPTCHAIN, I5-SECONDARY) remain credential-key OPEN.
- **Overlap/conflict:** No semantic conflict (main simply never took the
  expansion); textual merge clean. Staleness is the risk: the November
  free-plan quotas (2.5M rows/export, 12.5 GiB/week) and licence summary
  are dated claims the PR itself marks unverified.
- **Recommendation: salvage-rebase-as-new-slice.** Do not merge the
  stale branch; land an adapted docs slice on current `main`, then close
  #226 pointing at it. Still-missing requirements to carry over:
  - **R226-1** Per-dataset LSE evaluation section in the equity plan, with
    current terms/licence/quota re-verified at landing time (not copied
    from the November snapshot): options chains/prints, IV/Greeks
    availability timestamps, Parquet backfill vs the Alpaca SIP check,
    one macro dataset vs FRED/ALFRED, LSE Terminal component.
  - **R226-2** I5 pilot acceptance criteria stated in advance: SPY + AAPL,
    two expiries each, one completed session, predeclared comparison
    tolerances and coverage target against an entitled IBKR/qualified
    reference; quote-continuity checks separate from prints.
  - **R226-3** Rights/routing guardrails: personal-use-only description,
    keys/restricted rows out of source control, unknown upstream lineage
    labelled unknown (never counted as independent source), LSE data
    excluded from I8/PAPER routing and reconciliation.
  - **R226-4** Register row (`PROTOTYPE/EXPERIMENT`, dated) plus links
    from the native roadmap, Phase 9, and the dashboard plan — re-anchored
    to today's text, not the November hunks.

## #227 — Plan direct QuantMind adaptation in Research Brain

- **Branch/head:** `docs/quantmind-research-brain` @ `23a8db9`
  (2026-11-27), 1 commit, 4 files, +68/−0. **State:** OPEN draft.
- **Intent:** Bounded paper-to-evidence prototype under I6/Phase 9:
  directly adapt a small QuantMind component (pinned rev `10e9dbd`,
  MIT) inside AdvisorAI's Research Brain, reusing Scout, model gateway,
  workflow, registry, and retrieval. Acceptance centres on one
  reproducible PDF→retrieval run and a regression rejecting a page-2
  quotation cited to page 1 within a multi-page chunk.
- **On `main`:** Zero `QuantMind`/`quantmind` hits; no
  `docs/plans/quantmind-paper-evidence.md`; no exact-page citation
  regression found. Analogous but distinct work landed instead:
  `paper-to-code-prototype.md` and the 2026-12-11 paper→code
  demonstrator, which ran **abstract-only** (ScienceDirect PDF 403,
  `paper-code-demonstrator-2026-12-11.md:17`). The full-text intake gap
  is still tracked as I6-FULLTEXT
  (`roadmap-gaps-inventory-2026-12-29.md:104`). Research Brain substrate
  the PR assumes (Scout, PaperCard, registry) does exist on `main`
  (`src/advisorai/research/{scout,cards,registry}.py`).
- **Overlap/conflict:** None on main; the missing piece is the prototype
  plan plus its page-citation acceptance tests, which complement (not
  duplicate) the Paper2Code demonstrator — evidence extraction vs
  paper-to-implementation.
- **Recommendation: salvage-rebase-as-new-slice.** Docs slice first
  (adapted plan + register row + I6/Phase-9 links); implementation
  follows only with a rights-cleared PDF, sharing the I6-FULLTEXT access
  blocker. Still-missing requirements:
  - **R227-1** Adapted plan file: re-pin the exact upstream revision,
    preserve MIT notice in code and `THIRD_PARTY_NOTICES.md`, review
    parser/dependency/PDF rights separately, scope to existing Scout/
    gateway/coordinator/registry (no second store or pipeline).
  - **R227-2** Page-local span preservation across retrieval chunks and
    deterministic citation resolution validating each quote against its
    cited physical page.
  - **R227-3** Regression set: wrong-page quote rejected / correct-page
    accepted, plus invented quotes, unknown pages, wrong document
    hashes, and citation-only-restricted sources.
  - **R227-4** One real admitted-PDF demonstration (extraction →
    registry → retrieval) with source/output hashes, budgets, latency,
    hand-verified reference findings, idempotent reruns, and a
    value comparison against the existing metadata-only workflow.

## #228 — docs: free-first live intelligence and adaptive AI routing

- **Branch/head:** `docs/free-first-intelligence-2026-11-27` @ `3d35e40`
  (2026-11-28), 11 commits, 11 files, +435/−0. **State:** OPEN (not draft),
  no reviews/comments. Centrepiece: new `docs/plans/free-first-live-intelligence.md`
  (323 lines) defining LI-0…LI-6 work packages inside I1–I9.
- **Intent:** Adopted-in-plan target architecture: free-first source
  inventory with per-feed rights/quota records, a lightweight Live
  Intelligence Hub (native push → official API/RSS → conditional HTTP →
  permitted change detection), rapid parallel event intelligence
  (local NLP/FinBERT ∥ remote AI ∥ deterministic market reaction), a
  six-tier adaptive routing table (local → free public → economical →
  GPT-6.2 Sol low/med → high → xhigh/max), privacy lanes (training vs
  no-training routes), cost profiles with a proposed $30 hard cap, and
  research-led champion/challenger optimisation of collectors/routes.
- **On `main`:** The plan file does **not** exist, and LI-0…LI-6 appear
  in no roadmap; no Live Intelligence Hub/collector (FreshRSS,
  changedetection, etc.) exists in `docs/` or `src/`. But the routing
  core was **superseded by later landed work**: free-first gateway
  (#287/#290/#291, live-verified in the I2 council), the L0–L6
  `TierLevel` router (#306, merged; fake-transport tests only),
  logical aliases and quota scheduling — all codified in
  `docs/runbooks/model-gateway-policy.md` (hybrid-tier addendum,
  2026-12-11) and `AGENTS.md` ("Free-first inference policy"). Provider
  authority/PIT classification landed as ADR 0011
  (`docs/decisions/0011-provider-source-authority-and-pit.md`), and
  prompt-tier design continued in #307 (merged 2026-12-12, merge
  `c50689c`: opt-in PromptCompiler + exact-response cache) and
  `prompt-routing-eval-2026-12-11.md` /
  `structured-output-streaming-decision-2026-12-29.md`.
- **Overlap/conflict:** Highest of the five. Textually clean, but
  semantically #228's tier table, model identities, and November-2026
  prices (Sol $2/$10 per Mtok, OpenCode Go $10, OpenRouter $10-credit
  threshold, Black-Friday offers, Muse Spark Contributor terms) would
  resurrect a superseded design competing with the #306 L0–L6 policy
  whose addendum explicitly "supersedes conflicting earlier routing
  assignments". Merging or rebasing wholesale is therefore wrong even
  though it applies cleanly.
- **Recommendation: close-as-superseded** (in part, by #287/#290/#291/#306/#307
  and the model-gateway policy) **with the still-missing requirements
  below salvaged into the backlog** — not rebased as a plan. Drop or
  replace on salvage: the six-tier table (use L0–L6), all dated
  prices/model IDs/offers, and the $30 cap (needs fresh owner approval
  against current policy). Still-missing requirements:
  - **R228-1 (LI-0)** Versioned per-feed/per-model inventory record —
    origin/syndication family, terms + review date, intended-use grade,
    storage/TTL and training/redistribution rights, entitlement, quota
    dimensions, cost, latency/freshness, fallback — fail-closed when
    rights are missing. (ADR 0011 states the classification principle;
    the operational inventory does not exist.)
  - **R228-2 (LI-1/LI-2)** Live-acquisition + event-intelligence design:
    dedup by origin/syndication before model calls, typed event artifact
    (source IDs/hash/rights, publication/availability/ingestion/
    processing timestamps, revisions, model/prompt/cost lineage), late
    evidence as a new version for a later cutoff (never backdated),
    numeric verification against the primary release, prompt-injection
    isolation, no LLM/web call in the market/order hot path. None of
    this is implemented on `main`.
  - **R228-3 (LI-5)** Research-led scorecard for collectors/routes:
    time-to-first-origin, unique coverage, factual/numeric accuracy,
    cost per *validated success* (including failures), latency
    percentiles, out-of-sample incremental utility; negative results
    preserved in Research Brain registries; propose → build-in-quarantine
    → independent validation → owner-approved activation.
  - **R228-4 (LI-6)** Optional always-on read-only collector admission
    criteria (no broker credentials, no trading/promotion authority,
    separately admitted; owner session remains default). Unimplemented
    and unadmitted on `main`.

## #229 — docs: plan future AWS Amplify Gen 3 deployment

- **Branch/head:** `docs/future-amplify-gen3` @ `4b8a9b1` (2026-12-10),
  5 commits, 5 files, +142/−0. **State:** OPEN (not draft).
- **Intent:** Deferred, optional post-PAPER-V1 plan to host the existing
  React dashboard on AWS Amplify Gen 3 Basic as a read-only remote
  monitoring companion: outbound-only bounded publisher of sanitized
  projections, no second ledger/store, local/LAN console remains
  authoritative (incl. emergency halt), $0-target cost envelope with
  quota pause behaviour, 5-step admission sequence with synthetic-data
  preview first. Explicitly no change to PAPER-V1, I1–I9, or trading
  authority. No AWS resources provisioned.
- **On `main`:** Nothing. Zero `Amplify` hits in `docs/`/`README.md`;
  `docs/plans/future-amplify-web-deployment.md` absent; the dashboard
  plan's headings on `main` contain no hosted-monitoring section.
- **Overlap/conflict:** None — main neither implements nor contradicts
  it. PAPER-V1 is not yet ready (forward-data and owner-approval gates
  open), which is precisely the PR's stated precondition.
- **Recommendation: keep-open with reason.** The PR is self-declared
  DEFERRED with a post-PAPER-V1 revisit gate; closing it now would
  discard an intact, conflict-free plan for no gain, and its admission
  sequence is the correct order of work when revived. When revived,
  rebase as a fresh slice rather than merging the stale branch, and
  re-verify the December-10-2026 AWS Basic allowances/pricing at that
  time (the plan already requires this). Salvage requirements if it is
  ever closed instead:
  - **R229-1** Admission sequence: post-PAPER-V1 demand/region/rights/
    pricing recheck → synthetic-data Basic preview → projection-contract,
    tenant-isolation, session-expiry and secret-free-build tests →
    measured workload (build time, transfer, CDN requests, BCU-hours,
    storage, associated AWS cost) → owner decision before any real data.
  - **R229-2** Safety invariants: read-only remote surface, outbound-only
    publisher with narrow revocable identity, cloud holds disposable
    projections only (no ledger/research/market-data truth), stale
    snapshot never shown as live, local halt independent of cloud.
  - **R229-3** Cost guardrails: 50%/80% usage warnings, disable optional
    publishing at a conservative threshold, billing alerts understood as
    non-capping, no paid plans/overages without owner approval, static-
    hosting alternative (e.g. Cloudflare Pages) compared before choosing.

## #274 — docs: prioritize permitted private use over redistribution licensing

- **Branch/head:** `docs/private-use-license-policy` @ `4bc072a`
  (2026-12-11), 4 commits, 4 files, +27/−0. **State:** OPEN (not draft).
- **Intent:** Owner-requested policy: AdvisorAI is an owner-operated
  private workstation, so distribution-only licensing concerns
  (copyleft/research-only/non-commercial labels unsuitable for a future
  product) must not block otherwise *permitted* private research or
  integration. Actual use restrictions, provider terms, security, and
  trading gates unchanged; TimesFM given as the worked example (NC
  weights label alone ≠ skip a permitted private benchmark). Additions
  only to `AGENTS.md`, `README.md`, `docs/compliance/license-audit.md`,
  and the native roadmap.
- **On `main`:** The policy is absent. `AGENTS.md` has no private-use
  section (sections: Workstation delivery, Required security review,
  Free-first inference policy, Hybrid architecture reconciliation);
  `README.md` License section (L240) has no private-use paragraph;
  `license-audit.md` headings contain no private-use policy and no
  TimesFM mention; the roadmap has no such section. Closest existing
  text, `docs/compliance/distribution-matrix.md` profile A ("Private
  internal use — Ready with terms controls … Do not assume private use
  permits unrestricted model/data use"), is a distribution-readiness
  profile, not the development-prioritisation rule #274 states.
- **Overlap/conflict:** None substantive — the PR text itself preserves
  actual restrictions and all admission gates, consistent with main's
  audit stance. Textually clean; anchors have merely shifted (README
  License now at L240, AGENTS intro, license-audit decision section,
  roadmap "Non-negotiable development rules" lead-in).
- **Recommendation: salvage-rebase-as-new-slice.** Smallest, freshest,
  and the only owner-policy item of the five; carry the four additions
  onto current anchors as a new docs slice, then close #274 pointing at
  it. Still-missing requirements:
  - **R274-1** `AGENTS.md` private-use licensing section: do not block
    an integration solely on distribution suitability when the specific
    private use is permitted; escalate only genuine conflicts/material
    uncertainty; keep restricted code/weights/data out of GitHub;
    no weakening of security/trading gates.
  - **R274-2** License-audit policy subsection: private-use-first
    prioritisation, proportionate (record-once) review, actual
    restrictions still matter (profit-seeking use is not automatically
    "non-commercial"), no unauthorised redistribution, historical audit
    preserved as dated evidence.
  - **R274-3** README License paragraph + roadmap scope note, including
    the TimesFM example scoped to a permitted private benchmark with
    its resource budget resolved separately.

## Cross-cutting notes

1. **Do not merge any stale branch wholesale**, despite clean textual
   merges: dated provider prices, quotas, model IDs, and status claims
   would re-enter as if current. Salvage = new slice on `396dbf8`
   (or later) carrying only the requirements named above, re-anchored
   and re-verified.
2. **Suggested close pointers** (for whoever acts on this memo; none
   applied here): #226 → its salvage slice; #227 → its salvage slice +
   I6-FULLTEXT; #228 → #306/model-gateway-policy/ADR 0011 plus backlog
   items R228-1…4; #274 → its salvage slice. #229 stays open per above.
3. **Backlog intake:** R226-1…4, R227-1…4, R228-1…4, R229-1…3,
   R274-1…3 are the complete preserved-requirement set. R227-3/R227-4
   and R228-2 are the only items naming future *implementation* work;
   everything else is docs/inventory that can land without credentials.
   Credential-gated legs (LSE pilot account, entitled options data,
   rights-cleared full-text PDF) remain blocked on owner-supplied
   entitled access, consistent with the I5/I6 gaps inventory.
4. **Verification limits:** equivalence was established by file/symbol
   search of `main` plus diff reading, not by running the absent
   implementations. Absence claims are scoped to the searched trees
   (`docs/`, `src/`, root docs) at `396dbf8`.
