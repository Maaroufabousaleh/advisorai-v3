# I7-NAUTREPLAY — NautilusTrader replay of the locked Qlib Top20 signals (2026-12-29)

Inventory item `I7-NAUTREPLAY` (roadmap gaps inventory rank 10; roadmap
I7.1/I7.4 replay leg): replay the existing Qlib Top20-LGBM signals through
the pinned `BacktestEngine` as **plumbing-equivalence evidence only**. No
new strategy claim, no promotion implied, no venue, no credentials, no
orders outside the Nautilus simulated exchange. Runner:
`scripts/run_i7_nautilus_replay.py`; machine record:
`docs/evidence/i7-nautilus-replay-2026-12-29.json` (includes the full
close-marked daily NAV series).

## Environments (both pinned; neither venv has both packages)

- **Sidecar (signals):** `/tmp/omp-qlib-venv` was absent at start, so it
  was recreated exactly per the #375 recipe (recorded here as required):
  `uv venv --python 3.12` (CPython 3.12.3), `pyqlib==0.9.7 --no-deps`,
  then `lightgbm==4.7.0 pandas==3.0.5 numpy==2.5.1 scikit-learn==1.10.0
  scipy==1.18.0 joblib==1.6.0 filelock==4.4.2 ruamel.yaml==0.19.1
  fire==0.7.1 python-redis-lock==4.0.1 redis==8.1.0 loguru==0.8.0
  dill==0.4.1 pydantic-settings==2.14.2 mlflow==3.18.1 tqdm pyyaml`.
  Import smoke: qlib 0.9.7, LightGBM 4.7.0. Main lock untouched.
- **Replay (engine):** locked project venv, `nautilus_trader` **1.231.0**
  (the #419 pin; the runner fails closed on any other version).
- CPU-only serial throughout (`CUDA_VISIBLE_DEVICES=""`,
  `OMP/MKL/OPENBLAS_NUM_THREADS=1`, `nice -n 15`, LightGBM `n_jobs=1`).
  Sealed ≤2022-12-31 enforced by the frozen harness truncation (asserted
  in the runner before any engine bar is built).

## Commands

```bash
# 1. Regenerate the #375 signals identically (unchanged screen path)
/tmp/omp-qlib-venv/bin/python scripts/run_i7_nautilus_replay.py \
  --emit-scores --provider-root /home/maaro/omp-campaign3-data/qlib-universe \
  --manifest docs/evidence/qlib-universe-manifest-rebuilt-2026-12-13.json \
  --scores-out /tmp/i7nr-scores.json        # 52.4 s, 36,359 scores, 363 signals

# 2. Harness recompute + Nautilus replay (run twice internally)
PYTHONPATH=src .venv/bin/python scripts/run_i7_nautilus_replay.py \
  --replay --provider-root /home/maaro/omp-campaign3-data/qlib-universe \
  --manifest docs/evidence/qlib-universe-manifest-rebuilt-2026-12-13.json \
  --scores-in /tmp/i7nr-scores.json \
  --out docs/evidence/i7-nautilus-replay-2026-12-29.json
```

Engine setup mirrors the I1 precedent: `BacktestEngine` +
SimulatedExchange (NASDAQ, NETTING/CASH, `BestPriceFillModel`,
`bar_execution=True`), 5 bps taker fee on fill notional (the frozen
harness cost), starting cash $1,000,000, provider OHLCV bars at 2dp,
175,764 bars fed (2016-01-08..2022-12-30), zero synthesized OHLC bars.

## Equivalence table (engine vs frozen harness vs #375 record)

| Quantity | #375 sidecar record | Harness recomputed here | Nautilus engine |
|---|---|---|---|
| Mean weekly IC | +0.021545 | +0.021545 (exact) | n/a — see note |
| Pooled net (5 bps) | +354.61% | +354.61% (exact) | **+342.96%** (close-marked 2022-12-30) |
| Pooled gross | +466.71% | +466.71% | — (fees paid at fill; $700,898 total) |
| Max drawdown | −50.06% | −50.06% | −54.29% (close-marked NAV) |
| One-way turnover | 220.35 | 220.35 | 224.07 (NAV-normalized) |
| Fills | — | — | 11,624 (6,345 buys / 5,279 sells), 0 denied, 0 rejected |
| Terminal wealth ratio | — | 4.546× | 4.430× (0.974 of harness) |

IC agreement is exact by construction once the scores match: the
runner asserts `reproduces_375_mean_ic` and
`reproduces_375_pooled_net_pct` (both true to <1e-9/<1e-6) from the
**regenerated** scores — i.e. the sidecar regeneration is bit-equivalent
for eval purposes (fold best-iterations also match #375 exactly:
6/29/1/7/3/40/24). The engine leg therefore tests execution plumbing,
not the signal: identical Top20 target weights, executed by the real
upstream matching engine, land within **−11.64pp** of harness net on a
+354.61% base (terminal-wealth ratio 0.974). At the harness's own end
mark (2022-12-27, engine NAV close-marked that day $4,304,568) the gap
is −24.15pp (ratio 0.947); the final three days 12-27→12-30 contribute
the other +12.5pp. That end-date mismatch is itself one of the named
alignment diffs below, disclosed rather than smoothed over.

I1-style reconciliation asserts (all recorded in the JSON):
second-run fills economics identical, second-run final cash identical,
second-run denials identical (none), and cash rebuilt independently
from the fill list alone matches the strategy cash ledger to <1¢
($1,112.02 residual cash; 20 open positions marked in NAV, positions
not liquidated at end — matching the harness segment convention).

## Alignment diffs (named, quantified where measurable)

1. **Signal/exec time.** Harness: signal at ISO-week last trading day,
   execution at **next open**. Engine: daily bars only, so market
   orders fill at the **exec day's close** (BestPriceFillModel; probed
   directly — an order submitted on bar *D* fills at bar *D*'s close).
   Orders are submitted only after every instrument's bar for that date
   has processed, so all fills that day use that date's close uniformly
   (without this, later-processed symbols would fill off the prior
   day's stale close — verified in the probe). Fill vs harness exec
   open: mean abs **1.56%** per fill; signed means are mildly
   *favourable* to the engine (buys −0.105% vs open, sells +0.182%),
   so exec-price drift alone does not explain the residual gap — the
   dominant terms are the mark/boundary conventions (diff 5) and the
   churn path noise (mean-abs 1.56% × ~11.6k fills).
2. **Top20 construction.** Harness: fractional equal weights
   (1/20 of NAV per name, ties by symbol). Engine: **whole shares**
   (`Equity` lot_size=1; fractional quantities are silently denied —
   probed), sized as `floor(weight × NAVmarked-at-close / close)`.
   Rounding leaves residual cash (final $1,112 on $4.43M; intra-period
   drag small but nonzero). In 13 of 363 rebalances buy sizes were
   scaled down pro-rata to keep estimated cash ≥ estimated cost
   (recorded as `scaled_buy_rebalances`); zero orders were denied or
   rejected by the exchange.
3. **Eligibility lookahead (inherited, not introduced).** Both legs use
   the harness eligibility rule — a name enters that week's candidate
   set only if its open exists at both this exec and the *next* exec —
   so this replay does not tighten the harness's own construction.
   A causal-eligibility variant would be a different strategy input,
   out of scope for a plumbing slice.
4. **Missing bars.** Harness forward-fills opens within a symbol's
   listed span; the engine sees only real bars (no bar, no fill, no
   mark update that day). Provider OHLCV is complete for all 105
   symbols on their listed spans (0 synthesized bars), so this diff is
   confined to pre-IPO / suspended days.
5. **Marks and boundaries.** Harness returns are open-to-open between
   exec dates; engine NAV is close-marked daily and runs to
   2022-12-30, three calendar days past the harness's last interval
   end (2022-12-27). Per-year engine NAV returns are calendar-year
   close-to-close (2016 +30.57%, 2017 +38.05%, 2018 +9.73%, 2019
   +44.79%, 2020 +79.26%, 2021 +43.28%, 2022 −39.78%) and are **not**
   directly comparable to harness fold returns (exec-window segments:
   +38.56/+30.78/+9.51/+40.03/+99.78/+13.67/−27.89%) — boundary and
   mark diffs dominate the year-level gaps.
6. **Cost base.** Harness: 5 bps × |Δweight| levied before the exec
   day's return. Engine: 5 bps × traded notional at the fill close.
   NAV-normalized one-way turnover agrees closely (224.07 vs 220.35),
   so the fee drags are near-identical in aggregate ($700,898 paid
   over the run); remaining diff is price-base (close vs open) noise.
7. **Price quantization.** Engine bars/prices at 2dp (`price_increment`
   0.01) vs harness float opens; sub-cent names round, effect ≪ diff 1.
   Provider prices are used as-is (adjusted series, per #375 caveats:
   survivorship HIGH, 105 present-day tickers, `vwap := close_adj`).

## Verdict

**Plumbing equivalence demonstrated within quantified diffs.** The
regenerated #375 signals reproduce the harness record exactly; the
same Top20 weights executed through the pinned upstream
`BacktestEngine` produce 11,624 genuine fills, zero denials, exact
second-run determinism, and cash reconciled from fills alone, landing
at +342.96% net vs +354.61% harness (−11.64pp pooled; −24.15pp at the
harness end mark), with the gap attributable to the named
close-vs-next-open execution, whole-share construction, close marking
and end-boundary diffs above. This is evidence about the
signal→engine plumbing only. It does not rehabilitate the #375
strategy verdict (net trails the incumbent mom12_1, turnover 220,
2022 fold negative) and implies **no promotion**. I7 remains OPEN
(RD-Agent, TradingAgents, Optuna legs untouched).
