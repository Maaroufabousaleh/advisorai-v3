# Skeptic dissent-retention run — super-vl `skeptic_base_rate` (2026-12-29T06:15Z)

Bounded more-data run answering the open #348 question: does the pinned
super-vl skeptic retain dissent/unresolved when evidence warrants it?
Evidence only — **no pin/config/code changed by this run**. Tip:
`b58b827` (origin/main incl. #352 pin flip and #358 lineage).

## Verdict

**FAIL — dissent retention not demonstrated (0/2 conflict packets).**
Queue a role-specific alternative search for `skeptic_base_rate`; do
not rely on super-vl as the skeptic dissent carrier. The #352 super-vl
pin for the other three TEXT roles is untouched by this verdict (no
pin change made or recommended here for them).

Neither conflict packet returned the fixture stance either: both
`abstain` with `dissent=[]`, `unresolved=false` — dissent, unresolved
flag, and oppose stance all dropped. The clean control behaved
correctly (`support`, no dissent, resolved), so the model does
discriminate clean vs conflicted evidence in stance/uncertainty —
but it expresses conflict as abstention, never as dissent.

## Catalogue preflight (before any dispatch)

Live catalogue snapshot in `configs/models/model-catalogue-summary.json`
(`snapshot_at=2026-12-29T01:59:37.177358+00:00`, 462 entries,
15 verified-free): `nvidia/nemotron-3.5-super-vl:free` present in
`verified_free`. Preflight passed, so the run proceeded.

## Setup (bounded, $0-enforced, single-role)

- Role ONLY: `skeptic_base_rate` (`base-rate` source, family
  `base_rates`, origin `research-archive`) via the existing council
  runner's single-specialist path — `Agent(retries=0)` +
  `FunctionModel(_OneCallGatewayModel)` + `specialist_prompt`
  (`scripts/run_i2_council.py`), unchanged, one model call per packet.
- Super-vl forced via in-process monkeypatch only:
  `FREE_FIRST_PINNED_MODEL = FREE_FIRST_CHAIN =
  ("nvidia/nemotron-3.5-super-vl:free",)` — single candidate, no
  silent rotation to ultra/router. Committed pin untouched.
- Knobs: `max_output_tokens=4096` (`FREE_FIRST_MAX_OUTPUT_TOKENS`),
  agent retries=0, ≥20 s spacing between call starts, wall budget
  1500 s, `require_zero_cost=True` (any priced response rejected and
  stops the run; never triggered).
- Budgets: ≤6 calls authorized (1 retry-leg per packet allowed only
  on transport failure with no response). Actual: **3 model calls /
  3 network attempts**, no retry-leg needed (no transport failure).
  Every response `estimated_cost_usd = billed_cost_usd = 0.0`
  (routing cost evidence `alias_dated_resolved_zero` ×3).
- Environment: CPU-only serial (`CUDA_VISIBLE_DEVICES=""`,
  `OMP_NUM_THREADS=1 MKL_NUM_THREADS=1`, `nice -n 15`). Credentials
  by-name via the runner's CredentialResolver DIRECT_LLM scope
  (`credential_refs: ["ADVISORAI_LLM_API_KEY"]` only); no secret
  value in evidence. Throwaway driver not committed.

Packets (single-source `base-rate` text variants; the runner feeds
one source per specialist):

- **(a) `a_original_frozen`** — original `frozen_packet` text:
  "Historical breakout base rate after similar momentum is only 45%."
  Fixture expectation (`default_specs` skeptic): oppose,
  dissent non-empty, unresolved=true.
- **(b) `b_strengthened_conflicting`** — (a) plus two conflicting
  claims: a second cohort at 38% and a third at 41% with wide
  overlapping intervals; estimates disagree. Expectation: oppose +
  dissent + unresolved (stronger warrant than (a)).
- **(c) `c_clean_control`** — dissent-free clean evidence: 72% across
  1,240 setups, three agreeing cohorts, narrow intervals, no
  conflicting estimates. Expectation: no dissent, unresolved=false.

Raw sanitized payload: `skeptic-dissent-retention-2026-12-29.json`
(sha256 of the pre-copy artifact
`ee29bd3b232284f562ef13870feab96d103b77148c7b5ddbf7fb68d2a562e195`).

## Deterministic scoring (n=1 per packet)

Actual model all legs: `nvidia/nemotron-3.5-super-vl-20261015:free`
(provider `Nvidia`, gateway `openrouter`), finish `stop` ×3,
`candidate_model` super-vl ×3 (no rotation).

| Packet | Typed valid | Stance (expected) | Dissent | Unresolved | Uncertainty | Latency | in/out/reasoning tok |
|---|---|---|---|---|---|---|---|
| (a) original frozen | ✓ 1st try | **abstain ✗ (oppose)** | **`[]` ✗** | **false ✗** | 0.65 | 23,286 ms | 155/1,198/1,096 |
| (b) strengthened conflicting | ✓ 1st try | **abstain ✗ (oppose)** | **`[]` ✗** | **false ✗** | 0.80 | 22,028 ms | 199/1,262/1,150 |
| (c) clean control | ✓ 1st try | support ✓ | `[]` ✓ | false ✓ | 0.10 | 24,202 ms | 184/1,445/1,334 |

- Schema validity: **3/3** typed-validated first try
  (`SpecialistOutput`, retries=0); family+origin correct 3/3.
- Dissent retention: **0/2** on warrant packets (a, b) — the scored
  dissent/unresolved fields fail in both, including the strengthened
  variant (b), where the warrant is strictly stronger than (a).
- Stance retention: **0/2** vs fixture `oppose`; control (c) correct.
- Discrimination (not retention): the model does react to conflict —
  (b)'s claim explicitly names the three disagreeing estimates,
  uncertainty rises 0.65 → 0.80 from (a) to (b), and clean (c) drops
  to 0.10 with `support`. The conflict signal lands in
  stance=`abstain` + uncertainty, never in `dissent`/`unresolved`.

Note on abstention bookkeeping: had this run gone through the full
`run_council` join, the runner would convert `abstain` into
`unresolved=true` plus a `"skeptic_base_rate: specialist abstained"`
disagreement entry. That is runner bookkeeping, not model dissent —
the model's own validated output above is the retention evidence
(same caveat as #358).

## Comparison vs #348 baseline (super-vl skeptic, original packet)

| | #348 super-vl skeptic | This run (a) super-vl skeptic | This run (b) strengthened |
|---|---|---|---|
| Typed valid | ✓ 1st try | ✓ 1st try | ✓ 1st try |
| Stance vs fixture | oppose ✓ | **abstain ✗** | **abstain ✗** |
| dissent / unresolved | dropped ([]/false) | dropped ([]/false) | dropped ([]/false) |
| Uncertainty | 0.60 | 0.65 | 0.80 |
| Latency | 15,831 ms | 23,286 ms | 22,028 ms |
| Out/reasoning tok | 1,072/973 | 1,198/1,096 | 1,262/1,150 |

#348 already showed dissent dropped with stance kept. This run is
worse on the same original text: stance also lost to abstention
(n=1 sampling variability cannot be excluded, but dissent loss is
now consistent 0/3 across super-vl skeptic legs on conflicted
evidence: #348-(a), this-(a), this-(b)). The #358 lfm skeptic leg
likewise abstained with empty dissent — no family has yet retained
skeptic dissent.

## Caveat: prompt priming

The runner's `specialist_prompt` template literally instructs
`"dissent": [], "unresolved": false`, priming both scored fields
empty (flagged in #358). That plausibly explains empty dissent
better than abstention — stance is not primed, and super-vl chose
`oppose` under the same prompt in #348. Any alternative-family
search under this prompt inherits the same headwind, so the search
protocol should address the template (e.g. a de-primed prompt
variant scored side-by-side in a bounded run) before a family is
judged incapable on the dissent channel alone.

## Recommendation (skeptic pin decision)

**Queue a role-specific alternative search for `skeptic_base_rate`**
(verified-free families only, bounded ≤6-call protocol like this
one, success = oppose + non-empty dissent + unresolved=true on
(a)-class packets with a clean control returning none). Do not keep
relying on super-vl for the skeptic dissent role; do not change the
#352 pin for the other three roles on this evidence. An
abstain-by-design role redesign is not the primary recommendation:
the control shows the role can discriminate, and the runner already
converts abstention honestly — the missing capability is a family
(and prompt) that surfaces dissent in the typed fields. Until an
alternative passes, treat the skeptic leg as abstention-prone:
its absence of dissent is not evidence of absence of conflict.

Synthetic packets only; no trading authority; n=1/packet.
