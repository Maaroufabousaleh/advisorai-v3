# OpenBB re-evaluation (2026-12-11): framework integrates, use-case deferred

Addendum to the [OpenBB V5 research adapter](../architecture/openbb-v5-research-adapter.md)
note and the FRED gap verdict in `src/advisorai/research/openbb_gap.py`. The
historical record stands: that evaluation installed nothing, made no network
calls, and rejected OpenBB **for the FRED gap** because the direct ALFRED path
already keeps vintages point-in-time correct while the OpenBB `fred` route
wraps the same St. Louis Fed publisher behind a credential. This memo separates
the two questions that verdict conflated, with live evidence from a probe run
2026-12-11 in an isolated venv outside the repo. Raw results:
[`openbb-probe-2026-12-11.json`](../evidence/openbb-probe-2026-12-11.json).
No paid or keyed calls were made; no provider key was present in the
environment.

## What was probed

Minimal per-provider install (not the `openbb` metapackage):
`openbb-core[pandas]==2.0.1`, `openbb-sec==2.0.0`, `openbb-fred==2.0.0`,
`openbb-cboe==2.0.0`, `openbb-ecb==2.0.0` — all Apache-2.0. The venv measured
231 MB after install (257 MB after the first-import extension-registry build),
102 distributions. A dry run shows the full `openbb==5.0.0` bundle would add
115 more (cli, charting, mcp-server, platform-api, news, …); the bundle must
never be installed here — per-provider packages import and work standalone.

Head-to-head probes ran the same fields through OpenBB and through the direct
AdvisorAI/upstream paths: SEC filings for AAPL (accession, form, acceptance,
report date), FRED DGS10 for 2026-11-02→2026-12-10, Cboe SPY historical bars
and options chains, and ECB key interest rates.

## Results

| Route | OpenBB (keyless) | Direct path | Agreement |
|---|---|---|---|
| SEC 10-K/10-Q filings, AAPL | OK, 0.24–0.88 s, provider `sec` | OK, 8.59 s (full 164 KB submissions doc) | **Identical**: all 12 accessions equal; `accepted_date` == direct `first_available_at` (e.g. `0000320193-26-000026` → `2026-11-03T13:05:15Z` both paths) |
| SEC company overview | OK, 2.47 s; extracted 10-K Item 1 text | No equivalent (would need HTML parsing) | n/a — derived content, no accession/as-of in row |
| FRED `fred_series` DGS10 | **Hard fail** pre-flight: `Missing credential 'fred_api_key'` | `api.stlouisfed.org` reachable in 0.2 s but returns 400 without key; keyless fredgraph CSV host stalled (120 s timeout from this egress) | Both paths need a key for the API; OpenBB adds nothing |
| Cboe SPY historical + options chains | Fail: 403 from `cdn-api.cboe.com` | Fail: identical 403 on the exact URL OpenBB used, and on `cdn.cboe.com` | Same upstream egress block — neither path proven |
| ECB key interest rates | OK, 1.45 s, 10,207 rows from 1999; latest 2026-12-11 DFR 2.5 / MRR 2.65 / MLF 2.9 | Hand-built SDMX query returned empty 200 for the tested window (inconclusive hand-query) | OpenBB's SDMX plumbing works end-to-end |

Latency figures are not workload-comparable (targeted cached endpoint vs full
document fetch); values were compared, not timings.

## Framework verdict: integrates, with caveats

Per-provider Apache-2.0 packages install cleanly, typed results carry provider
attribution, and genuinely keyless routes (SEC, ECB) work end-to-end. Caveats
that any port must handle:

- `openbb-sec` ships a placeholder SEC identity —
  `User-Agent: my real company name definitelynot@fakecompany.com` plus a
  fixed `Host: www.sec.gov` (`openbb_sec/utils/definitions.py`). That is not
  the declared User-Agent SEC fair access requires; a port must override it,
  and unattributed shared identity risks upstream throttling.
- Unknown kwargs are silently ignored: `form="10-K"` returned unfiltered
  filings (first row a Form 4) where the correct param is `form_type`.
  AdvisorAI collectors fail closed; an OpenBB port would need its own
  param validation.
- Result rows carry no retrieval timestamp, query URL, or content hash —
  provenance stamping stays AdvisorAI's job (the direct path already emits
  hash-pinned manifests).
- First import builds an extension registry (~4.7 s, writes caches).
- Licence trap: `openbb-yfinance==2.1.0` is **AGPL-3.0-only** (not installed).
  Pin Apache-2.0 provider releases only.
- Footprint: ~231 MB / 102 distributions to duplicate two stdlib-only
  collectors that already produce PIT-correct, hash-pinned output.

## Use-case verdict: defer as a runtime dependency

The prior rejection was a **use-case rejection**, and live evidence confirms
it rather than overturning it:

- The FRED gap stays rejected empirically: OpenBB's fred route hard-blocks
  without `fred_api_key`, wraps the same publisher, and the direct ALFRED
  parser already preserves vintages (`openbb_gap.py` verdict unchanged).
- For SEC filings — the one gap where OpenBB was untested — values are
  identical to the direct collector, which additionally enforces a declared
  User-Agent, joins acceptance timestamps, and pins raw/normalized hashes.
- OpenBB's plausible incremental value today is breadth: options chains,
  one-API access to many publishers, extracted filing text. Options are
  **unproven** (Cboe 403s from this egress on both paths, so Cboe-behind-
  OpenBB cannot be credited), and breadth/text extraction are not admitted
  I5 needs while direct SEC/FRED paths meet the demo bar.

**Decision:** keep OpenBB out of the repo venv and runtime. It remains
ADOPTED-IN-PLAN only as a bounded prototype behind a `ResearchDataAdapter`
port, activated per gap below.

## Reopen triggers and bounded budget

Reopen when any trigger fires; then spend at most **1 provider, isolated venv,
2 working days**, behind the port, with the head-to-head repeated on the
deployment host:

1. Options replay needs a chains/quotes source and Cboe (or another OpenBB
   options provider) is reachable from the target host.
2. A required dataset exists only via an OpenBB provider route whose upstream
   publisher is independent of feeds already qualified.
3. Macro breadth beyond direct FRED/ALFRED + hand-built ECB SDMX becomes a
   stated I5 need (ECB-via-OpenBB already proved keyless-functional).
4. Research agents need extracted filing text at scale and `company_overview`
   is shown to carry usable provenance (accession + as-of) after a port
   stamps its own.

Kill conditions on reopen: provider needs a paid/keyed entitlement whose terms
are unclear, values disagree with the direct upstream on identical fields/
cutoffs, or the port cannot stamp retrieval provenance and declared identity
(e.g. SEC User-Agent) on every row.
