# Live intelligence backlog

**Decision date:** 2026-12-31. **Status:** BACKLOG; PLAN ONLY; no implementation
or admission. This file preserves the still-missing live-intelligence
requirements from the superseded #228 plan as recorded in the
[PR reconciliation](../evidence/pr-reconciliation-2026-12-29.md). It is not a
plan to re-adopt that PR, and it creates no new process owner, store, gateway,
or trading authority.

## Superseded routing

The adaptive-routing portion of #228 is superseded by the L0–L6 `TierLevel`
router (#306, merged; fake-transport tests only) and the
[model-gateway policy](../runbooks/model-gateway-policy.md) hybrid-tier
addendum, with provider authority and point-in-time classification in
[ADR 0011](../decisions/0011-provider-source-authority-and-pit.md). Do not
restore #228's tier table, model identities, dated prices or offers, or spend
cap; any budget change requires fresh owner approval against current policy.

## Backlog items

- **LI-0 — Feed and model rights inventory (R228-1).** Maintain a versioned
  per-feed and per-model record: origin and syndication family, terms and
  review date, intended-use grade, storage/TTL and training or redistribution
  rights, entitlement, quota dimensions, cost, latency/freshness, and fallback.
  A use fails closed when required rights are missing. ADR 0011 states the
  classification principle; the operational inventory does not exist yet.
- **LI-1/LI-2 — Live acquisition and event-intelligence design (R228-2).**
  Deduplicate by origin and syndication family before model calls. Define a
  typed event artifact carrying source IDs, content hash and rights,
  publication/availability/ingestion/processing timestamps, revisions, and
  model/prompt/cost lineage. Late evidence is a new version for a later cutoff
  and is never backdated. Verify numeric claims against the primary release,
  isolate prompt-injection content, and make no LLM or web call in the
  market/order hot path. None of this is implemented.
- **LI-5 — Research-led scorecard (R228-3).** Score collectors and routes on
  time-to-first-origin, unique coverage, factual/numeric accuracy, cost per
  validated success (including failures), latency percentiles, and
  out-of-sample incremental utility. Preserve negative results in Research
  Brain registries. Follow propose → build in quarantine → independent
  validation → owner-approved activation; a researcher cannot activate or
  purchase anything.
- **LI-6 — Optional always-on read-only collector admission (R228-4).**
  Define separate admission criteria for a collector profile that runs while
  the workstation is off: no broker credentials, no trading or promotion
  authority, separately admitted, with the owner session remaining the
  default. This profile is unimplemented and unadmitted.

These items reuse existing collectors, the point-in-time data lake,
ModelGateway, Prefect/Hamilton, and Research Brain boundaries. No provider or
model is admitted by this backlog, and the existing PAPER-V1 and paper-trading
gates are unchanged.
