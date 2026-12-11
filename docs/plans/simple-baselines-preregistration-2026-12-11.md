# Simple baselines — preregistration (dated 2026-12-11)

**Status: REGISTERED BEFORE ANY RUN OF THIS EXPERIMENT.** No signal was
evaluated and no result below was computed before this document was
committed. Deviations, if any, are appended under "Deviations" (dated)
and affected results are labelled. Signals, folds, costs and the gate
may not be changed after seeing results.

**Scope:** research experiment only. No trading authority, no
promotion, no orders, no ML model of any kind. **No promotion
regardless of outcome** — even a gate pass earns only forward
(post-2025) paper evaluation under a new preregistration.

## 1. Prior evidence motivating this study

- #262 built universe v1: 105 present-day tickers, 2010-01-04–2025-12-31,
  **HIGH survivorship bias, 0 delisted, not point-in-time membership**
  (carried into §7). Provider stays outside git in
  `artifacts/qlib-universe/`; committed manifest
  `docs/evidence/qlib-universe-manifest.json` carries SHA-256 hashes.
- #263 (corrected Qlib experiment, viewed 2016–2025): no strategy
  passed its gate; momentum-252 baseline pooled IC +0.0070, compounded
  net +880.37% vs buy-and-hold EW +621.21% (NR-2026-12-10-05). The
  simple-baseline question — do textbook factor signals carry
  cross-sectional IC on this universe under identical accounting —
  was not answered signal-by-signal per fold.
- This run restricts evaluation to **2016–2022 development folds
  only**. **2023–2025 is declared CONSUMED/VIEWED** (used by #242,
  #259, #263, #264) and is not evaluated here. The untouched holdout
  is **post-2025**, for which no data exists yet; no holdout claim is
  made anywhere in this experiment.

## 2. Data (verified before use, read-only, fail-closed)

- Provider: `artifacts/qlib-universe/qlib_provider` (105 instruments,
  calendar 4,024 trading days 2010-01-04–2025-12-31), produced by the
  #262 builder `scripts/build_qlib_universe.py` on this branch's base.
- **Manifest verification (fail-closed):** the runner re-verifies
  every provider file's SHA-256 against the committed manifest
  (`docs/evidence/qlib-universe-manifest.json` at the base commit)
  before reading any price. Any missing file or hash mismatch stops
  the run with no results (a rebuild whose data differs from the
  committed manifest is a finding to report, not silently proceed on).
- Price basis (manifest `provider_price_basis`): open/high/low =
  Yahoo chart OHLC × dividend adj_factor (chart already
  split-adjusted), close = total-return `close_adj`, vwap = close_adj.
  Signals use provider **close** (total-return adjusted); execution
  and realised returns use provider **open** — adjustment-coherent,
  exactly as #263.
- No paid data purchases, no new sources. If the builder must be
  re-run to recreate the (gitignored) provider, that is a rebuild of
  the identical manifest dataset, not a new data route; hashes decide.

## 3. Signals (simple, defensible, no tuning — fixed here)

Signal date *t* = last trading day of each ISO week in the provider
calendar (the #263 `signal_dates` rule). All inputs are closes/opens
dated ≤ *t*; nothing dated after *t* enters a score.

| Signal | Score at *t* (higher = held) | Eligibility |
|---|---|---|
| (a) `mom12_1` | `close[t−21] / close[t−252] − 1` (12-1 momentum, recent month skipped) | finite closes at *t−21* and *t−252* |
| (b) `rev21` | `−(close[t] / close[t−21] − 1)` (21d short-term reversal) | finite closes at *t* and *t−21* |
| (c) `mom63` | `close[t] / close[t−63] − 1` (63d momentum) | finite closes at *t* and *t−63* |
| (d) `lowvol60` | `−vol60[t]`, where vol60 = std(ddof=1) of daily close returns over the trailing 60 trading days ending at *t* (inverse-volatility rank) | ≥55 daily returns in window (#263 `trailing_vol` rule) |

Common eligibility at *t*: finite score **and** finite provider opens
at both the execution date and the interval-end date (§4). No
eligibility rule uses future data.

## 4. Execution, label, accounting (identical to corrected #263)

- **Execution:** decision at signal close *t*; **execution at the next
  trading day's open**; holding interval runs open-to-open to the next
  rebalance's execution open (≈5 trading days, weekly rebalance).
- **Label / realised return:** `open[next_exec] / open[exec] − 1` —
  the horizon-consistent 5-day executable return. Rank IC is the
  Spearman correlation of score at *t* vs this realised return over
  eligible names at that signal.
- **Intervals** whose end-demanded open falls after 2022-12-31 are
  dropped (registered in advance; keeps evaluation strictly inside
  2016–2022).
- **Portfolio per signal:** Top-20 eligible names by score descending
  (ties by symbol ascending, #263 `topk_weights`), **equal-weight**
  (1/20 each; fewer if fewer eligible, flat if none).
- **Costs:** flat **5 bps per unit traded per asset** on `|Δweight|`
  at each execution, charged multiplicatively `(1−cost)·(1+gross)` —
  the #263 convention, unchanged.
- **Accounting:** compounded returns everywhere; day *i* =
  [open_i, open_{i+1}) with weights/cost applied at open_i before that
  day's return (the #263 D1-fixed convention). Daily marks
  open-to-open; missing opens forward-filled within a symbol's listed
  span only (never before first / after last listed bar).

## 5. Folds and baselines

- **Development folds:** yearly test folds Y ∈ {2016, …, 2022} (7
  folds), expanding-history by construction: no parameter is fit on
  any fold (scores are closed-form trailing formulas read at *t*
  only), so there is nothing to train/validate/purge; lookback data
  before each test year is history, never evaluation. An interval
  belongs to the fold of its signal year.
- **Per-fold accounting:** each fold is accounted as a stand-alone
  segment from flat at the fold's first execution open to the fold's
  last interval-end open (entry cost from flat charged), for the
  signal portfolios and both baselines identically.
- **Baselines (same folds, same segment accounting):**
  - **EW-universe buy-and-hold:** static equal weight over
    instruments with a finite open at the fold's first execution and
    at the fold's last interval-end (#263 rule), entry cost 5 bps;
    exit cost reported as a memo line only.
  - **SPY buy-and-hold:** 100% SPY over the same segment if its opens
    at both segment ends are finite (entry cost 5 bps; exit memo).
- **Pooled:** one continuous accounting run over all 2016–2022
  intervals (no fold resets) for each signal and baseline; pooled IC
  is the mean of all weekly ICs 2016–2022.

## 6. Metrics and gate (registered before running)

Per signal, per fold: mean weekly rank IC; Top20 equal-weight
compounded net %; EW-universe and SPY buy-and-hold compounded net %
(same fold); one-way turnover (Σ ½|Δw| incl. entry from flat) and
total cost in bps. Pooled per signal: mean rank IC, ICIR
(mean / std(ddof=1) of weekly ICs), compounded net %, turnover, cost
bps, plus both baselines pooled.

**Gate (per signal, applied exactly as registered): PASS iff pooled
rank IC ≥ 0.02 AND fold-segment compounded net beats the EW-universe
buy-and-hold net in a majority of folds (≥4 of 7).** SPY is reported
as a secondary reference and is not part of the gate. Anything else
is **REJECTED FOR PROMOTION in this scope** (and, if all four signals
reject, recorded in the negative-results log). Even a gate pass is
dev-fold evidence on a survivorship-biased, viewed universe only —
never promotion, never an untouched-test claim.

## 7. Data-quality section (reported with results, not used to edit)

- Coverage per ticker and per year from the provider itself: bars per
  ticker within its listed span vs provider-calendar days in span,
  missing-bar counts, and per-year eligible-name counts at signals.
- Survivorship statement carried from #262 unchanged: 105
  present-day tickers (incl. SPY/QQQ/TLT/GLD), **0 delisted**,
  constituents selected with hindsight, **HIGH residual bias** for
  long-horizon levels; only relative comparisons on identical
  eligibility/execution are interpretable. 2023–2025 remains
  CONSUMED/VIEWED; untouched holdout = post-2025 (no data yet).

## 8. Budget and stopping criteria

- One deterministic run; no hyperparameter search, no extra signals,
  no fold/window edits after results. Runner reads provider `.bin`
  series directly (numpy only; imports the #263 accounting helpers —
  no Qlib model fitting exists in this experiment).
- Fail-closed stops before any metric: manifest hash mismatch;
  <100 instruments in provider; SPY absent from provider.
- Any bug found after a first run is a logged deviation; affected
  results are rerun under a new dated heading, never overwritten
  silently (the #263 D1 precedent).

## Deviations

- **D1 (2026-12-11, pre-run data provenance; no metric computed yet):**
  the original gitignored provider under `/tmp/omp-qlib-universe/` no
  longer exists on this machine, so the provider was rebuilt with the
  unmodified #262 builder (`scripts/build_qlib_universe.py`, unchanged
  since `d62aeed`) into this worktree's `artifacts/qlib-universe/`.
  Verification against the committed manifest then **failed on price
  fields**: 385 of 632 provider files differ — exactly the
  open/high/low/close/vwap `.day.bin` files of 77 tickers (78 tickers'
  `close_adj` series hashes differ; one is absorbed by float32
  packing). Everything else is identical: 0 calendar/instrument/
  volume mismatches, 0 coverage, split-event, dividend-event,
  universe or download-failure differences; same 105 tickers and
  4,024-day calendar. Yahoo evidently revised dividend-adjusted
  closes between the committed build (2026-12-11T04:57Z) and this
  rebuild (2026-12-11T15:20Z): every differing file is a price field
  (volume untouched), and the only series-level hash that differs is
  `close_adj` — consistent with Yahoo revising dividend-adjusted
  closes, though raw-OHLC vs factor contributions cannot be separated
  without the lost original provider. Amendment (registered here
  before any run): the runner verifies the rebuilt provider
  fail-closed against the **rebuilt** manifest
  (`docs/evidence/qlib-universe-manifest-rebuilt-2026-12-11.json`,
  hashes/aggregates only, committed with the results); signals,
  folds, costs and gate are unchanged. Limitation carried into the
  results doc: price *levels* may differ from the #262/#263 provider
  by the adjustment revision; within-ticker returns (all any signal
  or accounting formula here uses) are affected only if Yahoo's
  per-day factors changed non-uniformly, which cannot be checked
  against the lost original provider and is therefore disclosed,
  not asserted away.
- **D2 (2026-12-11, runner serialization bug in first run):** the first
  run completed all accounting and printed pooled summary lines, then
  crashed writing evidence JSON (`TypeError`: numpy bool from the
  per-fold `beat_ew` comparison). No evidence file was written and no
  per-fold table exists from that run. Fix is serialization-only
  (explicit `float()`/`bool()` casts + `default=float`); signals,
  folds, costs and gate unchanged. The experiment was rerun in full
  deterministically; all reported results are from the rerun. The
  crashed run's printed pooled lines (all four signals gate=False)
  are superseded by the rerun's evidence.
- **D3 (2026-12-11, signal-date ordering bug found after rerun;
  superseded runs recorded):** the first full rerun's per-fold table
  showed entry-only costs (5.0 bps, one-way turnover 0.5) for every
  signal in folds 2018 and 2019 — impossible for weekly rebalancing.
  Root cause: the reused #263 `signal_dates` groups by (calendar
  year, ISO week) and sorts by that key, so 2018-12-31 (ISO
  2019-W01) sorts to the start of the 2018 block and the
  Jan/Dec W01 dates of 2019 merge into one group (2019-01-04 signal
  lost; backward intervals with end before execution). Fix: this
  runner groups by ISO (year, week) and sorts chronologically —
  the preregistered "last trading day of each ISO week" wording
  (§3), unchanged in intent. Signals, folds, costs and gate
  unchanged. Both prior runs (the D2-crashed run and the first full
  rerun, whose pooled lines were identical) are superseded in full
  by a deterministic rerun with the fix; only the rerun is reported.
  Note: the same helper was used by #263's pooled runs; that
  published result is not altered here, but its boundary-week
  intervals carry the same ordering defect.
