# I7 Qlib universe dataset v1 — source evaluation, coverage, and bias caveats (2026-12-10)

Research dataset only. Raw data and the Qlib provider stay outside git under
`artifacts/qlib-universe/` (already gitignored by `artifacts/*`); the committed
manifest `qlib-universe-manifest.json` carries per-file SHA-256 hashes, download
sizes, coverage and corporate-action counts so the build is auditable without
redistributing prices. Builder: `scripts/build_qlib_universe.py`. Smoke:
`scripts/run_qlib_universe_smoke.py`.

**Status in one line:** 105 present-day tickers in the provider (target ≥20 met,
100 crossed), **0 delisted names** — every no-key source checked in December 2026
failed to supply delisted daily bars, so survivorship bias is **not** mitigated
in v1 and this dataset must not support unbiased long-horizon performance claims.

## Window and contamination discipline

Processed window 2010-01-01–2025-12-31. The 2023–2025 slice is a **viewed**
retrospective window (already used by the #242 SPY/TLT spike); no untouched-holdout
or final-test claim is made from it. The smoke below fits no model and reports no
returns. Nothing here touches P06 forward data.

## Source evaluation (probed 2026-12-10, single cached downloads)

| Source | Licence / access | Adjustment fields | Delisted coverage | Verdict |
|---|---|---|---|---|
| **Yahoo Finance chart API v8** (`query2.finance.yahoo.com`) | No key; terms limit to personal/research use, redistribution prohibited → raw/provider outside git, hashes+aggregates only in git | Chart OHLC is **split-adjusted, dividend-unadjusted**; separate `adjclose` (total-return), split/dividend events published | **None:** HTTP 404 for all 17 delisted tickers attempted (TWTR, ATVI, CERN, XLNX, MXIM, CELG, MON, ANDV, TWX, PXD, ANSS, JNPR, WBA, HES, SIVB, FRC, WCG) | **Primary for prices** (same family as the frozen #242 snapshot) |
| **Stooq** per-ticker CSV | Free for personal use; ToS §5.3: redistribution not allowed without consent; bulk page: “solely for personal use” | Only one adjusted series (no raw/adjusted separation) | Symbol search returns “TWTR.US does not exist”; CSV endpoint denied (below) | **Rejected as primary** (see evidence) |
| **Stooq bulk** US daily ZIP | Same terms | Same | Would carry delisted, but file is **603 MB** for all US instruments and the download page is behind a captcha gate | Rejected: disproportionate for 128 tickers |
| **SEC EDGAR** | US-government public information; declared UA required, fair-access rate limits | No prices at all — identity/filings metadata only | Company-name search resolves CIKs for delisted filers (Twitter → 0001418091) | **Adopted for identity**, not prices |
| **Nasdaq API** (`api.nasdaq.com`) | No key for chart endpoint | Chart only, no separate adjusted field/event feed used | **None:** TWTR/ATVI return `400 Symbol not exists` | Rejected: no advantage over Yahoo, no delisted |
| Paid/keyed (Tiingo, Polygon, EODHD, Alpha Vantage free tier) | Require accounts/keys | — | Some carry delisted | **Excluded by assignment** (no paid keys, no `secrets.env`) |

Stooq gate evidence (all attempts 2026-12-10): plain `curl` of
`https://stooq.com/q/d/l/?s=twtr.us&i=d` returns a JavaScript proof-of-work page
(SHA-256 challenge, `d=4`); solving it in Python earned the `auth` cookie yet the
CSV endpoint still answered `Access denied`; a real headless Chromium session got
the same `Access denied` via both in-page `fetch` and `fetchFile`, and its quote
search reported `TWTR.US` does not exist. No credential or paywall was bypassed —
the publicly offered CSV simply was not served to this environment. Revisit only
if Stooq consent/bulk access is obtained deliberately, not by scraping around the gate.

Adjustment methodology (verified, not assumed): Yahoo's **chart** close for AAPL on
2020-08-28 is 124.81 — the split-adjusted level (traded price was ~499 before the
4:1 split on 2020-08-31), so chart OHLC must not be called “raw traded prices”.
`adjclose` additionally removes dividends: AAPL `adj_factor = adjclose/chart_close
= 0.9684` that day. V1 therefore keeps three things separate and never mixes them:
chart OHLC (`*_raw` columns, defined in the builder docstring), total-return
`close_adj`, and the per-day `adj_factor`. The Qlib provider then applies **only**
the dividend factor on top of the split-adjusted chart series
(`open/high/low = chart × factor`, `close = vwap = close_adj`; `vwap` has no daily
source and equals adjusted close — disclosed approximation inherited from #242).
Split events (51 across the universe in-window) and dividend events (4,366) are
recorded per ticker in the manifest from the same payload.

## Universe construction and deviations

Attempted **128**: 105 current (101 equities + SPY/QQQ/TLT/GLD ETFs) and 17 delisted
attempts plus 6 former-ticker attempts. Selection was by recognisable present-day
large-cap liquidity, never by observed returns; every failure is retained in the
manifest `failures` list. Deviations logged: (1) a second tranche of 24 current
names was added **after** delisted downloads 404'd, to reach the 100 target with
present-day names — this worsens, not hides, the survivorship caveat below;
(2) former tickers FB and FISV returned series under Yahoo that do not end at their
rename years (FB: only 2025-06-26 onward; FISV: continues to 2025 under the old
label) and were **excluded** as `excluded_former_ticker_series_spans_rename`;
ANTM/KORS/BLL/GPS 404'd like the delisted set. SEC identity: 103/105 current
tickers resolved in `company_tickers_exchange.json` (QQQ, TLT absent from that
file — recorded, not invented); EDGAR name search resolved 15/17 delisted and 5/6
former CIKs (JNPR, SIVB, BLL unresolved — recorded as no-match).

## PIT / survivorship honesty

This is **not** point-in-time index membership: there is no PIT constituent file in
the no-key sources above, and today's tickers ≠ historical membership. A bar dated
`t` carries `available_at = t 16:00 America/New_York` (offset-aware; EDT −04:00 /
EST −05:00) so features may only use it at/after that timestamp, but *which*
tickers are in the universe at `t` is hindsight-selected. Residual bias is
therefore **HIGH**: delisted losers and failed firms are absent (17 attempted,
0 delivered), winners that were acquired cheaply are absent, and present-day
survivors are over-weighted. Legitimate uses: provider-format/feature-scale
smokes, cross-sectional methodology development on viewed windows labelled as
such, and RD-Agent-style search plumbing with the final holdout kept elsewhere.
Illegitimate use: any unbiased long-window performance, capacity, or
“the model beats buy-and-hold” claim citing this universe alone.

## Coverage and gap report (computed from the built data; full per-ticker table in the manifest)

- Provider calendar: **4,024** trading days, 2010-01-04–2025-12-31; instruments
  in provider: **105**; total provider rows: **389,778**.
- Per-ticker span completeness vs the union calendar: **0 missing in-span days for
  every ticker** (large caps trade every session; IPOs start late — shortest span
  ABNB, 1,270 rows from 2020-12-10 — which is absence before listing, not a gap).
  The provider writer NaN-fills any in-span absence so calendar alignment cannot
  shift (unit-tested); none occurred in v1.
- Data-quality counts over the provider: duplicate dates 0, non-positive closes 0,
  NaN adj factors 0, zero-volume rows 4 (AMD, DXCM, SHOP, TEAM — 1 each).
- Hashes spot-verified after build: AAPL raw JSON, processed CSV and provider
  close bin all match the manifest SHA-256 values.

## Sizes (single downloads, cached on rerun — later runs reuse files verbatim)

Total downloaded incl. SEC exchange file: **43.4 MB** (Yahoo JSON ≈0.41 MB/ticker
full-history). On disk under `artifacts/qlib-universe/`: raw 40.9 MiB, processed
57.3 MiB, Qlib provider 9.0 MiB, SEC cache 0.7 MiB. Nothing price-bearing is committed.

## Qlib smoke (features only, no model, no returns)

```bash
MLFLOW_DISABLE_AGENT_HINT=1 /tmp/i7-clean/bin/python \
  scripts/run_qlib_universe_smoke.py   # provider under artifacts/qlib-universe/qlib_provider
```

Observed: **PASS** — 105 instruments, upstream Alpha158 materialised **158**
features over 2024-01-01–2024-12-31 (26,460 rows), all 105 instruments with ≥100
fully-finite feature rows. Tests: `tests/native_delivery/test_qlib_universe.py`
(8 passed in the pinned `/tmp/i7-clean` venv: 6 builder/provider unit tests, the
committed-manifest shape test, and the live smoke when the provider is built).

## Rebuild / verify

```bash
/tmp/i7-clean/bin/python scripts/build_qlib_universe.py   # cached downloads; rewrites provider + manifest
/tmp/i7-clean/bin/python scripts/run_qlib_universe_smoke.py
```

Reuse limits: personal/research only under Yahoo/Stooq terms — no redistribution,
no commercial/product use. A production or promotion-grade universe needs licensed
data with true PIT constituents and delisted coverage; that procurement decision
is explicitly **not** taken here.
