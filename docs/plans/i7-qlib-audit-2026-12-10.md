# I7 Qlib audit and corrected accounting (2026-12-10)

Audit of the PR #242 / I7 spike (`scripts/run_i7_qlib_benchmark.py`,
roadmap I7 evidence 2026-12-10). The original experiment and its recorded
results are preserved verbatim below as historical record; this memo is a
**new dated experiment** (same pinned configuration, same frozen snapshot,
predictions regenerated) that recomputes the suspect accounting paths on
those same predictions. Deviations from the original run: none to
handler/label/model configuration; the audit rerun additionally captures
predictions and model diagnostics the original run did not persist, and
adds compounded-accounting helpers (`evaluate_top1_compounded`,
`scripts/audit_i7_qlib_accounting.py`). The 2023–2025 window is **VIEWED**
data: this is a retrospective audit, no untouched-test claim is made.

Reproduction: pinned clean venv `/tmp/i7-clean` (pre-existing, reused;
739 MB measured at audit time), pyqlib 0.9.7 / mlflow 3.18.1 /
lightgbm 4.7.0 / pandas 3.0.5 / numpy 2.5.1, python 3.12.3. The audit
rerun reproduced the recorded aggregates bit-identically
(gross 4335.627934071717, costs 2272.0, net 2063.627934071701, turnover
505, IC mean 0.04, 750 obs). One stray non-pinned run under `/tmp`
(net +720.76 bps, IC 0.0133, turnover 583) differs and is not the
recorded configuration; determinism holds only under the pinned
single-thread config (roadmap already warns multithreaded LightGBM is
nondeterministic).

## Historical record (original #242 results, preserved verbatim)

Test window 2023-01-03–2025-12-30, 750 obs, costs SPY 4 / TLT 5 bps:
rank IC mean 0.040, hit-rate 46.67%; daily top-1 gross +4335.63 bps,
costs 2272.00 bps (505 turnover units), net +2063.63 bps (all arithmetic
sums); buy-and-hold SPY +8767.23 bps, TLT −256.31 bps; early stopping at
iteration 1. Verdict recorded: challenger not promoted.

## Per-suspect findings

### (a) Arithmetic-sum vs compounded returns — CONFIRMED (method mismatch), verdict unchanged vs SPY, worsens on correction

`evaluate_top1` sums daily bps (`gross += day_gross`, line 119;
`net += day_gross - day_cost`, line 120), while buy-and-hold is the
compounded endpoint ratio (line 130). The roadmap table therefore
compared an arithmetic sum to a compounded total.

Corrected like-for-like on the same predictions (costs multiplicative:
daily factor `(1−cost)·(1+gross)`):

| Series | Arithmetic Σ bps | Compounded bps |
|---|---:|---:|
| Top-1 gross | +4335.63 | +4863.31 |
| Top-1 net | +2063.63 | **+1841.30** |
| SPY buy-and-hold | +6646.25 | +8767.23 |
| TLT buy-and-hold | +77.00 | −256.31 |

The mixed comparison understated the SPY gap: compounded-vs-compounded
the strategy trails SPY buy-and-hold (net of entry+exit costs,
+8752.22 bps) by **6910.92 bps**, wider than the recorded mixed gap of
6703.60 bps. TLT's sign flips by method (+77.00 arithmetic vs −256.31
compounded), so the method matters for every comparison, but the
strategy-vs-TLT ordering is unchanged. Compounding does not rescue the
verdict; it widens the loss to SPY.

### (b) Execution timing / look-ahead — CONFIRMED optimistic close execution; REFUTED feature/label look-ahead; timing fix does not invert the verdict

Features are trailing-only (Alpha158 fields use `Ref(·, d≥0)`, trailing
means/maxima; qlib 0.9.7 `Alpha158DL`), the custom label
`Ref($close,-1)/$close-1` (line 156) aligns prediction date *t* with the
*t→t+1* return, and train/valid ends purge the 1-day label (last train
label realised 2019-12-31, valid samples start 2020-01-02; last valid
label realised 2022-12-30, test starts 2023-01-03). No cross-split
label leakage; `Alpha158` has no infer processors, so no fitted scaler
leaks either.

But the original evaluation trades **at close *t*** using features that
include close-*t* information (kbar/rolling features on `$close`,
`$volume`, `$vwap` at *t*) — a closing-price fill that cannot be
submitted with full close-*t* information. Timing-consistent variants
on the same predictions:

| Execution | Net arithmetic bps | Net compounded bps |
|---|---:|---:|
| Close *t* (original assumption) | +2063.63 | +1841.30 |
| Lag-1: decide *t*, trade close *t+1* | +1760.43 | +1550.01 |
| Next-open trade, open-to-open (749 d) | +3542.27 | +3727.16 |

The lag-1 haircut is −291.29 bps compounded. The next-open variant is
*higher* in this window (overnight/intraday decomposition) yet still
trails SPY open-to-open buy-and-hold over its window (+8663.58 bps
gross) by ~4936 bps compounded. Every executable timing loses to SPY
buy-and-hold: **the verdict is unchanged**, but the original timing is
not executable as stated and must not be reused.

### (c) Adjusted-close mixing with unadjusted OHLC — REFUTED (docstring was wrong, now corrected)

`close`/`vwap` are fed `adj_close` (lines 76–77) and OHLC as stored.
The snapshot's stored OHLC are adjustment-consistent with `adj_close`:
yearly mean `open/adj_close` is 0.99932–1.00078 (SPY) and 0.99937–1.00062
(TLT) in **every** year 2015–2025, `adj_close` lies inside [low, high]
on 2766/2766 bars for both symbols, and `open` inside [low, high]
everywhere. Had OHLC been unadjusted, the ratio would trend with the
cumulative adjustment factor instead of sitting at 1.000. The script
docstring's "raw open/high/low" claim (lines 14–17, now corrected) was
the error; the data fed to Alpha158 are coherent. Residual caveat:
the snapshot carries no raw-close field, so the adjustment factor
cannot be recomputed directly; evidence is internal consistency.

### (d) VWAP substitution — CONFIRMED substitution, REFUTED material impact

`vwap` is fed `adj_close` (line 77), so Alpha158's only vwap feature,
`VWAP0 = $vwap/$close` (qlib `Alpha158.get_feature_config`: price
windows `[0]`, features OPEN/HIGH/LOW/VWAP; loader expands it once), is
identically 1.0 — the **sole constant column of 158** in train, valid
and test feature matrices. A constant feature cannot split; the single
fitted tree's splits (e.g. WVMA5, ROC30, VSUMP60, MA20) never use it.
The experiment therefore did not test true-VWAP information (the
snapshot has no vwap field), but VWAP substitution cannot explain any
part of the recorded result.

### (e) Turnover / cost accounting — REFUTED arithmetic error; CONFIRMED definition caveat; costs deepen, do not cause, the shortfall

Turnover units (line 122) sum `|Δweight|` over both assets: entry
1 unit + each switch 2 units (sell + buy). Reconciliation is exact:
505 = 1 + 2×252 switches (126 SPY→TLT, 126 TLT→SPY), cost = 4 (entry
SPY) + 252×(4+5) = **2272.00 bps**. By the conventional one-way
definition turnover is 252.5 units — the recorded "505 turnover units"
is 2× that and should be quoted as such. Switch cost is a symmetric
9 bps in both directions (the two assets' rates), correctly applied.

Minor omissions, both immaterial against a ~6900 bps gap: no final
liquidation cost (last winner SPY; charging exit gives +1836.57 bps
compounded net, −4.73 bps), and buy-and-hold was quoted gross of costs
(SPY net of entry+exit +8752.22 bps, −15.01 bps vs gross). Additive vs
multiplicative cost compounding differs by 2.33 bps total. Cost drag
is material to the *strategy's own* net (2272 bps = 52% of arithmetic
gross) but gross compounded (+4863.31) already trails SPY buy-and-hold
by 3903.92 bps before costs.

### (f) 100% concentration — CONFIRMED material design flaw; does not explain the SPY shortfall

Top-1 holds 100% in one asset every day (SPY 435 d, TLT 315 d; mean run
3.43 d SPY / 2.50 d TLT, 253 runs). On 80/750 days predictions tie
exactly and `max()` (line 115) resolves every tie to SPY (first in
sorted order). On 188/750 days (25.1%) **both** predictions are
negative yet the strategy still goes 100% long the lesser loser.

Same-prediction counterfactuals (original timing, compounded net):
static 50/50 target weights **+3728.68 bps** (ann. vol 11.23%, max
drawdown −13.36%) vs top-1 +1841.30 bps (15.84%, −24.42%) — selection
adds gross value (+4863.31 vs +3734.86 gross compounded) but daily
flipping costs (2272.00 vs 4.50 bps) destroy it. Cash-when-both-negative
is *worse* (+1267.08 bps, costs 1868.00): negative predictions did not
mean negative next-day returns in this window (drift). Concentration
explains underperforming a static blend and the drawdown, but every
counterfactual still trails SPY buy-and-hold by >4900 bps.

### (g) Alpha158 on 2 assets — CONFIRMED degenerate (universe/handler mismatch, not engine failure)

- Rank IC per day is ternary {−1, 0, +1} (`spearman2`, line 85):
  350 positive / 320 negative / 80 tie days (all prediction ties, zero
  return ties). Hit-rate 350/750 = 46.67% < 50% while mean IC is
  +0.040 = (350−320)/750 — the positive mean is a tie-denominator
  artefact, exactly as the roadmap's "near zero" verdict states.
- Alpha158's default learn processor `CSZScoreNorm` on the label
  z-scores across instruments each day; with 2 assets the transformed
  train/valid labels are **exactly ±0.707107** (1257 of each sign in
  train, 755 in valid): the winner/loser *sign* only, return magnitude
  discarded, however large or small the daily gap.
- 2514 train rows are only 1257 independent days × 2 assets against
  158 features: a pooled two-series regression, not cross-sectional
  learning. Predictions take ≤31 distinct values per asset (one tree,
  `num_leaves=31`).

### (h) Early stopping / config limits — CONFIRMED stop at iteration 1; REFUTED config-cap causation

The script sets `lr=0.05, num_leaves=31`, seeds, `num_threads=1`
(lines 159–169) and neither stopping parameter: qlib `LGBModel`
defaults apply (`num_boost_round=1000`, `early_stopping_rounds=50`,
qlib/contrib/model/gbdt.py:19). Training ran 51 trees and truncated to
`best_iteration=1` (single tree; SPY predictions take 31 distinct
values). Valid L2 worsens from iteration 1 (0.50035) to ~51 (0.52157)
while train L2 falls (0.49411 → 0.28698): more trees strictly overfit.
The 1000-round cap never binds; removing early stopping would make
valid performance *worse*, not better. Bounded caveat: `lr`/`num_leaves`
were not tuned (no Optuna study yet), so this refutes "the cap caused
failure" for the tested configuration, not every possible configuration.

## Corrected totals (summary addendum)

Same predictions, original timing unless stated: arithmetic gross
+4335.63 / cost 2272.00 / net +2063.63 bps (historical, unchanged);
**compounded gross +4863.31 / net +1841.30 bps** (+1836.57 with final
exit). Like-for-like buy-and-hold: SPY arithmetic +6646.25, compounded
+8767.23 (net of entry+exit +8752.22); TLT arithmetic +77.00,
compounded −256.31 (net −266.05). Timing-consistent nets: lag-1 close
+1550.01 compounded; next-open open-to-open +3727.16 compounded
(vs SPY +8663.58 gross over that window). **No correction changes the
verdict: the strategy loses to SPY buy-and-hold under every accounting
and timing variant, by ≥4900 bps compounded.**

## Verdicts (framework vs strategy, separated)

- **Framework (Qlib integration): PASS as an engineering spike, not
  rejected.** Real provider conversion, Alpha158 handler and LightGBM
  train/predict executed; snapshot hash/counts fail closed; pinned-env
  reruns are bit-identical. This spike proves execution only — a
  2-asset universe cannot evidence ranking quality (§g), and no
  promotion-scale claim follows.
- **Strategy (2-asset daily top-1 Alpha158 + 1-tree LightGBM on
  SPY/TLT): REJECTED FOR PROMOTION** in the tested scope. It loses to
  SPY buy-and-hold gross and net under arithmetic, compounded,
  lagged-close and next-open accounting; its IC is a tie-artefact near
  zero; costs consume 52% of arithmetic gross. Reopen only on: a wide
  universe (dozens of names, so rank IC and CS-normalisation are
  meaningful), preregistered compounded accounting with next-open (or
  later) execution, walk-forward splits with horizon purging, and a
  fresh forward holdout — the viewed 2023–2025 window cannot reopen it.

Evidence: `scripts/audit_i7_qlib_accounting.py` (aggregate JSON to
--workdir only; private bars/predictions never enter the repo),
`bench.evaluate_top1_compounded` + tests in
`tests/native_delivery/test_i7_qlib.py`. Snapshot bars sha256
`86183246194fb712…1e3` (unchanged, local only).
