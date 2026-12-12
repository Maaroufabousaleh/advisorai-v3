# Prompt A/B live measurement (2026-12-11) — PARTIAL: input-token delta measured on super-vl pair; muse and B-quality unmeasured

Live, bounded measurement of original vs compiled prompts. Arm A:
original messages via the direct gateway adapter (`allow_fallbacks=False`).
Arm B: identical requests via a PolicyGateway TEXT profile
(`prompt_compile_enabled=True`, exact cache on) wrapping a direct adapter.
Same deterministic synthetic tasks in both arms:

- **C1** council packet synthesis (3-source packet SRC-A/B/C, JSON
  stance/claim/source_id/uncertainty; expected stance `support`)
- **R1** research summarization (synthetic public text; rubric: 14000,
  8000, 2.5%, caution retained, ≤3 sentences)
- **E1** structured extraction (eps 2.40, growth 0.18, stance positive)

Runner: `scripts/run_prompt_ab_live.py` (env-gated
`ADVISORAI_RUN_NETWORK_PROMPT_AB=1`, `--max-calls ≤12`, ≥20 s spacing,
retries 0 via `maximum_attempts=1`, 90 s/call, priced-response abort,
per-(provider,arm) 429 abort). Credentials via `CredentialResolver`
DIRECT_LLM scope only. Offline tests:
`tests/contracts/test_prompt_ab_live.py` (6 passed, incl. fake-adapter
compiled-profile cache hit, 429-arm abort, priced abort).

## Verdict first

**PARTIAL.** Provider-reported input tokens were measured in both arms
for the super-vl pair (E1, R1): compiled input was **−52.6% / −52.1%**
(see table). Everything else the plan wanted is unmeasured, for reasons
itemized below: muse produced no token sample in either arm
(`blank_content` on C1 both arms, 429 on R1 both arms, E1 skipped by the
429 arm-abort), super-vl B responses were rejected by PolicyGateway
post-response identity validation (their provider tokens were captured
at the adapter layer, but content never reached the scorer), and the
live exact-cache repeat never ran (it requires a prior compiled
success; there was none live — the offline fake-adapter test does prove
the cache-hit path in the same profile code).

## Results (provider-reported tokens; billed $0.00 on every dispatched call)

| Cell | Arm A (original, direct) | Arm B (compiled TEXT profile) |
|---|---|---|
| muse C1 | error `blank_content` (finish=length), 2765 ms, no tokens | error `blank_content`, 1135 ms, no tokens |
| muse R1 | **429** → muse A arm aborted | **429** → muse B arm aborted |
| muse E1 | skipped (`arm_aborted_after_429`) | skipped (`arm_aborted_after_429`) |
| super-vl E1 | **321 in / 228 out, PASS** (all 6 rubric checks), 8868 ms | 152 in / 219 out captured at adapter; response rejected post-response (`GatewayPolicyError`), 1557 ms, unscored |
| super-vl R1 | **466 in / 314 out, PASS** (all 6 rubric checks), 1956 ms | 223 in / 228 out captured at adapter; rejected post-response, 1828 ms, unscored |

Super-vl deltas (B−A, provider-reported): E1 input −169 (**−52.6%**),
output −9 (−3.9%); R1 input −243 (**−52.1%**), output −86 (−27.4%).
Output tokens are generation-dependent (n=1 per cell); the input delta
is the prompt-shape effect. Latency B-vs-A is not comparable for the
rejected B calls (adapter time only, no policy return).

Offline char/4 previews for these exact shapes (in every results file):
C1 446→300 est (−32.7%, 7 deduped), R1 415→206 (−50.4%, 4 deduped),
E1 245→139 (−43.3%, 5 deduped). Against #325's offline estimates
(council −19.9%, autoresearch −47.9% on different shapes): the live
provider input deltas on E1/R1 (−52%) are in the same direction and
roughly the preview magnitude for R1, larger than preview for E1 —
tokenizer and shape dependent; do not quote a single savings percentage
from n=1 cells.

Account free-request counter (shared account): 54 → 64 across the four
runs (+10; includes +1 between part2/part3 boundaries not attributable
to these runs). 429/404/blank dispatches are not all counted by that
counter, so dispatched-call accounting below is by runner records.

## Run accounting (four runs, harness fixes between them)

Dispatched provider calls: **12/12** (4 + 4 + 2 + 2). Runner attempts:
17, of which 5 (run 1, Arm B) were rejected pre-dispatch and never
reached a provider. No gateway code was changed; all fixes below are in
the measurement runner only. Continuation runs re-dispatched only cells
that had never returned a sample (each cell: one provider generation
attempt per dispatch, no automatic retries).

| Run | Attempts | Dispatched | Outcome / defect found |
|---|---:|---:|---|
| 1 (full plan) | 9 | 4 | super-vl A E1/R1 PASS with tokens. muse A C1 blank, R1 429 (arm aborted). All 5 B attempts rejected pre-dispatch in 12–50 ms: dynamic profile emits `allow_fallbacks=True`/`require_parameters=False`, which the direct adapter refuses (`routing_policy_override`) before HTTP. |
| 2 (B-only) | 4 | 4 | Fix 1: allowlisted profile (`allow_fallbacks=False`). B now dispatches: muse C1 blank, muse R1 429 (B arm aborted), super-vl B ×2 HTTP **404** — free VL endpoints reject the profile's `data_collection`+`max_price` provider constraints (no eligible endpoint). |
| 3 (super-vl B) | 2 | 2 | Fix 2: capture wrapper normalizes provider options to the direct adapter's admitted shape (policy still compiles/caches/validates; zero-price via preflight + post-hoc caps + priced-abort). 404 gone; responses rejected by policy `require_parameters` check (super-vl responses omit unit prices). |
| 4 (super-vl B) | 2 | 2 | Fix 3: policy `require_parameters=False`. Responses dispatch and return from the adapter (tokens captured: E1 152/219, R1 223/228, billed 0.0) but PolicyGateway post-response validation rejects them (`GatewayPolicyError`): the direct adapter's `route.provider` is the model slug while `actual_provider` is the observed provider name, and identity validation requires them to match. |

Fix 4 (remaining defect, out of scope here): direct-adapter-behind-
PolicyGateway TEXT profiles cannot return successful responses until
the adapter/profile normalizes observed-provider identity (e.g. route
provider = observed name for governed OpenRouter responses, as the
free-first adapter path does). That is a gateway change for a separate,
reviewed PR; this measurement deliberately changed no gateway code.

Cache repeat: skipped in every run (`no_prior_compiled_success`) —
never measured live. The exact-cache hit path is covered offline by
`test_fake_run_completes_and_cache_repeat_hits` (same compiled profile,
fake adapter: repeat is `cache_hit=True`, no provider attempt).

## Bounds compliance

- Provider-dispatched calls 12 ≤ 12; billed $0.00 everywhere; both
  planned models verified zero-priced at catalogue preflight in every
  run (muse and super-vl pricing.prompt = pricing.completion = "0").
- 429 handling worked as specified: first 429 recorded, that
  (provider, arm) aborted, remaining cells of that arm skipped without
  dispatch (muse A and muse B independently).
- Priced abort never triggered (no priced response observed); covered
  by offline test.
- ≥20 s start-to-start spacing enforced within each run; retries 0.

## What this does and does not support

Supports: on repeated-evidence prompt shapes (system re-sent as
history, evidence re-sent per round), compilation cuts provider
**input** tokens by roughly half on the super-vl pair measured
(−52%), consistent with the #325 offline estimates' direction.

Does not support: any muse token delta (blank/429, n=0 samples), any
compiled-arm quality claim (B content never reached the scorer), any
live cache saving, or a latency claim. Recommended follow-up: fix the
direct-adapter identity normalization (defect 4), then rerun the muse
cells and super-vl B scoring under a fresh ≤12-call cap.

Evidence files: `prompt-ab-live-2026-12-11.results.json` (run 1),
`-part2` (run 2), `-part3` (run 3), `-part4` (run 4), schema
`advisorai.prompt-ab-live.v1`.
