# mom12-1 regime/cost diagnostics — results (2026-12-11)

**Preregistration:** `mom12-1-regime-diagnostics-preregistration-2026-12-11.md`,
committed `3bba471` before any run; deviation D1 (pre-results runner
bug, no evidence written) logged there.
**Runner:** `scripts/run_mom12_regime_diagnostics.py` (imports the #276
runner by module load; the only #276 change is a backward-compatible
`cost_bps` parameter on `run_segment`, defaulting to 5 bps).
**Tests:** `tests/native_delivery/test_mom12_regime_diagnostics.py`
(7 new) + `test_simple_baselines.py` (8) — 15 passed.

**EXPLORATORY — pure diagnostics, no gate re-evaluation.** mom12-1
already **FAILED the #276 preregistered gate** (pooled IC +0.0179 <
0.02, NR-2026-12-11-10 in the #276 results). Nothing below is a gate
pass, a promotion argument, or a new signal. Any follow-up requires a
fresh preregistration on untouched data. Development folds 2016–2022
only; 2023+ untouched; 105 present-day tickers, HIGH survivorship
bias (carried from #262/#276).

## Reproduction check (fail-closed sanity, passed)

Same rebuilt provider as #276, all 632 files verified against
`qlib-universe-manifest-rebuilt-2026-12-11.json`: pooled IC
+0.0179, net at 5 bps +417.42%, gross +439.67%, cost 421.0 bps,
one-way turnover 42.10, 363 intervals, span 2016-01-11–2022-12-27 —
exact #276 reproduction. Per-fold 5-bps nets also match #276.

## Q1. Regime-conditional rank IC (pooled mean of weekly ICs)

Regime at signal date from SPY closes, past-only: trend =
`close[t]/close[t−63]−1` (up if > 0); vol63 terciles by thresholds
fixed from pre-2016 SPY vol63 (n=1,455 obs): low ≤ 0.732%, mid
≤ 0.887%, high above (daily vol). 0 of 363 intervals regime-missing.
Weekly-IC std is 0.25–0.33 in every large cell — cell means are small
relative to dispersion; no significance claim is made.

| Cell | n | Mean IC | Median IC | Std IC |
|---|---|---|---|---|
| up \| low | 133 | +0.0533 | +0.0616 | 0.254 |
| up \| high | 86 | +0.0504 | +0.0304 | 0.328 |
| up \| mid | 44 | −0.0879 | −0.0916 | 0.280 |
| down \| high | 91 | −0.0099 | +0.0073 | 0.282 |
| down \| low | 6 | −0.0674 ⚠ small-n | −0.1086 | 0.214 |
| down \| mid | 3 | +0.0771 ⚠ small-n | +0.1187 | 0.143 |

Marginals: trend up +0.0287 (n=263) vs down −0.0107 (n=100);
vol low +0.0481 (n=139), mid −0.0774 (n=47), high +0.0194 (n=177).

Reading, recorded whichever way: (i) the sign split is the cleaner
pattern — positive pooled IC concentrates in SPY-uptrend intervals;
(ii) vol is **non-monotone** (mid is the worst tercile, low/high both
positive), so no vol-regime story survives as stated; (iii) pre-2016
tercile cuts partition the dev window very unevenly (down intervals
are 91/100 high-vol; only 47 mid intervals exist), so down×low/mid
cells are uninformative (flagged ⚠); (iv) regime composition is
confounded with calendar folds (Q4) — e.g. 2022 is mostly down|high
yet its fold IC is +0.0629. **These pockets are exploratory
description of a viewed dev window, not a conditional gate pass.**

## Q2. Cost sensitivity (pooled continuous, same weights)

| Flat cost | Net % | Gross % | Cost sum (bps) | Drag (pp) | Drag share of gross | Sharpe | MaxDD % |
|---|---|---|---|---|---|---|---|
| 0 bps | +439.67 | +439.67 | 0.0 | 0.00 | 0.0% | 1.028 | −34.81 |
| 5 bps | +417.42 | +439.67 | 421.0 | 22.25 | 5.1% | 1.006 | −34.84 |
| 15 bps | +375.62 | +439.67 | 1,263.0 | 64.05 | 14.6% | 0.961 | −34.90 |
| 30 bps | +319.15 | +439.67 | 2,526.0 | 120.51 | 27.4% | 0.894 | −34.99 |

Gross is identical across costs (weights unchanged). Pooled net stays
strongly positive even at 30 bps — cost level is not what fails this
signal in #276; the preregistered IC leg is. Per-fold nets at all
four costs are in the evidence JSON (e.g. 2021 turns −0.88% at
30 bps vs +2.91% at 5 bps; all other folds stay positive at 30 bps).

## Q3. Turnover decomposition (pooled)

One-way turnover **42.10** over 1,753 trading days (≈6.96 years) =
**6.05 per year annualised** (one-way = Σ½|Δw| incl. entry from
flat). At 5 bps: total cost 421.0 bps, drag 22.25 pp = **5.06% of
gross** (+439.67% → +417.42%). Turnover is roughly one full portfolio
rotation per weekly rebalance × ~6 years — moderate for weekly
Top-20, and the drag share grows linearly with the cost grid (Q2).

## Q4. Fold stability (extends #276 per-fold table)

| Fold | Mean IC | Sign | n IC | Nets 0/5/15/30 bps % | Dominant regime intervals |
|---|---|---|---|---|---|
| 2016 | −0.0233 | − | 52 | +24.84 / +24.03 / +22.44 / +20.09 | up\|low 15, up\|mid 16, down\|high 11 |
| 2017 | +0.0657 | + | 52 | +49.31 / +48.49 / +46.85 / +44.42 | up\|low 52 (all) |
| 2018 | +0.0250 | + | 52 | +5.21 / +4.70 / +3.69 / +2.19 | up\|low 20, down\|high 18 |
| 2019 | +0.0065 | + | 52 | +41.37 / +40.35 / +38.32 / +35.35 | up\|high 17, up\|low 15 |
| 2020 | +0.0230 | + | 53 | +65.54 / +64.54 / +62.56 / +59.63 | up\|high 31, down\|high 14 |
| 2021 | −0.0332 | − | 52 | +3.69 / +2.91 / +1.38 / −0.88 | up\|low 23, up\|high 16 |
| 2022 | +0.0629 | + | 50 | +13.42 / +12.64 / +11.11 / +8.85 | down\|high 41 |

IC sign is negative in 2/7 folds (2016, 2021) and ranges
−0.033…+0.066 — the pooled +0.0179 is an average of unstable folds,
not a steady edge. Regime composition by fold shows the confound in
Q1: 2017 is exclusively up|low (its +0.0657 fits the up|low pocket),
but 2022 is mostly down|high with IC +0.0629 while pooled down|high
is −0.0099, and 2021 is up-dominated yet negative. A regime filter
fit on this window would be fitting calendar folds.

## Notes

- **Verdict unchanged:** diagnostics describe *where* the failed
  #276 signal's dev IC sat; they do not rehabilitate it. Cost
  robustness (positive to 30 bps pooled) does not rescue the IC leg,
  and the favourable regime pockets are explicitly **exploratory** —
  selecting `up-trend only` or a vol tercile now, on this viewed
  window, would be tuning after the fact.
- **Provider provenance:** rebuilt #276 provider (read from the #276
  worktree; this worktree has no `artifacts/` copy), 632/632 files
  manifest-verified fail-closed before any metric. Evidence JSON
  (incl. per-fold cost grid and regime counts) written to the run
  workdir `/tmp/mom12-regime-diag-work/`; provider files stay
  outside git.
- **Superseded run:** D1 (fold-filter index bug) crashed before any
  output; only the deterministic rerun is reported.
