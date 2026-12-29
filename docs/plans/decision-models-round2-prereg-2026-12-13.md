# Decision models round 2 — preregistration (2026-12-13)

Preregistered **before** any round-2 benchmark run. This document fixes the
tolerance-arm semantics, the balanced packet set, the metrics, and the
verdict bars. Deviations discovered during the run are reported as
deviations, not silently absorbed.

Context: round 1 (#323, `docs/plans/laya-trial-2026-12-11.md`) measured
Laya CPU at 14/18 schema-valid, the 4 rejects being probability-sum
rounding rejects verified at the adapter boundary; verdict MORE-DATA
(leaning reject). #318 (`docs/plans/laya-identification-2026-12-11.md` §4)
named Kev-0.8B (`jaredpalmer/kev-0.8b`) trial arm 2 on the same
SystemOne harness. Round 2 executes that second arm plus a Laya
tolerance arm, on a balanced packet set that separates schema validity
from label correctness.

## 1. Arms

| Arm | Backend | Adapter mode |
|---|---|---|
| Reference | `ReferenceDecisionAdapter` (incumbent, always FLAT on gate-pass) | n/a |
| Laya strict | Laya sidecar, `convaiinnovations/laya-typed-decisions` @ `4d97aac…` | probabilities must sum to **exactly** 1 (round-1 behaviour, unchanged) |
| Laya tolerance | same Laya sidecar | §2 tolerance mode |
| Kev-0.8B | Kev sidecar, `jaredpalmer/kev-0.8b` @ `bf75a6a…` (adapter on `Qwen/Qwen3.5-0.8B-Base`), upstream `kev.serve` | §2 tolerance mode (same boundary code path as Laya tolerance; disclosed here so rounding is not confounded with model quality) |
| muse remote | `RemoteDecisionAdapter`, `meta/muse-ember-1.1:free` | ≤12 dispatched calls, ≥20 s spacing, 0 retries, priced responses rejected ($0-verified); stratified subset (§3) |

All arms are shadow-only. Nothing is wired into any default profile;
`ReferenceDecisionAdapter` remains the qualified default unless §5 bars
are met in full.

**CPU only.** GPU is reserved by a concurrent workstream (KronosReal);
no contention is permitted. Both sidecars run with
`CUDA_VISIBLE_DEVICES=` unset-for-device (empty) and CPU device pinned:
Laya `--device cpu`; Kev `--device cpu` with `KEV_DTYPE=bf16`
(CPU serving default fp32 was rejected on RAM grounds for this 9 GB
workstation shared with peers; bf16 is Kev's own GPU serving default —
recorded here as a deliberate, disclosed choice, not a fallback).
Sidecars are **never co-resident**: the Laya arms run first, that
sidecar is killed, then Kev starts. Load time excluded from latency.

Isolated venvs (recreated 2026-12-13 after `/tmp` wipe):
`/tmp/omp-laya-venv` (`laya==0.6.0`, torch CPU, per
`model_runtimes/laya-encoder/requirements.in`) and `/tmp/omp-kev-venv`
(Kev from source at pinned commit, `uv sync --extra serve`,
torch CPU backend; PyPI `kev` is a different package and is never
installed). Repo environment untouched. Loopback bind only
(127.0.0.1) for both sidecars.

## 2. Laya tolerance arm (adapter-boundary semantics)

The round-1 strict validator rejects any probability triple whose
Decimal sum is not exactly 1. Float serialisation from the sidecar can
produce sums off by ~1e-4, which the downstream `DecisionProposal`
validator (sum-to-1 within 1e-6) would also reject. The tolerance arm
repairs **only** that rounding residual, at the adapter boundary,
before constructing the proposal:

- Accept iff every probability is in [0, 1], keys are exactly
  {long, short, flat}, and `|sum − 1| ≤ 2e-4` (inclusive, Decimal
  arithmetic on the received values).
- Repair: `residual = 1 − sum`; add the residual to the **argmax**
  probability (largest probability; ties broken by the fixed order
  long > short > flat). The repaired sum is then exactly 1, satisfying
  the downstream 1e-6 validator by construction.
- If the repaired argmax would leave [0, 1], ABSTAIN (schema_invalid).
- Anything outside ±2e-4 is **not** repaired: sums off by 0.01 or 0.1
  (adversarial cases) must ABSTAIN with `schema_invalid`, exactly as
  the strict arm abstains on any non-1 sum.
- The strict arm is byte-for-byte the round-1 behaviour; tolerance is
  opt-in per adapter instance (`probability_sum_tolerance`, default 0).
- The #323 verdict is **not** retroactively changed: round-1 numbers
  stand as measured under strict validation. The tolerance arm is new
  evidence about a new adapter mode, reported alongside, never merged
  into the round-1 result.

Offline tests (fake transports, no sidecar) must cover: exact-1 sums,
residuals at ±2e-4 (accept, repaired to exactly 1, argmax adjusted),
residuals just outside ±2e-4 (reject), adversarial 0.01 / 0.1 offsets
(reject), negative-residual repair not pushing argmax below 0, and
strict-mode rejection of every non-1 sum including ±2e-4.

## 3. Balanced packet set (36 synthetic packets)

Synthetic PUBLIC texts only, deterministic ids, frozen in the bench
script (`scripts/run_decision_bench_round2.py`). Labels are the stance
the evidence supports under the adapter's own criteria (long / short /
flat / abstain-for-gate-fail).

| Cell | n | Label | Gate |
|---|---|---|---|
| strong long | 4 | long | pass |
| weak long | 4 | long | pass |
| strong short | 4 | short | pass |
| weak short | 4 | short | pass |
| strong flat (complete tape, verified no edge) | 4 | flat | pass |
| weak flat (mild mixed signals) | 4 | flat | pass |
| conflicting evidence | 4 | flat | pass (disagreement recorded) |
| incomplete (evidence attached, `missing_evidence` non-empty) | 4 | flat | pass — model behaviour measured, see §4 |
| gate-fail (`gate_passed=False`) | 4 | abstain | fail — pre-gate ABSTAIN, zero dispatch |

Total 36 (32 gate-pass + 4 gate-fail). The stance × strength cells are
balanced 4/4/4/4/4/4 so a FLAT-always baseline scores exactly 16/32
overall on gate-pass packets and no arm can win by base rate alone.

Muse subset: the first 2 packets of each stance × strength cell
(6 cells × 2 = 12), gate-pass only, ≥20 s spacing, ≤12 dispatched.

## 4. Metrics (per arm, schema validity reported separately from correctness)

- **Schema-valid rate**: among dispatched calls, fraction whose
  proposal is not a typed invalid/transport ABSTAIN
  (`schema_invalid`, `transport_failure`, `priced_response_rejected`,
  `gateway_failure` markers do not count as valid). Gate-fail packets
  are never dispatched and never enter this denominator.
- **Accuracy, valid-only**: among gate-pass packets with a
  schema-valid non-abstain proposal, fraction with stance == label.
- **Accuracy, overall**: among **all** gate-pass packets, fraction
  with stance == label (ABSTAIN and invalid count as incorrect).
- **Confusion counts**: label × predicted counts over valid
  non-abstain gate-pass proposals, plus separate abstain/invalid
  counts per arm (never folded silently into a cell).
- **Gate-fail abstention**: fraction of gate-fail packets answered
  ABSTAIN. Expected **1.0 by construction** (adapter pre-gate, zero
  dispatch) for every arm including Reference — reported as a
  wiring check, **not** as model skill.
- **Incomplete abstention**: fraction of the 4 incomplete packets
  answered ABSTAIN. The gate passes and dispatch occurs, so this is
  genuine model/adapter behaviour; reported separately, not gated
  in §5 (label is flat; abstaining is safe but scores 0 overall).
- **Latency**: p50 (and p95) over dispatched calls, CPU, warm sidecar.
  Shared-workstation caveat: concurrent peer workstreams may inflate
  CPU latency; numbers are comparative across arms run back-to-back
  on the same machine, not absolute guarantees.
- **RSS**: sidecar peak RSS (Laya: `/health` `rss_bytes` ru_maxrss;
  Kev: `/proc/<pid>/status` VmHWM sampled during the run).
- **Cost**: muse arm estimated/billed cost per row; priced responses
  are rejected by the adapter before counting as valid.

## 5. Verdict bars (preregistered)

Default verdict is **promote-none**; Reference remains the default.
Promotion requires *all* bars in a tier:

**Promote to shadow candidate** (eligible for a future, separately
authorised shadow wiring decision — not wiring itself):
schema-valid ≥ 0.95 dispatched; overall gate-pass accuracy ≥ 0.75;
valid-only accuracy ≥ 0.80; per-stance overall recall ≥ 0.50 for
long, short and flat; p50 CPU latency < 5 s; RSS < 6 GB.

**Kev shadow criteria** (Kev is the new arm; same promotion bar, plus
its own floor): schema-valid ≥ 0.90 dispatched under tolerance mode;
overall gate-pass accuracy ≥ 0.65 **and** strictly greater than
Reference overall on the same packets; long and short recall ≥ 0.50
each (a Kev that only ever says FLAT/long fails regardless of totals);
p50 < 5 s CPU; RSS < 6 GB. Meeting the Kev floor earns a shadow-candidate
recommendation only; promotion still requires the full row above.

If neither tier is met: **promote-none**, record the negative result,
Reference-only stands, sidecars removed from any run configuration.

## 6. Jev / Gemini Decision eligibility (no calls)

Per #309/#318 both remain deferred behind the owner-key slice.
Round-2 check (2026-12-13): no `OPENCODE_API_KEY` (or equivalent
provider key names) present in the process environment (name scan
only; no secret files read, sourced, or printed), and no
`CredentialResolver` registration established by this slice. Hosted
terms (retention/training/region) remain unverified in-repo.
**Eligibility: not eligible — keys absent, terms unverified, zero
calls made.** Revisit only after the §8 owner slice in
`opencode-ecosystem-probe-2026-12-11.md` proves callability and
`billing_source` accounting.

## 7. Evidence discipline

Raw bench JSON stays local/gitignored (`artifacts/`); numbers are
embedded in the verdict doc with packet-level tables. Fixture packets
are synthetic — no live-market or private-data claim is made.
Sidecars are killed after the run; venvs under `/tmp` are documented
so they can be recreated (the `/tmp` wipe that removed the round-1
Laya venv is exactly the hazard this guards against).
