# Deterministic v2 Feature Sweep — Evidence (2026-12-29 preregistration)

Machine record: `deterministic-feature-sweep-2026-12-29.json` (same dir). Preregistration: `docs/plans/deterministic-feature-sweep-preregistration-2026-12-29.md` (committed before any trial; in HEAD at run start `655ed2d43a17…`).

**Scope: exploratory-dev only (≤2022), survivorship-labelled. No promotion authority; `keep` below is the declarative `decide_verdict` reporting label only. 0 LLM calls; CPU-only serial.**

## Ranked results — all 13 frozen specs (no cherry-picking)

| Rank | Spec | Family | Mean IC | Pooled net % | EW net % | Net−EW % | Fold wins | Turnover (1-way) | Max DD % | Verdict |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | `rev5_volfilter` | reversal + vol filter | 0.0162 | 350.77 | 281.36 | 69.40 | 4/7 | 283.500 | -33.97 | discard |
| 2 | `rtv_mom126_21_rv20` | reward-to-vol | 0.0083 | 379.61 | 281.36 | 98.25 | 5/7 | 74.550 | -32.28 | discard |
| 3 | `liq_mom126_21_shrink` | liquidity-conditioned momentum | 0.0081 | 314.70 | 281.36 | 33.34 | 5/7 | 61.200 | -30.99 | discard |
| 4 | `rtv_mom63_5_rv20` | reward-to-vol | 0.0060 | 329.13 | 281.36 | 47.77 | 3/7 | 86.750 | -29.63 | discard |
| 5 | `volint_mom63_voltrend` | volume interaction | 0.0055 | 365.36 | 281.36 | 84.00 | 4/7 | 84.650 | -38.83 | discard |
| 6 | `liq_mom63_5_shrink` | liquidity-conditioned momentum | 0.0022 | 229.29 | 281.36 | -52.07 | 2/7 | 80.300 | -36.79 | discard |
| 7 | `rev1_volfilter` | reversal + vol filter | 0.0021 | 412.73 | 281.36 | 131.37 | 4/7 | 284.000 | -32.75 | discard |
| 8 | `vsm_mom10_rv20` | vol-scaled momentum / reward-to-vol | -0.0058 | 195.06 | 281.36 | -86.31 | 2/7 | 198.750 | -24.82 | discard |
| 9 | `vsm_mom21_rv20` | vol-scaled momentum / reward-to-vol | -0.0065 | 234.72 | 281.36 | -46.65 | 3/7 | 140.550 | -25.57 | discard |
| 10 | `lv_rv20` | low-vol | -0.0103 | 145.09 | 281.36 | -136.28 | 1/7 | 74.050 | -22.35 | discard |
| 11 | `lv_rv60` | low-vol | -0.0130 | 167.78 | 281.36 | -113.58 | 2/7 | 31.900 | -21.76 | discard |
| 12 | `lv_rv10` | low-vol | -0.0131 | 132.02 | 281.36 | -149.35 | 1/7 | 128.150 | -23.77 | discard |
| 13 | `liq_rank_product` | liquidity x momentum interaction | -0.0208 | 179.15 | 281.36 | -102.21 | 2/7 | 61.950 | -40.88 | discard |

Baseline incumbent `mom12_1` (re-evaluated, identical harness): mean IC 0.0178, pooled net 417.42%, EW pooled net 281.36%, fold wins 5/7, turnover 42.100, max DD -34.84%.

## Best-spec verdict (honest)

Best by pooled IC is `rev5_volfilter` (rev(5,t) if rank20_vol(t)<2/3 else 0.25*rev(5,t); mean IC 0.0162 vs incumbent 0.0178 and adjusted floor 0.0420 at trial 12; pooled net 350.77% vs EW 281.36%; fold wins 4/7). Declarative verdict: **discard**; failed: ic_below_adjusted_min:0.016206590872238004<0.0420; ic_below_incumbent_plus_min_delta:0.016206590872238004<0.0228.

This clears (or fails) only the frozen reporting thresholds on survivorship-conditioned dev data. It is **not** a promotion, admission, or readiness claim of any kind.

## Regime splits — top 3 by mean IC

| Spec | Regime | Years | Mean IC | Pooled net % | EW net % | Fold wins | Turnover | Max DD % |
|---|---|---|---|---|---|---|---|---|
| `rev5_volfilter` (rank 1) | le2019 | 2016–2019 | 0.0258 | 147.63 | 147.39 | 2/4 | 160.200 | -19.73 |
| `rev5_volfilter` (rank 1) | 2020 | 2020–2020 | 0.0281 | 64.60 | 44.70 | 1/1 | 40.950 | -33.97 |
| `rev5_volfilter` (rank 1) | ge2021 | 2021–2022 | -0.0096 | 8.46 | 8.12 | 1/2 | 80.150 | -28.82 |
| `rtv_mom126_21_rv20` (rank 2) | le2019 | 2016–2019 | 0.0134 | 173.60 | 147.39 | 3/4 | 44.000 | -17.78 |
| `rtv_mom126_21_rv20` (rank 2) | 2020 | 2020–2020 | 0.0144 | 55.32 | 44.70 | 1/1 | 9.950 | -32.28 |
| `rtv_mom126_21_rv20` (rank 2) | ge2021 | 2021–2022 | -0.0018 | 11.54 | 8.12 | 1/2 | 20.850 | -24.01 |
| `liq_mom126_21_shrink` (rank 3) | le2019 | 2016–2019 | 0.0081 | 152.29 | 147.39 | 3/4 | 35.450 | -18.86 |
| `liq_mom126_21_shrink` (rank 3) | 2020 | 2020–2020 | 0.0229 | 52.88 | 44.70 | 1/1 | 8.000 | -30.99 |
| `liq_mom126_21_shrink` (rank 3) | ge2021 | 2021–2022 | 0.0046 | 7.32 | 8.12 | 1/2 | 18.100 | -29.18 |

## Reproducibility & method

- `results_sha256` (canonical specs + incumbent + regimes payload): `2110901da9539c47fe9cdc5f36d9c0150a76e6b58afa2afd8cd490186bb1af0b`.
- Rerun check: second run reproduced sha `2110901da9539c47fe9cdc5f36d9c0150a76e6b58afa2afd8cd490186bb1af0b` — match=True (identical).
- Scores computed in-process from v2 `FeatureFrame` fields at signal dates (`build_feature_frame`, `rolling_std_causal`, `cross_sectional_pct_ranks`); all inputs trailing-only (PIT). Metrics via frozen #276 `evaluate_scores`; labels via `decide_verdict` (floor IC adj = 0.03 + 0.001×trial_index, incumbent + 0.005, pooled net > EW, ≥4 fold wins).
- Data: 105 symbols, 3272 dev calendar days to 2022-12-30 (2023+ sealed), manifest verified (632 files).
- Promoted: false. LLM calls: 0.
