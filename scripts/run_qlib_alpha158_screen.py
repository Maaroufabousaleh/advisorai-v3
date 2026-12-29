"""Bounded Qlib Alpha158 screen (preregistered 2026-12-29, informational only).

Single config: Qlib Alpha158 (<=2022-12-31) + LightGBM (n_jobs=1) else
Ridge, walk-forward 2016-2022, scored through the frozen autoresearch
harness (weekly next-open ~1wk hold, Top20 EW, 5bps, compounded) so the
Qlib screen, incumbent mom12_1 and EW buy-and-hold share one eval
definition. Reuses corrected-experiment helpers; no new convention.

Safety: invocation must run CPU-only single-threaded, e.g.
  CUDA_VISIBLE_DEVICES="" OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 \
  OPENBLAS_NUM_THREADS=1 nice -n 15 .venv/bin/python \
    scripts/run_qlib_alpha158_screen.py ...
If `import qlib` fails in the locked env the exact error is recorded
in the evidence JSON and the Qlib path stops (no installs attempted);
the incumbent/EW baseline is still computed on the identical eval.

Evidence header (config frozen before run):
docs/evidence/qlib-alpha158-screen-2026-12-29.md
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import math
import os
import sys
import time
import traceback
from collections import defaultdict
from pathlib import Path

# Thread caps must be set before numpy/lightgbm/qlib load their pools.
for _v in ("OMP_NUM_THREADS", "MKL_NUM_THREADS", "OPENBLAS_NUM_THREADS"):
    os.environ[_v] = "1"
os.environ["CUDA_VISIBLE_DEVICES"] = ""

import numpy as np  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
WINDOW_END = "2022-12-31"
DEV_YEARS = tuple(range(2016, 2023))
SEED = 20261210  # same seed as the corrected experiment (preregistered above)
LABEL_EXPR = "Ref($open,-6)/Ref($open,-1)-1"
PURGE = 6


def _load(name: str, rel: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / rel)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {rel}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def load_corrected():
    return _load("qlib_corrected_experiment", "scripts/run_qlib_corrected_experiment.py")


def fit_single_model(x_train, y_train, x_valid, y_valid):
    """Preregistered single config: LightGBM if importable, else Ridge."""
    try:
        import lightgbm as lgb

        model = lgb.LGBMRegressor(
            objective="mse",
            learning_rate=0.05,
            num_leaves=31,
            n_estimators=1000,
            random_state=SEED,
            bagging_seed=SEED,
            feature_fraction_seed=SEED,
            data_random_seed=SEED,
            bagging_freq=1,
            feature_fraction=0.8,
            n_jobs=1,
            deterministic=True,
            verbose=-1,
        )
        model.fit(
            x_train,
            y_train,
            eval_set=[(x_valid, y_valid)],
            callbacks=[lgb.early_stopping(50, verbose=False)],
        )
        return model, "lightgbm", {"best_iteration": int(model.best_iteration_ or 0)}
    except ImportError:
        from sklearn.linear_model import Ridge
        from sklearn.pipeline import Pipeline
        from sklearn.preprocessing import StandardScaler

        model = Pipeline([("scaler", StandardScaler()), ("ridge", Ridge(alpha=1.0))])
        model.fit(x_train, y_train)
        return model, "ridge_fallback", {}


def run_qlib_path(exp, provider_root: Path, provider: Path, calendar_dev, t0, cap_s):
    """Real Qlib invocation. Returns (qlib_block, scores_by_sym, diag)."""
    import qlib
    from qlib.contrib.data.handler import Alpha158
    from qlib.data.dataset import DatasetH

    qlib.init(provider_uri=str(provider), region="us")
    instruments = exp.read_instruments(provider)
    handler = Alpha158(
        instruments=instruments,
        start_time="2010-01-01",
        end_time=WINDOW_END,
        label=([LABEL_EXPR], ["LABEL0"]),
        learn_processors=[],
    )
    dataset = DatasetH(
        handler=handler, segments={"all": ("2010-01-01", WINDOW_END)}
    )
    frame = dataset.prepare("all", col_set=["feature", "label"], data_key="learn")
    frame.columns = [c[1] if isinstance(c, tuple) else c for c in frame.columns]

    cal_idx = {d: i for i, d in enumerate(calendar_dev)}
    opens = {
        s: exp.read_provider_series(provider, s, "open", calendar_dev)
        for s in instruments
    }
    # Label alignment spot-check vs dev opens (fail closed, as corrected runner).
    label_check_max_abs = 0.0
    for (dt, inst), row in frame.iloc[::9973].iterrows():
        d, s = str(dt)[:10], str(inst).upper()
        i = cal_idx.get(d)
        if i is None or i + PURGE >= len(calendar_dev):
            continue
        o1 = opens.get(s, {}).get(calendar_dev[i + 1])
        o6 = opens.get(s, {}).get(calendar_dev[i + PURGE])
        lab = float(row["LABEL0"])
        if o1 and o6 and math.isfinite(lab):
            label_check_max_abs = max(
                label_check_max_abs, abs(lab - (o6 / o1 - 1.0))
            )
    if label_check_max_abs > 1e-4:
        raise ValueError(
            f"label alignment check failed: max abs diff {label_check_max_abs}"
        )

    dates_arr = np.array(
        [cal_idx[str(d)[:10]] for d in frame.index.get_level_values(0)]
    )
    sym_arr = np.array([str(s).upper() for s in frame.index.get_level_values(1)])
    feat_cols = [c for c in frame.columns if c != "LABEL0"]
    x_all = frame[feat_cols].to_numpy(dtype=float)
    y_all = frame["LABEL0"].to_numpy(dtype=float)
    finite_rows = np.isfinite(x_all).all(axis=1) & np.isfinite(y_all)
    row_of = {(int(dates_arr[i]), sym_arr[i]): i for i in range(len(dates_arr))}

    sb = _load("simple_baselines", "scripts/run_simple_baselines.py")
    signals = sb.signal_dates_iso(calendar_dev, list(DEV_YEARS))

    def year_start_idx(year: int) -> int:
        for i, d in enumerate(calendar_dev):
            if d >= f"{year}-01-01":
                return i
        return len(calendar_dev)

    scores_by_sym: dict[str, dict[str, float]] = defaultdict(dict)
    completed: list[int] = []
    fold_diag: dict = {}
    model_kind = None
    stopped_early = False
    for year in DEV_YEARS:
        if time.time() - t0 > cap_s:
            stopped_early = True
            fold_diag[str(year)] = {"status": "not_started_wall_clock_cap"}
            continue
        valid_start = year_start_idx(year - 1)
        test_start = year_start_idx(year)
        train_cut = exp.last_usable_sample_idx(valid_start, purge=PURGE)
        valid_cut = exp.last_usable_sample_idx(test_start, purge=PURGE)
        train_mask = finite_rows & (dates_arr <= train_cut)
        valid_mask = (
            finite_rows & (dates_arr >= valid_start) & (dates_arr <= valid_cut)
        )
        if train_mask.sum() < 1000 or valid_mask.sum() < 100:
            fold_diag[str(year)] = {"status": "insufficient_train_valid_rows"}
            continue
        model, model_kind, diag = fit_single_model(
            x_all[train_mask], y_all[train_mask], x_all[valid_mask], y_all[valid_mask]
        )
        diag.update({"status": "ok", "model": model_kind})
        fold_diag[str(year)] = diag
        completed.append(year)
        for sig in signals:
            if int(sig[:4]) != year:
                continue
            si = cal_idx[sig]
            rows, syms = [], []
            for sym in instruments:
                r = row_of.get((si, sym))
                if r is not None and finite_rows[r]:
                    rows.append(r)
                    syms.append(sym)
            if rows:
                for sym, pv in zip(syms, model.predict(x_all[np.array(rows)]), strict=True):
                    scores_by_sym[sym][sig] = float(pv)

    diag = {
        "qlib_version": qlib.__version__,
        "model": model_kind,
        "label_alignment_check_max_abs_diff": label_check_max_abs,
        "n_feature_rows": int(len(frame)),
        "n_features": len(feat_cols),
        "completed_years": completed,
        "stopped_early_wall_clock": stopped_early,
        "folds": fold_diag,
    }
    return scores_by_sym, diag


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--provider-root", required=True)
    ap.add_argument("--manifest", required=True)
    ap.add_argument(
        "--out",
        default="docs/evidence/qlib-alpha158-screen-2026-12-29.json",
    )
    ap.add_argument("--wall-clock-cap-s", type=int, default=900)
    args = ap.parse_args()

    t0 = time.time()
    sys.path.insert(0, str(ROOT / "src"))
    exp = load_corrected()
    root = Path(args.provider_root)
    manifest = exp.verify_provider_manifest(root, ROOT / args.manifest)
    provider = root / "qlib_provider"
    full_calendar = exp.read_calendar(provider)
    calendar_dev = [d for d in full_calendar if d <= WINDOW_END]
    if not calendar_dev or calendar_dev[-1] > WINDOW_END:
        raise ValueError("dev truncation failed: fail closed")

    # Incumbent + EW on the identical frozen eval (no qlib needed).
    from advisorai.research.autoresearch import (
        BarsData,
        CampaignSpec,
        evaluate_incumbent,
        evaluate_scores,
    )

    bars = BarsData.from_provider(root, window_end=WINDOW_END)
    spec = CampaignSpec()  # dev 2016-2022, window_end 2022-12-31, top_k 20
    incumbent = evaluate_incumbent(bars, spec)

    evidence: dict = {
        "screen": "qlib-alpha158-screen-2026-12-29",
        "informational_only": True,
        "promotion_path": None,
        "window_label": "dev <=2022-12-31 only; sealed 2023+ never read",
        "survivorship": "HIGH (105 present-day tickers, 0 delisted; not PIT)",
        "provider_root": str(root),
        "manifest_verified_files": len(manifest["provider_files"]),
        "instruments": len(exp.read_instruments(provider)),
        "calendar_dev": [calendar_dev[0], calendar_dev[-1], len(calendar_dev)],
        "thread_env": {
            v: os.environ.get(v)
            for v in (
                "CUDA_VISIBLE_DEVICES",
                "OMP_NUM_THREADS",
                "MKL_NUM_THREADS",
                "OPENBLAS_NUM_THREADS",
            )
        },
        "n_jobs": 1,
        "label_expr": LABEL_EXPR,
        "dev_years": list(DEV_YEARS),
        "incumbent_mom12_1": incumbent,
        "qlib": None,
        "comparison": None,
    }

    try:
        scores, qdiag = run_qlib_path(
            exp, root, provider, calendar_dev, t0, args.wall_clock_cap_s
        )
    except Exception as exc:  # exact blocker recorded verbatim; no installs
        evidence["qlib_blocker"] = {
            "type": type(exc).__name__,
            "message": str(exc),
            "traceback_tail": traceback.format_exc()[-3000:],
            "note": "qlib path stopped at import/init in locked env; no pip installs attempted",
        }
        evidence["elapsed_s"] = time.time() - t0
        out = ROOT / args.out
        out.write_text(json.dumps(evidence, indent=1, sort_keys=True))
        print(json.dumps({"qlib_blocker": evidence["qlib_blocker"],
                          "incumbent_mean_ic": incumbent["mean_ic"],
                          "incumbent_pooled_net_pct": incumbent["pooled_net_pct"],
                          "ew_net_pct": incumbent["ew_net_pct"]}, indent=1))
        return

    completed = qdiag.pop("completed_years")
    eval_spec = CampaignSpec(dev_years=tuple(completed)) if completed else spec
    qlib_result = evaluate_scores(dict(scores), bars, eval_spec)
    evidence["qlib"] = {**qdiag, "result": qlib_result}
    evidence["comparison"] = {
        "qlib_mean_ic": qlib_result["mean_ic"],
        "incumbent_mean_ic": incumbent["mean_ic"],
        "delta_ic_qlib_minus_incumbent": (
            qlib_result["mean_ic"] - incumbent["mean_ic"]
            if qlib_result["mean_ic"] is not None and incumbent["mean_ic"] is not None
            else None
        ),
        "qlib_pooled_net_pct": qlib_result["pooled_net_pct"],
        "incumbent_pooled_net_pct": incumbent["pooled_net_pct"],
        "ew_net_pct": incumbent["ew_net_pct"],
        "partial_folds": len(completed) < len(DEV_YEARS),
    }
    evidence["elapsed_s"] = time.time() - t0
    out = ROOT / args.out
    out.write_text(json.dumps(evidence, indent=1, sort_keys=True))
    print(json.dumps(evidence["comparison"], indent=1))


if __name__ == "__main__":
    main()
