# Decision models round 2 — verdict (2026-12-13 preregistration)

Executed 2026-12-28 under the laptop safety protocol (GPU bench disabled;
CPU only, `CUDA_VISIBLE_DEVICES=` empty, all thread pools = 1, `nice -n 15`;
sidecars strictly sequential, each killed and its port verified free before
the next leg started). Preregistration:
`docs/plans/decision-models-round2-prereg-2026-12-13.md` (frozen before any
run). Raw evidence: `docs/evidence/decision-models-round2-2026-12-13.json`
(156 rows: Reference 36, Laya strict 36, Laya tolerance 36, Kev 36, muse
subset 12). Every row is $0 (`estimated_cost_usd == 0.0`, `billed_cost_usd`
null; `all_zero_cost: true`).

## Results (schema validity separated from correctness)

| Arm | Schema-valid (dispatched) | Accuracy valid-only | Accuracy overall (gate-pass) | Recall L/S/F | p50 CPU | Peak RSS |
|---|---|---|---|---|---|---|
| Reference | 1.000 (32/32) | 0.500 | 0.500 | 0 / 0 / 1.000 | 0 ms (local) | n/a |
| Laya strict | 0.844 (27/32) | 0.519 | 0.438 | 0.375 / 0 / 0.688 | 1.670 s | 2.81 GB |
| Laya tolerance (±2e-4) | 1.000 (32/32) | 0.531 | 0.531 | 0.625 / 0 / 0.750 | 1.707 s | 2.81 GB |
| Kev-0.8B (tolerance) | 1.000 (32/32) | 0.781 | 0.781 | 0.625 / 0.625 / 0.938 | 13.854 s | 2.18 GB |
| muse subset (12) | 0.000 (0/12 dispatched valid) | n/a | 0.000 | 0 / 0 / 0 | 0 ms (gateway reject) | n/a |

Confusion (gate-pass, label → predicted; abstain/invalid kept separate):

- **Reference**: long→flat 8; short→flat 8; flat→flat 16. (FLAT-always baseline, exactly as preregistered.)
- **Laya strict**: long→{long 3, flat 3, invalid 2}; short→{short 0, flat 5, long 1, invalid 2}; flat→{flat 11, long 4, invalid 1}. Five `schema_invalid` rejects are the probability-sum rounding failures tolerance repairs.
- **Laya tolerance**: long→{long 5, flat 3}; short→{short 0, flat 7, long 1}; flat→{flat 12, long 4}. Zero invalid — the ±2e-4 argmax repair recovered all 5 strict rejects (valid 0.844 → 1.000, overall 0.438 → 0.531) exactly as designed. Correctness did not follow: short recall stays 0.
- **Kev-0.8B**: long→{long 5, flat 3}; short→{short 5, flat 3}; flat→{flat 15, short 1}. Zero invalid, zero abstain on gate-pass.
- **Muse**: all 12 subset rows `gateway_failure:TierRouterError` / `no_verified_free_candidate` — the `meta/muse-ember-1.1:free` slug is retired. Recorded as measured; no paid substitution, no retry, $0. This is an upstream availability result, not a model-quality measurement.

Gate-fail abstention is 1.000 for Reference/Laya/Kev (4/4 each) — pre-gate
by construction, reported as a wiring check, not skill. Incomplete-packet
abstention is 0.000 for every local arm (label flat; dispatched, answered).
Offline tolerance tests: `tests/decision/test_laya_sidecar.py` — 33 passed
(serial, threads=1) before the legs ran.

Revisions actually served (all from the local HF cache, `HF_HUB_OFFLINE=1`;
no downloads): Laya `convaiinnovations/laya-typed-decisions@4d97aac…`;
Kev adapter `jaredpalmer/kev-0.8b@bf75a6a…` on
`Qwen/Qwen3.5-0.8B-Base@dc7cdfe…`, Kev source
`jaredpalmer/kev@3293aa8…`, `KEV_DTYPE=bf16`, `/v1/models` confirmed
`device: cpu, dtype: bfloat16`. Isolated venvs `/tmp/omp-laya-venv`
(laya==0.6.0, torch 2.15.0+cpu) and `/tmp/omp-kev-venv` were recreated
serially after the `/tmp` wipe. Launch commands are recorded verbatim in
the evidence JSON (`execution.legs`).

## Verdict vs preregistered bars (§5): PROMOTE-NONE

Promotion requires **all** bars in a tier. Default stands: **promote-none,
Reference remains the qualified default.**

- **Laya (either mode)** fails the promotion tier on accuracy and recall:
  tolerance fixes validity (1.000 ≥ 0.95) but overall accuracy 0.531 < 0.75,
  valid-only 0.531 < 0.80, and short recall 0 < 0.50. Strict additionally
  fails validity (0.844 < 0.95). The tolerance arm is validated as a repair
  mechanism; Laya itself is not promotable on this packet set. Round-1
  (#323) numbers/verdict are unchanged — tolerance is new evidence about a
  new adapter mode, not a retroactive amendment.
- **Kev-0.8B** clears every Kev-floor bar except latency: valid 1.000 ≥ 0.90;
  overall 0.781 ≥ 0.65 and > Reference 0.500; long/short recall 0.625 ≥ 0.50;
  RSS 2.18 GB < 6 GB — but p50 13.854 s is not < 5 s. It also misses the full
  promotion tier on valid-only accuracy (0.781 < 0.80) besides latency.
  Therefore the Kev floor is **not met** and no shadow-candidate
  recommendation is earned. Kev is the strongest measured arm on correctness
  (25/32 overall vs Reference 16/32) and the only arm with non-zero recall on
  all three stances; its blocker under this run is CPU latency under the
  safety caps (threads=1, shared workstation), recorded as measured, not
  extrapolated.
- **Muse remote**: 0/12 — slug retired upstream (`no_verified_free_candidate`).
  No verdict possible; $0 preserved, no substitution made.
- **Jev / Gemini eligibility** (§6): rechecked by env-var *name* scan only
  (no files read/sourced/printed): no provider key names present.
  **Not eligible — keys absent, terms unverified, zero calls.**

If neither tier is met: sidecars removed from any run configuration
(prereg §5). No wiring change is made by this result; any future Kev
re-test at production threading would need a fresh preregistration, not a
reinterpretation of these numbers.

## Deviations from a single-script run (disclosed)

- The bench script runs all arms in one invocation; to honour the
  never-co-resident rule it was invoked per leg (`--no-kev --no-muse`,
  then `--no-laya --no-muse`, then `--no-laya --no-kev`) and the leg JSONs
  merged (Reference counted once, from the Laya leg). Packet set, metrics,
  and muse spacing (≥20 s, 0 retries, 12 dispatched) are unchanged.
- Kev's venv resolved torch 2.8.0+cu128 from the upstream lock despite
  `UV_TORCH_BACKEND=cpu`; serving was CPU-pinned (`CUDA_VISIBLE_DEVICES=`,
  `--device cpu`, confirmed in `/v1/models`) so no GPU was touched.
- Merge of `origin/main` (incl. #338/#340/#341) into this branch was clean
  (no conflicts) before execution.

All sidecars were killed after their legs; ports 18765/18766 verified free.
Synthetic packets only — no live-market or private-data claim.
