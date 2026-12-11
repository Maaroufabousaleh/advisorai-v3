# OpenBB V5 read-only research adapter

The [native integration roadmap](../plans/native-first-integration-roadmap.md)
selects one entitled OpenBB V5 endpoint for I5. Implementation and provider
qualification are pending. Direct AdvisorAI providers remain the sources for
execution-grade feeds.

## Intended role

OpenBB V5 can provide a discovery and normalization layer for research agents:
Hermes, Research Scout, Evidence Council, and Research Brain may request
candidate sources through an explicit allowlisted catalog. A thin AdvisorAI
port should translate those results into source candidates with provider,
dataset, retrieval time, license/terms reference, raw source URL, source
revision, and independent-source family. The existing evidence and temporal
validation pipeline remains responsible for acceptance and durable truth.

## Guardrails

- Keep provider packages optional and opt in per provider/dataset. Do not load
  all OpenBB providers or install provider plugins by default.
- Prefer anonymous, genuinely free, read-only endpoints. Credentialed adapters
  must use provider-specific scopes and the trusted CredentialResolver path.
- Do not route orders, balances, account state, or trading decisions through
  OpenBB. Do not use it as a substitute for direct exchange, market, or official
  macro feeds.
- Store source provenance and raw evidence references; do not merge normalized
  values across providers without preserving each observation's identity,
  units, timestamp semantics, revisions, and lineage.
- Independent corroboration requires independent upstream publishers. Two
  OpenBB routes backed by the same provider count as one source family.
- Apply rate limits, cache policy, terms/license checks, and free-tier budgets
  at the provider boundary. If a free tier or terms are unclear, mark the
  provider unavailable until reviewed; never allow an SDK default to trigger a
  paid service.
- Any future integration must be behind a ResearchDataAdapter protocol and
  pass source-policy, provenance, and offline contract tests before opt-in.

## Suggested phased evaluation

1. Pin a V5-compatible OpenBB core/provider set in an isolated research extra;
   verify current API shape, licenses, and runtime dependencies.
2. Run one native read-only market-data or options-chain endpoint with an
   entitled provider. Compare the output against the direct upstream for
   timestamps, units, revisions and source identity.
3. Benchmark coverage, latency, limits, and maintenance cost. Keep the direct
   connector authoritative; add OpenBB only where it improves discovery or
   provides genuinely independent corroboration.
4. Require explicit config allowlisting per provider. Do not enable the adapter
   in Hermes or any other role until isolation, cost controls, and data lineage
   are reviewed.

No OpenBB package was activated or installed as part of this change.

## Addendum (2026-12-11): live probe supersedes the no-install note above

The sentence above is preserved as the historical record. A later isolated
probe (outside the repo venv, no keys or paid calls) exercised the real
providers; see the [re-evaluation memo](../plans/openbb-reevaluation-2026-12-11.md)
and [probe evidence](../evidence/openbb-probe-2026-12-11.json). Separated
verdicts: the framework integrates (keyless SEC/ECB routes work; SEC values
identical to the direct collector), but the use-case stays deferred (FRED
route is credentialed, Cboe was unreachable from the probe egress, and the
direct paths already meet the admitted needs with stronger provenance).
Reopen triggers and the bounded budget are in the memo; the guardrails above
continue to apply to any future port.
