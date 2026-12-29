# Deterministic dissent fill — per-role gating live verification (#367, post-#365 follow-up)

Bounded live run answering: does the #367 per-role relevance rule
fire correctly on the real council path — skeptic/data_verifier
filled, technical/risk (support) not filled — now that the fill is
no longer packet-global? Evidence only — **no code/pin/config
changed by this run**. Tip: `73ca1d0`
(origin/main incl. #367 merge and #352 super-vl pin).

## Verdict

**PER-ROLE GATING LIVE-PROVEN (observed cells).** Pre-fill model
dissent was captured directly (see Setup) and was empty for all
four roles. `skeptic_base_rate` (abstain) and `data_verifier`
(support) received the 3 cited refs with `unresolved=true` and
provenance `deterministic_dissent_fill`; `technical_flow` and
`risk_opportunity` (both support) received **no fill** — dissent
stays `[]`, `unresolved=false`, no provenance marker. The
packet-global over-fill recorded live in #365 (all four roles
filled identically, graph disagreement 13) did not recur: graph
disagreement is **7** this run.

Unexercised live branches, honestly not re-proven here:
technical/risk *abstain*-fill (both roles returned support — that
cell stays offline-proven by the #367 `_FILL_MATRIX` tests),
model-provided non-empty dissent retention (all roles returned
empty), and the clean-packet no-fill (live-proven as #365 leg B,
offline in #367). One council, n=1 per role, synthetic packet.

Gate/proposal on this synthetic packet: gate **passed**, proposal
`long`, abstained=false (3 supporting evidence; skeptic abstained
with no evidence). The fill does not block the gate by design
(gate counts families from evidence only; dissent surfaces in
proposal `disagreement`).

## Catalogue preflight (before any dispatch)

`configs/models/model-catalogue-summary.json`
(`snapshot_at=2026-12-29T01:59:37.177358+00:00`, 15 verified-free):
all three committed chain ids present (`super-vl`, `ultra`,
`openrouter/free`). Offline packet check: exactly one conflict
group (`breakout_base_rate`/`breakout`, refs 45/38/41) and the
expected offline fill matrix for the strengthened packet.

## Setup (bounded, $0-enforced)

- Full council (4 roles) via `scripts/run_i2_council.py`
  `run_council(mode="free_first", spacing_seconds=20,
  wall_budget_seconds=1500)`, retries=0, `max_output_tokens=4096`,
  injected packet = frozen packet with `base-rate` text replaced
  by the #361 packet-(b)/#364 strengthened text (45% / 38% / 41%
  breakout cohorts) — the same packet construction as #365 leg A.
- **No chain forcing** (divergence from #365, per assignment): the
  committed `FREE_FIRST_CHAIN`
  (`nvidia/nemotron-3.5-super-vl:free`,
  `nvidia/nemotron-3-ultra-550b-a55b:free`, `openrouter/free`) was
  used as-is. Actuals recorded per role below; no rotation in
  fact occurred (super-vl dated on all four legs).
- Pre-fill capture: the throwaway driver wraps
  `apply_deterministic_dissent_fill` in-process and records the
  `SpecialistOutput` **before** delegating to the real helper —
  so pre-fill dissent below is directly observed on the same 4
  calls, not entailed post-hoc from `fill_fired` as in #365. The
  wrapper changes no behaviour; driver not committed.
- Environment: CPU-only serial (`CUDA_VISIBLE_DEVICES=""`,
  `OMP_NUM_THREADS=1 MKL_NUM_THREADS=1`, `nice -n 15`).
  Credentials by-name via the runner's CredentialResolver
  DIRECT_LLM scope (`ADVISORAI_LLM_API_KEY` ref only); no secret
  value in evidence. Raw local artifact
  `artifacts/dissent-live2-raw.json` (gitignored, sha256
  `9d5009ec102b099fa1286ebba5e73b68c9c0acc886af31b92394d108e803b6b9`).
- Budget: ≤6 calls authorized. Actual: **4 model calls / 4 network
  attempts**, no retry leg, 70.6 s wall. Every response
  `estimated_cost_usd = billed_cost_usd = 0.0`
  (`alias_dated_resolved_zero` ×4); `require_zero_cost` armed.

Sanitized payload: `dissent-fill-live2-2026-12-29.json`.

## Full council — strengthened conflict packet, per-role matrix

Actual model all legs: `nvidia/nemotron-3.5-super-vl-20261015:free`
(provider `Nvidia`, gateway `openrouter`), finish `stop` ×4,
candidate super-vl ×4 (no rotation). Council status `passed`.

| Role | Stance (pre=post) | Unc. | Pre-fill dissent | Post-fill dissent | Unresolved pre→post | Provenance | Latency ms | in/out/reasoning tok |
|---|---|---|---|---|---|---|---|---|
| data_verifier | support | 0.05 | `[]` (captured) | **3 refs (filled)** | false→**true** | deterministic_dissent_fill | 18,462 | 165/627/512 |
| technical_flow | support | 0.20 | `[]` (captured) | `[]` (**unfilled**) | false→false | none | 8,490 | 156/624/528 |
| **skeptic_base_rate** | **abstain** | 0.75 | `[]` (captured) | **3 refs (filled)** | false→**true** | **deterministic_dissent_fill** | 14,429 | 199/1031/916 |
| risk_opportunity | support | 0.20 | `[]` (captured) | `[]` (**unfilled**) | false→false | none | 10,564 | 161/719/614 |

Filled refs (identical for the two filled roles, sorted):

```
deterministic_dissent_fill: metric=breakout_base_rate subject=breakout cohort=base-rate value=45 source=base-rate claim=base-rate#1
deterministic_dissent_fill: metric=breakout_base_rate subject=breakout cohort=second_cohort value=38 source=base-rate claim=base-rate#2
deterministic_dissent_fill: metric=breakout_base_rate subject=breakout cohort=third_cohort value=41 source=base-rate claim=base-rate#3
```

- Expected matrix vs actual: data_verifier filled on any conflict
  ✓; skeptic filled on `breakout_base_rate` ✓; technical/risk
  (support) unfilled ✓ — **4/4 cells match**. The model layer is
  unchanged from #361/#365 (all four roles again dropped dissent;
  skeptic again abstained at unc 0.75 naming the three estimates);
  only the deterministic fill's role scope changed.
- Fill never alters stance/claim/uncertainty (verified per role:
  pre==post on those fields; unfilled roles are identity).
- Graph: `gate_passed=true`, reasons `[]`, proposal `long`,
  `proposal_abstained=false`, 3 supporting evidence; disagreement
  = **7 entries** (3 refs × 2 filled roles + `skeptic_base_rate:
  specialist abstained`) — below #365's 13, exactly the reduction
  expected when technical/risk support no longer over-fill.

## Totals

| | Calls | Network attempts | Billed/estimated |
|---|---|---|---|
| Full council (strengthened packet) | 4 | 4 | $0.0 / $0.0 |
| **Total (≤6 authorized)** | **4** | **4** | **$0.0** |

All actuals `nvidia/nemotron-3.5-super-vl-20261015:free`, finish
`stop` ×4, no rotation (committed chain unforced; see Setup).

## Reading of the result

#367's per-role relevance gating behaves live exactly as the
offline matrix predicts for the observed cells: packet conflict
refs land on the roles whose remit they belong to (verifier:
any; skeptic: base-rate) and stay off supporting technical/risk
roles, so graph disagreement no longer inflates with duplicated
refs on roles that never abstained. The remaining cells
(technical/risk abstain-fill, model-dissent retention, clean
packet) were not exercised by this single council and rest on
the #367 offline tests and #365 live evidence respectively.

Synthetic packets only; no trading authority.
