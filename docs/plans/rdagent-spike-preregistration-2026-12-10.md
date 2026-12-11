# RD-Agent spike preregistration (2026-12-10, written before candidate runs)

**Scope:** roadmap I7 item 5 (bounded RD-Agent factor/model search in the
Qlib adapter). This preregistration covers only the credential-free spike
authorized for this assignment: no credentialed/paid LLM calls, no paid
data, no source secrets. The 2023-2025 private window is VIEWED — this
spike uses a labeled synthetic fixture only and makes no untouched-holdout
claim. Framework failure and strategy failure are recorded separately.

**Upstream pinned for feasibility measurement:** `rdagent==1.0.0` from
PyPI (wheel 1,443,053 B; MIT per GitHub repo metadata; requires Python
>=3.10, upstream CI well-tested on 3.10/3.11). Isolated venv
`/tmp/rdagent-spike-venv` (Python 3.11.15), **not** the shared
`/tmp/i7-clean` Qlib venv: a dry-run against i7-clean resolved 285
packages, would install 189 / download 150 / uninstall 3, and RD-Agent
pulls `mlflow==3.18.0` vs the Qlib spike's pinned `mlflow==3.18.1` —
forcing it into the shared Qlib venv would mutate a verified env.

## Questions

1. What does the RD-Agent core quant loop require before it can propose
   and code one factor (LLM chat + embedding models, Docker/Qlib
   execution, provider data), and what is the install footprint?
2. Which RD-Agent components run with **no** LLM credentials, and what do
   they do on a fixed candidate set?
3. On identical fixture/budget/costs, how does that non-LLM slice compare
   with a manual candidate loop in wall-clock, peak RSS, and candidate
   quality? (This compares plumbing, not discovery intelligence.)

## Fixture (frozen, labeled SYNTHETIC)

- 30 synthetic symbols, 600 business days from 2020-01-02, seed 20261210.
- Planted signal: next-day cross-sectional return loads on
  `z(momentum10 / vol20)` (coefficient fixed in the script before runs)
  plus idiosyncratic noise. All other structure is random-walk noise.
- Chronological split with 1-day purge/embargo at boundaries (label is
  t→t+1, so the last search day's label is dropped): search days
  0–399, step/test days 400–599.
- Costs: 5 bps per unit turnover (see script for the exact turnover
  definition). Returns are **compounded** (`prod(1+r)-1`), never summed.

## Candidate budget (identical for both loops): N = 16

Formula factors: momentum {1,5,10,21,63}, `-momentum5` (reversal),
`momentum10/vol20` (planted form), `momentum21/vol20`, `1/vol20`
(low-vol), `vol20`, price/MA20 deviation, `momentum5/vol5`, and four
seeded noise factors. Selection on search-window mean daily Spearman
rank IC; reporting on the step window with the identical cost model.

## Loops compared

- **Manual loop:** pandas/numpy candidate generation + rank-IC/cost
  evaluation written in the spike script (no upstream code).
- **RD-Agent non-LLM slice:** the same 16 candidate DataFrames
  (datetime × instrument index) passed through RD-Agent's own
  `FactorInfEvaluator`, `FactorSingleColumnEvaluator`,
  `FactorDatetimeDailyEvaluator`, `FactorMissingValuesEvaluator`,
  `FactorEqualValueRatioEvaluator`, `FactorCorrelationEvaluator`
  (whichever import and run without an LLM call — verified per-class in
  the script) plus `QlibFactorRunner.deduplicate_new_factors`, then the
  **same** rank-IC/cost evaluator as the manual loop. RD-Agent's own
  Qlib runner (Docker `qrun` + Qlib provider data) is out of scope for
  the run and recorded as a blocker chain, not silently replaced.

## LLM-blocker probe (no completion call)

Record `LLMSettings` defaults (`chat_model`, `embedding_model`,
key fields) with all provider key env vars absent, and inspect which
loop steps call `APIBackend` (proposing, CoSTEER coding, code/format
evaluators, summarizer). No chat/embedding completion is issued.

## Stopping / verdict rules

- If any credential is required for the core proposing/coding loop, the
  verdict separates **framework feasibility with credentials** (untested)
  from **strategy quality** (not tested by this spike at all).
- Candidate quality is reported even if the planted form wins — that
  validates the evaluator plumbing, not RD-Agent discovery.
- Resources: wall-clock and peak RSS (`resource.getrusage`) per loop;
  venv size on disk; package count.
- Deviations from this document are logged in the verdict memo.
