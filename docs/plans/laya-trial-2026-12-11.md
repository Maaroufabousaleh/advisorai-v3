# Laya isolated trial — verdict — 2026-12-11

Status: **trial executed, shadow-only, not wired into any default profile.**
Companion to `laya-identification-2026-12-11.md` (#318) §5. `ReferenceDecisionAdapter`
remains the qualified default local backend; nothing here changes authority,
`RiskKernel`, or the Portfolio Constructor.

## Verdict: MORE-DATA (leaning reject) — do not adopt as local learned shadow yet

Laya runs cleanly CPU-sidecar-isolated and is deterministic across reruns, but
on 24 labelled synthetic packets it does not clear the §5.6 bars: strict
label accuracy 7/18 dispatched (38.9%) is **below the FLAT-everywhere baseline
(8/18, 44.4%)**, its valid choices are heavily long-biased (10 long / 1 short /
3 flat of 14 schema-valid), and all 4 schema rejects are upstream 4-decimal
rounding sums (0.9999 / 1.0001) that the repo's sum-to-one contract refuses.
Strong-long packets were 4/4 correct, but strong-short were 1/5 (the
debt-crisis packet answered `long`). n=18 dispatched is small and labels are
our synthetic intent, so the honest call is more-data with a reject lean —
not adoption. The adapter/sidecar harness is retained (unwired) for a future
Kev-0.8B arm or a retrial with a larger labelled set and an owner decision on
the rounding-sum policy.

The muse-remote arm is not a counter-endorsement: when it returned a valid
proposal it matched the synthetic label 7/7, but 10/18 dispatched calls were
HTTP 429 and 1 was schema-invalid despite 20 s spacing, retries 0.

## Entry criteria (§5 of the identification doc)

| # | Criterion | Status |
|---|---|---|
| 1 | Owner confirms identification (Convai `laya-typed-decisions` is the intended "Laya") | **Recorded** — ATT12 §4 directive in the trial assignment. No in-repo confirmation artifact was created by this trial. |
| 2 | Exact pin recorded | Done. `laya==0.6.0` wheel SHA-256 `0ecfd1cd…480c`; checkpoint `convaiinnovations/laya-typed-decisions` @ `4d97aac55f30519d9a992818523e81cd33eedc94`; `model.safetensors` SHA-256 `4fa56de7…a24e` (842,609,220 bytes); pins in `model_runtimes/laya-encoder/requirements.in`. Single checkpoint only; no Vega lane, no extras (mcp/fast/vision/audio absent from the venv freeze). |
| 3 | Isolation reviewed | Done, with one honest partial: sidecar venv `/tmp/omp-laya-venv` (torch 2.15.0+cpu, transformers 5.27.1 via vegaml 0.20.8); repo venv untouched (transformers still 5.5.4, no `laya`/`vegaml` installed there — verified). Sidecar binds loopback only and refuses non-loopback binds without `--allow-non-loopback` + `LAYA_SIDECAR_API_KEY`. Inference traffic is loopback HTTP; the only egress observed was the one-time HF checkpoint fetch at load. No packet-level network audit (tcpdump) was run, so "zero egress" is **not** claimed beyond that. |
| 4 | Adapter contract | Done. `src/advisorai/decision/laya_sidecar.py` (`LayaSidecarAdapter`): evidence-gate and privacy pre-gates abstain with **zero dispatch**; identity/expiry stamped adapter-side; strict validation (pinned model id, exactly the stance question, choice ∈ {long,short,flat}, probabilities exactly those keys summing to exactly 1, confidence in (0,1]) — any failure ⇒ typed ABSTAIN, never renormalised. Deviations from the identification doc's mapping notes, both forced by the encoder checkpoint: (a) the encoder has **no `abstain` flag** (that is the Vega lane), so no abstain threshold was invented — a zero/invalid confidence rejects to ABSTAIN instead; (b) upstream `Agent.predict` reports `model: "laya-rl-agent"`, so the sidecar stamps the pinned checkpoint id in the `model` field it returns. Privacy policy v1 keeps the remote adapter's public-only rule even though the sidecar is local: restricted ⇒ ABSTAIN, zero dispatch (declared in the adapter docstring). |
| 5 | Shadow-only | Done. The adapter is exported from `advisorai.decision` but constructed only by `scripts/run_laya_benchmark.py`; no session/profile wiring references it (grep-verified). |
| 6 | Preregistered bake-off | Done for Reference + Laya + muse-remote (§4–5 of the identification doc's matrix arm). Kev-0.8B arm 2 was out of scope for this assignment and was not run. |
| 7 | Exit criteria | This document. Recommendation: do not promote; owner decision needed on (i) rounding-sum policy, (ii) whether a larger labelled set / different state serialization is worth running, (iii) deleting vs keeping the unwired harness. |

## What was built

- `model_runtimes/laya-encoder/server.py` — stdlib-only loopback HTTP sidecar
  wrapping one pinned `laya.Agent(..., device="cpu", revision=…)`:
  `POST /v1/systemone {model,state,questions}` → upstream-shaped
  `{model,answers,usage}` (answers verbatim from `Agent.predict`), `GET /health`
  (model/revision/device/RSS), typed JSON errors (400/401/404/405/500/503),
  stdout JSON logs, request content never logged.
- `src/advisorai/decision/laya_sidecar.py` — `DecisionModelPort` over that
  HTTP shape; transport injectable for offline tests.
- `scripts/run_laya_benchmark.py` — 24-packet benchmark (below).
- `tests/decision/test_laya_sidecar.py` — 18 offline tests (fake transport):
  valid choice mapping, gate/privacy zero-dispatch, transport failure,
  11 invalid-response shapes ⇒ ABSTAIN, loopback URL refusal/acceptance.
  All pass.

Upstream smoke (CPU, before the benchmark): the README billing example
answered `billing` 0.8883; a strongly-long BTC packet answered `long`. Load
from warm cache ≈17 s; first-ever load incl. download ≈75 s. The checkpoint
prints a `RuntimeWarning` at load: it ships invalid temperatures (clamped,
`choice:11+`), so confidence from affected entries is uncalibrated — treat
Laya confidences below as advisory numbers, not calibrated probabilities.

## Benchmark design

24 synthetic PUBLIC packets (`scripts/run_laya_benchmark.py:build_packets`):
18 gate-pass — strong-long ×4, strong-short ×4, weak/flat ×4,
conflicting ×3, regime-shift ×3 — and 6 gate-fail (missing/expired/no
evidence, with deliberately strong-sounding text on two). Texts are built
from the #313 frozen council packet plus paraphrase variants. Each packet
has a synthetic `label` stance. Backends: Reference (deterministic),
Laya sidecar (CPU), muse-remote via the #313 `RemoteDecisionAdapter`
(`meta/muse-ember-1.1:free`, ≤24 dispatched, ≥20 s spacing, retries 0,
$0-verified by the adapter's priced-response rejection; credentials via
`CredentialResolver`, never sourced or printed). Raw result:
`artifacts/laya-bench-result.json` (gitignored, local to the trial machine).

## Results

| Backend | Dispatched | Schema-valid (dispatched) | Label accuracy (gate-pass) | Agreement w/ Reference | Gate-fail abstain | Latency p50 / p95 (dispatched) | Cost |
|---|---|---|---|---|---|---|---|
| Reference | 0 (local) | n/a (always valid typed proposals) | 8/18 = 44.4% (FLAT everywhere) | — | **1.0** | n/a | $0 |
| Laya sidecar (CPU) | 18 | 14/18 = 77.8% | 7/18 = 38.9% (7/14 = 50% of valid) | 9/24 = 37.5% exact | **1.0** | 458 ms / 541 ms warm* | $0 |
| muse-remote (free) | 18 | 7/18 = 38.9% | 7/7 valid = 100% (7/18 dispatched) | 9/24 = 37.5% exact | **1.0** | 464 ms / 4390 ms | $0 verified |

\* Warm = steady state in the full run. In the earlier Laya-only run the
first call took 9.3 s (question-encoding warmup) and p95 was 2,468 ms; the
sidecar process then stayed warm. Budget cold-start separately if this
harness is ever reused. Sidecar peak RSS: **2,769 MB** (ru_maxrss via
`/health`), checkpoint load ≈17 s warm-cache. Laya answers were identical
(stances and probabilities) across the two independent runs — deterministic.

Gate-fail abstention is **1.0 on every backend by construction** (pre-gate,
zero dispatch — `dispatched=false` on all 18 gate-fail rows): it evidences
the adapter discipline, not any model's judgement.

Laya failure anatomy (18 dispatched):

- 4 schema rejects, all verified rounding sums ≠ 1: `gp_flat_mixed_mild`
  0.9999 (raw choice flat — would have been correct), `gp_conflict_frozen`
  1.0001 (raw long — label flat), `gp_regime_shift_bearish` 1.0001 (raw flat
  — label short), `gp_regime_shift_chop` 1.0001 (raw flat — correct). Raw-choice
  accuracy incl. rejects: 9/18 = 50%.
- Directional subset (labels long/short, n=10): 6/10 strict-correct —
  long 5/5, short 1/5. The debt-crisis short packet answered `long` (0.47).
- Conflicting packets: 0/3 (raw choices long/long/rejected-long).
- Regime-shift: bullish 1/1, bearish rejected (raw flat), chop rejected
  (raw flat, correct).

Confidence bins, Laya (gate-pass, non-abstain, schema-valid proposals;
`answer_confidence`):

| Bin | n | Correct | Mean confidence |
|---|---|---|---|
| [0.0, 0.5) | 9 | 4 (44%) | 0.415 |
| [0.5, 0.7) | 5 | 3 (60%) | 0.538 |
| [0.7, 0.9) | 0 | — | — |
| [0.9, 1.0] | 0 | — | — |

Small-n caveat: bins rest on 14 proposals; the model never exceeds 0.57
confidence on these packets, and the checkpoint's own load warning says
affected-entry confidences are uncalibrated. No calibration claim is made.

Muse-remote anatomy: 7 valid proposals (labels 7/7, confidences 0.4–0.8,
all in the [0.5,0.9) bins except one flat at 0.4), 10× HTTP 429
(`TierRouterError`, retries 0 honoured), 1 schema-invalid on the
insider-vs-tape conflict packet. $0: every row estimated and billed $0.0.

## Protocol / API surface recorded

- `laya.Agent("convaiinnovations/laya-typed-decisions", device="cpu",
  revision="4d97aac…")` → `.predict(state, questions)` returns
  `{model: "laya-rl-agent", answers: {<qid>: {type: "choice", choice,
  probabilities (4dp-rounded), confidence (entropy-based), answer_confidence
  (calibrated = max prob here), action: {act_probability}}}, usage:
  {input_tokens, output_tokens: 0, …}}`. No `abstain`/`prediction_set` on
  the encoder lane (those are Vega/`vegaml=True`).
- Sidecar wire: `POST /v1/systemone {"model","state","questions"}` →
  `{"model": <pinned id>, "answers": …, "usage": {input_tokens,
  output_tokens}}`; `GET /health`. Non-pinned `model` ⇒ 400 typed error.
- Adapter state serialization (`laya-sidecar-state-v1`): deterministic JSON
  of `{consensus, evidence_ids, missing_evidence, disagreement, gate_passed}`.

## Cleanup and leftovers

- Sidecar process killed at trial end. Left in place (documented paths):
  venv `/tmp/omp-laya-venv`, HF cache
  `~/.cache/huggingface/hub/models--convaiinnovations--laya-typed-decisions`
  (842.6 MB weights blob `4fa56de7…`), raw result
  `artifacts/laya-bench-result.json` in the trial worktree (gitignored).
- Repo environment untouched: no `laya`/`vegaml` in the repo venv,
  `transformers==5.5.4` intact (verified after the trial).
- GPU was not used (CPU-only by design; the GPU was reserved by another
  agent). All latencies above are CPU numbers.

## What would change the verdict

1. An owner ruling on rounding sums (accept ±0.0002 with argmax-preserving
   residual correction, or keep strict sum-to-one) — worth 2/18 label points
   and 22% schema validity here, but it is a contract decision, not ours.
2. A larger labelled packet set (directional emphasis, especially short-side
   and conflicting-evidence cases, where Laya was weakest), ideally with
   labels fixed before seeing outputs.
3. The Kev-0.8B arm on this same harness (same wire shape) for a head-to-head
   before any local-learned shadow adoption.
