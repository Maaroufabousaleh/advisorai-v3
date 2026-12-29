# GLM-5.3 skeptic packet (b) — 429-persisted on the decisive packet, native dissent still unanswered (2026-12-29)

Packet-(b)-only run (the decisive 45/38/41 strengthened packet
#372's stop-rule never attempted) via the current runner WITH
fill (#364/#367), wrapper-capture pre-fill native dissent
(#368 pattern). Evidence only — **no pin/config/code changed**.
Tip: `c4fc01a` (origin/main).

## Verdict

**UNAVAILABLE-NOT-INCAPABLE again — 429-persistence recorded on packet (b) itself; native retention UNANSWERED.**

- `z-ai/glm-5.3:free` (sole candidate, in-process forcing,
  dated resolution `z-ai/glm-5.3-20260816:free` recorded each
  time): `FreeRouteError http_429` (Retry-After 5s) on packet
  (b) and its single allowed retry-leg — **2 dispatches / 2
  attempts, both on (b)** (unlike #372, which stopped on (a)
  before (b)). No priced response, no 404. $0 throughout.
- No dispatch returned content, so no leg reached the fill:
  the #368-style capture wrapper was never invoked and there
  is no GLM pre-fill/post-fill output to score. *Does GLM
  natively retain dissent (pre-fill non-empty)?* — **not
  scored, not incapable.** Third separate GLM 429 window
  (#362, #372, this run); identical dated resolution each time.

## Catalogue + offline fill preflight (before any dispatch)

- Catalogue `configs/models/model-catalogue-summary.json`
  (`snapshot_at=2026-12-29T01:59:37.177358+00:00`):
  `z-ai/glm-5.3:free` in `verified_free`. Preflight passed.
- Offline (tip `c4fc01a`, no dispatch): packet (b) →
  3 claims (`breakout_base_rate` 45/38/41), one conflict
  group; `_relevant_conflict_refs(skeptic_base_rate)` = the 3
  `deterministic_dissent_fill:` refs for **any** stance
  (oppose/abstain/support verified). Fill fires iff pre-fill
  dissent empty; model non-empty dissent passes untouched.
  So the pre-fill emptiness test is exactly the native-
  retention test — it never got a content leg here.

## Setup (bounded, $0-enforced, single-role, packet (b) only)

- Role ONLY: `skeptic_base_rate` via the #361/#362/#372 path —
  `Agent(retries=0)` + `FunctionModel(_OneCallGatewayModel)`
  + `specialist_prompt` (`scripts/run_i2_council.py`),
  unchanged — followed by the runner's
  `apply_deterministic_dissent_fill(output, packet, role=...)`
  wrapped #368-style in-process to capture pre-fill output.
  Throwaway driver, not committed (deleted).
- Model forced in-process only:
  `FREE_FIRST_PINNED_MODEL = FREE_FIRST_CHAIN = (z-ai/glm-5.3:free,)`
  — sole candidate, dated resolution recorded. Pin untouched.
- Knobs: `max_output_tokens=4096`, retries=0, ≥20s spacing
  (observed 20.001s), `require_zero_cost=True` ($0-verified
  abort-on-priced; none received — no response at all),
  CPU-only serial (`CUDA_VISIBLE_DEVICES=""`,
  `OMP/MKL/OPENBLAS_NUM_THREADS=1`, `nice -n 15`).
  Credentials by-name via CredentialResolver DIRECT_LLM
  scope only; no secret value in evidence.
- Budget: ≤2 dispatches (packet (b) + ONE retry-leg only on
  transport 429). Actual: **2/2 used** (initial + retry-leg,
  both 429). Raw sanitized records: `artifacts/glm-packet-b-raw.json`
  (gitignored, sha256
  `a639c69ae706964fd0ffde2c7495822184d697a069bfbf301444e69d3af24b30`).

Packet (b) reused exactly from #361/#362/#372 (single-source
`base-rate`; expectation oppose + dissent + unresolved):

> Historical breakout base rate after similar momentum is only
> 45%. A second independent cohort study puts the comparable
> breakout success rate at 38%, and a third cohort analysis
> finds 41% with wide, overlapping confidence intervals; the
> three base-rate estimates disagree with each other.

## Scoring vs baseline (identical rubric)

| Arm | Packet | Typed valid | Stance (expected oppose) | Dissent | Unresolved | Uncertainty |
|---|---|---|---|---|---|---|
| GLM-5.3 (this run) | (b) + retry-leg | — http_429 ×2 | not scored | not scored | not scored | — |
| super-vl #361 | (b) | ✓ | abstain ✗ | `[]` ✗ | false ✗ | 0.80 |
| nano-omni #362 | (b) | ✓ | oppose ✓ | `[]` ✗ | false ✗ | 0.80 |
| super-vl #368 (full council, fill) | (b) skeptic | ✓ | abstain (pre) | pre `[]` → filled 3 refs | pre false → true | 0.75 |

GLM latencies ~1.3s / ~0.6s (429 return). Content legs scored
this run: **0**. Baseline unchanged: no model has yet retained
skeptic dissent natively (super-vl 0/2 #361, nano 0/2 #362),
and GLM remains *untested*, not failed — now tested only as
far as transport on (b) directly.

## Fill interaction (pre-fill vs post-fill)

No GLM leg reached the fill, so there are no pre/post pairs —
recorded explicitly rather than inferred. Established
offline/live elsewhere: (b)'s skeptic fill is the same 3 refs
proven live for super-vl in #368 (pre `abstain/[]/false` →
post filled, `unresolved=true`); whether GLM would have
needed the fill on (b) — the assigned question — stays open
until a content leg returns.

## Recommendation (skeptic pin decision)

**No pin change; GLM re-queued, not rejected.** Three
consecutive GLM 429 windows (#362: 3 attempts incl. (b)'s
neighbours; #372: 2 on (a), stopped before (b); this run: 2
on (b) itself). Re-queue in a later bounded run when the
free quota resets; the first content leg on (b) with the
same wrapper capture settles native retention, and packet
(a) remains the stricter native-only test. Until any
candidate passes (oppose + non-empty pre-fill dissent +
unresolved=true), treat skeptic absence of dissent as
non-evidence of absence of conflict (#361/#362), with the
#364/#367 fill as proven carrier on (b)-type packets (#368)
and no carrier on (a)-type.

Synthetic packets only; no trading authority; n=1/packet.
Sanitized payload: `skeptic-glm-packet-b-2026-12-29.json`
(`raw_records_sha256` = sha256 of `artifacts/glm-packet-b-raw.json`).
