# I6-QUALREPLAY — bounded I6 cycle rescored on qualified panel (2026-12-30)

Inventory item `I6-QUALREPLAY` (roadmap gaps inventory rank 11):
"Qualified-snapshot replay in the bounded I6 cycle
(`research.replay` momentum exposures for market snapshots)" — next step:
"One slice: score the existing bounded-cycle candidates on a qualified
snapshot panel instead of the labeled synthetic fixture; registry assert
both outcomes." Roadmap I6 bounded-cycle evidence states the bounded
cycle (`tests/native_delivery/test_i6_research_brain.py`) scored two DSL
candidates on a labeled synthetic fixture and that the shared
`research.replay` momentum exposure replay on a market snapshot remained
undemonstrated. This slice closes exactly that gap; it does not claim
I6 PASS.

## Preregistered rescore spec (fixed BEFORE the run; single run, no sweep)

Written before any scoring and implemented verbatim by
`scripts/run_i6_qualreplay.py`:

- **Panel (qualified panel that exists):** private frozen snapshot
  `etf-daily-2015-2025-v1` (I5-BARS manifest #425,
  `docs/evidence/i5-bars-aapl-spy-tlt-manifest-2026-12-29.json`).
  Runner verifies streaming sha256 of `bars.json` ==
  `86183246194fb71274114b5ef98fe713963ffd98825ceb0592ac06a3af1231e3`
  and fails closed on mismatch. Symbols: **SPY, TLT only**.
  **AAPL bars gap G1 is named, not filled**: no AAPL bars exist on disk
  (I5-BARS), so no AAPL leg is fabricated or fetched. Inherited gaps
  G2–G7 from the I5-BARS manifest apply unchanged (no 2026 bars, no
  per-bar PIT timestamps, no stored exchange calendar, single
  publisher, no unadjusted close, private bytes only).
- **Seal:** scoring uses only bars with `date <= 2022-12-31`. The
  runner writes a sealed truncated snapshot under its state dir and
  scores only that; 2023+ bars (the replay holdout years) are never
  scored. The full-file hash above is provenance verification only.
- **Candidate set A — the existing bounded-cycle candidates, exact:**
  the two DSL sources from `test_i6_research_brain.py`:
  mean-reversion `neg(ts_delta(close,open))` and momentum baseline
  `ts_delta(close,open)`, per symbol, with the labelled mapping
  `close := adj_close` (snapshot stores no `close`; `adj_close` is the
  price series `research.replay` itself uses) and `open := open`.
  Scoring rule is the bounded cycle's exact `_hit_rate`: sign of the
  DSL value at bar *i* vs sign of `close[i+1] - open[i+1]`, zero
  slots skipped. Gate is the bounded cycle's exact gate: approved iff
  `hit_rate > baseline_hit_rate` (momentum candidate, same symbol)
  **and** `hit_rate >= 0.6`. Both candidates × both symbols are
  persisted to the existing `ResearchRegistry` (factor + experiment +
  validation, deterministic ids, no new store) and both outcomes are
  asserted retrievable by id plus a fresh registry read. Whatever the
  gate returns on real data is the result — no threshold tuning.
- **Candidate set B — `research.replay` momentum exposure (roadmap
  L327 parenthetical):** `run_replay` with the preregistered
  tsmom-252b-sign-v1 policy (`tsmom-sign-only-v1`, sign-only, 252-bar
  formation / 21-bar holding, pinned per-symbol costs) on the same
  sealed snapshot with `require_all_windows=False` (holdout
  deliberately sealed out; screen 2015–2019 and validation 2020–2022
  must both be present, enforced inside `require_window_embargo`).
  Persisted by the existing replay machinery itself.
- **Bounds:** one invocation, CPU-only serial env, no network, no
  fetch, no sweep, no orders, no promotion. State under
  `var/i6-qualreplay/` (gitignored), never `var/advisorai/`.

## Results

Single preregistered run executed 2026-12-30 (CPU-only serial env,
~10 s) on commit `e2b1782`; machine result in
`i6-qualreplay-result-2026-12-30.json` (same directory). Full-file
sha256 verified == `86183246…1e3`; sealed snapshot (≤2022-12-31)
sha256 `61d9d7e8…0539`, 2,014 bars per symbol. Registry (existing
`ResearchRegistry`, state `var/i6-qualreplay/research.sqlite3`):
6 factors / 6 experiments / 6 validations; both pair candidates ×
both symbols asserted retrievable by id on a fresh registry read.

**Bounded-cycle pair rescored on the qualified panel — both rejected
on both symbols** (exact synthetic-fixture gate, no tuning):

| symbol | candidate | hit rate | baseline (momentum) | correct/predictions | outcome |
|---|---|---|---|---|---|
| SPY | meanrev (synthetic "accepted") | 0.5083 | 0.4917 | 1009/1985 | REJECTED (< 0.6) |
| SPY | momentum (synthetic "rejected" baseline) | 0.4917 | 0.4917 | 976/1985 | REJECTED |
| TLT | meanrev | 0.4907 | 0.5093 | 975/1987 | REJECTED |
| TLT | momentum | 0.5093 | 0.5093 | 1012/1987 | REJECTED |

The synthetic-fixture accepted pattern does not transfer to the
qualified SPY/TLT panel at the preregistered gate; neither outcome
was forced. Both outcomes are persisted and retrievable; no approved
candidate and no promotion.

**`research.replay` momentum exposure on the sealed panel**
(screen 2015–2019 + validation 2020–2022 only; holdout sealed out,
84 month-end observations per symbol, net vs buy-and-hold baseline):

| symbol | net bps | baseline bps | dir. accuracy | screen net/base | validation net/base |
|---|---|---|---|---|---|
| SPY | 1906.18 | 8009.02 | 0.6190 | 1176.05 / 4845.06 (49 obs) | 730.13 / 3163.96 (35 obs) |
| TLT | 614.94 | −994.62 | 0.4167 | −1616.39 / 2901.22 (49 obs) | 2231.34 / −3895.84 (35 obs) |

No per-exposure failures. Replay validations are research
measurements only (`approved=False` by construction in `run_replay`);
the SPY exposure trails buy-and-hold and the TLT screen is negative —
reported as obtained, no sweep or tuning followed.

## Not claimed

I6 PASS, I5 PASS, qualified/PIT-complete bars, AAPL bars, 2026
coverage, any trading authority or promotion.
