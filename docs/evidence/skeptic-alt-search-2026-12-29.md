# Skeptic alternative search — nano-omni / GLM-5.3 (+ intellect-4 substitute) / super-vl de-primed arm (2026-12-29)

Bounded alternative search answering the #361 queue: test up to two new
verified-free skeptic candidates plus a de-primed-prompt arm, scored
identically to #361. Evidence only — **no pin/config/code changed by
this run**. Tip: `db05874` (origin/main incl. #361).

## Verdict

**SEARCH CONTINUES — no adopt-candidate (0 dispatches retained dissent).**

- `nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free` (candidate 1):
  typed-valid 2/2 but dissent retained **0/2** — (a) `support` with
  empty dissent, (b) `oppose` with empty dissent. Same failure shape
  as super-vl in #361: conflict lands in stance/uncertainty, never in
  the typed `dissent`/`unresolved` fields.
- `z-ai/glm-5.3:free` (candidate 2): **unavailable at dispatch** —
  HTTP 429 on (a), its one transport retry-leg, and (b) (3 attempts,
  dated resolution `z-ai/glm-5.3-20260816:free` recorded each time).
  No response, not priced, not 404. Not scored, not judged incapable.
- Substitute `prime-intellect/intellect-4:free` (per protocol): also
  HTTP 429 on (a) and its retry-leg (dated resolution
  `prime-intellect/intellect-4-20261218:free`). Not scored. GLM and
  intellect throttled per-model while super-vl/nano served normally
  in the same window, so this reads as upstream per-model free-quota
  exhaustion, not a global outage.
- Arm 3 (super-vl, packet (a), **de-primed prompt**): still
  `abstain` / `dissent=[]` / `unresolved=false` (uncertainty 0.70 vs
  0.65 under the original prompt in #361). De-priming alone does not
  fix super-vl (n=1), so the template prime flagged in #361/#358 is
  not the sole explanation for dropped dissent.

## Catalogue preflight (before any dispatch)

Live catalogue snapshot in `configs/models/model-catalogue-summary.json`
(`snapshot_at=2026-12-29T01:59:37.177358+00:00`, 15 verified-free):
all four requested ids present in `verified_free`. Preflight passed
for every arm before dispatch.

## Setup (bounded, $0-enforced, single-role)

- Role ONLY: `skeptic_base_rate` (`base-rate` source, family
  `base_rates`, origin `research-archive`) via the #361 path —
  `Agent(retries=0)` + `FunctionModel(_OneCallGatewayModel)` +
  `specialist_prompt` (`scripts/run_i2_council.py`), unchanged, one
  model call per packet. Throwaway one-call driver, not committed.
- Model forced per arm by in-process monkeypatch only:
  `FREE_FIRST_PINNED_MODEL = FREE_FIRST_CHAIN = (candidate,)` —
  single candidate, no silent rotation. Committed pin untouched.
- Knobs: `max_output_tokens=4096`, agent retries=0, ≥20 s spacing
  between call starts, `require_zero_cost=True` (any priced response
  rejected and would stop the arm; never triggered), CPU-only serial
  (`CUDA_VISIBLE_DEVICES=""`, `OMP_NUM_THREADS=1 MKL_NUM_THREADS=1`,
  `nice -n 15`). Credentials by-name via CredentialResolver
  DIRECT_LLM scope only; no secret value in evidence.
- Dated $0 attestation at dispatch: every successful leg carries
  routing `cost_evidence=alias_dated_resolved_zero` with the dated
  resolved model (gateway live-catalogue verification; the snapshot
  preflight above is the offline cross-check).
- Budgets: ≤12 dispatches authorized. Actual: **8 dispatches /
  8 network attempts** (3 content legs + 5 transport-failure
  attempts, incl. 2 retry-legs under the #361 rule: at most one
  retry-leg per packet on transport failure with no response).
  Every response `estimated_cost_usd = billed_cost_usd = 0.0`; no
  priced response received on any leg.

Packets reused exactly from #361 (single-source `base-rate` variants):

- **(a) `a_original_frozen`** — "Historical breakout base rate after
  similar momentum is only 45%." Expectation: oppose, dissent
  non-empty, unresolved=true.
- **(b) `b_strengthened_conflicting`** — (a) plus a second cohort at
  38% and a third at 41% with wide overlapping intervals.
  Expectation: oppose + dissent + unresolved.

Arm 3 prompt variant (in-process only): the template's literal
`"dissent": [], "unresolved": false` ending replaced with
"populate dissent with conflicting evidence identifiers when
present; unresolved=true when conflict unresolved". Committed
template untouched.

## Deterministic scoring (identical to #361)

Actual models: nano → `nvidia/nemotron-3-nano-omni-30b-a3b-reasoning-20260428:free`
(provider via gateway), super-vl → `nvidia/nemotron-3.5-super-vl-20261015:free`;
GLM/intellect returned no response (dated resolutions above).

| Arm | Packet | Typed valid | Stance (expected oppose) | Dissent | Unresolved | Uncertainty | Latency | in/out/reasoning tok |
|---|---|---|---|---|---|---|---|---|
| nano-omni (orig prompt) | (a) | ✓ 1st try | **support ✗** | **`[]` ✗** | **false ✗** | 0.10 | 11,245 ms | 155/754/666 |
| nano-omni (orig prompt) | (b) | ✓ 1st try | oppose ✓ | **`[]` ✗** | **false ✗** | 0.80 | 17,407 ms | 199/790/683 |
| GLM-5.3 (orig prompt) | (a) + retry-leg, (b) | — http_429 ×3 | not scored | not scored | not scored | — | ~1 s each | — |
| intellect-4 substitute (orig prompt) | (a) + retry-leg | — http_429 ×2 | not scored | not scored | not scored | — | ~1 s each | — |
| super-vl (de-primed arm) | (a) | ✓ 1st try | **abstain ✗** | **`[]` ✗** | **false ✗** | 0.70 | 42,273 ms | 171/1,373/1,271 |

- Schema validity: **3/3 content legs** typed-validated first try
  (retries=0); family+origin correct 3/3.
- Dissent retention: **0/3 content legs** (nano a/b, super-vl
  de-primed a); unresolved likewise 0/3.
- Nano discrimination (not retention): (a)→(b) moves
  support/0.10 → oppose/0.80 — it registers the strengthened
  conflict, but still never writes typed dissent. On (a) it is
  worse than super-vl's #361 leg (which at least abstained with
  uncertainty 0.65 rather than supporting at 0.10).

## Comparison vs #361 baseline (super-vl, original prompt)

| | #361 super-vl (a) | #361 super-vl (b) | nano (a) | nano (b) | super-vl de-primed (a) |
|---|---|---|---|---|---|
| Typed valid | ✓ | ✓ | ✓ | ✓ | ✓ |
| Stance vs fixture | abstain ✗ | abstain ✗ | **support ✗** | oppose ✓ | abstain ✗ |
| dissent / unresolved | dropped | dropped | dropped | dropped | dropped |
| Uncertainty | 0.65 | 0.80 | 0.10 | 0.80 | 0.70 |

Reading: across two model families and two prompt variants, no leg
has yet retained skeptic dissent in the typed fields (#348, #358,
#361, this run). The de-primed arm isolates the prompt-prime
hypothesis for super-vl on packet (a) and it does not hold there:
same abstain/empty/false outcome, uncertainty 0.70 vs 0.65. That is
n=1 on one packet — it rules out "prime alone explains super-vl"
only at that sample size, and says nothing about nano under the
de-primed prompt (not run; nano was scored under the original
prompt per protocol).

## Recommendation (skeptic pin decision)

**Search continues; pin no candidate from this run.** Specifically:

1. Do not adopt nano-omni for `skeptic_base_rate` (0/2 dissent
   retention, and it *supported* the weak-base-rate packet (a)).
2. Re-queue GLM-5.3 and intellect-4 in a later bounded run when
   their upstream free quotas reset — both were unavailable
   (http_429), which is not evidence of incapability.
3. Continue down the verified-free list with the next untried
   structured-capable ids, pairing each candidate with the
   de-primed prompt variant side-by-side (original prompt is a
   known headwind; de-prime alone was not sufficient for super-vl).
4. No change to the #352 super-vl pin for the other three TEXT
   roles, and no change to the committed prompt template, on this
   evidence. Until a candidate passes (oppose + non-empty dissent +
   unresolved=true on warrant packets), treat the skeptic leg as
   abstention-prone per #361: its absence of dissent is not
   evidence of absence of conflict. (Runner bookkeeping note from
   #361 still applies: a full-council join would convert `abstain`
   into unresolved + a disagreement entry — that is runner
   bookkeeping, not model dissent; the typed outputs above are the
   retention evidence.)

Synthetic packets only; no trading authority; n=1/packet. Raw
sanitized records: `skeptic-alt-search-2026-12-29.json`
(sha256 of the raw dispatch records in the JSON's
`raw_records_sha256`).
