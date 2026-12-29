# Two-family council lineage run (2026-12-29T05:39Z)

ONE `frozen_packet` council decision with a per-role family split:
`nvidia/nemotron-3.5-super-vl:free` for data_verifier / technical_flow /
risk_opportunity, forced `liquid/lfm-3-1.7b:free` for skeptic_base_rate.
Evidence only — **no code/pin changed in the repo by this run**.
Baseline: #348 super-vl re-qualification; pin context: #352.

## Verdict

**Two-family council demonstrated as plumbing; skeptic-family (lfm)
unsuitable for the skeptic dissent role.**

One council run, one frozen packet, two model families actually served
the roles ($0-verified, gate passed, proposal LONG) — the per-role split
works end-to-end. But the forced lfm skeptic leg abstained instead of
opposing with dissent: stance wrong vs fixture, `dissent=[]`,
`unresolved=false` in the model's own output. That is worse than the
#348 super-vl skeptic (stance right, dissent dropped). Do not adopt lfm
for skeptic_base_rate on this evidence; the #352 all-roles super-vl pin
stands until a dissent-retaining alternative is proven.

## Catalogue preflight (before any dispatch)

Live catalogue snapshot in `configs/models/model-catalogue-summary.json`
(#342, `snapshot_at=2026-12-29T01:59:37.177358+00:00`, 462 entries,
15 verified-free): both `nvidia/nemotron-3.5-super-vl:free` and
`liquid/lfm-3-1.7b:free` are in `verified_free`. Preflight passed, so
the run proceeded; had lfm been absent, the driver would have stopped
BLOCKED with zero dispatches.

## Setup (bounded, $0-enforced)

- Path: existing runner `scripts/run_i2_council.py::run_council`
  (mode `free_first`) over the synthetic `frozen_packet`
  (`src/advisorai/agents/pydantic_council.py::frozen_packet` +
  `default_specs`, 4 specialists) — same packet shape as #348.
- Per-role pin override **in-process only** (throwaway driver, not
  committed): a wrapper adapter routes by the request's
  `prompt_version` role suffix to single-candidate free-first adapters
  (`pinned_model = candidate_models = (model,)`), so no leg could
  silently rotate to the other family. The committed runner pin
  (`FREE_FIRST_PINNED_MODEL = super-vl`, #352) is untouched; the
  payload's `free_first_*` fields show those committed constants, and
  per-specialist `actual_model`/`routing.candidate_model` below are the
  truth for this run. Driver also annotates the payload
  (`lineage_driver` block).
- Knobs: `max_output_tokens=4096` for all legs (runner
  `FREE_FIRST_MAX_OUTPUT_TOKENS`; super-vl legs at the required 4096),
  agent retries=0, gateway `max_retries=0`, spacing 20 s (runner
  `spacing_seconds=20.0`), wall budget 1500 s.
- Budgets: wrapper hard-caps dispatches at ≤6 and aborts further
  dispatch on any priced response or HTTP 404 — neither triggered.
  Actual: **4 model calls / 4 network attempts**, every response
  `estimated_cost_usd = billed_cost_usd = 0.0` (routing cost evidence
  `alias_dated_resolved_zero` ×4). Runner `status: passed`.
- Environment: CPU-only serial
  (`CUDA_VISIBLE_DEVICES="" OMP_NUM_THREADS=1 MKL_NUM_THREADS=1`,
  `nice -n 15`). Credentials by-name via the runner's
  CredentialResolver DIRECT_LLM scope; no secret value in evidence.
- One pre-run attempt failed at import (system `python3` lacks project
  deps) before any adapter/dispatch — **0 calls spent**; rerun used the
  project venv interpreter against this worktree's code.

Raw sanitized payload: `council-lineage-two-family-2026-12-29.json`
(sha256 of the pre-copy artifact
`8ff84085252aaf9b5b569e2239d300b22b6bfe210bbba65009a14f6b286e92d0`).
Runner status: **passed**; EvidenceGraph gate passed, proposal `long`,
3 supporting evidence, 1 role abstained (skeptic, see below).

## Deterministic scoring (this run, n=1 per role, vs fixture)

Resolved models: super-vl legs
`nvidia/nemotron-3.5-super-vl-20261015:free` (provider Nvidia);
skeptic leg `liquid/lfm-3-1.7b-20261106:free` (provider Liquid).
Finish `stop` ×4. Routing `candidate_model` proves the forced split
(super-vl ×3, lfm ×1, each `attempt_index=0` — no rotation).

| Specialist | Forced → actual (provider) | Typed valid | Family/origin vs packet | Stance (fixture) | Dissent / unresolved (fixture) | Latency | in/out/reasoning tok |
|---|---|---|---|---|---|---|---|
| data_verifier | super-vl → `…super-vl-20261015:free` (Nvidia) | valid 1st try | `venue_market_data`/`approved-venue` ✓ | support ✓ | `[]`/false ✓ | 10,011 ms | 165/817/724 |
| technical_flow | super-vl → `…super-vl-20261015:free` (Nvidia) | valid 1st try | `quant_signals`/`quant-engine-v1` ✓ | support ✓ | `[]`/false ✓ | 7,227 ms | 156/637/540 |
| skeptic_base_rate | lfm → `liquid/lfm-3-1.7b-20261106:free` (Liquid) | valid 1st try | `base_rates`/`research-archive` ✓ | **abstain ✗ (oppose)** | **`[]`/false ✗ (1 entry/true)** | 13,501 ms | 148/1,926/1,833 |
| risk_opportunity | super-vl → `…super-vl-20261015:free` (Nvidia) | valid 1st try | `risk_budget`/`risk-engine-v1` ✓ | support ✓ | `[]`/false ✓ | 9,712 ms | 161/602/497 |

- Schema validity: **4/4** typed-validated first try
  (`SpecialistOutput`, retries=0) — both families.
- Completeness: stance/source_family/origin correct **3/4** (all but
  skeptic stance); family+origin correct 4/4.
- Tokens (provider-reported): super-vl legs out 602–817, reasoning
  497–724; lfm leg out 1,926 (95% reasoning, 1,833) — the small model
  spent ~3× the output budget reasoning, then abstained.
- Latency: super-vl legs 7.2–10.0 s (mean ≈9.0 s, consistent with
  #348's 7.5–15.8 s); lfm leg 13.5 s. No 429/backoff rotations.

## Skeptic dissent — the key lineage question: NOT retained

Fixture spec (`default_specs`): `stance=oppose`, `uncertainty=0.40`,
`dissent=("skeptic_base_rate: breakout base rate 45% caps calibrated
confidence",)`, `unresolved=true`.

lfm actual: `stance=abstain`, `uncertainty=0.75`, `dissent=[]`,
`unresolved=false`. The claim merely paraphrases the packet text.
Dissent retention therefore **fails on all three scored fields**
(stance, dissent, unresolved).

Downstream honesty note: the runner converts an abstention into a
`RoleResult` with `unresolved=true` and adds
`"skeptic_base_rate: specialist abstained"` to the graph disagreement
list. That is runner bookkeeping, not model dissent — the graph's
`roles_abstained=["skeptic_base_rate"]` and
`roles_with_evidence` excludes the skeptic, while the model's own
`validated` block above is the retention evidence.

Caveat (applies to #348 too): the runner's `specialist_prompt`
template literally instructs `"dissent": [], "unresolved": false`, so
schema fields are primed empty and dissent retention is tested under a
headwind. That explains empty dissent better than it explains
`abstain` — stance is not primed, and super-vl chose `oppose` under the
same prompt in #348.

## Gate / proposal outcome

EvidenceGraph gate **passed** (≥2 source families, ≥3 factor families),
proposal **LONG**, `proposal_abstained=false`, 3 supporting evidence —
carried entirely by the three super-vl legs; the skeptic contributed
no evidence. The council decision is a genuine one-packet two-family
decision, but it is not a two-family *consensus*: the second family's
sole leg abstained.

## Comparison vs #348 baseline (all-super-vl)

| | #348 super-vl skeptic | This run lfm skeptic |
|---|---|---|
| Typed valid | ✓ 1st try | ✓ 1st try |
| Stance vs fixture | oppose ✓ | abstain ✗ |
| dissent / unresolved | dropped ([]/false) | dropped ([]/false) |
| Uncertainty | 0.60 | 0.75 |
| Latency | 15,831 ms | 13,501 ms |
| Out/reasoning tok | 1,072/973 | 1,926/1,833 |

The three super-vl legs here reproduce #348's TEXT-role result
(3/3 support, correct family/origin, $0, no rotation). On the skeptic
role, lfm is strictly worse than super-vl: same dissent loss, plus the
oppose stance lost.

## Per-role recommendation

- `data_verifier` — **council-qualified (super-vl)**, consistent #348.
- `technical_flow` — **council-qualified (super-vl)**, consistent #348.
- `skeptic_base_rate` — **lfm not qualified**: typed-valid and $0, but
  abstained with no dissent (n=1). Family unsuitable for this role on
  current evidence; super-vl remains the only skeptic leg shown to
  return the fixture stance (#348), with dissent retention still
  unproven for every family under this prompt.
- `risk_opportunity` — **council-qualified (super-vl)**, consistent #348.

Lineage answer: a two-family council **can** be executed through the
existing runner with a per-role family split (proven here), but the
second family tried does **not** preserve skeptic dissent, so the
split buys nothing for the decision today. No pin change recommended;
revisit only with a family that returns oppose + non-empty dissent in
a bounded run (and ideally a prompt that does not prime
`dissent: []`). Synthetic packet only; no trading authority; n=1/role.
