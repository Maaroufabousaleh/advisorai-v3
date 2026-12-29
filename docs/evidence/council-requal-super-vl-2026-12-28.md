# Council re-qualification smoke — super-vl primary (2026-12-29T03:05Z)

Bounded re-qualification of `nvidia/nemotron-3.5-super-vl:free` as council
primary after the muse slug retirement (#342 re-pin; muse absent from the
2026-12-29 catalogue summary's `verified_free` set, super-vl present).
Recommendation only — **no config/pin changed in code** by this run.

## Setup (bounded, $0-enforced)

- Path: existing council runner `scripts/run_i2_council.py::run_council`
  (mode `free_first`) over the synthetic `frozen_packet` (#313 fixture
  shape; `src/advisorai/agents/pydantic_council.py::frozen_packet` +
  `default_specs`, 4 specialists).
- Super-vl forced via in-process driver monkeypatch only:
  `FREE_FIRST_PINNED_MODEL = FREE_FIRST_CHAIN = (nvidia/nemotron-3.5-super-vl:free,)`.
  The committed runner still pins the retired muse slug first — flipping
  that pin is the follow-up this evidence recommends, not done here.
- Knobs: `max_output_tokens = 4096` (runner `FREE_FIRST_MAX_OUTPUT_TOKENS`,
  recorded in payload), agent `retries=0`, spacing forced to 20 s
  (`spacing_seconds=20.0`; free-first default is 0), wall budget 1500 s.
- Budgets: ≤12 calls — actual **4 model calls / 4 network attempts**.
  Free-first mode rejects any priced response
  (`_PricedResponseRejectedError`, zero-cost requirement per call);
  never triggered. Every response: `estimated_cost_usd = billed_cost_usd = 0.0`.
- Tip includes #347 (merged `omp/hermes-2turn-r3`, e1767c6 merge).

Raw sanitized payload: `council-requal-super-vl-2026-12-28.json`
(sha256 of the pre-copy artifact `6db781ec…cc8766d969764e1ffa78e7163`).
Runner status: **passed**; EvidenceGraph gate passed, proposal `long`,
3 supporting evidence, 0 abstentions.

## Deterministic scoring (this run, n=1 per role)

Resolved model for all 4: `nvidia/nemotron-3.5-super-vl-20261015:free`
(provider `Nvidia`, endpoint selected), finish `stop` ×4.

| Specialist | Schema | Required fields (packet family+origin) | Stance (fixture) | Latency | in/out/reasoning tok |
|---|---|---|---|---|---|
| data_verifier | valid 1st try | `venue_market_data`/`approved-venue` ✓ | support ✓ | 11,087 ms | 165/781/685 |
| technical_flow | valid 1st try | `quant_signals`/`quant-engine-v1` ✓ | support ✓ | 7,468 ms | 156/621/524 |
| skeptic_base_rate | valid 1st try | `base_rates`/`research-archive` ✓ | oppose ✓ | 15,831 ms | 155/1,072/973 |
| risk_opportunity | valid 1st try | `risk_budget`/`risk-engine-v1` ✓ | support ✓ | 9,633 ms | 161/741/635 |

- Schema validity: **4/4** typed-validated on first attempt (pydantic
  `SpecialistOutput`, retries=0) — no blank/length failures at 4096.
- Completeness: stance/source_family/origin correct **4/4** vs packet.
- Stance distribution: 3 support / 1 oppose / 0 abstain — exactly the
  `default_specs` fixture stances (4/4 match).
- Qualifier divergence: skeptic returned `unresolved=false`, `dissent=[]`
  where the fixture spec carries `unresolved=true` + a dissent entry.
  Stance was right; dissent retention was not exercised. Uncertainty
  values differed from fixture (0.60 skeptic vs 0.40 spec) — expected,
  model-generated.
- Tokens (provider-reported): total output 3,215, reasoning 2,817
  (88% of output) — reasoning-heavy but no cap exhaustion.
- Latency mean ≈11.0 s/role, max 15.8 s; no 429/backoff rotations.

## Comparison vs historical muse council (#290/#291, attempt 4, 2026-12-11)

`docs/plans/i2-real-council-evidence-2026-12-11.md` attempt 4 (same
packet, 4096 knob): 4/4 validated, gate passed — but muse served only
3 roles (data_verifier 6,422 ms, skeptic 4,444 ms, risk 3,975 ms; all
`meta/muse-ember-1.1-20261208:free`/Google) and technical_flow rotated
muse `http_429` → super-vl (gateway 15,940 ms). Qual matrix
(`docs/plans/free-model-qual-matrix-2026-12-11.md`): muse T1/T3 PASS,
T2 `blank_content` unproven; super-vl the only model passing all three
tasks. Qualitatively: super-vl here reproduces the attempt-4 outcome
(4/4, gate passed, LONG) single-handedly, at ~7.5–15.8 s/role vs muse's
~4–6.4 s clean calls — slower, but no 429 rotation and no blank/length
failure, and it clears the reasoning-shaped skeptic role that muse
never proved (T2).

## Per-role recommendation

- `data_verifier` — **council-qualified (TEXT+STRUCTURED)**.
- `technical_flow` — **council-qualified** (clean 7.5 s pass; no rotation).
- `skeptic_base_rate` — **more-data**: stance correct, but
  `unresolved`/`dissent` dropped vs fixture; one n=1 smoke cannot prove
  dissent retention for the role whose job is dissent.
- `risk_opportunity` — **council-qualified**.

Overall: **super-vl council-qualified for TEXT roles** at
`max_output_tokens=4096`, ≥20 s spacing, $0-verified — recommend a
separate pin flip of `scripts/run_i2_council.py` (muse→super-vl) with
owner approval; not performed here. Skeptic dissent retention needs a
follow-up bounded run before relying on it.
