# Simple baselines — results (2026-12-11)

**Preregistration:** `simple-baselines-preregistration-2026-12-11.md`,
committed `87dbe1d` before any run; deviations D1 (`e241981`, pre-run
data provenance), D2 (`ca68c2a`, evidence-serialization crash) and D3
(`218d947`, chronological ISO-week signals) logged there and
superseded runs recorded, never overwritten silently.
**Runner:** `scripts/run_simple_baselines.py` (numpy only; imports the
corrected #263 accounting helpers). **Tests:**
`tests/native_delivery/test_simple_baselines.py` (8 passed).

**Scope reminder:** development folds 2016–2022 only. 2023–2025 is
CONSUMED/VIEWED and was not evaluated; untouched holdout = post-2025
(no data yet). No promotion regardless of outcome. Survivorship:
105 present-day tickers, 0 delisted, **HIGH residual bias**, not
point-in-time membership (carried from #262, §Data quality).

## Verdict

**All four signals FAIL the preregistered gate** (pooled rank
IC ≥ 0.02 AND majority-of-folds beat EW-universe buy-and-hold net)
and are **REJECTED FOR PROMOTION in this scope** (NR-2026-12-11-09).
Framework execution passed (manifest-verified provider, aligned
5-day open-to-open labels, deterministic reruns reproducing pooled
lines exactly); the strategies did not clear the gate. Closest is
12-1 momentum: it passes the fold-majority leg (5/7) but pooled IC
0.0179 < 0.02 fails the IC leg as registered.

## Pooled results (continuous 2016-01-11 → 2022-12-27, 363 weekly intervals)

| Signal | Mean rank IC | ICIR | Net % | Gross % | Cost bps | One-way TO | Sharpe | MaxDD % | Fold wins vs EW | Gate |
|---|---|---|---|---|---|---|---|---|---|---|
| mom12_1 | +0.0179 | +0.063 | +417.42 | +439.67 | 421.0 | 42.10 | 1.006 | −34.84 | 5/7 | **FAIL** (IC) |
| rev21 | +0.0087 | +0.039 | +288.00 | +343.30 | 1332.0 | 133.20 | 0.830 | −45.15 | 2/7 | **FAIL** (both) |
| mom63 | +0.0034 | +0.013 | +348.65 | +384.11 | 760.5 | 76.05 | 1.040 | −36.49 | 4/7 | **FAIL** (IC) |
| lowvol60 | −0.0127 | −0.043 | +167.28 | +175.93 | 318.5 | 31.85 | 1.185 | −22.11 | 2/7 | **FAIL** (both) |
| EW-universe BH | — | — | +281.36 | +281.55 | 5.0 | — | 1.075 | −31.80 | — | baseline |
| SPY BH | — | — | +124.83 | +124.94 | 5.0 | — | 0.743 | −32.05 | — | reference |

Costs are summed bps at the flat 5 bps per unit per asset (#263
convention). Entry cost only for buy-and-hold baselines (exit cost
memo in prereg §5 not in headline net, as #263). Mean eligible names
per signal: mom12_1 98.3 (min 92), rev21 99.8 (min 94), mom63 99.6
(min 94), lowvol60 99.6 (min 94); 363 IC signals per signal.

## Per-fold results (stand-alone segments; net % vs same-fold baselines)

EW-universe / SPY fold nets are identical across signal rows:
2016: +31.05 / +20.03 · 2017: +36.11 / +22.73 · 2018: +2.00 / −5.84 ·
2019: +37.84 / +29.17 · 2020: +46.61 / +20.04 · 2021: +26.24 / +24.03 ·
2022: −14.39 / −15.97.

### mom12_1 (close[t−21]/close[t−252]−1)

| Fold | Mean IC | Net % | EW % | SPY % | Beat EW | Cost bps | One-way TO |
|---|---|---|---|---|---|---|---|
| 2016 | −0.0233 | +24.03 | +31.05 | +20.03 | no | 64.5 | 6.45 |
| 2017 | +0.0657 | +48.49 | +36.11 | +22.73 | yes | 55.5 | 5.55 |
| 2018 | +0.0250 | +4.70 | +2.00 | −5.84 | yes | 48.5 | 4.85 |
| 2019 | +0.0065 | +40.35 | +37.84 | +29.17 | yes | 72.5 | 7.25 |
| 2020 | +0.0230 | +64.54 | +46.61 | +20.04 | yes | 60.5 | 6.05 |
| 2021 | −0.0332 | +2.91 | +26.24 | +24.03 | no | 75.0 | 7.50 |
| 2022 | +0.0629 | +12.64 | −14.39 | −15.97 | yes | 68.5 | 6.85 |

### rev21 (−(close[t]/close[t−21]−1))

| Fold | Mean IC | Net % | EW % | SPY % | Beat EW | Cost bps | One-way TO |
|---|---|---|---|---|---|---|---|
| 2016 | +0.0436 | +40.05 | +31.05 | +20.03 | yes | 187.0 | 18.70 |
| 2017 | −0.0054 | +33.09 | +36.11 | +22.73 | no | 174.5 | 17.45 |
| 2018 | −0.0254 | −9.63 | +2.00 | −5.84 | no | 178.5 | 17.85 |
| 2019 | +0.0314 | +57.04 | +37.84 | +29.17 | yes | 198.5 | 19.85 |
| 2020 | −0.0185 | +43.57 | +46.61 | +20.04 | no | 218.5 | 21.85 |
| 2021 | +0.0182 | +20.30 | +26.24 | +24.03 | no | 191.5 | 19.15 |
| 2022 | +0.0178 | −15.13 | −14.39 | −15.97 | no | 190.0 | 19.00 |

### mom63 (close[t]/close[t−63]−1)

| Fold | Mean IC | Net % | EW % | SPY % | Beat EW | Cost bps | One-way TO |
|---|---|---|---|---|---|---|---|
| 2016 | −0.0318 | +34.48 | +31.05 | +20.03 | yes | 115.0 | 11.50 |
| 2017 | +0.0388 | +37.45 | +36.11 | +22.73 | yes | 106.0 | 10.60 |
| 2018 | +0.0255 | +10.05 | +2.00 | −5.84 | yes | 105.0 | 10.50 |
| 2019 | −0.0071 | +34.13 | +37.84 | +29.17 | no | 122.5 | 12.25 |
| 2020 | +0.0293 | +71.89 | +46.61 | +20.04 | yes | 108.5 | 10.85 |
| 2021 | −0.0217 | +19.42 | +26.24 | +24.03 | no | 106.5 | 10.65 |
| 2022 | −0.0104 | −20.06 | −14.39 | −15.97 | no | 117.5 | 11.75 |

### lowvol60 (−trailing-60d vol)

| Fold | Mean IC | Net % | EW % | SPY % | Beat EW | Cost bps | One-way TO |
|---|---|---|---|---|---|---|---|
| 2016 | −0.0458 | +14.70 | +31.05 | +20.03 | no | 50.0 | 5.00 |
| 2017 | −0.0199 | +23.81 | +36.11 | +22.73 | no | 56.5 | 5.55 |
| 2018 | +0.0012 | +3.31 | +2.00 | −5.84 | yes | 60.5 | 6.05 |
| 2019 | −0.0417 | +22.45 | +37.84 | +29.17 | no | 50.0 | 5.00 |
| 2020 | −0.0410 | +18.89 | +46.61 | +20.04 | no | 53.5 | 5.35 |
| 2021 | +0.0004 | +21.89 | +26.24 | +24.03 | no | 43.0 | 4.30 |
| 2022 | +0.0611 | +2.41 | −14.39 | −15.97 | yes | 30.5 | 3.05 |

## Data quality (computed from the provider by the runner)

- **Coverage:** 105 tickers; per-ticker close rows in-span range
  1,270 (latest listings, e.g. recent IPOs) to 4,024 (full calendar).
  **0 tickers with missing bars inside their listed span; 0 missing
  bars in total** across all years. Per year (calendar days /
  tickers listed / bars present / missing in span): 2016:
  252 / 95 / 23,940 / 0 · 2017: 251 / 96 / 23,895 / 0 · 2018:
  251 / 98 / 24,283 / 0 · 2019: 252 / 102 / 25,250 / 0 · 2020:
  253 / 105 / 25,961 / 0 · 2021: 252 / 105 / 26,460 / 0 · 2022:
  251 / 105 / 26,355 / 0. Late listings explain the rising listed
  count; no backfilled pre-listing bars are used (eligibility
  requires finite trailing closes/opens at *t*).
- **Provider provenance (D1):** the original gitignored provider
  was lost with `/tmp`; this run rebuilt it with the unmodified
  #262 builder and verified all 632 files fail-closed against the
  rebuilt manifest (`docs/evidence/qlib-universe-manifest-rebuilt-2026-12-11.json`).
  Against the committed #262 manifest, 385/632 files differ — every
  price field of 77 tickers, zero calendar/volume/coverage/event
  differences — consistent with Yahoo revising dividend-adjusted
  closes between the two same-day builds. Price levels may differ
  from the #262/#263 provider; all formulas here use within-ticker
  returns. Disclosed, not asserted away (prereg D1).
- **Survivorship (carried from #262):** 105 present-day tickers
  (incl. SPY/QQQ/TLT/GLD), 0 delisted attempted-in-provider (17
  delisted names 404'd at source, NR-2026-12-10-04), constituents
  selected with hindsight — **HIGH residual bias** for long-horizon
  levels; only relative comparisons on identical
  eligibility/execution are interpretable. 2023–2025 remains
  CONSUMED/VIEWED; untouched holdout = post-2025 (no data yet).

## Notes

- **Framework vs strategy:** the execution framework (provider
  verification, next-open execution, compounded accounting at
  5 bps, deterministic rerun) passed; all four strategies failed
  the preregistered gate on dev folds. Rejection is of these
  signals at these exact definitions on this universe/window —
  no tuning was performed or is proposed on this viewed window.
- **Superseded runs:** D2 (serialization crash, no evidence file)
  and the first full rerun (D3 signal-ordering defect in the reused
  #263 `signal_dates` helper at New-Year ISO weeks) are recorded in
  the preregistration deviations; every number above is from the
  final deterministic rerun (`218d947` code). The D3 defect also
  existed in #263's helper; its published pooled result is not
  altered here.
- Evidence JSON (runner output, incl. per-ticker coverage) was
  written to the run workdir; aggregates above are transcribed
  from it. Raw/provider files remain outside git.
