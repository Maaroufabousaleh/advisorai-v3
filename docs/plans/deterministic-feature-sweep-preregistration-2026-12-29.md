# Deterministic v2 Feature Sweep — Preregistration (2026-12-29)

Status: **preregistered before any trial**. This document is committed
before the sweep executes; its commit predates every result it
governs (the runner refuses unless this file is in HEAD, the
campaign 1–4 pattern). A change to any term below is a new
preregistration.

Scope label: **exploratory-dev only, survivorship-labelled**. The
provider universe is the frozen #262/#276 snapshot (survivorship
conditioned); dev verdicts here never generalise to a live universe
and carry **no promotion authority**. `decide_verdict` "keep" below
is a reporting label against the frozen thresholds only; nothing is
promoted, admitted, or traded, regardless of outcome.

## Question

On the v2 `FeatureFrame` contract (#330, merged), evaluated on dev
bars ≤2022 through the existing autoresearch evaluator, does any
member of a small frozen deterministic grid (no LLM) clear the
campaign decide thresholds against the `mom12_1` incumbent and EW
buy-and-hold? All grid members are reported; no cherry-picking.

## Frozen contract

- Runner: `scripts/run_deterministic_feature_sweep.py` (committed
  with the evidence; refuses unless this preregistration is in HEAD
  and `ADVISORAI_RUN_DET_SWEEP=1`). CPU-only, serial, single-threaded
  env (`CUDA_VISIBLE_DEVICES=""`, `OMP_NUM_THREADS=1`,
  `MKL_NUM_THREADS=1`, `nice -n 15`); no GPU, no network, no model
  calls (0 LLM calls by construction).
- Campaign spec: `CampaignSpec(campaign_id=
  "det-sweep-2026-12-29", feature_contract_version=2,
  incumbent_name="mom12_1", dev_years=2016..2022,
  window_end="2022-12-31", top_k=20, trial_budget=13,
  call_budget=13, seeds=(12345,), ic_min=0.03,
  ic_tightening_per_trial=0.001, min_delta=0.005, min_fold_wins=4)`.
  Bars truncated to `window_end` before any read/scoring (2023+
  sealed; runner asserts `max_date <= 2022-12-31`).
- Data: qlib universe provider snapshot, manifest
  `docs/evidence/qlib-universe-manifest-rebuilt-2026-12-13.json`
  verified fail-closed before any price read (campaign-3 pattern).
  Refuses if the provider carries no volume series.
- Evaluation: the frozen #276 harness via `evaluate_scores`
  (imported, never copied) — pooled IC (Spearman, weekly signal
  dates, next-open execution, 5 bps/unit costs, Top20 EW), pooled
  net vs EW/SPY buy-and-hold, per-fold wins vs EW, one-way turnover,
  max drawdown. Incumbent re-evaluated via `evaluate_incumbent`.
- Decide reporting: `decide_verdict` with the frozen thresholds
  above; `trials_attempted` = the spec's 0-based index in the frozen
  grid order below, so the adjusted IC floor is
  `0.03 + 0.001 × index`. Declarative only (see scope label).

## Feature definitions (all causal, PIT)

Built once from `build_feature_frame(bars)` (v2: `close`, `volume`,
`dollar_volume = close × volume`, `log_return`,
`realized_vol_20`, `liquidity_20` = 20d mean dollar volume,
per-date cross-sectional pct ranks in `[0,1]`). Derived here, all
trailing-only at decision index `t` (same-date cross-section only):

- `rvW(t)`: `rolling_std_causal(log_return, window=W, min_periods=W)`
  — sample std (ddof=1) of log returns over rows `[t−W+1, t]`;
  `None` unless ≥W non-`None` values in window. `rv20` is the
  frame's own `realized_vol_20` field (identical construction).
- `rankW_vol(t)`: cross-sectional pct rank of `rvW` at `t`
  (`cross_sectional_pct_ranks`); `liq_rank(t)` =
  `ranks["liquidity_20"]` from the frame.
- `mom(skip, lb, t) = close[t−skip]/close[t−lb] − 1`; `None` if
  `t < lb` or either close missing/non-finite/≤0.
  `rev(k, t) = −(close[t]/close[t−k] − 1)`; `None` likewise.
- `liq20(t)` = frame `liquidity_20`; volume trend
  `Vt(t) = liq20(t)/liq20(t−20)`.

Scores are computed in-process from these frame fields at signal
dates only (the frozen formulas themselves are the candidates; no
untrusted code is executed, so no sandbox path is used). Every
input at `t` uses rows `≤ t`; appending future bars cannot change
any score (v2 PIT property, unit-tested upstream in #330).

## Frozen grid — exactly 13 specs (≤14), in trial order

| # | ID | Family | Frozen formula (score at `t`; `None` if any input `None`) |
|---|---|---|---|
| 0 | `lv_rv10` | low-vol | `−rank10_vol(t)` |
| 1 | `lv_rv20` | low-vol | `−rank20_vol(t)` (rank of frame `realized_vol_20`) |
| 2 | `lv_rv60` | low-vol | `−rank60_vol(t)` |
| 3 | `liq_mom63_5_shrink` | liquidity-conditioned momentum | `mom(5,63,t) × 0.25` if `liq_rank(t) < 1/3` else `mom(5,63,t)` |
| 4 | `liq_mom126_21_shrink` | liquidity-conditioned momentum | `mom(21,126,t) × 0.25` if `liq_rank(t) < 1/3` else `mom(21,126,t)` |
| 5 | `liq_rank_product` | liquidity × momentum interaction | `rank_pct(mom(5,63,t)) × liq_rank(t)` (`rank_pct(mom)` = cross-sectional pct rank of `mom(5,63)` at `t`) |
| 6 | `volint_mom63_voltrend` | volume interaction | `mom(5,63,t) × min(Vt(t), 2.0)`; rising dollar-volume trend amplifies momentum (≤2×), falling dampens toward 0; sign preserved |
| 7 | `vsm_mom10_rv20` | vol-scaled momentum / reward-to-vol | `mom(0,10,t) / rv20(t)`; `None` if `rv20 ≤ 0` |
| 8 | `vsm_mom21_rv20` | vol-scaled momentum / reward-to-vol | `mom(0,21,t) / rv20(t)`; `None` if `rv20 ≤ 0` |
| 9 | `rtv_mom63_5_rv20` | reward-to-vol | `mom(5,63,t) / rv20(t)`; `None` if `rv20 ≤ 0` |
| 10 | `rtv_mom126_21_rv20` | reward-to-vol | `mom(21,126,t) / rv20(t)`; `None` if `rv20 ≤ 0` |
| 11 | `rev1_volfilter` | reversal + vol filter | `rev(1,t)` if `rank20_vol(t) < 2/3` else `0.25 × rev(1,t)` |
| 12 | `rev5_volfilter` | reversal + vol filter | `rev(5,t)` if `rank20_vol(t) < 2/3` else `0.25 × rev(5,t)` |

Baselines (not grid members):
- Incumbent `mom12_1` = `close[t−21]/close[t−252] − 1`, re-evaluated
  under the identical harness.
- EW buy-and-hold (and SPY) pooled net from the harness, per fold.

## Reporting (frozen)

- Ranked table of **all 13 specs** by pooled mean IC descending
  (`None` IC last, ties by pooled net descending), with pooled net
  vs EW, fold wins, turnover, drawdown, and the declarative
  `decide_verdict` label + reasons per spec. No hiding of losers.
- Regime splits for the top-3 by mean IC (campaign-3 regimes,
  identical `evaluate_scores`): `le2019` (2016–2019), `2020`,
  `ge2021` (2021–2022) — mean IC, pooled net vs EW, turnover,
  drawdown, fold wins per regime.
- Best-spec honest verdict against the frozen thresholds +
  incumbent delta; if none clears, say so plainly.
- Reproducibility: the runner records `results_sha256` over the
  canonical (specs + incumbent metrics) payload; the sweep is run
  twice and the second run must reproduce the identical hash
  (asserted in-runner via `--rerun-of-sha256`), recorded in the
  evidence. Wall-clock/timestamps are excluded from the hash.
- Evidence: `docs/evidence/deterministic-feature-sweep-2026-12-29.json`
  (machine record) + `.md` (ranked table, verdict, regimes).
  Failures per spec are recorded, never hidden.
