# Qlib Alpha158 screen — shared-venv pin addendum (rerun of #374/#375, 2026-12-31)

**Status: COMPLETED (environment-state slice).** The pinned Qlib set from
the #375 sidecar (`docs/evidence/qlib-alpha158-screen-sidecar-2026-12-29.*`)
is installed into the shared research venv
`/mnt/c/projects/advisorai-v3/.venv`, and the #374/#375 preregistered
screen plus the roadmap I7 spike script were re-run with that shared
Python. Results match the recorded runs: the shared-venv screen JSON is
**identical to the #375 sidecar JSON in every field except `elapsed_s`**
(and the spike script reproduces the recorded 2026-12-10 numbers
exactly). Informational-only: **no promotion path, no trading
authority, no orders**; main lock untouched (`pyproject.toml`/`uv.lock`
unchanged — this is a local environment-state pin, not a lock change).

## Environment pin (shared `.venv`)

- **Quiescence check** immediately before install: no `pytest` or
  `/mnt/c/projects/advisorai-v3/.venv/bin/python` process was running
  against the shared venv (the only `pytest` on the host belonged to the
  unrelated `/tmp/aiat-venv-merge` venv).
- **Disk pre-check:** `df -h /` → **777G available** (≥3G required);
  775G free after install and both runs.
- **Interpreter:** CPython **3.12.3**, pip 26.3.1.
- **Recipe** (same exact pins as #375; `pyqlib` installed `--no-deps`
  because upstream's full dep tree pulls jupyter/gym/pymongo etc.;
  `tqdm`/`pyyaml` were unpinned in #375 and resolved to `4.70.2`/`6.0.5`,
  so those exact versions are pinned here):

```bash
nice -n 15 /mnt/c/projects/advisorai-v3/.venv/bin/pip install --no-deps pyqlib==0.9.7
nice -n 15 /mnt/c/projects/advisorai-v3/.venv/bin/pip install \
  lightgbm==4.7.0 pandas==3.0.5 numpy==2.5.1 scikit-learn==1.10.0 \
  scipy==1.18.0 joblib==1.6.0 filelock==4.4.2 ruamel.yaml==0.19.1 \
  fire==0.7.1 python-redis-lock==4.0.1 redis==8.1.0 loguru==0.8.0 \
  dill==0.4.1 pydantic-settings==2.14.2 mlflow==3.18.1 \
  tqdm==4.70.2 pyyaml==6.0.5
```

- **Install wall:** pyqlib + import smoke 35s; pinned deps 398s (pip
  fetched from PyPI and writes to `/mnt/c` DrvFs were slow; the wheels
  themselves are ~50.6 MB: 49.24 MB for the 34 dependency wheels + 1.4 MB
  pyqlib — far below the 2 GB bound).
- **`pip freeze` before/after:** 234 → 266 lines; 36 packages added and
  4 existing packages replaced (upgraded), full diff below.
- **Relevant freeze pins after:** `pyqlib==0.9.7`, `lightgbm==4.7.0`,
  `numpy==2.5.1`, `pandas==3.0.5`, `scikit-learn==1.10.0`,
  `scipy==1.18.0`, `mlflow==3.18.1` (full, plus `mlflow-skinny==3.18.1`
  and `mlflow-tracing==3.18.1`), `joblib==1.6.0`, `filelock==4.4.2`,
  `ruamel.yaml==0.19.1`, `fire==0.7.1`, `python-redis-lock==4.0.1`,
  `redis==8.1.0`, `loguru==0.8.0`, `dill==0.4.1`,
  `pydantic-settings==2.14.2`, `tqdm==4.70.2`, `PyYAML==6.0.5`.
- **Import smoke (shared venv, CPU serial):** `qlib 0.9.7`, `Alpha158`,
  `LGBModel`, `qlib.workflow.R`, `lightgbm 4.7.0`, `pandas 3.0.5`,
  `numpy 2.5.1`, `scipy 1.18.0`, `mlflow 3.18.1`,
  `advisorai.research.autoresearch` (`BarsData`, `CampaignSpec`,
  `evaluate_scores`, `evaluate_incumbent`) all imported.

### Freeze diff (before → after)

```diff
22a23
> blinker==1.9.0
26c27
< certifi==2026.7.22
---
> certifi==2026.11.20
33a35
> contourpy==1.4.0
39a42
> cycler==0.12.1
40a44
> databricks-sdk==0.180.0
56c60,64
< filelock==3.32.2
---
> filelock==4.4.2
> fire==0.7.1
> Flask==3.1.3
> flask-cors==6.1.0
> fonttools==4.69.1
59a68,69
> gitdb==4.0.12
> GitPython==3.2.1
63a74,76
> graphene==3.4.3
> graphql-core==3.2.15
> graphql-relay==3.2.0
68a82
> gunicorn==26.2.0
79a94
> huey==3.6.0
85a101
> itsdangerous==2.2.0
99a116
> kiwisolver==1.5.1
103a121
> loguru==0.8.0
107a126
> matplotlib==3.11.2
109a129,131
> mlflow==3.18.1
> mlflow-skinny==3.18.1
> mlflow-tracing==3.18.1
136a159
> pillow==13.0.0
143a167
> prettytable==3.19.0
164a189
> pyparsing==3.3.4
165a191
> pyqlib==0.9.7
171a198
> python-redis-lock==4.0.1
174c201
< PyYAML==6.0.3
---
> PyYAML==6.0.5
199a227,228
> skops==0.16.0
> smmap==5.0.3
203a233
> sqlparse==0.6.1
207a238
> termcolor==3.4.0
215c246
< tqdm==4.70.0
---
> tqdm==4.70.2
230a262
> Werkzeug==3.1.9
```

### Resolver notes / caveats

- pip's warning `pyqlib 0.9.7 requires gym/jupyter/nbconvert/pymongo,
  which is not installed` is expected from the `--no-deps` recipe used by
  #375 as well; the exercised paths (Alpha158/DatasetH and
  `LGBModel` + `R.start(sqlite)`) run without them.
- Pre-existing, unchanged conflicts `datasets 3.6.0` (dill/fsspec/
  multiprocess), `granite-tsfm 0.3.12` (scikit-learn, deprecated) were
  already present before the install (same package versions in both
  freezes).
- **`uv sync` caveat:** `pyproject.toml`/`uv.lock` are unchanged, so a
  future `uv sync`/lock-based rebuild will remove `pyqlib` and revert the
  4 upgraded packages (`certifi` 2026.7.22→2026.11.20, `filelock`
  3.32.2→4.4.2, `PyYAML` 6.0.3→6.0.5, `tqdm` 4.70.0→4.70.2) to lock
  versions. Making Qlib part of the locked environment remains a
  separate lock-change decision.

## Run 1 — #374/#375 screen rerun with shared Python (sealed ≤2022-12-31)

Script-name resolution: roadmap L397–L410/L424 names
`scripts/run_i7_qlib_benchmark.py` (the SPY/TLT spike, 2015–2025); the
sealed-≤2022-12-31 runner matching #375's evidence is
`scripts/run_qlib_alpha158_screen.py`. Both were re-run with the shared
`/mnt/c/projects/advisorai-v3/.venv/bin/python`; results below.

```bash
CUDA_VISIBLE_DEVICES="" OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 \
OPENBLAS_NUM_THREADS=1 MLFLOW_DISABLE_AGENT_HINT=1 nice -n 15 \
/mnt/c/projects/advisorai-v3/.venv/bin/python \
  scripts/run_qlib_alpha158_screen.py \
  --provider-root /home/maaro/omp-campaign3-data/qlib-universe \
  --manifest docs/evidence/qlib-universe-manifest-rebuilt-2026-12-13.json \
  --out docs/evidence/qlib-alpha158-screen-sharedvenv-2026-12-31.json \
  --wall-clock-cap-s 900
```

- Wall **101 s** (runner `elapsed_s` **98.99** vs #375 sidecar 55.95 —
  shared venv sits on `/mnt/c`, so imports/reads are slower; well under
  the 900 s cap). All **7 folds complete**, `partial_folds: false`,
  `stopped_early_wall_clock: false`.
- JSON parity: comparing
  `qlib-alpha158-screen-sharedvenv-2026-12-31.json` against
  `qlib-alpha158-screen-sidecar-2026-12-29.json` → **deep-equal in all
  fields after dropping `elapsed_s`** (keys equal; identical
  `comparison`, `qlib`, `incumbent_mom12_1`, `thread_env`, manifest and
  calendar fields). `qlib_blocker` absent.
- Reproduced values (qdiag): `qlib_version 0.9.7`, model `lightgbm`,
  158 features, 310,818 feature rows, label-alignment max abs diff
  `5.669568703403627e-08`, 632 manifest files verified, 105 instruments,
  calendar_dev 2010-01-04..2022-12-30 (3272), per-fold best iterations
  2016: 6, 2017: 29, 2018: 1, 2019: 7, 2020: 3, 2021: 40, 2022: 24.

| Metric (dev 2016–2022) | Shared venv | #375 sidecar | Match |
|---|---|---|---|
| Qlib mean IC | 0.021544954659850776 | 0.021544954659850776 | exact |
| Qlib pooled net (5 bps) | +354.60596811926814% | +354.60596811926814% | exact |
| Qlib pooled gross | +466.71203613540104% | +466.71203613540104% | exact |
| ΔIC vs incumbent | 0.0036955747240545733 | 0.0036955747240545733 | exact |
| Incumbent mean IC / net | 0.017849379935796203 / +417.4174104823662% | same | exact |
| EW net | +281.3631924957098% | same | exact |
| Wall / `elapsed_s` | 101 s / 98.99 | 56.5 s / 55.95 | timing only |

## Run 2 — roadmap I7 spike rerun with shared Python (`run_i7_qlib_benchmark.py`)

```bash
CUDA_VISIBLE_DEVICES="" OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 \
OPENBLAS_NUM_THREADS=1 MLFLOW_DISABLE_AGENT_HINT=1 nice -n 15 \
/mnt/c/projects/advisorai-v3/.venv/bin/python \
  scripts/run_i7_qlib_benchmark.py \
  --snapshot /home/maaro/private-advisorai-data/etf-daily-2015-2025-v1 \
  --workdir /tmp/venpin-i7-spike-work
```

Wall **130 s** (`elapsed_s` 128.84). Snapshot `bars.json` sha256
`86183246194fb71274114b5ef98fe713963ffd98825ceb0592ac06a3af1231e3` (matches
the recorded manifest hash). Test span 2023-01-03..2025-12-30, **750
obs**. Exact match to the 2026-12-10 audit numbers: rank IC mean
**0.04**, hit-rate **0.4666666666666667** (350/750), gross
**4335.627934071717 bps**, costs **2272.000000000012 bps**, net
**2063.627934071701 bps**, turnover **505.0** units; buy-and-hold SPY
**8767.22670475341 bps**, TLT **-256.3123398608291 bps**; early stopping
best iteration 1 (train l2 0.494111 / valid l2 0.500353 — same weak-fit
caveat as recorded). Versions recorded by the runner: python 3.12.3,
qlib 0.9.7, mlflow 3.18.1, lightgbm 4.7.0, pandas 3.0.5, numpy 2.5.1.
Aggregate-only JSON saved as
`docs/evidence/i7-qlib-spike-sharedvenv-2026-12-31.json` (raw private
snapshot/provider data stay outside git).

## Hashes (base `origin/main` b644613, incl. #447–#449)

- `scripts/run_qlib_alpha158_screen.py`:
  `aba56a730c4826d17752da73f5cd9d28cba7fa3320ce0460a4e477f46118f458`
- `scripts/run_i7_qlib_benchmark.py`:
  `e3fe0f9f5196053ef2805f33305e45f705a639cded48c1e2be8b6aab352679f6`
- `docs/evidence/qlib-universe-manifest-rebuilt-2026-12-13.json`:
  `0523650c62ce8fdd7616341a301c026308f53a045739b425f16ebb10d08d90bd`
- `docs/evidence/qlib-alpha158-screen-sidecar-2026-12-29.json` (#375):
  `0530cb37a827b2b7da37eb031e23c4ca76ad4b04e479ef6cb54f5e4b016d9416`
- `docs/evidence/qlib-alpha158-screen-sharedvenv-2026-12-31.json`:
  `f72d372531fc89f379160fbbfc41f680f4d6aa18cdcd0dbce97052cfdfce1802`
- `docs/evidence/i7-qlib-spike-sharedvenv-2026-12-31.json`:
  `f210a099697df84785b8ec3d15b5da88fe9e435f393cd04c1204bae6ef994c2a`

## Verdict

Shared-venv Qlib pin **WORKING**: the exact #375 pinned set is installed
in `/mnt/c/projects/advisorai-v3/.venv` and the shared Python reproduces
the #375 screen bit-identically (all non-timing JSON fields equal) and
the roadmap spike numbers exactly. Strategy verdicts are unchanged
(informational only; no promotion). Caveat: environment-state change is
not captured in `uv.lock`; `uv sync` would revert it.
