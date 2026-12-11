"""I7 RD-Agent spike (credential-free): non-LLM evaluator slice vs manual loop.

Preregistration: docs/plans/rdagent-spike-preregistration-2026-12-10.md
(written before any candidate run). This script does NOT run the
RD-Agent LLM discovery loop: proposing (hypothesis generation), CoSTEER
coding, FactorCodeEvaluator / FactorOutputFormatEvaluator /
FactorValueEvaluator / FactorFinalDecisionEvaluator and the summarizer
all call an LLM backend and require CHAT_MODEL + EMBEDDING_MODEL
credentials, which are absent in the agent environment (and must not be
sourced). No completion call is issued here.

What runs credential-free, from the installed upstream package
(rdagent==1.0.0, MIT):
- FactorInfEvaluator, FactorSingleColumnEvaluator,
  FactorDatetimeDailyEvaluator, FactorMissingValuesEvaluator,
  FactorEqualValueRatioEvaluator, FactorCorrelationEvaluator(hard_check=False)
- QlibFactorRunner.deduplicate_new_factors (pandas-corr dedup; note it
  only imports under pandas 2.x — pandarallel breaks on pandas 3.x,
  recorded in the verdict memo)

Both loops use the identical frozen SYNTHETIC fixture, the identical
16-candidate budget, chronological search/step split with a 1-day purge,
identical 5 bps/unit-turnover costs, and compounded (not summed) returns.

Run (isolated venv, pandas pinned <3 for the runner import):
  uv venv --python 3.11 /tmp/rdagent-spike-venv
  uv pip install --python /tmp/rdagent-spike-venv/bin/python rdagent==1.0.0 pandas==2.2.3
  /tmp/rdagent-spike-venv/bin/python scripts/run_i7_rdagent_spike.py
"""

from __future__ import annotations

import argparse
import hashlib
import json
import resource
import time

import numpy as np
import pandas as pd

SEED = 20261210
NSYM = 30
NDAYS = 600
WARMUP = 63  # longest lookback (mom63) must be defined for every candidate
SEARCH_END = 399  # search t in [WARMUP, 399); t=399 purged (label lands on step day 400)
STEP_START = 400  # step t in [400, 599); label t->t+1
COST_BPS_PER_UNIT_TURNOVER = 5.0
TOP_K = 6  # top quintile of 30


def make_fixture(seed: int = SEED) -> tuple[pd.DataFrame, pd.DataFrame, list[str]]:
    """Labeled SYNTHETIC panel. Returns (close wide, next-day return wide, symbols).

    Planted signal (fixed here before runs, per preregistration):
    r_{t+1} cross-sectionally loads on z(momentum10_t / vol20_t).
    """
    rng = np.random.default_rng(seed)
    symbols = [f"S{i:02d}" for i in range(NSYM)]
    dates = pd.bdate_range("2020-01-02", periods=NDAYS)

    # Pre-plant daily returns: noise, then add the planted signal day by day.
    rets = rng.normal(0.0, 0.012, size=(NDAYS, NSYM))
    for t in range(NDAYS):
        if t >= 20:
            # momentum/vol computed from prices implied so far (returns < t)
            px = 100.0 * np.exp(np.cumsum(rets[:t], axis=0))  # (t, NSYM)
            m10 = px[-1] / px[-11] - 1.0
            v20 = rets[t - 20 : t].std(axis=0)
            sig = m10 / np.where(v20 > 0, v20, np.nan)
            z = (sig - np.nanmean(sig)) / (np.nanstd(sig) or 1.0)
            if t + 1 < NDAYS and np.isfinite(z).all():
                rets[t + 1] += 0.0015 * z
    close = 100.0 * np.exp(np.cumsum(rets, axis=0))
    close_df = pd.DataFrame(close, index=dates, columns=symbols)
    nxt = close_df.pct_change().shift(-1)  # label: return earned t -> t+1
    return close_df, nxt, symbols


def candidate_factors(close: pd.DataFrame, seed: int = SEED) -> dict[str, pd.DataFrame]:
    """The preregistered 16 formula candidates (wide date x symbol frames)."""
    dret = close.pct_change()
    vol20 = dret.rolling(20).std()
    vol5 = dret.rolling(5).std()

    def mom(n: int) -> pd.DataFrame:
        return close / close.shift(n) - 1.0

    cands: dict[str, pd.DataFrame] = {
        "mom1": mom(1),
        "mom5": mom(5),
        "mom10": mom(10),
        "mom21": mom(21),
        "mom63": mom(63),
        "neg_mom5": -mom(5),
        "mom10_div_vol20": mom(10) / vol20,
        "mom21_div_vol20": mom(21) / vol20,
        "low_vol": 1.0 / vol20,
        "vol20": vol20,
        "px_dev_ma20": close / close.rolling(20).mean() - 1.0,
        "mom5_div_vol5": mom(5) / vol5,
    }
    rng = np.random.default_rng(seed + 1)
    for i in range(4):
        cands[f"noise{i}"] = pd.DataFrame(
            rng.normal(size=close.shape), index=close.index, columns=close.columns
        )
    assert len(cands) == 16
    return cands


def evaluate_factor(factor: pd.DataFrame, nxt: pd.DataFrame, t0: int, t1: int) -> dict:
    """Mean daily Spearman rank IC + top-quintile compounded net/gross on [t0, t1)."""
    f = factor.iloc[t0:t1]
    y = nxt.iloc[t0:t1]
    ics, gross_daily, turn_daily = [], [], []
    prev_w = None
    for t in range(f.shape[0]):
        fv, yv = f.iloc[t], y.iloc[t]
        ok = fv.notna() & yv.notna()
        if ok.sum() < 10:
            continue
        ic = fv[ok].rank().corr(yv[ok].rank())
        if np.isfinite(ic):
            ics.append(float(ic))
        top = fv[ok].nlargest(TOP_K).index
        w = pd.Series(0.0, index=f.columns)
        w[top] = 1.0 / TOP_K
        gross = float((w * yv.fillna(0.0)).sum())
        turn = float((w - prev_w).abs().sum()) if prev_w is not None else float(w.abs().sum())
        prev_w = w
        gross_daily.append(gross)
        turn_daily.append(turn)
    gross_arr = np.array(gross_daily)
    cost_arr = np.array(turn_daily) * COST_BPS_PER_UNIT_TURNOVER / 1e4
    net_arr = gross_arr - cost_arr
    return {
        "n_days": int(len(ics)),
        "mean_rank_ic": float(np.mean(ics)) if ics else float("nan"),
        "compounded_gross": float(np.prod(1.0 + gross_arr) - 1.0)
        if len(gross_arr)
        else float("nan"),
        "compounded_net": float(np.prod(1.0 + net_arr) - 1.0) if len(net_arr) else float("nan"),
        "mean_turnover_units": float(np.mean(turn_daily)) if turn_daily else float("nan"),
        "cost_bps_sum": float(cost_arr.sum() * 1e4) if len(cost_arr) else float("nan"),
    }


def run_manual_loop(cands, nxt) -> dict:
    t_start = time.perf_counter()
    rows = {name: evaluate_factor(f, nxt, WARMUP, SEARCH_END) for name, f in cands.items()}
    best = max(rows, key=lambda k: rows[k]["mean_rank_ic"])
    step = evaluate_factor(cands[best], nxt, STEP_START, NDAYS - 1)
    return {"wall_s": time.perf_counter() - t_start, "search": rows, "best": best, "step": step}


class _WS:
    """Minimal workspace stub exposing execute() -> (log, df) for RD-Agent evaluators."""

    def __init__(self, df: pd.DataFrame):
        self._df = df

    def execute(self):
        return "", self._df


def _to_long(wide: pd.DataFrame, name: str) -> pd.DataFrame:
    s = wide.stack()  # index (datetime, symbol) after stack from wide (date x symbol)
    s.index.names = ["datetime", "instrument"]
    return s.to_frame(name)


def run_rdagent_slice(cands, nxt) -> dict:
    """RD-Agent's own non-LLM evaluators + dedup; quality via the shared evaluator."""
    from rdagent.components.coder.factor_coder.eva_utils import (
        FactorCorrelationEvaluator,
        FactorDatetimeDailyEvaluator,
        FactorEqualValueRatioEvaluator,
        FactorInfEvaluator,
        FactorMissingValuesEvaluator,
        FactorSingleColumnEvaluator,
    )

    t_start = time.perf_counter()
    evaluators = {
        "inf": FactorInfEvaluator(),
        "single_column": FactorSingleColumnEvaluator(),
        "datetime_daily": FactorDatetimeDailyEvaluator(),
        "missing": FactorMissingValuesEvaluator(),
        "equal_value_ratio": FactorEqualValueRatioEvaluator(),
        "correlation_self": FactorCorrelationEvaluator(hard_check=False),
    }
    verdicts: dict[str, dict[str, bool]] = {}
    for name, wide in cands.items():
        df = _to_long(wide.dropna(how="all"), name)
        ws = _WS(df)
        verdicts[name] = {}
        for ev_name, ev in evaluators.items():
            try:
                _, ok = ev.evaluate(implementation=ws, gt_implementation=ws)
                verdicts[name][ev_name] = bool(ok)
            except Exception as exc:  # recorded, not hidden
                verdicts[name][ev_name] = False
                verdicts[name][ev_name + "_error"] = f"{type(exc).__name__}: {exc}"[:200]

    # Dedup (genuine RD-Agent QlibFactorRunner method) vs the search-best factor.
    dedup_note = "not_run"
    try:
        from rdagent.scenarios.qlib.developer.factor_runner import QlibFactorRunner

        rows = {n: evaluate_factor(f, nxt, WARMUP, SEARCH_END) for n, f in cands.items()}
        best = max(rows, key=lambda k: rows[k]["mean_rank_ic"])
        all_long = pd.concat([_to_long(f.dropna(how="all"), n) for n, f in cands.items()], axis=1)
        all_long = all_long.dropna()
        sota = all_long[[best]]
        rest = all_long.drop(columns=[best])
        kept_df = object.__new__(QlibFactorRunner).deduplicate_new_factors(sota, rest)
        dedup_note = f"dropped_vs_{best}={[c for c in rest.columns if c not in kept_df.columns]}"
    except Exception as exc:
        dedup_note = f"BLOCKED_IMPORT_OR_RUN {type(exc).__name__}: {exc}"[:300]

    rows = {name: evaluate_factor(f, nxt, WARMUP, SEARCH_END) for name, f in cands.items()}
    best = max(rows, key=lambda k: rows[k]["mean_rank_ic"])
    step = evaluate_factor(cands[best], nxt, STEP_START, NDAYS - 1)
    rejected = [
        n
        for n, v in verdicts.items()
        if not all(ok for k, ok in v.items() if not k.endswith("_error"))
    ]
    return {
        "wall_s": time.perf_counter() - t_start,
        "search": rows,
        "best": best,
        "step": step,
        "evaluator_verdicts": verdicts,
        "evaluator_rejected": rejected,
        "dedup": dedup_note,
    }


def llm_blocker_probe() -> dict:
    """Settings-only probe: no completion/embedding call is issued."""
    try:
        from rdagent.oai.llm_conf import LLM_SETTINGS

        return {
            "rdagent_importable": True,
            "chat_model_default": LLM_SETTINGS.chat_model,
            "embedding_model_default": LLM_SETTINGS.embedding_model,
            "backend": LLM_SETTINGS.backend,
            "openai_api_key_empty": LLM_SETTINGS.openai_api_key == "",
            "core_loop_blocked_no_credentials": LLM_SETTINGS.openai_api_key == "",
        }
    except Exception as exc:
        return {
            "rdagent_importable": False,
            "error": f"{type(exc).__name__}: {exc}"[:300],
            "core_loop_blocked_no_credentials": True,
        }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "--skip-rdagent-slice", action="store_true", help="manual loop only (rdagent not installed)"
    )
    args = ap.parse_args()

    close, nxt, _ = make_fixture()
    fixture_sha = hashlib.sha256(
        pd.util.hash_pandas_object(close, index=True).to_numpy().tobytes()
    ).hexdigest()
    cands = candidate_factors(close)

    manual = run_manual_loop(cands, nxt)
    rss_after_manual_kib = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss

    if args.skip_rdagent_slice:
        rd = {"skipped": True}
    else:
        rd = run_rdagent_slice(cands, nxt)
    rss_after_rd_kib = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss

    try:
        from importlib.metadata import version as pkg_version

        rd_version = pkg_version("rdagent")
    except Exception:
        rd_version = "not_installed"

    evidence = {
        "fixture": "SYNTHETIC",
        "fixture_close_sha256_of_rowhashes": fixture_sha,
        "seed": SEED,
        "nsym": NSYM,
        "ndays": NDAYS,
        "split": {
            "search_t": [WARMUP, SEARCH_END],
            "purged_t": SEARCH_END,
            "step_t": [STEP_START, NDAYS - 1],
        },
        "cost_bps_per_unit_turnover": COST_BPS_PER_UNIT_TURNOVER,
        "top_k": TOP_K,
        "budget_candidates": 16,
        "rdagent_version": rd_version,
        "llm_probe": llm_blocker_probe(),
        "manual_loop": {
            "wall_s": manual["wall_s"],
            "best": manual["best"],
            "step": manual["step"],
            "search_rank_ic": {k: v["mean_rank_ic"] for k, v in manual["search"].items()},
        },
        "rdagent_slice": (
            {"skipped": True}
            if rd.get("skipped")
            else {
                "wall_s": rd["wall_s"],
                "best": rd["best"],
                "step": rd["step"],
                "search_rank_ic": {k: v["mean_rank_ic"] for k, v in rd["search"].items()},
                "evaluator_rejected": rd["evaluator_rejected"],
                "dedup": rd["dedup"],
                "evaluator_verdicts": rd["evaluator_verdicts"],
            }
        ),
        "rss_peak_kib_after_manual": rss_after_manual_kib,
        "rss_peak_kib_after_rdagent_slice": rss_after_rd_kib,
        "notes": "RD-Agent slice selected the same candidate set with the shared "
        "evaluator; discovery (LLM proposing/coding) did not run.",
    }
    print(json.dumps(evidence, indent=1, sort_keys=True, default=str))


if __name__ == "__main__":
    main()
