# I6-HERMESCAND — upstream-Hermes candidate on the qualified panel (2026-12-31)

Inventory item `I6-HERMESCAND` (roadmap gaps inventory rank 18): "I6 PASS
core: upstream-Hermes-emitted candidate scored on a qualified snapshot,
with accepted+rejected pair retrievable after restart (demonstrator outcome
was REJECTED-only; bounded cycles used synthetic fixtures)." Preregistered
in `i6-hermescand-prereg-2026-12-31.md` and committed **before any
dispatch** (commit `3861f2a`); no sweep, no re-prompt, no tuning. This
slice does **not** claim I6 PASS.

## Preregistration (commit 3861f2a)

- **Panel:** I5-BARS frozen snapshot `etf-daily-2015-2025-v1` (#425),
  full bars sha256 `86183246…1e3` verified; symbols SPY/TLT (AAPL gap G1
  omitted, not fabricated); sealed to bars `<= 2022-12-31` (2,014 rows
  each, 2015-01-02..2022-12-30), sealed sha256 `61d9d7e8…0539`; 2023+
  never scored. `close := adj_close`, `open := open` (as #447).
- **Candidate-generation prompt:** verbatim
  `build_hermes_prompt`/`CANDIDATE_SPEC` from
  `scripts/run_paper_code_demonstrator.py`; prompt sha256
  `e11c351c…5ade` recorded before dispatch. Real Hermes Agent in bwrap
  (unshared netns + single loopback relay) through the canonical local
  endpoint `127.0.0.1:4000/v1`, `advisor-fast` alias, free-first chain
  `nvidia/nemotron-3.5-super-vl:free` → `liquid/lfm-3-1.7b:free`,
  `max_output_tokens=8192`, retries 0, `budget_approved=False`,
  <=6 dispatches counted at dispatch, >=20 s spacing, <=2 sequential legs,
  240 s wall/leg, endpoint+relay stopped between legs, CPU-only serial
  env, $0 verified after each leg.
- **Gate (verbatim from `scripts/run_i6_qualreplay.py`):** `_hit_rate`
  sign rule vs next-bar `(close - open)`, zeros skipped; per symbol
  `approved = float(rate) > float(baseline_rate) and float(rate) >= 0.6`
  with `baseline_rate` = same rule on bounded-cycle momentum DSL
  `ts_delta(close,open)` (asserted equal to #447: SPY 0.4917, TLT 0.5093).
  Candidate ACCEPTED iff gate holds on **both** SPY and TLT.
- **Expected outcome:** REJECTED; either outcome counts.

## Results (single preregistered run, 2026-12-31)

Dispatched 2/6 upstream calls (`hermes-leg1`: turn 1 `tool_calls` →
`write_file`, turn 2 `stop`; dispatch times 20:51:57Z and 20:52:39Z =
41 s spacing), actual model `nvidia/nemotron-3.5-super-vl-20261015:free`
via openrouter, billed/estimated cost **0.0 / 0.0** (priced paid-alias
probe 404 `model_not_found`, `budget_approved=False`), retries 0, Hermes
wall 48.0 s, exit 0, artifact AST validation passed
(`require_valid_candidate` + demonstrator validator). Isolation probe in
the Hermes netns: DNS/HTTPS/external TCP denied, loopback relay connected.
Endpoint stopped and port 4000 verified free after the leg and at end.

**Hermes artifact:** `i6-hermescand-candidate-2026-12-31.py`
(sha256 `0e649688…2b4`) — the mom/vol `score(series, calendar, idx)`
implementing the preregistered spec. Executed **only** in no-network bwrap
(`--unshare-all`, `share_net=False`, cap-drop ALL, clearenv) over a
PIT-sliced payload (`calendar[:idx+1]`, no future closes); 0 sandbox
failures, 1,762 finite scores per symbol, scores sha256
`f662b2d0…42e`.

**Outcome on the sealed qualified panel — REJECTED (both symbols):**

| symbol | candidate hit rate | baseline (momentum DSL) | correct / predictions | gate |
|---|---|---|---|---|
| SPY | 0.5229 | 0.4917 | 915 / 1750 | REJECTED (< 0.6) |
| TLT | 0.4874 | 0.5093 | 853 / 1750 | REJECTED (< baseline) |

The preregistered expectation held; no threshold tuning or re-run
followed. This run therefore adds **one more rejected** upstream-Hermes
outcome; the accepted+rejected pair remains unmet (no accepted upstream
candidate exists yet).

## Persistence and restart retrieval

I6-QUALREPLAY #447's state lived only in its gitignored worktree `var/`
and was gone. Because `scripts/run_i6_qualreplay.py` is deterministic
(hash-pinned panel, fixed ids/timestamps), it was re-executed before this
slice's dispatch with `--state-dir var/i6-hermescand`; the runner
asserted all four #447 bounded-cycle experiment ids were `rejected` in
the shared registry before dispatching (fail-closed; ids reproduced
exactly: `19b606fe…`, `ce6278a7…`, `42ec898b…`, `8fe33c86…`).

This slice persisted to the same existing `ResearchRegistry`
(`var/i6-hermescand/research.sqlite3`, no new store): hypothesis
`8feda977-cbfe-56c3-a228-b773f81e2e70`, factor
`19c869d5-6b71-50ab-aaac-c076c1ea7d4b` (rejected), experiment
`e2605c75-8c5d-5e4f-a3bf-5a37ee185d20` (rejected), validation
`ca2a992a-df71-53d2-9860-faca0d3209dd` (`approved=false`). Counts after
persistence: 1 hypothesis / 7 factors / 7 experiments / 7 validations.

A fresh Python process (pid 101601) reopened the registry and retrieved
by id: #447 SPY/TLT meanrev+momentum experiments all `rejected`; #447's
two replay exposure experiments are present as `proposed` (run_replay
records replay research measurements as proposed, not accepted/rejected);
plus this run's factor/experiment `rejected` and validation
`approved=false`. The in-run fresh-process retrieval attempt failed on a
`Path`/`str` bug in the helper *after* persistence succeeded; the helper
was fixed and the recorded fresh-process retrieval re-executed post-run
(recorded in `restart_retrieval_note`).

Machine evidence: `i6-hermescand-2026-12-31.json` (same directory;
`secret_values_absent_from_evidence=true`).

## Not claimed

I6 PASS, the accepted+rejected pair (still rejected-only), I5 PASS,
qualified/PIT-complete bars, AAPL bars, 2026 coverage, trading authority,
or promotion.
