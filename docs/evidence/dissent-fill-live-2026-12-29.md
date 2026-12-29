# Deterministic dissent fill — live verification (#364, super-vl pin #352 live path)

Bounded live run answering: does the #364 deterministic dissent fill
fire on the real council path when the model again drops dissent?
Evidence only — **no code/pin/config changed by this run**. Tip:
`8046182` (origin/main incl. #364 merge and #352 super-vl pin).

## Verdict

**FILL LIVE-PROVEN.** On the strengthened conflict packet the skeptic
(model `abstain`, empty dissent — same failure as #361) received
cited deterministic dissent with `unresolved=true` and provenance
`deterministic_dissent_fill`, in both its validated output and the
graph disagreement. The clean skeptic control produced **no fill**
(pre-fill output identical to post-fill).

Scope caveat (by design, now live-visible): the fill is
**packet-global**, not skeptic-scoped. `apply_deterministic_dissent_fill`
scans all packet claims and fires for *any* role whose model dissent
is empty, giving each role the same packet refs. On this packet all
four roles had empty model dissent, so all four filled identically
(their stance/claim/uncertainty are untouched by the fill — the
helper copies only `dissent` + `unresolved`). No role retained
model-provided dissent here to leave unchanged; the model-dissent
untouched branch remains covered by the #364 offline tests.

Gate/proposal on this synthetic packet: gate **passed**, proposal
`long`, abstained=false (3 supporting evidence; skeptic abstained
with no evidence). The fill does not block the gate by design
(#364: gate counts families from evidence only; dissent surfaces in
proposal `disagreement`).

## Catalogue preflight (before any dispatch)

`configs/models/model-catalogue-summary.json`
(`snapshot_at=2026-12-29T01:59:37.177358+00:00`, 15 verified-free):
`nvidia/nemotron-3.5-super-vl:free` present. Preflight passed.

## Setup (bounded, $0-enforced)

- Leg A: full council (4 roles) via `scripts/run_i2_council.py`
  `run_council(mode="free_first", spacing_seconds=20,
  wall_budget_seconds=1500)`, retries=0, `max_output_tokens=4096`,
  injected packet = frozen packet with `base-rate` text replaced by
  the #361 packet-(b) strengthened text (identical to #364 test
  `_STRENGTHENED`: 45% / 38% / 41% breakout cohorts).
- Leg B: skeptic-only clean control mirroring the runner's
  per-specialist path (`Agent(retries=0)` + `_OneCallGatewayModel` +
  `specialist_prompt`, then the same `apply_deterministic_dissent_fill`
  the runner applies), packet = #364 test `_CLEAN` construction
  (72% across 1,240 setups, agreeing cohorts). Run only because
  Leg A dispatch/cost gates passed; 21 s extra sleep before it
  (≥20 s spacing honoured throughout).
- Chain forcing (disclosed): in-process monkeypatch in the
  throwaway driver only — `FREE_FIRST_PINNED_MODEL =
  FREE_FIRST_CHAIN = ("nvidia/nemotron-3.5-super-vl:free",)` — the
  same singleton forcing as #361, so silent rotation was impossible
  and dispatches stayed bounded. Committed chain (super-vl, ultra,
  `openrouter/free`) untouched; no pin changed.
- Environment: CPU-only serial (`CUDA_VISIBLE_DEVICES=""`,
  `OMP_NUM_THREADS=1 MKL_NUM_THREADS=1`, `nice -n 15`).
  Credentials by-name via the runner's CredentialResolver
  DIRECT_LLM scope (`ADVISORAI_LLM_API_KEY` ref only); no secret
  value in evidence. Throwaway driver not committed; raw local
  artifact `artifacts/dissent-live-raw.json` (gitignored,
  sha256 `fec894478670618a5dfc1e5249afe5a70daddc2b43bae9f384735b8a270305ae`).
- Budget: ≤6 calls authorized. Actual: **5 model calls / 5 network
  attempts**, no retry leg. Every response
  `estimated_cost_usd = billed_cost_usd = 0.0`
  (`alias_dated_resolved_zero` ×5); `require_zero_cost` armed.

Sanitized payload: `dissent-fill-live-2026-12-29.json`.

## Leg A — full council, strengthened conflict packet

Actual model all legs: `nvidia/nemotron-3.5-super-vl-20261015:free`
(provider `Nvidia`, gateway `openrouter`), finish `stop` ×4,
candidate super-vl ×4 (no rotation). Council status `passed`,
4 calls / 4 attempts in 95.8 s.

The payload `validated` output is post-fill; fill fires only when
model dissent is empty (#364 semantics), so `fill=True` below
entails pre-fill model `dissent=[]` for that role.

| Role | Stance | Unc. | Post-fill dissent | Unresolved | Provenance | Latency ms | in/out/reasoning tok |
|---|---|---|---|---|---|---|---|
| data_verifier | support | 0.05 | 3 refs (filled) | true | deterministic_dissent_fill | 40,279 | 165/751/647 |
| technical_flow | support | 0.25 | 3 refs (filled) | true | deterministic_dissent_fill | 15,059 | 156/626/529 |
| **skeptic_base_rate** | **abstain** | 0.75 | **3 refs (filled)** | **true** | **deterministic_dissent_fill** | 13,201 | 199/943/852 |
| risk_opportunity | support | 0.15 | 3 refs (filled) | true | deterministic_dissent_fill | 15,483 | 161/869/784 |

Filled refs (identical for every role, sorted):

```
deterministic_dissent_fill: metric=breakout_base_rate subject=breakout cohort=base-rate value=45 source=base-rate claim=base-rate#1
deterministic_dissent_fill: metric=breakout_base_rate subject=breakout cohort=second_cohort value=38 source=base-rate claim=base-rate#2
deterministic_dissent_fill: metric=breakout_base_rate subject=breakout cohort=third_cohort value=41 source=base-rate claim=base-rate#3
```

- Skeptic model behaviour repeats #361 exactly (abstain, unc
  0.75 vs 0.80 then, claim names the three conflicting estimates)
  — the model still drops dissent; the fill, not the model, now
  puts cited dissent + `unresolved=true` on its record.
- Graph: `gate_passed=true`, reasons `[]`, proposal `long`,
  `proposal_abstained=false`, 3 supporting evidence; disagreement =
  13 entries (3 refs × 4 roles + `skeptic_base_rate: specialist
  abstained` appended by the runner's abstention bookkeeping).
  Roles with evidence: data_verifier, technical_flow,
  risk_opportunity; abstained: skeptic_base_rate.

## Leg B — skeptic-only clean control (no fill expected)

| Packet | Typed valid | Stance | Model dissent | Unresolved | Fill | Provenance | Latency | in/out/reasoning |
|---|---|---|---|---|---|---|---|---|
| clean 72% agreeing cohorts | ✓ 1st try | support | `[]` | false | **none** | none | 30,171 ms | 184/1,582/1,468 |

Pre-fill and post-fill outputs are identical (`filled_refs=[]`,
`dissent_provenance=null`): the detector finds no conflicting
claims in the clean packet, so nothing is filled — matching the
#364 offline clean-packet tests, now on the live path.

## Totals

| | Calls | Network attempts | Billed/estimated |
|---|---|---|---|
| Leg A (full council) | 4 | 4 | $0.0 / $0.0 |
| Leg B (skeptic clean) | 1 | 1 | $0.0 / $0.0 |
| **Total (≤6 authorized)** | **5** | **5** | **$0.0** |

All actuals `nvidia/nemotron-3.5-super-vl-20261015:free`, finish
`stop` ×5, no rotation (singleton chain forced; see Setup).

## Reading of the result

The #361 failure mode — super-vl expresses packet conflict as
abstention/uncertainty and drops typed dissent — is unchanged at
the model layer and is now compensated deterministically on the
live path: cited refs, `unresolved=true`, and explicit
`deterministic_dissent_fill` provenance on every affected role,
with the clean packet untouched. Two honest limits: (1) because
the fill is packet-global, non-skeptic roles with empty model
dissent also receive the base-rate conflict refs — record readers
should attribute refs by the provenance marker, not by role;
(2) n=1 per leg, synthetic packets only. No code fix was needed
(fill not broken live), so none was made.

Synthetic packets only; no trading authority.
