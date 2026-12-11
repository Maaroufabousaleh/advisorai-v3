# Qlib corrected experiment — results (2026-12-11)

Preregistration: `qlib-corrected-experiment-preregistration-2026-12-10.md`
(committed `aab8885` before any run; deviations D0/D1 logged there and
summarised below). Runner: `scripts/run_qlib_corrected_experiment.py` in
the pinned `/tmp/i7-clean` venv (qlib 0.9.7, LightGBM 4.7.0, sklearn
1.10.0, python 3.12.3; 739 MB pre-existing venv reused, not mutated).

**Window labelling:** 2016–2025 test folds are walk-forward *within
VIEWED data* (2010–2025). No untouched-test/holdout claim anywhere.
**Survivorship: HIGH** — 105 present-day tickers, 0 delisted, not
point-in-time membership (#262). Every level below (including
buy-and-hold EW +621%) is upward-biased as an ex-ante claim; only the
relative ordering of strategies sharing identical eligibility,
execution and costs is interpretable, and even that inherits the bias.

Setup as preregistered: provider manifest re-verified fail-closed
(**632/632 files sha256-match**); Alpha158 over 105 instruments;
horizon label `Ref($open,-6)/Ref($open,-1)-1` (alignment spot-check vs
provider opens: max abs diff 5.9e-8); yearly expanding folds 2016–2025
with ≥6-trading-day purge; weekly signals (last trading day of week),
execution next open, held open-to-open; flat 5 bps/unit/asset;
compounded accounting. 519 intervals, span 2016-01-11–2025-12-29,
10/10 folds completed, no fold failures, elapsed ~56 s (correcting
run); 2016-fold determinism refit max prediction diff = **0.0**.

## Deviation D1 — first completed run SUPERSEDED (buggy timing)

The first completed run had an execution-day off-by-one in
`run_strategy`: weights updated at execution day *i* were applied to
the *pre-execution* return [open(i−1), open(i)) (every rebalance one
day early — Friday-close signals effectively earning Friday's own
move), and the loop skipped the first execution day, leaving
buy-and-hold EW at 0.00%. Buggy results were: LGBM net −79.00%,
Ridge −43.71%, momentum +1573.11%, BH-EW 0.00%. These are **wrong and
superseded**; they are preserved in the workdir evidence copy and
quoted only here for the record. The fix (day *i* =
[open_i, open_{i+1}), cost+weights applied at open_i before that day's
return) was committed (`e86f0c8`) and the full experiment rerun.
**All numbers below are from the corrected rerun.** The size of the
D1 swing (e.g. LGBM −79% → +860%) is itself the audit-#259 suspect
(b) quantified at universe scale: boundary-day timing assignment is
~20% of holding days and close-based features correlate with the
signal day's own return.

## Corrected results (pooled 2016–2025 test folds, compounded)

| Strategy | Net % | Gross % | Sharpe | Sortino | MaxDD % | Cost Σbps | One-way turn (ann.) | Mean weekly IC |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Top20-LGBM eq | +860.49 | +1225.24 | 0.928 | 1.214 | −53.19 | 3218.0 | 321.8 (32.4×) | +0.0125 |
| Top20-LGBM vol | +751.55 | +1117.41 | 0.938 | 1.213 | −47.83 | 3573.0 | 357.3 (35.9×) | +0.0125 |
| Top20-Ridge eq | +941.81 | +1364.07 | 0.959 | 1.251 | −47.34 | 3401.5 | 340.2 (34.2×) | +0.0187 |
| Top20-Ridge vol | +789.42 | +1191.44 | 0.960 | 1.236 | −42.26 | 3728.0 | 372.8 (37.5×) | +0.0187 |
| Momentum-252 Top20 | +880.37 | +938.04 | 1.023 | 1.269 | −30.57 | 571.5 | 57.1 (5.7×) | +0.0070 |
| Buy-and-hold EW (95) | +621.21 | +621.57 | 1.156 | 1.422 | −31.80 | 5.0 | 0.5 (0.05×) | — |

BH-EW net of final exit cost: +620.85%. Mean eligible names per signal
≈101 (models) / 100 (momentum). Accounting note: daily equity uses
open-to-open daily-rebalanced-within-week compounding (weights reset
daily inside each weekly interval); interval realised returns for IC
are exact open-to-open buy-and-hold per name. CVXPY was not used
(preregistered reason: absent from the pinned venv); the inverse-vol
variants above are closed-form.

Per-fold LightGBM best iterations: 2016:6, 2017:16, 2018:16, 2019:5,
2020:3, 2021:45, 2022:23, 2023:3, 2024:70, 2025:3 (early stopping on the
prior-year valid fold; no fold hit the 1000-round cap). Weekly IC by
year stays in [−0.04, +0.07] for every strategy with no stable sign
pattern (e.g. LGBM: 2020 +0.047, 2022 −0.017, 2025 −0.014; momentum:
2017 +0.068, 2016/2021 −0.037) — pooled means are averages of noisy
years, not a persistent effect. Momentum's near-zero 5-day IC
(+0.0070) alongside its large compounded return is a horizon mismatch
in the metric, not a contradiction: it holds slow winners for months
(5.7× annual turnover vs ~32–37× for the models), so a 5-day IC does
not capture where its return comes from.

## Preregistered gate evaluation (§6: H1 IC>0.02 AND H2 beat both baselines)

- **Top20-LGBM:** H1 **FAIL** (IC +0.0125 < 0.02). H2 partial: beats
  BH-EW (+860.49 > +621.21) but **loses to momentum** (+860.49 <
  +880.37). Gate FAIL.
- **Top20-Ridge:** H1 **FAIL by 0.0013** (IC +0.0187 < 0.02). H2 PASS
  (+941.81 > momentum +880.37 and BH-EW +621.21). Gate requires both →
  **FAIL**. The threshold is applied as registered; no threshold
  shopping after the fact.
- **Vol-scaled variants:** strictly worse net than their equal-weight
  counterparts (LGBM −108.94 pp, Ridge −152.39 pp compounded) at higher
  cost — recorded as failures of the vol-scaling idea at this horizon.
- **Momentum-252 / BH-EW** are baselines, not candidates; their levels
  are survivorship-inflated (BH-EW holds 95 present-day survivors from
  2016). Momentum costs 571.5 bps Σ vs 3218–3728 bps for the models:
  the models' gross edge (+1225%/+1364% vs momentum gross +938%) is
  mostly consumed by weekly churn costs.

**No strategy meets the preregistered candidate gate.** All model
strategies are REJECTED FOR PROMOTION in this scope (negative-results
log NR-2026-12-10-05).

## Verdicts (framework vs strategy, separated)

- **Framework: PASS.** Real Qlib Alpha158 materialisation at
  105-asset scale over the manifest-verified provider, horizon-matched
  labels verified against provider opens, purge-correct walk-forward
  folds, deterministic refit (diff 0.0), 10/10 folds in ~56 s. The
  engine executes correctly; the D1 bug was in *this experiment's*
  accounting loop, caught by the BH-EW sanity check, not in Qlib.
- **Strategy: FAIL / rejected.** On a viewed, survivorship-biased
  universe, neither Alpha158 model clears the preregistered IC gate,
  LGBM also loses to the momentum baseline, and both pay ~6× momentum's
  costs for weekly churn. Even Ridge's headline +941.81% is a
  hindsight-universe artefact until proven on PIT constituents.
  Reopen requires: licensed point-in-time constituents incl. delisted
  names, a fresh preregistration, and forward (post-2025) paper
  evidence. The viewed window cannot reopen these candidates.

Reproduce:
`MLFLOW_DISABLE_AGENT_HINT=1 /tmp/i7-clean/bin/python scripts/run_qlib_corrected_experiment.py --provider-root /tmp/omp-qlib-universe/artifacts/qlib-universe --manifest docs/evidence/qlib-universe-manifest.json`
(aggregates only; provider read-only). Tests:
`tests/native_delivery/test_qlib_corrected_experiment.py` (8 deterministic).
