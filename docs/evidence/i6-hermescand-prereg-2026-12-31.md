# I6-HERMESCAND — preregistration (2026-12-31)

Inventory item `I6-HERMESCAND` (roadmap gaps inventory rank 18):
"Bounded upstream-Hermes candidate on qualified panel, persist either
outcome." Roadmap L317–337 I6 PASS core requires an upstream-Hermes-emitted
candidate scored on a qualified snapshot with accepted+rejected outcomes
retrievable after restart (demonstrator outcome was REJECTED-only; bounded
cycles used synthetic fixtures). This slice does **not** claim I6 PASS.

This preregistration is written and committed **before any upstream model
dispatch**. No sweep, no re-prompt, no threshold tuning.

## Panel and cutoff (exact)

- **Qualified panel:** private frozen snapshot `etf-daily-2015-2025-v1`
  (I5-BARS manifest #425,
  `docs/evidence/i5-bars-aapl-spy-tlt-manifest-2026-12-29.json`).
  Runner verifies streaming sha256 of `bars.json` ==
  `86183246194fb71274114b5ef98fe713963ffd98825ceb0592ac06a3af1231e3`
  and fails closed on mismatch. Symbols: **SPY, TLT only**;
  **AAPL gap G1 is named, not filled** (no AAPL bars on disk, none
  fabricated or fetched). Inherited gaps G2–G7 (no 2026 bars, no per-bar
  PIT timestamps, no stored exchange calendar, single publisher, no
  unadjusted close, private bytes only) apply unchanged.
- **I1-ETH #419** is the qualified ETHUSDT crypto slice (separate 24/7
  UTC-day calendar, bars not on disk); it is referenced as the other
  qualified-snapshot output but is **not** merged into this equity/ETF
  panel (no cross-calendar join fabricated).
- **Cutoff / seal:** scoring uses only bars with `date <= 2022-12-31`.
  Sealed SPY/TLT bars: 2,014 rows each, 2015-01-02..2022-12-30, sealed
  snapshot sha256 `61d9d7e80d4486cb0d86128284a41f7bd798840f01db295fc0ced3a5f1520539`.
  2023+ bars are never scored (full-file hash is provenance only).
  Feature mapping: `close := adj_close` (the snapshot stores no `close`),
  `open := open` — identical to I6-QUALREPLAY #447.

## Candidate-generation prompt shape (exact)

- **Upstream model:** real pinned Hermes Agent (`hermes -z <prompt>
  --provider custom -m advisor-fast -t file --usage-file
  /sandbox/usage.json`) inside bwrap with unshared network netns and only
  one loopback relay socket, via the **canonical local endpoint**
  `127.0.0.1:4000/v1` (direct streaming path, `advisor-fast` alias).
  Free-first canonical gateway chain: primary
  `nvidia/nemotron-3.5-super-vl:free`, fallback `liquid/lfm-3-1.7b:free`.
  Host-side OpenRouter key resolved only through CredentialResolver
  (LITELLM scope); never sourced/printed. Hermes gets a synthetic endpoint
  token only. `max_turns: 4` in Hermes config, `api_max_retries: 0`,
  endpoint `GenerationBudget(max_output_tokens=8192,
  max_expected_cost_usd=0.01, max_billed_cost_usd=0.01,
  timeout_seconds=120, maximum_attempts=1)`, budget_approved=False
  (paid alias probe must abort).
- **Prompt template** = verbatim `build_hermes_prompt` from
  `scripts/run_paper_code_demonstrator.py`:
  ```
  Bounded coding task. Use the write_file tool exactly once to write
  /sandbox/candidate.py implementing the specification below exactly.
  Use no other tool. Then reply with the single word done.
  Specification: <CANDIDATE_SPEC>
  Paper packet (context only, do not restate in code): <json(packet, sort_keys=True)>
  ```
- **CANDIDATE_SPEC** = verbatim `CANDIDATE_SPEC` from
  `scripts/run_paper_code_demonstrator.py` (MOP time-series momentum
  adapted cross-sectionally; exact mom/vol definition:
  `mom = series[calendar[idx-21]] / series[calendar[idx-252]] - 1`,
  `vol` = ddof=1 sample std of 60 daily returns at idx-59..idx,
  `score = mom / vol`, `None` on missing/non-finite/non-positive data;
  `import math` only, pure function, no I/O/network/random/time/globals).
- **Packet** (JSON object, context only): `panel` = frozen snapshot name,
  symbols `["SPY","TLT"]`, full bars sha256, sealed snapshot sha256,
  seal end `2022-12-31`, rows per symbol 2014, `close_field` =
  `adj_close mapped to close`, gaps note; `source_context_citation_only`
  = Moskowitz, Ouellette & Pedersen (2012), Time series momentum, JFE,
  DOI 10.1016/j.jfineco.2011.11.003, citation-only (no full text fetched
  or reproduced); `specification` = CANDIDATE_SPEC. Prompt sha256 is
  recorded in evidence before dispatch.
- **Bounds:** <=6 upstream dispatches counted at dispatch, >=20 s spacing
  between dispatches (enforced in shared pacing), retries 0, max 2
  sequential Hermes legs (leg 2 only if leg 1 produced no artifact and
  dispatch headroom >= 3 remains), <=240 s Hermes wall per leg, CPU-only
  serial env (`CUDA_VISIBLE_DEVICES=""`, `OMP/MKL/OPENBLAS_NUM_THREADS=1`,
  `nice -n 15`), endpoint and relay killed between legs, port 4000
  verified free. Stop immediately on upstream 429/quota and record
  honestly. $0 verified after every leg (billed and estimated cost sums
  exactly 0; nonzero cost is a priced abort with evidence retained).

## Gate (verbatim from qualified-panel harness)

Scoring rule and gate are copied verbatim from
`scripts/run_i6_qualreplay.py` (I6-QUALREPLAY #447), the harness already
run on this sealed panel:

```python
def _hit_rate(source: str, series: dict) -> tuple[str, int, int]:
    """Exact bounded-cycle rule: sign vs next-bar (close - open), zeros skipped."""
    values = dsl.evaluate(dsl.parse(source), series).values
    correct = total = 0
    for i in range(len(values) - 1):
        nxt = series["close"][i + 1] - series["open"][i + 1]
        if values[i] == 0 or nxt == 0:
            continue
        total += 1
        correct += int((values[i] > 0) == (nxt > 0))
    return (f"{correct / total:.4f}" if total else "0.0000"), correct, total
```

```python
approved = float(rate) > float(baseline_rate) and float(rate) >= 0.6
```

- Candidate `values[i]` = the Hermes candidate `score(series, calendar,
  idx=i)` evaluated **only inside the no-network bwrap sandbox** on a
  PIT-sliced payload (`calendar[:i+1]`, series restricted to dates
  `<= calendar[i]`, `idx = len(calendar)-1` so no row beyond the decision
  bar exists). Host-side the candidate is AST-validated with the
  demonstrator validator and **never executed**. Bars where the candidate
  returns `None` are not predictions and are excluded from
  `correct/total`; zero scores are skipped per the verbatim rule.
- `baseline_rate` = the same `_hit_rate` on the bounded-cycle momentum DSL
  `{"op": "ts_delta", "args": [{"field": "close"}, {"field": "open"}]}`
  for the same symbol with `close := adj_close` (expected values from
  #447: SPY 0.4917, TLT 0.5093; runner asserts equality fail-closed).
- Gate is applied **per symbol** verbatim. Candidate-level verdict:
  **ACCEPTED iff `approved` on BOTH SPY and TLT** (no cherry-picking one
  symbol); otherwise **REJECTED**.

## Expected outcome statement

**Expected: REJECTED.** The mom/vol sign on SPY/TLT daily bars is expected
not to reach the >=0.6 hit-rate floor or to beat the momentum baseline on
both symbols. Either outcome counts as evidence: if ACCEPTED, the shared
registry then holds an accepted+rejected pair alongside I6-QUALREPLAY
#447's rejects; if REJECTED, one more rejected upstream-Hermes outcome is
persisted and the accepted+rejected pair remains unmet. No outcome will be
forced, tuned, or re-run.

## Persistence and restart plan

- I6-QUALREPLAY #447's state (`var/i6-qualreplay/`, gitignored) was not
  retained on disk after its worktree was removed. Because
  `scripts/run_i6_qualreplay.py` is deterministic (hash-pinned panel,
  fixed ids/timestamps), it is re-executed **before** this slice's
  dispatch with `--state-dir var/i6-hermescand` to reconstruct the same
  rejected experiments in the shared registry; the runner asserts all
  four #447 experiment ids/statuses from
  `docs/evidence/i6-qualreplay-result-2026-12-30.json` exist and are
  `rejected` before dispatch, failing closed otherwise.
- This slice persists its outcome **regardless** (accept or reject,
  including Hermes failure) to the existing `ResearchRegistry`
  (`var/i6-hermescand/research.sqlite3`, `var/` gitignored; no new store):
  HypothesisCard (citation-only source + panel metadata),
  CandidateFactorArtifact (Hermes source sha256 + lineage),
  ExperimentArtifact (per-symbol metrics, panel hashes, route/dispatch
  bounds), ValidationReport (gate verdict per symbol, approved =
  candidate-level verdict). Deterministic ids under
  `uuid5(NAMESPACE_URL, "i6-hermescand-v1:...")` so reruns are idempotent.
- Retrieval proof after restart: a fresh Python process opens the same
  registry and reads back #447's reject(s) and this slice's outcome by id
  and status; counts and retrieved statuses are recorded in evidence.
- No trading authority, no venue, no promotion (Research Brain research
  artifacts only).
