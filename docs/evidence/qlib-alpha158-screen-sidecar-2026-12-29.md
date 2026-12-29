# Qlib Alpha158 screen — sidecar addendum (rerun of #374, 2026-12-29)

**Status: COMPLETED as a screen.** This addendum unblocks #374
(`docs/evidence/qlib-alpha158-screen-2026-12-29.{md,json}`, unchanged
here): #374 stopped at `ModuleNotFoundError: No module named 'qlib'`
in the locked project env. This rerun executes the **identical
preregistered single config** (`scripts/run_qlib_alpha158_screen.py`,
dev ≤2022-12-31, purge 6, frozen autoresearch harness) with a real
Qlib install in an isolated sidecar venv. Main lock untouched
(`pyproject.toml`/`uv.lock` unchanged; no project `.venv` used).
Informational-only: **no promotion path, no trading authority, no
orders**, regardless of outcome. No sweep, no retuning — same runner,
same config, same eval definition as #374.

## Sidecar environment (pinned, isolated)

- Disk pre-check: `df -h /tmp` → 728G avail (≥3G required).
- Venv: `/tmp/omp-qlib-venv`, CPython **3.12.3** (`uv venv --python 3.12`),
  702M on disk. Worktree `/tmp/omp-qlib-sidecar`, branch
  `omp/qlib-sidecar` (from `origin/main@ d85e56a`, incl. #374).
- PyPI check at install time: latest stable `pyqlib` = **0.9.7**
  (`requires_python >=3.8.0`; releases end at 0.9.7). Pinned exactly.
- Recipe (proven pinned set from the historical `/tmp/i7-clean` venv,
  #242/#263; `pyqlib` installed `--no-deps` because upstream's full
  dep tree pulls jupyter/gym/pymongo etc. disproportionate to
  Alpha158 feature materialisation, then the named pinned deps):

```bash
uv venv --python 3.12 /tmp/omp-qlib-venv
uv pip install --python /tmp/omp-qlib-venv/bin/python --no-deps pyqlib==0.9.7
uv pip install --python /tmp/omp-qlib-venv/bin/python \
  lightgbm==4.7.0 pandas==3.0.5 numpy==2.5.1 scikit-learn==1.10.0 \
  scipy==1.18.0 joblib==1.6.0 filelock==4.4.2 ruamel.yaml==0.19.1 \
  fire==0.7.1 python-redis-lock==4.0.1 redis==8.1.0 loguru==0.8.0 \
  dill==0.4.1 pydantic-settings==2.14.2 mlflow==3.18.1 tqdm pyyaml
```

- Relevant `uv pip freeze` pins in the sidecar (101 packages total):
  `pyqlib==0.9.7`, `lightgbm==4.7.0`, `numpy==2.5.1`, `pandas==3.0.5`,
  `scikit-learn==1.10.0`, `scipy==1.18.0`, `mlflow==3.18.1`,
  `joblib==1.6.0`, `filelock==4.4.2`, `ruamel-yaml==0.19.1`,
  `fire==0.7.1`, `redis==8.1.0`, `loguru==0.8.0`, `dill==0.4.1`,
  `pydantic-settings==2.14.2`, `tqdm==4.70.2`, `pyyaml==6.0.5`
  (tqdm/pyyaml unpinned at install, resolved as shown; all other
  direct deps exact-pinned above).
- Import smoke before the run: `qlib 0.9.7`, `Alpha158`, LightGBM
  4.7.0, and the frozen harness (`advisorai.research.autoresearch`,
  `run_simple_baselines`) all import in the sidecar.
- Install wall time ≈2 s (warm uv cache), far under the 10 min bound.

## Run

```bash
CUDA_VISIBLE_DEVICES="" OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 \
OPENBLAS_NUM_THREADS=1 MLFLOW_DISABLE_AGENT_HINT=1 \
nice -n 15 /tmp/omp-qlib-venv/bin/python \
  scripts/run_qlib_alpha158_screen.py \
  --provider-root /home/maaro/omp-campaign3-data/qlib-universe \
  --manifest docs/evidence/qlib-universe-manifest-rebuilt-2026-12-13.json \
  --out docs/evidence/qlib-alpha158-screen-sidecar-2026-12-29.json \
  --wall-clock-cap-s 900
```

CPU-only serial throughout (`n_jobs=1`, thread envs =1, `nice -n 15`
also on installs). Wall **56.5 s** (runner `elapsed_s` 55.95), well
under the 900 s cap; all 7 folds completed (`partial_folds: false`,
`stopped_early_wall_clock: false`). Machine record:
`docs/evidence/qlib-alpha158-screen-sidecar-2026-12-29.json`
(verbatim runner output; 632 manifest files sha256-verified,
105 instruments, calendar_dev 2010-01-04..2022-12-30).

Qlib path diagnostics: `qlib_version 0.9.7`, model `lightgbm`
(preregistered LightGBM config, `n_jobs=1`), 310,818 feature rows,
158 features, label-alignment check max abs diff 5.7e-08. Early
stopping best iterations per fold are very small (2016: 6, 2017: 29,
2018: 1, 2019: 7, 2020: 3, 2021: 40, 2022: 24 of 1000) — the valid
year stops the fit almost immediately, i.e. a weak fit, disclosed
as-is (no retuning permitted by the preregistration).

## Results (identical eval for Qlib / incumbent / EW, dev 2016–2022)

| Strategy | Mean weekly IC | Pooled net (5 bps) | Gross | Max DD |
|---|---|---|---|---|
| Qlib Alpha158 + LightGBM (sidecar) | **+0.02154** | +354.61% | +466.71% | −50.06% |
| Incumbent `mom12_1` (#374, same eval) | +0.01785 | **+417.42%** | +439.67% | −34.84% |
| EW buy-and-hold | — | +281.36% | — | — |
| SPY buy-and-hold | — | +124.83% | — | — |

- **ΔIC (Qlib − incumbent) = +0.00370** (363 weekly signals, span
  2016-01-11..2022-12-27). H1 is numerically supported on this
  screen — by a small margin.
- **H2 fails:** Qlib pooled net (+354.61%) trails the incumbent
  (+417.42%) despite beating EW; fold wins vs EW 4/7. One-way
  turnover is 220.35 (vs incumbent 42.10): frequent Top-20 churn
  pays ~112pp of gross to costs. Per-fold Qlib IC / net: 2016
  +0.0248/+38.56%, 2017 +0.0153/+30.78%, 2018 +0.0203/+9.51%,
  2019 +0.0430/+40.03%, 2020 +0.0486/+99.78%, 2021 +0.0129/+13.67%,
  2022 −0.0162/−27.89% (2022 negative IC and the only losing fold).
- Incumbent reproduced exactly in this run (IC 0.017849…, net
  +417.42%, EW +281.36%), matching #374 to float noise and
  validating the sidecar harness path.

## Verdict

Framework (sidecar) — **WORKING**: pinned pyqlib 0.9.7 in an
isolated venv runs the #374 preregistered screen end-to-end in
~56 s single-threaded, main lock untouched. Strategy —
**INFORMATIONAL ONLY, no promotion**: marginally higher rank IC
than the incumbent (+0.0037) but lower net return after costs,
higher turnover and deeper drawdown, with near-immediate early
stopping (weak fit). Caveats unchanged from #374: survivorship
HIGH (105 present-day tickers, not PIT), provider `vwap := close_adj`
(`VWAP0 ≡ 1.0`), sealed 2023+ never read. Adding pyqlib to the
locked env remains a separate lock-change decision; this sidecar
does not change it.
