# mom12-1 regime/cost diagnostics — preregistration (2026-12-11)

**Status: REGISTERED BEFORE ANY RUN OF THIS DIAGNOSTIC.** No regime,
cost-sensitivity, or turnover computation for this study was performed
before this document was committed. Definitions below are fixed before
seeing diagnostic results; any deviation is appended dated under
"Deviations" and affected numbers are labelled.

**Exploratory label (binding):** this is pure diagnostics on the best
dev signal from #276 (mom12_1: pooled IC +0.0179, net +417.42% on dev
folds, gate FAIL on the IC leg). **No new signals, no tuning, no
promotion path.** A positive regime cell or cost level is **not** a
gate pass and does not reopen the #276 verdict; any follow-up would
require a fresh preregistration on untouched data.

**Scope:** development folds 2016–2022 only, identical universe,
provider, signal, execution and accounting to #276
(`docs/plans/simple-baselines-preregistration-2026-12-11.md`).
2023–2025 is CONSUMED/VIEWED and is not evaluated; post-2025 holdout
has no data yet and no holdout claim is made.

## Data (verified before use, fail-closed)

- Same rebuilt provider as #276: `artifacts/qlib-universe/qlib_provider`
  (105 instruments, calendar 2010-01-04–2025-12-31), verified
  fail-closed by SHA-256 against the rebuilt manifest
  `docs/evidence/qlib-universe-manifest-rebuilt-2026-12-11.json`
  (prereg D1 of #276) before any price is read. If the provider is
  absent in this worktree it is read from the #276 worktree's rebuilt
  provider — same manifest hashes decide; a mismatch stops the run.
- Signal/execution/label/accounting identical to #276 §3–§5: weekly
  ISO signal dates (`signal_dates_iso`), next-trading-day open
  execution, open-to-open realised returns, Top-20 equal-weight
  mom12_1 (`close[t−21]/close[t−252]−1`), intervals ending after
  2022-12-31 dropped. Expected reproduction target at 5 bps (sanity
  check, not a tuning target): pooled IC +0.0179, net +417.42%,
  gross +439.67%, cost 421.0 bps, one-way turnover 42.10, 363 weekly
  intervals — any material mismatch is investigated and reported,
  never silently accepted.

## Questions (fixed here)

1. **Regime-conditional rank IC.** For each dev weekly interval,
   regime at signal date *t* from the same provider's SPY close
   series, past-only:
   - trend = `close_SPY[t] / close_SPY[t−63] − 1`; label `up` if
     trend > 0, else `down` (exact zero counts as `down`);
   - vol63 = std(ddof=1) of daily SPY close returns over the trailing
     63 trading days ending at *t* (≥55 returns required, None
     otherwise — interval excluded from regime tables, count
     reported);
   - vol tercile (`low`/`mid`/`high`) by thresholds fixed **before**
     the dev window: the 1/3 and 2/3 quantiles of vol63 over all
     SPY dates strictly before 2016-01-01. No dev-period value enters
     a threshold.
   Report pooled mean rank IC (mean of weekly ICs), n intervals, and
   median IC per cell of the 2×3 trend×vol cross-tab, plus trend and
   vol marginals. Cells with n < 10 are flagged small-n/unreliable.
2. **Cost sensitivity.** Pooled continuous net % at flat costs
   0 / 5 / 15 / 30 bps per unit traded per asset, same weights and
   `(1−cost)·(1+gross)` accounting as #276 (5 bps run must reproduce
   #276). Per-fold nets at the same four costs are recorded in the
   evidence JSON.
3. **Turnover decomposition (pooled, 5 bps headline).** One-way
   turnover Σ½|Δw| incl. entry from flat; annualised turnover =
   one-way / (trading days in segment / 252); total cost bps;
   cost drag in pp (gross % − net % at each cost level, gross =
   0-bps run) and drag share = drag pp / gross % (reported only when
   gross > 0, else n/a).
4. **Fold stability.** Per-fold (2016–2022) mean IC, n IC signals and
   sign for mom12_1 — extending the #276 per-fold table — shown with
   each fold's regime-cell interval counts (regime table only; no new
   fold definitions).

## Method constraints

- Runner imports #276 helpers by module load
  (`scripts/run_simple_baselines.py`, which imports the #263 helpers)
  — no copied accounting code. The only change to #276 code, if any,
  is a backward-compatible optional cost parameter on `run_segment`
  defaulting to the #276 5 bps, with #276 numbers reproduced exactly.
- One deterministic run; no parameter search; regime windows (63d),
  cost grid, and tercile source above are fixed here and may not be
  edited after results.
- Fail-closed stops: manifest mismatch; <100 instruments; SPY absent;
  reproduction mismatch at 5 bps beyond rounding (investigate first).

## Deviations

- None at registration.
- **D1 (2026-12-11, pre-results runner bug):** first run crashed in
  the per-fold loop (`int(iv[0][0][:4])` — first character of the
  signal date instead of `int(iv[0][:4])`), before any evidence was
  written or printed. Fix is the one-index correction; definitions,
  costs, folds and regime rules unchanged. Only the rerun is reported.
