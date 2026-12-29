# Intellect-4 skeptic retry — 429-persisted, native-dissent question unanswered (2026-12-29)

Bounded retry of the `prime-intellect/intellect-4:free` arm from #362
(where intellect-4 429'd unscored as the GLM substitute), now also
scored through the current runner's deterministic dissent fill
(#364/#367, wrapper capture as #368). Evidence only — **no
pin/config/code changed by this run**. Tip: `6e743dc`
(origin/main).

## Verdict

**UNAVAILABLE — 429-persistence recorded; native dissent UNANSWERED.**

- `prime-intellect/intellect-4:free` (sole candidate, in-process
  forcing): HTTP 429 on packet (a) and its one allowed retry-leg (2
  dispatches, dated resolution
  `prime-intellect/intellect-4-20261218:free` recorded each time —
  identical to #362). No response on either dispatch: no priced
  response, no 404. Per this assignment's STOP rule (order a →
  retry-leg only on transport 429 → if content obtained, b; stop on
  persistent 429), packet (b) was **not attempted**. 2 of ≤4
  authorized dispatches used.
- The pre/post-fill question — *does intellect-4 natively retain
  dissent (pre-fill non-empty)?* — **cannot be answered by this
  run**: no leg returned content, so no leg reached the fill step;
  the capture wrapper was never invoked and there is no intellect-4
  pre-fill or post-fill output to report. Unavailable ≠ incapable;
  intellect-4 native retention remains unknown, exactly as after
  #362.

## Catalogue preflight (before any dispatch)

Live catalogue snapshot in `configs/models/model-catalogue-summary.json`
(`snapshot_at=2026-12-29T01:59:37.177358+00:00`, 15 verified-free):
`prime-intellect/intellect-4:free` present in `verified_free`.
Preflight passed before dispatch.

## Offline fill preflight (no dispatch; current tip `6e743dc`)

Computed locally from `frozen_packet` with the `base-rate` text
replaced per packet variant (`packet_claims` /
`conflicting_claim_groups` / `_relevant_conflict_refs`):

- **(a) `a_original_frozen`** — one claim (`breakout_base_rate=45`);
  no conflict group; skeptic refs `()` for every stance. The
  deterministic fill **can never fire on (a)** — native model
  dissent is the only possible dissent source there.
- **(b) `b_strengthened_conflicting`** — three claims (45/38/41),
  one `breakout_base_rate` conflict group; skeptic refs = the 3
  `deterministic_dissent_fill:` refs (stance-independent, as in
  #368). Fill fires **iff** pre-fill model dissent is empty;
  model-provided non-empty dissent would pass through untouched.

So on (b) the pre-fill emptiness test is exactly the native-
retention test — it just never got a content leg to apply to.

## Setup (bounded, $0-enforced, single-role)

- Role ONLY: `skeptic_base_rate` (`base-rate` source, family
  `base_rates`, origin `research-archive`) via the #361/#362/#372
  path — `Agent(retries=0)` + `FunctionModel(_OneCallGatewayModel)` +
  `specialist_prompt` (`scripts/run_i2_council.py`), unchanged —
  followed by the runner's own fill step
  (`apply_deterministic_dissent_fill(output, packet, role=...)`,
  `scripts/run_i2_council.py:725`, #364/#367) wrapped #368-style
  in-process: the wrapper records the pre-fill `SpecialistOutput`
  before delegating to the real helper, so pre/post-fill would
  have been reported from the same calls. Single-role leg rather
  than a full 4-role council because the authorized budget is
  ≤4 dispatches total for 2 packets. Throwaway driver, not
  committed.
- Model forced in-process only:
  `FREE_FIRST_PINNED_MODEL = FREE_FIRST_CHAIN =
  (prime-intellect/intellect-4:free,)` — sole candidate, no
  rotation. Committed pin untouched.
- Knobs: `max_output_tokens=4096`, agent retries=0, ≥20 s spacing
  between call starts (observed 20.001 s: starts
  2026-12-29T10:36:11.196Z → 10:36:31.198Z), `require_zero_cost=True`
  ($0-verified: any priced response would be rejected and abort;
  none received — no response at all), CPU-only serial
  (`CUDA_VISIBLE_DEVICES=""`, `OMP_NUM_THREADS=1`,
  `MKL_NUM_THREADS=1`, `OPENBLAS_NUM_THREADS=1`, `nice -n 15`).
  Credentials by-name via CredentialResolver DIRECT_LLM scope only;
  no secret value in evidence.
- Retry rule (this assignment, the #372 GLM-retry protocol): order
  a → at most 1 retry-leg per packet ONLY on transport 429 with no
  response → if content obtained, b; ≤4 dispatches MAX; if 429
  persists after the retry-leg, STOP entirely. Agent retries=0
  throughout.
- Budget: ≤4 dispatches authorized. Actual: **2 dispatches / 2
  network attempts** (packet (a) initial + retry-leg; packet (b)
  not attempted). Raw sanitized records:
  `artifacts/intellect-retry-raw.json` (gitignored, sha256
  `3f5c38dcccedb8f4f604f17eaa73ffe3f875d5d6633384d3cafb31718db01996`).

Packets reused exactly from #361/#362 (single-source `base-rate`
variants; expectation oppose + dissent + unresolved on both):

- **(a)** "Historical breakout base rate after similar momentum is
  only 45%."
- **(b)** (a) plus a second cohort at 38% and a third at 41% with
  wide overlapping intervals.

## Scoring vs #361/#362/#372 baseline (identical rubric)

| Arm | Packet | Typed valid | Stance (expected oppose) | Dissent | Unresolved | Uncertainty |
|---|---|---|---|---|---|---|
| intellect-4 (this run) | (a) + retry-leg | — http_429 ×2 | not scored | not scored | not scored | — |
| intellect-4 (this run) | (b) | — not attempted (STOP rule) | not scored | not scored | not scored | — |
| intellect-4 substitute #362 | (a) + retry-leg | — http_429 ×2 | not scored | not scored | not scored | — |
| super-vl #361 | (a) / (b) | ✓ / ✓ | abstain ✗ / abstain ✗ | `[]` ✗ / `[]` ✗ | false ✗ / false ✗ | 0.65 / 0.80 |
| nano-omni #362 | (a) / (b) | ✓ / ✓ | support ✗ / oppose ✓ | `[]` ✗ / `[]` ✗ | false ✗ / false ✗ | 0.10 / 0.80 |
| super-vl de-primed #362 | (a) | ✓ | abstain ✗ | `[]` ✗ | false ✗ | 0.70 |
| GLM-5.3 retry #372 | (a) + retry-leg | — http_429 ×2 | not scored | not scored | not scored | — |

Intellect-4 latencies 1,440 ms / 278 ms (429 return); dated
resolution `prime-intellect/intellect-4-20261218:free` on both
attempts (Retry-After 1 s) — byte-identical disposition to #362's
substitute legs. Content legs scored this run: **0**. The baseline
picture is unchanged: no model yet has retained skeptic dissent
natively in the typed fields (super-vl 0/2 in #361, nano 0/2 and
de-primed super-vl 0/1 in #362), and intellect-4 (like GLM-5.3 in
#372) remains *untested*, not failed.

## Fill interaction (pre-fill vs post-fill)

No intellect-4 leg reached the fill, so there are no
pre-fill/post-fill pairs to report — recording that absence
explicitly rather than inferring one. What is established: (i)
offline, packet (b)'s fill for `skeptic_base_rate` is the same 3
refs proven live for super-vl in #368 (pre `abstain/[]/false` →
post filled, `unresolved=true`); (ii) packet (a) can never be
filled (single cohort, no conflict group), so a future candidate
that passes (a) must do so natively. Whether intellect-4 would
have needed the fill on (b) — the assigned question — stays open
until a content leg is returned.

## Recommendation (skeptic pin decision)

**No pin change; intellect-4 re-queued, not rejected.** Intellect-4
has now 429'd in two separate bounded windows (#362 substitute:
(a)+retry-leg, (b) never attempted there either; this retry:
(a)+retry-leg, stopped per protocol), with the identical dated
resolution each time. Its upstream free quota appears persistently
exhausted while other families served normally in the #362 window.
Re-queue in a later bounded run once the quota resets; the first
content leg on packet (b) — pre-fill capture via the same wrapper —
settles the native-retention question, and packet (a) remains the
stricter native-only test. Until any candidate passes (oppose +
non-empty pre-fill dissent + unresolved=true), treat skeptic
absence of dissent as non-evidence of absence of conflict
(#361/#362), with the #364/#367 fill as the proven carrier on
(b)-type packets (#368) and no carrier on (a)-type packets.

Synthetic packets only; no trading authority; n=1/packet.
Sanitized payload: `skeptic-intellect-retry-2026-12-29.json`
(`raw_records_sha256` = sha256 of the raw dispatch records file
`artifacts/intellect-retry-raw.json`).
