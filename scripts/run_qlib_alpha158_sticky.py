"""Turnover-aware sticky variant of the #375 Qlib Alpha158 screen.

Preregistered 2026-12-29 BEFORE any sticky run:
docs/evidence/qlib-alpha158-sticky-2026-12-29.md (commit 1d301f1).
Exactly ONE sticky rule: K=20, retain held names ranked <=30, fill
only from the current Top-20. Signals are regenerated via the
identical #375 runner path (run_qlib_alpha158_screen.run_qlib_path,
same seed/config/folds); evaluation reuses the frozen autoresearch
harness accounting (run_simple_baselines.run_segment, 5 bps) — the
sticky rule changes only portfolio weights, never IC (raw scores)
or costs. The same-run non-sticky control is evaluate_scores itself.

Safety: CPU-only serial, e.g.
  CUDA_VISIBLE_DEVICES="" OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 \
  OPENBLAS_NUM_THREADS=1 nice -n 15 /tmp/omp-qlib-venv/bin/python \
    scripts/run_qlib_alpha158_sticky.py \
    --provider-root /home/maaro/omp-campaign3-data/qlib-universe \
    --manifest docs/evidence/qlib-universe-manifest-rebuilt-2026-12-13.json \
    --out docs/evidence/qlib-alpha158-sticky-2026-12-29.json \
    --wall-clock-cap-s 900
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import math
import os
import sys
import time
from pathlib import Path

# Thread caps must be set before numpy/lightgbm/qlib load their pools.
for _v in ("OMP_NUM_THREADS", "MKL_NUM_THREADS", "OPENBLAS_NUM_THREADS"):
    os.environ[_v] = "1"
os.environ["CUDA_VISIBLE_DEVICES"] = ""

import numpy as np  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
WINDOW_END = "2022-12-31"
K = 20
RETENTION_RANK = 30
# #375 recorded values (docs/evidence/qlib-alpha158-screen-sidecar-2026-12-29.json)
INCUMBENT_NET_375_PCT = 417.4174104823662
CONTROL_TURNOVER_375 = 220.35
IC_CAMPAIGN_FLOOR = 0.03  # CampaignSpec.ic_min (frozen harness)


def _load(name: str, rel: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / rel)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {rel}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def sticky_weights(
    scores: dict[str, float], prev_holdings: list[str]
) -> tuple[dict[str, float], list[str], dict[str, int]]:
    """Preregistered hysteresis rule (K=20, retention rank 30).

    Rank eligible symbols by score desc, ties by symbol asc (the same
    ranking topk_weights uses). Retain previously held symbols ranked
    <=30; fill remaining slots to K from the current Top-20 not already
    retained, in rank order. Equal-weight over actual holdings.
    """
    ranked = sorted(scores, key=lambda s: (-scores[s], s))
    rank = {s: i + 1 for i, s in enumerate(ranked)}
    prev_set = set(prev_holdings)
    retained = [s for s in ranked if s in prev_set and rank[s] <= RETENTION_RANK]
    retained = retained[:K]
    retained_set = set(retained)
    fillers = [s for s in ranked[:K] if s not in retained_set]
    holdings = retained + fillers[: K - len(retained)]
    weights = {s: 1.0 / len(holdings) for s in holdings} if holdings else {}
    diag = {
        "n_retained": len(retained),
        "n_entered": len([s for s in holdings if s not in prev_set]),
        "n_exited": len([s for s in prev_set if s not in set(holdings)]),
        "n_holdings": len(holdings),
    }
    return weights, holdings, diag


def sticky_evaluate(scores_by_sym, bars, spec) -> dict:
    """evaluate_scores accounting with sticky weights replacing topk.

    Mirrors advisorai.research.autoresearch.evaluate_scores interval,
    eligibility, realised-return, fold-slicing and baseline logic
    exactly; only the weights dict construction differs.
    """
    sb = _load("simple_baselines", "scripts/run_simple_baselines.py")
    exp = sb.exp
    dev = bars.truncated(spec.window_end)
    calendar = list(dev.calendar)
    if not calendar:
        raise ValueError("no dev bars in window: fail closed")
    cal_idx = {d: i for i, d in enumerate(calendar)}
    instruments = sorted(dev.opens)
    signals = sb.signal_dates_iso(calendar, list(spec.dev_years))
    exec_of = {}
    for sig in signals:
        nxt = cal_idx[sig] + 1
        exec_of[sig] = calendar[nxt] if nxt < len(calendar) else None
    live = [s for s in signals if exec_of[s] is not None]
    intervals = []
    for sig, nxt_sig in zip(live, live[1:], strict=False):
        en = exec_of[nxt_sig]
        if en <= spec.window_end:
            intervals.append((sig, exec_of[sig], en))
    if not intervals:
        raise ValueError("no intervals in dev window: fail closed")

    def realised(iv) -> dict[str, float]:
        _sig, ex, en = iv
        out = {}
        for s in instruments:
            o1, o2 = dev.opens[s].get(ex), dev.opens[s].get(en)
            if o1 and o2 and o1 > 0:
                out[s] = o2 / o1 - 1.0
        return out

    realised_by_sig = {iv[0]: realised(iv) for iv in intervals}
    fold_of_sig = {iv[0]: int(iv[0][:4]) for iv in intervals}

    weights: dict[str, dict[str, float]] = {}
    ics_by_fold: dict[int, list[float]] = {}
    all_ics: list[float] = []
    eligible: dict[str, int] = {}
    prev_holdings: list[str] = []
    sticky_diag_totals = {"n_retained": 0, "n_entered": 0, "n_exited": 0}
    n_holdings_list: list[int] = []
    for sig, ex, _en in intervals:
        scores = {}
        for s in instruments:
            if s not in realised_by_sig[sig]:
                continue
            v = scores_by_sym.get(s, {}).get(sig)
            if v is not None and math.isfinite(v):
                scores[s] = float(v)
        ic = exp.spearman_ic(scores, realised_by_sig[sig])
        if ic is not None:
            ics_by_fold.setdefault(fold_of_sig[sig], []).append(ic)
            all_ics.append(ic)
        w, prev_holdings, diag = sticky_weights(scores, prev_holdings)
        weights[ex] = w
        eligible[sig] = len(scores)
        n_holdings_list.append(diag["n_holdings"])
        for k in sticky_diag_totals:
            sticky_diag_totals[k] += diag[k]

    open_mat = {
        s: sb.ffilled_open_series(dev.opens[s], calendar, cal_idx) for s in instruments
    }
    folds = sorted({fold_of_sig[iv[0]] for iv in intervals})

    def bounds(ivs):
        return cal_idx[ivs[0][1]], cal_idx[ivs[-1][2]]

    def baseline_weights(start_date: str, end_date: str):
        ew_syms = [
            s
            for s in instruments
            if start_date in dev.opens[s] and end_date in dev.opens[s]
        ]
        spy = (
            sb.buy_and_hold_weights(["SPY"], start_date)
            if "SPY" in dev.opens
            and start_date in dev.opens["SPY"]
            and end_date in dev.opens["SPY"]
            else {}
        )
        return sb.buy_and_hold_weights(ew_syms, start_date), spy

    ps, pe = bounds(intervals)
    pooled = sb.run_segment(weights, ps, pe, open_mat, cal_idx)
    ew_w, spy_w = baseline_weights(calendar[ps], calendar[pe])
    pooled_ew = sb.run_segment(ew_w, ps, pe, open_mat, cal_idx)
    pooled_spy = sb.run_segment(spy_w, ps, pe, open_mat, cal_idx)

    fold_rows: dict[str, dict] = {}
    wins = 0
    for year in folds:
        fivs = [iv for iv in intervals if fold_of_sig[iv[0]] == year]
        fs, fe = bounds(fivs)
        fm = sb.run_segment(
            {ex: weights[ex] for _s, ex, _e in fivs}, fs, fe, open_mat, cal_idx
        )
        few_w, fspy_w = baseline_weights(calendar[fs], calendar[fe])
        few = sb.run_segment(few_w, fs, fe, open_mat, cal_idx)
        fspy = sb.run_segment(fspy_w, fs, fe, open_mat, cal_idx)
        beat = bool(fm["comp_net_pct"] > few["comp_net_pct"])
        wins += int(beat)
        fics = ics_by_fold.get(year, [])
        fold_rows[str(year)] = {
            "mean_ic": float(np.mean(fics)) if fics else None,
            "comp_net_pct": float(fm["comp_net_pct"]),
            "ew_universe_net_pct": float(few["comp_net_pct"]),
            "spy_net_pct": float(fspy["comp_net_pct"]),
            "max_drawdown_pct": fm.get("max_drawdown_pct"),
            "one_way_turnover": fm.get("one_way_turnover"),
            "beat_ew": beat,
        }
    n_iv = len(intervals)
    return {
        "mean_ic": float(np.mean(all_ics)) if all_ics else None,
        "pooled_net_pct": float(pooled["comp_net_pct"]),
        "pooled_gross_pct": pooled.get("comp_gross_pct"),
        "pooled_max_drawdown_pct": pooled.get("max_drawdown_pct"),
        "ew_net_pct": float(pooled_ew["comp_net_pct"]),
        "spy_net_pct": float(pooled_spy["comp_net_pct"]),
        "one_way_turnover": pooled.get("one_way_turnover"),
        "fold_wins_vs_ew": wins,
        "n_folds": len(folds),
        "folds": fold_rows,
        "n_intervals": n_iv,
        "n_ic_signals": len(all_ics),
        "mean_eligible": float(np.mean(list(eligible.values()))) if eligible else None,
        "span": [intervals[0][1], intervals[-1][2]],
        "window_end": spec.window_end,
        "max_date_used": max(intervals[-1][2], calendar[-1] if calendar else ""),
        "max_interval_end": intervals[-1][2],
        "sticky_rule": {"k": K, "retention_rank": RETENTION_RANK},
        "sticky_diagnostics": {
            **sticky_diag_totals,
            "mean_retained_per_signal": sticky_diag_totals["n_retained"] / n_iv,
            "mean_entered_per_signal": sticky_diag_totals["n_entered"] / n_iv,
            "mean_exited_per_signal": sticky_diag_totals["n_exited"] / n_iv,
            "mean_holdings": float(np.mean(n_holdings_list)) if n_holdings_list else None,
            "min_holdings": min(n_holdings_list) if n_holdings_list else None,
        },
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--provider-root", required=True)
    ap.add_argument("--manifest", required=True)
    ap.add_argument(
        "--out", default="docs/evidence/qlib-alpha158-sticky-2026-12-29.json"
    )
    ap.add_argument("--wall-clock-cap-s", type=int, default=900)
    args = ap.parse_args()

    t0 = time.time()
    screen = _load("qlib_alpha158_screen", "scripts/run_qlib_alpha158_screen.py")
    exp = screen.load_corrected()
    root = Path(args.provider_root)
    manifest = exp.verify_provider_manifest(root, ROOT / args.manifest)
    provider = root / "qlib_provider"
    full_calendar = exp.read_calendar(provider)
    calendar_dev = [d for d in full_calendar if d <= WINDOW_END]
    if not calendar_dev or calendar_dev[-1] > WINDOW_END:
        raise ValueError("dev truncation failed: fail closed")

    from advisorai.research.autoresearch import (
        BarsData,
        CampaignSpec,
        evaluate_incumbent,
        evaluate_scores,
    )

    bars = BarsData.from_provider(root, window_end=WINDOW_END)
    spec = CampaignSpec()
    incumbent = evaluate_incumbent(bars, spec)

    # Identical #375 signal path (regenerated; #375 saved no scores).
    scores, qdiag = screen.run_qlib_path(
        exp, root, provider, calendar_dev, t0, args.wall_clock_cap_s
    )
    completed = qdiag.pop("completed_years")
    eval_spec = CampaignSpec(dev_years=tuple(completed)) if completed else spec
    control = evaluate_scores(dict(scores), bars, eval_spec)
    sticky = sticky_evaluate(dict(scores), bars, eval_spec)

    # Fail-closed invariants: IC is a property of raw scores, untouched
    # by selection; sticky must reproduce control IC exactly.
    if (
        sticky["mean_ic"] is None
        or control["mean_ic"] is None
        or abs(sticky["mean_ic"] - control["mean_ic"]) > 1e-9
    ):
        raise ValueError(
            f"sticky/control IC mismatch: {sticky['mean_ic']} vs {control['mean_ic']}"
        )
    if sticky["n_intervals"] != control["n_intervals"]:
        raise ValueError("sticky/control interval count mismatch")

    turnover_cut = 0.5 * CONTROL_TURNOVER_375
    comparison = {
        "sticky_mean_ic": sticky["mean_ic"],
        "control_mean_ic": control["mean_ic"],
        "incumbent_mean_ic": incumbent["mean_ic"],
        "ic_375_incumbent": 0.017849379935796203,
        "delta_ic_sticky_minus_incumbent_same_run": (
            sticky["mean_ic"] - incumbent["mean_ic"]
        ),
        "campaign_ic_floor": IC_CAMPAIGN_FLOOR,
        "ic_gate_pass_ge_floor": sticky["mean_ic"] >= IC_CAMPAIGN_FLOOR,
        "sticky_pooled_net_pct": sticky["pooled_net_pct"],
        "control_pooled_net_pct": control["pooled_net_pct"],
        "incumbent_pooled_net_pct": incumbent["pooled_net_pct"],
        "delta_net_sticky_minus_control_pct": (
            sticky["pooled_net_pct"] - control["pooled_net_pct"]
        ),
        "delta_net_sticky_minus_incumbent_375_pct": (
            sticky["pooled_net_pct"] - INCUMBENT_NET_375_PCT
        ),
        "sticky_one_way_turnover": sticky["one_way_turnover"],
        "control_one_way_turnover": control["one_way_turnover"],
        "incumbent_one_way_turnover": incumbent["one_way_turnover"],
        "turnover_reduction_pct_vs_control_same_run": (
            (1.0 - sticky["one_way_turnover"] / control["one_way_turnover"]) * 100.0
            if control["one_way_turnover"]
            else None
        ),
        "ew_net_pct": incumbent["ew_net_pct"],
        "spy_net_pct": incumbent["spy_net_pct"],
        "sticky_fold_wins_vs_ew": sticky["fold_wins_vs_ew"],
        "control_fold_wins_vs_ew": control["fold_wins_vs_ew"],
        "partial_folds": len(completed) < len(screen.DEV_YEARS),
        # Preregistered primary success: net >= incumbent #375 AND
        # turnover at most half of #375 control (220.35/2 = 110.175).
        "prereg_net_threshold_pct": INCUMBENT_NET_375_PCT,
        "prereg_turnover_threshold": turnover_cut,
        "prereg_net_component_pass": sticky["pooled_net_pct"] >= INCUMBENT_NET_375_PCT,
        "prereg_turnover_component_pass": sticky["one_way_turnover"] <= turnover_cut,
        "prereg_primary_success": (
            sticky["pooled_net_pct"] >= INCUMBENT_NET_375_PCT
            and sticky["one_way_turnover"] <= turnover_cut
        ),
    }

    evidence = {
        "screen": "qlib-alpha158-sticky-2026-12-29",
        "preregistration": "docs/evidence/qlib-alpha158-sticky-2026-12-29.md @ 1d301f1 (BEFORE run)",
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
        "label_expr": screen.LABEL_EXPR,
        "dev_years": list(screen.DEV_YEARS),
        "signal_provenance": (
            "regenerated via identical #375 path "
            "(run_qlib_alpha158_screen.run_qlib_path, seed/config/folds "
            "unchanged); #375 saved no score series to reuse"
        ),
        "sticky_rule": {"k": K, "retention_rank": RETENTION_RANK},
        "incumbent_mom12_1": incumbent,
        "control_nonsticky_same_run": control,
        "sticky": sticky,
        "qlib_diag": qdiag,
        "comparison": comparison,
        "elapsed_s": time.time() - t0,
    }
    out = ROOT / args.out
    out.write_text(json.dumps(evidence, indent=1, sort_keys=True))
    print(json.dumps(comparison, indent=1))


if __name__ == "__main__":
    main()
