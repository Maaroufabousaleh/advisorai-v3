# I9-REALDATA — preregistration (2026-12-31)

Inventory item `I9-REALDATA` (`docs/evidence/roadmap-gaps-inventory-2026-12-29.md`,
rank 17): "Accepted candidate on real data: Hermes-builder-emitted (not
hand-built synthetic fixture), scored on a qualified market panel, driven
gate→Nautilus" (roadmap L550–551). Exact slice: join the I6-HERMESCAND #453
upstream-Hermes candidate artifact into `scripts/run_i9_e2e.py`'s
gate→Nautilus path on the qualified panel; a persisted **accept or reject**
both count as this slice's evidence.

This preregistration is written and committed **before** any re-evaluation
of the candidate or E2E run. No sweep, no re-prompt, no threshold tuning, no
synthetic fixture substitution.

## Panel and cutoff (exact)

- **Qualified panel:** private frozen snapshot `etf-daily-2015-2025-v1`
  (I5-BARS manifest #425). Runner streams sha256 of `bars.json` and fails
  closed unless it is
  `86183246194fb71274114b5ef98fe713963ffd98825ceb0592ac06a3af1231e3`.
  Symbols: **SPY, TLT only**; AAPL gap G1 is named, not fabricated.
- **Seal:** scoring uses only bars with `date <= 2022-12-31`; sealed SPY/TLT
  payload is canonical `json.dumps(sealed, sort_keys=True)` and must hash to
  `61d9d7e80d4486cb0d86128284a41f7bd798840f01db295fc0ced3a5f1520539`
  (2,014 rows per symbol, 2015-01-02..2022-12-30). 2023+ bars are never
  scored. Feature mapping: `close := adj_close`, `open := open` (as #447/#453).
- Gaps G2–G7 inherited from I5-BARS #425 unchanged.

## Candidate artifact (exact)

- `docs/evidence/i6-hermescand-candidate-2026-12-31.py` — the real upstream
  Hermes Agent artifact from #453 (not hand-built, not a synthetic fixture).
- Expected sha256:
  `0e6496885290ca6e0a85b8152402419c590aaf0acbf662c32c7361974506d2b4`.
  Runner hashes the file and fails closed on mismatch.
- Host-side: AST-validated only (`validate_candidate_source` +
  `require_valid_candidate`), **never executed** on the host.
- Execution: only inside no-network `bwrap` (`--unshare-all`,
  `share_net=False`, `--cap-drop ALL`, `--clearenv`) over the PIT-sliced
  payload (`calendar[:idx+1]`, closes restricted to `<= calendar[idx]`) using
  the #453 sandbox evaluation path (`run_sandbox_evaluation`).

## Gate (verbatim #453 / #447)

- Baseline per symbol: bounded-cycle momentum DSL
  `{"op": "ts_delta", "args": [{"field": "close"}, {"field": "open"}]}`
  scored by the verbatim `_hit_rate_dsl` rule; runner asserts the recorded
  baselines SPY `0.4917`, TLT `0.5093` and fails closed on mismatch.
- Candidate per symbol: verbatim `_hit_rate_candidate` rule — sign of
  `score` vs next-bar `(close - open)`, `None` predictions excluded, zero
  scores/next-bar deltas skipped.
- Per-symbol gate: `approved = float(rate) > float(baseline_rate) and
  float(rate) >= 0.6`. Candidate verdict: **ACCEPTED iff approved on BOTH
  SPY and TLT**, otherwise **REJECTED**.
- Re-evaluation consistency: the sandbox score map hash
  `sha256(json.dumps(scores, sort_keys=True))` must reproduce #453's
  `f662b2d009da7e0a4efe557a0c129769abed7503c3fa6d894c37d4eba49b842e`
  (asserted fail-closed).

## I9 gate→Nautilus join

1. **Replay verdict → production gate:** `solve_if_replay_accepted(problem,
   enabled=True, replay_approved=<candidate accepted>, replay_hash=<candidate
   sha256>)` (existing production gate, unchanged). The `OptimizerInput` is
   built with the existing `build_optimizer_problem` over real Hamilton PIT
   features computed on the sealed SPY bars (date+1d UTC close/availability
   convention, cutoff 2023-01-01T00:00Z — no synthetic inputs).
2. **Reject path (expected):** gate returns a typed no-trade; CVXPY solver
   is never invoked; `planned_orders_for` yields zero main orders; only the
   existing oversized RiskKernel probe order is planned and rejected with
   zero engine submissions.
3. **Accept path (if unexpected):** existing production joins invoke the
   solver, `sized_targets_from_weights` + `TargetPortfolioBuilder` size the
   allocation, RiskKernel approves/rejects, Nautilus executes with the same
   harness; evidence records accept.
4. **Engine leg (real data, not synthetic):** existing `_run_execution`
   harness on the qualified BTCUSDT snapshot (`p06-input-collection/snapshot`,
   bars sha256 `1ee07b5b24a5640da47e8be89964daf63a9bee86e18e8488fbf7136a10e53dce`,
   last-60-bar window, 60 bars processed) — the pinned Nautilus translation
   is a USDT-pair spot instrument, so the panel drives the verdict while the
   existing I9 execution leg runs on qualified BTCUSDT bars; the runner
   asserts the label is `QUALIFIED` (no fixture fallback).
5. **Asserts recorded:** determinism (two independent gate→Nautilus
   execution runs: equal fills, cash, submissions, risk-rejected ids,
   reconciliation), restart (rehydrate OMS/ledger from SQLite; replay plan
   refused; zero new submissions/fills; cash unchanged; fresh-process
   registry retrieval), cash identity (engine final cash == independent
   expected cash == ledger cash; ReconciliationService reconciled with zero
   discrepancies).
6. **Persistence:** existing `ResearchRegistry` (SQLite, no new store type)
   with deterministic `uuid5` ids; Hypothesis / CandidateFactor / Experiment
   / Validation records linking panel hashes, candidate sha, scores sha,
   per-symbol rates, gate verdict, optimizer no-trade reason, execution ids,
   reconciliation id and labels. Fresh-process retrieval proof recorded.

## Accepted-path inspection (reported with results)

The runner inspects `scripts/run_i9_e2e.py`'s accepted path and records
whether it can consume the real #453 artifact as-is, and — if the candidate
rejects — the exact remaining gap for accepted-path-on-real-panel proof.
Current expectation from reading the code: the artifact is a Python
`score(series, calendar, idx)` function (not a Factor DSL expression), and
`run_accepted_scenario` builds a hard-coded labeled synthetic DSL fixture;
the production gate consumes only a boolean verdict + 64-hex hash. No accepted
candidate exists on the qualified panel (#453 rejected; #447 bounded cycles
all rejected), so accepted-path-on-real-panel is expected to remain blocked
by absence of an accepted candidate plus the absent score→weights join.

## Expected outcome statement

**Expected: REJECTED** (reproducing #453: SPY 0.5229 < 0.6, TLT 0.4874 <
baseline 0.5093; `accepted=false`). The I9 gate then routes to a persisted
typed no-trade and the qualified-BTC Nautilus leg runs probe-only with zero
engine submissions. Either outcome counts; nothing will be tuned or re-run.
If the re-evaluation unexpectedly ACCEPTS, the gate invokes the solver and
the accepted path runs through Nautilus and is recorded as accepted.

## Bounds and safety

- CPU-only serial env (`CUDA_VISIBLE_DEVICES=""`, `OMP_NUM_THREADS=1`,
  `MKL_NUM_THREADS=1`, `OPENBLAS_NUM_THREADS=1`, `nice -n 15`); ≤ ~10 min
  compute; sealed ≤2022-12-31 for the development evaluation.
- Simulator only (`BacktestEngine` simulated exchange); no live trading, no
  orders, no credentials, no venue writes, no network in candidate eval.
- One re-evaluation, one E2E run; no sweep/tuning/re-prompt.

## Not claimed

Accepted-path-on-real-panel (if the candidate rejects), I9 PASS, I9 tests
1–8, PAPER ADMITTED, venue/paper admission, or closure of the I6
accepted+rejected pair.
