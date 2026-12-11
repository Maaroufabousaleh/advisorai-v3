# Free-model qualification matrix (2026-12-11)

Status: **bounded benchmark complete; $0 billed.** Six zero-price catalogue
candidates were preflight-verified and benchmarked on three synthetic tasks
through the existing gateway in TEXT mode. `meta/muse-ember-1.1:free` is the
programme **L1 base model** (owner preference, 2026-12-11): it ran first and
received repeat calls. One candidate (`nvidia/nemotron-3.5-super-vl:free`)
passed all three tasks; muse passed structured extraction and JSON-only
instruction-following cleanly, while its financial-reasoning cell produced a
gateway `blank_content` error and no quality sample (see below).

Runner: `scripts/run_free_model_qual_matrix.py`
(`ADVISORAI_RUN_NETWORK_QUAL_MATRIX=1`, `--max-calls` hard cap, env-gated,
45 s spacing, retries=0, 90 s/call, stop a model after 2 consecutive 429s).
Credentials via `CredentialResolver` scope `DIRECT_LLM` only; no secret
values in evidence. Offline tests:
`tests/native_delivery/test_free_model_qual_matrix.py` (skip/network-free).

Execution note (honest accounting): the first real attempt ran against a
stale editable checkout (PR #270 tree instead of this worktree) and failed
with a contained `AttributeError` after 5 counted requests whose replies
were lost. The corrected run pinned `PYTHONPATH=<worktree>/src` and was
capped at 14 calls so total counted free requests for this assignment stay
within bound: account `free_model_daily_requests.used` went 7 (probe start)
→ 13 (after the failed attempt + 1 manual muse T3 debug pass, also counted)
→ 21 (after the corrected 14-attempt run; its 6 fast 429s are not counted
by the account counter: 14 − 6 = 8). **Account-counted total: 14 ≤ 20.**
Billed cost on every recorded call: $0.00.

## 1. Zero-price preflight (live `/models`, before any inference)

`GET /api/v1/models?output=modality=text`: 437 text models, 14 priced at
exactly $0/$0. All selected candidates verified `pricing.prompt =
pricing.completion = 0` at preflight; no candidate was aborted for pricing
or absence. `/auth/key`: credited account, 1000/day free allowance, 987
remaining at run start.

| Model id | Context | Structured | Tools | Role in matrix |
|---|---|---|---|---|
| `meta/muse-ember-1.1:free` | 1,048,576 | yes | yes | **L1 base** (fixed) |
| `openrouter/free` | 200,000 | yes | yes | router (fixed) |
| `nvidia/nemotron-3.5-super-vl:free` | 1,000,000 | yes | yes | fixed |
| `liquid/lfm-3-1.7b:free` | 262,144 | yes | yes | fixed |
| `nvidia/nemotron-3-ultra-550b-a55b:free` | 1,000,000 | no | yes | largest-context addition |
| `nvidia/nemotron-3.5-lightning:free` | 1,000,000 | no | yes | largest-context addition |

Additions rule: zero-price, text-only output, generation-parameter capable
(`tools` + `max_tokens`), largest context first. This excludes the audio
`google/lyria-3-*-preview` rows and the tools-only `scaledown/toolcall:free`
(diagnosis §2). `lightning` passed preflight but received no calls (call
budget exhausted; §3).

## 2. Tasks (identical prompts per model)

- **T1 structured extraction:** synthetic brief (EPS $2.40, revenue +18%)
  → JSON exactly `{eps, revenue_growth (decimal), stance}`; pass requires
  exact keys, eps ≈ 2.40, growth ≈ 0.18, stance `positive`.
- **T2 financial reasoning:** flawed synthetic argument → verdict sentence
  (`SUPPORT`/`OPPOSE`) + justification sentence mentioning risk.
- **T3 instruction-following:** reply with ONLY `{"ok": true, "count": 3}`;
  pass requires the whole reply to be exactly that JSON.

## 3. Results (corrected run, 14 attempts, 2026-12-11T19:44Z)

Latency = gateway-measured wall time of the call. "—" = not attempted
(model stopped after 2 consecutive 429s, or call budget exhausted).

| Model (requested → resolved) | T1 | T2 | T3 | Latency (responded) | Billed |
|---|---|---|---|---|---|
| `meta/muse-ember-1.1:free` → `meta/muse-ember-1.1-20261208:free` | **PASS** 1309 ms (repeat: 429) | error `blank_content` 3010 ms (repeat: 429) | **PASS** 1944 ms (plus 1 debug pass 1996 ms) | mean ≈1627 ms (n=2) | $0 |
| `openrouter/free` → `nvidia/nemotron-3-ultra-550b-a55b-20260604:free` | **PASS** 5780 ms | 429 (364 ms) | 429 (311 ms) | 5780 ms (n=1) | $0 |
| `nvidia/nemotron-3.5-super-vl:free` → `nvidia/nemotron-3.5-super-vl-20261015:free` | **PASS** 2525 ms | **PASS** 2521 ms | **PASS** 877 ms | mean ≈1974 ms (n=3) | $0 |
| `liquid/lfm-3-1.7b:free` | 429 (298 ms) | 429 (231 ms) | — stopped | no responses | $0 |
| `nvidia/nemotron-3-ultra-550b-a55b:free` → `…-20260604:free` | **PASS** 4194 ms | — budget | — budget | 4194 ms (n=1) | $0 |
| `nvidia/nemotron-3.5-lightning:free` | — budget | — budget | — budget | no calls | $0 |

Success per task (attempted calls): T1 4/6 passed
(muse 1/2 incl. repeat, router 1/1, super-vl 1/1, ultra 1/1, liquid 0/1);
T2 1/5 (super-vl only; muse blank_content + 429 repeat, router/liquid 429);
T3 2/3 attempted (muse, super-vl; router 429; liquid not attempted).

Quality notes (reply excerpts are synthetic-only):
- muse T1/T3 replies were bare JSON, no fences or prose. T2 produced no
  content (`blank_content`, gateway-typed) — a generation/empty-response
  failure, not a reasoning-quality sample.
- super-vl T2: "OPPOSE because revenue growth and guidance are not certain
  predictors…" + risk sentence — valid verdict, expected stance, risk
  mentioned, exactly 2 sentences.
- Router resolved to a dated ultra snapshot differing from the pinned
  catalogue id (rotation, per diagnosis §2); the same snapshot served the
  pinned ultra candidate's T1 pass.

Dominant failure mode remains free-pool admission: six fast 429s
(231–429 ms) at 45 s spacing, consistent with the diagnosis (§3/§6:
45 s < the observed ≥180 s recovery spacing). Samples are n=1 per cell
(muse n=2–3); treat pass/fail as qualification evidence, not rates.

## 4. Per-task suitability and recommended free chain

Owner rule: muse is L1 default for council/smoke/research unless
task-qualification shows a specific gap. Findings per task:

| Task | L1 muse verdict | First recorded fallback |
|---|---|---|
| T1 extraction | **Suitable** — clean exact-schema JSON, fastest pass (1309 ms) | super-vl (equal quality) |
| T2 reasoning | **Unproven** — only attempt was `blank_content`; repeats 429'd. No quality evidence either way; retest at ≥180 s spacing before relying on muse for reasoning-formatted council roles | super-vl (only proven T2 pass) |
| T3 JSON-only | **Suitable** — exact only-JSON compliance twice | super-vl (also exact) |

Recommended pinned free chain (recorded fallback only on 429/breaker,
all ids pricing-zero-verified at preflight, `allow_fallbacks` scoped to
this list per diagnosis §5):

1. `meta/muse-ember-1.1:free` (L1 base)
2. `nvidia/nemotron-3.5-super-vl:free` (L2; proven across all three tasks)
3. `openrouter/free` router or pinned `nvidia/nemotron-3-ultra-550b-a55b:free` (L3; T1-proven)

`liquid/lfm-3-1.7b:free`: inconclusive — both attempts fast-429'd, no
quality sample; do not list ahead of proven candidates. `lightning`:
preflight-clean, untested; candidate for the next bounded pass.

Caveat: resolved dated snapshots rotate outside the catalogue pin list;
re-verify pricing/identity at every preflight, and record
`actual_model` per call (the runner does).

Sources: `docs/plans/openrouter-free-diagnosis-2026-12-11.md` (§2 catalogue,
§3 429 cause, §6 routing parameters); runner evidence JSON (schema
`advisorai.free-model-qual-matrix.v1`, recorded 2026-12-11T19:44Z).
