"""Deterministic v2 feature sweep executor (preregistered 2026-12-29).

Executes exactly the contract in
``docs/plans/deterministic-feature-sweep-preregistration-2026-12-29.md``
(frozen before any trial; refuses unless that document is in HEAD).
Thirteen frozen specs computed in-process from v2 ``FeatureFrame``
fields (closes/log returns/volumes only — no untrusted candidate code
is executed, so no sandbox path is used), scored through the frozen
#276 harness via ``evaluate_scores`` and labelled with
``decide_verdict`` (campaign thresholds, reporting only). Exploratory
dev only (≤2022 sealed), survivorship-labelled, zero LLM calls, no
promotion authority. CPU-only/serial by caller env.

Run: ADVISORAI_RUN_DET_SWEEP=1 python3 \
  scripts/run_deterministic_feature_sweep.py [--rerun-of-sha256 HEX]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import subprocess
import sys
import time
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from advisorai.research.autoresearch import (  # noqa: E402
    BarsData,
    CampaignSpec,
    _load_baselines,
    build_feature_frame,
    cross_sectional_pct_ranks,
    decide_verdict,
    evaluate_incumbent,
    evaluate_scores,
    rolling_std_causal,
)

PREREG_PATH = "docs/plans/deterministic-feature-sweep-preregistration-2026-12-29.md"
SCHEMA = "advisorai.deterministic-feature-sweep/v1"
REGIMES = (
    ("le2019", (2016, 2017, 2018, 2019)),
    ("2020", (2020,)),
    ("ge2021", (2021, 2022)),
)

# (id, family, frozen formula) — trial order is grid order (prereg).
GRID: tuple[tuple[str, str, str], ...] = (
    ("lv_rv10", "low-vol", "-rank10_vol(t)"),
    ("lv_rv20", "low-vol", "-rank20_vol(t)"),
    ("lv_rv60", "low-vol", "-rank60_vol(t)"),
    (
        "liq_mom63_5_shrink",
        "liquidity-conditioned momentum",
        "mom(5,63,t) x0.25 if liq_rank(t)<1/3 else mom(5,63,t)",
    ),
    (
        "liq_mom126_21_shrink",
        "liquidity-conditioned momentum",
        "mom(21,126,t) x0.25 if liq_rank(t)<1/3 else mom(21,126,t)",
    ),
    (
        "liq_rank_product",
        "liquidity x momentum interaction",
        "rank_pct(mom(5,63,t)) x liq_rank(t)",
    ),
    (
        "volint_mom63_voltrend",
        "volume interaction",
        "mom(5,63,t) x min(liq20(t)/liq20(t-20), 2.0)",
    ),
    ("vsm_mom10_rv20", "vol-scaled momentum / reward-to-vol", "mom(0,10,t)/rv20(t)"),
    ("vsm_mom21_rv20", "vol-scaled momentum / reward-to-vol", "mom(0,21,t)/rv20(t)"),
    ("rtv_mom63_5_rv20", "reward-to-vol", "mom(5,63,t)/rv20(t)"),
    ("rtv_mom126_21_rv20", "reward-to-vol", "mom(21,126,t)/rv20(t)"),
    (
        "rev1_volfilter",
        "reversal + vol filter",
        "rev(1,t) if rank20_vol(t)<2/3 else 0.25*rev(1,t)",
    ),
    (
        "rev5_volfilter",
        "reversal + vol filter",
        "rev(5,t) if rank20_vol(t)<2/3 else 0.25*rev(5,t)",
    ),
)


def _clean(obj: Any) -> Any:
    """Recursively coerce numpy-ish scalars to plain JSON types."""
    if isinstance(obj, dict):
        return {str(k): _clean(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_clean(v) for v in obj]
    if isinstance(obj, bool) or obj is None or isinstance(obj, (str, int)):
        return obj
    if isinstance(obj, float):
        return obj if math.isfinite(obj) else None
    return float(obj)


def _series_op(
    closes: tuple[float | None, ...], fn
) -> tuple[float | None, ...]:
    return tuple(fn(t) for t in range(len(closes)))


def build_score_matrices(
    bars: BarsData, signals: list[str]
) -> tuple[dict[str, dict[str, dict[str, float | None]]], dict[str, Any]]:
    """Compute the 13 frozen score matrices at signal dates from the
    v2 FeatureFrame fields. All derived series are trailing-only, so
    every value at index t uses rows <= t (PIT, #330 property)."""
    frame = build_feature_frame(bars)
    calendar = frame.calendar
    cal_idx = {d: i for i, d in enumerate(calendar)}
    sig_idx = [cal_idx[s] for s in signals]
    symbols = frame.symbols

    def _ok(v: float | None) -> float | None:
        return v if v is not None and math.isfinite(v) else None

    def _mom_series(skip: int, lb: int) -> dict[str, tuple[float | None, ...]]:
        out: dict[str, tuple[float | None, ...]] = {}
        for s in symbols:
            c = frame.closes[s]

            def val(t: int, c=c, skip=skip, lb=lb) -> float | None:
                if t < lb:
                    return None
                cur, old = _ok(c[t - skip]), _ok(c[t - lb])
                if cur is None or old is None or cur <= 0 or old <= 0:
                    return None
                return cur / old - 1.0

            out[s] = _series_op(c, val)
        return out

    def _rev_series(k: int) -> dict[str, tuple[float | None, ...]]:
        out: dict[str, tuple[float | None, ...]] = {}
        for s in symbols:
            c = frame.closes[s]

            def val(t: int, c=c, k=k) -> float | None:
                if t < k:
                    return None
                cur, old = _ok(c[t]), _ok(c[t - k])
                if cur is None or old is None or cur <= 0 or old <= 0:
                    return None
                return -(cur / old - 1.0)

            out[s] = _series_op(c, val)
        return out

    rv10 = {
        s: rolling_std_causal(frame.log_return[s], window=10, min_periods=10)
        for s in symbols
    }
    rv20 = frame.realized_vol_20
    rv60 = {
        s: rolling_std_causal(frame.log_return[s], window=60, min_periods=60)
        for s in symbols
    }
    rank_vol10 = cross_sectional_pct_ranks(rv10)
    rank_vol20 = cross_sectional_pct_ranks(rv20)
    rank_vol60 = cross_sectional_pct_ranks(rv60)
    liq_rank = frame.ranks["liquidity_20"]
    liq20 = frame.liquidity_20

    mom63_5 = _mom_series(5, 63)
    mom126_21 = _mom_series(21, 126)
    mom10 = _mom_series(0, 10)
    mom21 = _mom_series(0, 21)
    rev1 = _rev_series(1)
    rev5 = _rev_series(5)
    rank_mom63_5 = cross_sectional_pct_ranks(mom63_5)

    def _at(series_by_sym: dict[str, tuple[float | None, ...]], s: str, t: int):
        v = series_by_sym[s][t]
        return v if v is not None and math.isfinite(v) else None

    def _matrix(fn) -> dict[str, dict[str, float | None]]:
        return {
            s: {sig: fn(s, t) for sig, t in zip(signals, sig_idx, strict=True)}
            for s in symbols
        }

    def _shrink(mom, s: str, t: int):
        m, lr = _at(mom, s, t), _at(liq_rank, s, t)
        if m is None or lr is None:
            return None
        return m * 0.25 if lr < 1.0 / 3.0 else m

    def _rtv(mom, s: str, t: int):
        m, v = _at(mom, s, t), _at(rv20, s, t)
        if m is None or v is None or v <= 0:
            return None
        return m / v

    def _voltrend(s: str, t: int):
        m = _at(mom63_5, s, t)
        now, prev = _ok(liq20[s][t]), (_ok(liq20[s][t - 20]) if t >= 20 else None)
        if m is None or now is None or prev is None or prev <= 0:
            return None
        return m * min(now / prev, 2.0)

    def _revfilt(rev, s: str, t: int):
        r, rv = _at(rev, s, t), _at(rank_vol20, s, t)
        if r is None or rv is None:
            return None
        return r if rv < 2.0 / 3.0 else 0.25 * r

    def _negrank(ranks, s: str, t: int):
        v = _at(ranks, s, t)
        return None if v is None else -v

    matrices: dict[str, dict[str, dict[str, float | None]]] = {
        "lv_rv10": _matrix(lambda s, t: _negrank(rank_vol10, s, t)),
        "lv_rv20": _matrix(lambda s, t: _negrank(rank_vol20, s, t)),
        "lv_rv60": _matrix(lambda s, t: _negrank(rank_vol60, s, t)),
        "liq_mom63_5_shrink": _matrix(lambda s, t: _shrink(mom63_5, s, t)),
        "liq_mom126_21_shrink": _matrix(lambda s, t: _shrink(mom126_21, s, t)),
        "liq_rank_product": _matrix(
            lambda s, t: (
                None
                if _at(rank_mom63_5, s, t) is None or _at(liq_rank, s, t) is None
                else _at(rank_mom63_5, s, t) * _at(liq_rank, s, t)
            )
        ),
        "volint_mom63_voltrend": _matrix(_voltrend),
        "vsm_mom10_rv20": _matrix(lambda s, t: _rtv(mom10, s, t)),
        "vsm_mom21_rv20": _matrix(lambda s, t: _rtv(mom21, s, t)),
        "rtv_mom63_5_rv20": _matrix(lambda s, t: _rtv(mom63_5, s, t)),
        "rtv_mom126_21_rv20": _matrix(lambda s, t: _rtv(mom126_21, s, t)),
        "rev1_volfilter": _matrix(lambda s, t: _revfilt(rev1, s, t)),
        "rev5_volfilter": _matrix(lambda s, t: _revfilt(rev5, s, t)),
    }
    info = {
        "frame_version": frame.version,
        "n_symbols": len(symbols),
        "n_signals": len(signals),
        "sig_first": signals[0] if signals else None,
        "sig_last": signals[-1] if signals else None,
    }
    return matrices, info


def _fmt(v: Any, digits: int = 4) -> str:
    if v is None:
        return "—"
    if isinstance(v, float):
        return f"{v:.{digits}f}"
    return str(v)


def _metrics_subset(m: dict[str, Any]) -> dict[str, Any]:
    return {
        k: m.get(k)
        for k in (
            "mean_ic",
            "pooled_net_pct",
            "ew_net_pct",
            "one_way_turnover",
            "pooled_max_drawdown_pct",
            "fold_wins_vs_ew",
            "n_folds",
            "n_intervals",
        )
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--provider-root",
        type=Path,
        default=Path("/home/maaro/omp-campaign3-data/qlib-universe"),
    )
    parser.add_argument(
        "--manifest",
        type=Path,
        default=ROOT / "docs/evidence/qlib-universe-manifest-rebuilt-2026-12-13.json",
    )
    parser.add_argument(
        "--evidence-out",
        type=Path,
        default=ROOT / "docs/evidence/deterministic-feature-sweep-2026-12-29.json",
    )
    parser.add_argument("--rerun-of-sha256", default=None)
    args = parser.parse_args()

    if os.environ.get("ADVISORAI_RUN_DET_SWEEP") != "1":
        print("refused: set ADVISORAI_RUN_DET_SWEEP=1 to run the det sweep")
        return 2
    if not args.provider_root.is_dir() or not args.manifest.is_file():
        print("refused: provider root or manifest missing")
        return 2
    head = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True, check=True
    ).stdout.strip()
    prereg_in_head = (
        subprocess.run(
            ["git", "cat-file", "-e", f"HEAD:{PREREG_PATH}"],
            cwd=ROOT,
            capture_output=True,
            text=True,
        ).returncode
        == 0
    )
    if not prereg_in_head:
        print("refused: preregistration not in HEAD (prereg must predate trials)")
        return 2
    if len(GRID) > 14:
        print(f"refused: grid exceeds 14 specs ({len(GRID)})")
        return 2

    spec = CampaignSpec(
        campaign_id="det-sweep-2026-12-29",
        hypothesis_families=tuple(f for _i, f, _x in GRID),
        trial_budget=len(GRID),
        call_budget=len(GRID),
        wall_budget_seconds=3600.0,
        ic_min=0.03,
        ic_tightening_per_trial=0.001,
        min_delta=0.005,
        min_fold_wins=4,
        dev_years=tuple(range(2016, 2023)),
        window_end="2022-12-31",
        seeds=(12345,),
        top_k=20,
        trial_timeout_seconds=300.0,
        incumbent_name="mom12_1",
        feature_contract_version=2,
    )

    started_wall = time.monotonic()
    started_at = datetime.fromtimestamp(time.time(), UTC).isoformat()

    baselines = _load_baselines()
    manifest = baselines.exp.verify_provider_manifest(args.provider_root, args.manifest)
    manifest_sha256 = hashlib.sha256(args.manifest.read_bytes()).hexdigest()
    bars = BarsData.from_provider(args.provider_root, window_end=spec.window_end)
    assert bars.max_date is not None and bars.max_date <= spec.window_end
    if not bars.volumes:
        print("refused: provider carries no volume series (v2 cannot run)")
        return 2

    incumbent = _clean(evaluate_incumbent(bars, spec))
    inc_ic = incumbent.get("mean_ic")

    signals = baselines.signal_dates_iso(list(bars.calendar), list(spec.dev_years))
    matrices, frame_info = build_score_matrices(bars, signals)

    rows: list[dict[str, Any]] = []
    errors: dict[str, str] = {}
    for idx, (spec_id, family, formula) in enumerate(GRID):
        try:
            metrics = _clean(evaluate_scores(matrices[spec_id], bars, spec))
        except Exception as exc:  # recorded, never hidden
            errors[spec_id] = f"{type(exc).__name__}:{exc}"[:300]
            rows.append(
                {
                    "trial_index": idx,
                    "id": spec_id,
                    "family": family,
                    "formula": formula,
                    "error": errors[spec_id],
                    "metrics": None,
                    "decide": {"verdict": "error", "reasons": [errors[spec_id]],
                               "adjusted_ic_min": spec.adjusted_ic_min(idx)},
                }
            )
            continue
        verdict, reasons, adjusted = decide_verdict(metrics, inc_ic, spec, idx)
        rows.append(
            {
                "trial_index": idx,
                "id": spec_id,
                "family": family,
                "formula": formula,
                "metrics": metrics,
                "decide": {
                    "verdict": verdict,
                    "reasons": list(reasons),
                    "adjusted_ic_min": adjusted,
                    "trials_attempted": idx,
                },
            }
        )
        print(
            f"[{idx:2d}] {spec_id:24s} ic={_fmt(metrics.get('mean_ic'))} "
            f"net={_fmt(metrics.get('pooled_net_pct'), 2)} "
            f"ew={_fmt(metrics.get('ew_net_pct'), 2)} "
            f"wins={metrics.get('fold_wins_vs_ew')} verdict={verdict}",
            flush=True,
        )

    def _rank_key(r: dict[str, Any]):
        m = r.get("metrics") or {}
        ic = m.get("mean_ic")
        net = m.get("pooled_net_pct")
        return (
            ic is None,
            -(ic if ic is not None else 0.0),
            -(net if net is not None else 0.0),
        )

    ranked = sorted(rows, key=_rank_key)
    for rank, r in enumerate(ranked, start=1):
        r["rank_by_ic"] = rank

    # Regime splits for the top-3 by mean IC (same evaluator).
    regimes: dict[str, Any] = {}
    for r in ranked[:3]:
        if r.get("metrics") is None:
            continue
        entry: dict[str, Any] = {}
        for name, years in REGIMES:
            rm = _clean(
                evaluate_scores(
                    matrices[r["id"]], bars, replace(spec, dev_years=years)
                )
            )
            sub = _metrics_subset(rm)
            sub["years"] = list(years)
            entry[name] = sub
        regimes[r["id"]] = entry

    hash_payload = _clean(
        {
            "specs": [
                {
                    "id": r["id"],
                    "family": r["family"],
                    "metrics": r.get("metrics"),
                    "decide": r.get("decide"),
                    "error": r.get("error"),
                }
                for r in rows
            ],
            "incumbent": incumbent,
            "regimes": regimes,
        }
    )
    results_sha256 = hashlib.sha256(
        json.dumps(hash_payload, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    rerun_match: bool | None = None
    if args.rerun_of_sha256 is not None:
        rerun_match = results_sha256 == args.rerun_of_sha256
        print(f"rerun_of={args.rerun_of_sha256} computed={results_sha256} "
              f"match={rerun_match}")
        if not rerun_match:
            print("refused: rerun hash mismatch (non-deterministic sweep)")
            return 3

    finished_at = datetime.now(UTC).isoformat()
    evidence: dict[str, Any] = {
        "schema": SCHEMA,
        "started_at": started_at,
        "finished_at": finished_at,
        "head_at_run_start": head,
        "preregistration": PREREG_PATH,
        "preregistration_sha256": hashlib.sha256(
            (ROOT / PREREG_PATH).read_bytes()
        ).hexdigest(),
        "preregistration_in_head_before_trials": prereg_in_head,
        "scope": "exploratory-dev only; survivorship-labelled; no promotion",
        "promoted": False,
        "llm_calls": 0,
        "spec": {
            "campaign_id": spec.campaign_id,
            "ic_min": spec.ic_min,
            "ic_tightening_per_trial": spec.ic_tightening_per_trial,
            "min_delta": spec.min_delta,
            "min_fold_wins": spec.min_fold_wins,
            "dev_years": list(spec.dev_years),
            "window_end": spec.window_end,
            "top_k": spec.top_k,
            "incumbent_name": spec.incumbent_name,
            "feature_contract_version": spec.feature_contract_version,
            "n_specs": len(GRID),
        },
        "provider": {
            "root": str(args.provider_root),
            "manifest": str(args.manifest.relative_to(ROOT)) if args.manifest.is_relative_to(ROOT) else str(args.manifest),
            "manifest_sha256": manifest_sha256,
            "manifest_verified_files": len(manifest.get("provider_files") or {}),
            "bars_max_date": bars.max_date,
            "bars_n_symbols": len(bars.closes),
            "bars_n_volume_symbols": len(bars.volumes),
            "bars_calendar_days": len(bars.calendar),
            "sealed_2023plus": bars.max_date is not None and bars.max_date <= "2022-12-31",
        },
        "frame": frame_info,
        "incumbent_reevaluated": incumbent,
        "specs": rows,
        "ranked_ids_by_ic": [r["id"] for r in ranked],
        "regimes_top3": regimes,
        "errors": errors,
        "results_sha256": results_sha256,
        "rerun_of_sha256": args.rerun_of_sha256,
        "rerun_match": rerun_match,
        "wall_seconds": round(time.monotonic() - started_wall, 3),
    }
    args.evidence_out.write_text(
        json.dumps(_clean(evidence), indent=1, sort_keys=True) + "\n", encoding="utf-8"
    )

    # ---- Markdown evidence (deterministic content; no wall times) ----
    best = ranked[0] if ranked else None
    lines: list[str] = []
    lines.append("# Deterministic v2 Feature Sweep — Evidence (2026-12-29 preregistration)")
    lines.append("")
    lines.append(
        "Machine record: `deterministic-feature-sweep-2026-12-29.json` (same dir). "
        "Preregistration: `docs/plans/deterministic-feature-sweep-preregistration-2026-12-29.md` "
        f"(committed before any trial; in HEAD at run start `{head[:12]}…`)."
    )
    lines.append("")
    lines.append(
        "**Scope: exploratory-dev only (≤2022), survivorship-labelled. No promotion "
        "authority; `keep` below is the declarative `decide_verdict` reporting label "
        "only. 0 LLM calls; CPU-only serial.**"
    )
    lines.append("")
    lines.append("## Ranked results — all 13 frozen specs (no cherry-picking)")
    lines.append("")
    lines.append(
        "| Rank | Spec | Family | Mean IC | Pooled net % | EW net % | Net−EW % | "
        "Fold wins | Turnover (1-way) | Max DD % | Verdict |"
    )
    lines.append("|---|---|---|---|---|---|---|---|---|---|---|")
    for r in ranked:
        m = r.get("metrics") or {}
        net, ew = m.get("pooled_net_pct"), m.get("ew_net_pct")
        delta = (
            f"{net - ew:.2f}"
            if isinstance(net, (int, float)) and isinstance(ew, (int, float))
            else "—"
        )
        lines.append(
            f"| {r['rank_by_ic']} | `{r['id']}` | {r['family']} | "
            f"{_fmt(m.get('mean_ic'))} | {_fmt(net, 2)} | {_fmt(ew, 2)} | {delta} | "
            f"{m.get('fold_wins_vs_ew', '—')}/{m.get('n_folds', '—')} | "
            f"{_fmt(m.get('one_way_turnover'), 3)} | "
            f"{_fmt(m.get('pooled_max_drawdown_pct'), 2)} | {r['decide']['verdict']} |"
        )
    lines.append("")
    lines.append(
        f"Baseline incumbent `mom12_1` (re-evaluated, identical harness): "
        f"mean IC {_fmt(incumbent.get('mean_ic'))}, pooled net "
        f"{_fmt(incumbent.get('pooled_net_pct'), 2)}%, EW pooled net "
        f"{_fmt(incumbent.get('ew_net_pct'), 2)}%, fold wins "
        f"{incumbent.get('fold_wins_vs_ew')}/{incumbent.get('n_folds')}, "
        f"turnover {_fmt(incumbent.get('one_way_turnover'), 3)}, max DD "
        f"{_fmt(incumbent.get('pooled_max_drawdown_pct'), 2)}%."
    )
    lines.append("")
    if best is not None and best.get("metrics"):
        bm = best["metrics"]
        dec = best["decide"]
        lines.append("## Best-spec verdict (honest)")
        lines.append("")
        lines.append(
            f"Best by pooled IC is `{best['id']}` ({best['formula']}; "
            f"mean IC {_fmt(bm.get('mean_ic'))} vs incumbent "
            f"{_fmt(inc_ic)} and adjusted floor {dec['adjusted_ic_min']:.4f} at "
            f"trial {best['trial_index']}; pooled net "
            f"{_fmt(bm.get('pooled_net_pct'), 2)}% vs EW "
            f"{_fmt(bm.get('ew_net_pct'), 2)}%; fold wins "
            f"{bm.get('fold_wins_vs_ew')}/{bm.get('n_folds')}). "
            f"Declarative verdict: **{dec['verdict']}**"
            + (
                "."
                if not dec["reasons"]
                else f"; failed: {'; '.join(dec['reasons'])}."
            )
        )
        lines.append("")
        lines.append(
            "This clears (or fails) only the frozen reporting thresholds on "
            "survivorship-conditioned dev data. It is **not** a promotion, "
            "admission, or readiness claim of any kind."
        )
        lines.append("")
    lines.append("## Regime splits — top 3 by mean IC")
    lines.append("")
    lines.append(
        "| Spec | Regime | Years | Mean IC | Pooled net % | EW net % | Fold wins | Turnover | Max DD % |"
    )
    lines.append("|---|---|---|---|---|---|---|---|---|")
    for spec_id, regs in regimes.items():
        r = next(x for x in rows if x["id"] == spec_id)
        rr = regs
        for name, _years in REGIMES:
            s = rr[name]
            lines.append(
                f"| `{spec_id}` (rank {r['rank_by_ic']}) | {name} | "
                f"{s['years'][0]}–{s['years'][-1]} | {_fmt(s.get('mean_ic'))} | "
                f"{_fmt(s.get('pooled_net_pct'), 2)} | {_fmt(s.get('ew_net_pct'), 2)} | "
                f"{s.get('fold_wins_vs_ew')}/{s.get('n_folds')} | "
                f"{_fmt(s.get('one_way_turnover'), 3)} | "
                f"{_fmt(s.get('pooled_max_drawdown_pct'), 2)} |"
            )
    lines.append("")
    lines.append("## Reproducibility & method")
    lines.append("")
    lines.append(
        f"- `results_sha256` (canonical specs + incumbent + regimes payload): "
        f"`{results_sha256}`."
    )
    if rerun_match is not None:
        lines.append(
            f"- Rerun check: second run reproduced sha "
            f"`{args.rerun_of_sha256}` — match={rerun_match} (identical)."
        )
    lines.append(
        "- Scores computed in-process from v2 `FeatureFrame` fields at signal "
        "dates (`build_feature_frame`, `rolling_std_causal`, "
        "`cross_sectional_pct_ranks`); all inputs trailing-only (PIT). "
        "Metrics via frozen #276 `evaluate_scores`; labels via "
        "`decide_verdict` (floor IC adj = 0.03 + 0.001×trial_index, "
        "incumbent + 0.005, pooled net > EW, ≥4 fold wins)."
    )
    lines.append(
        f"- Data: {evidence['provider']['bars_n_symbols']} symbols, "
        f"{evidence['provider']['bars_calendar_days']} dev calendar days to "
        f"{bars.max_date} (2023+ sealed), manifest verified "
        f"({evidence['provider']['manifest_verified_files']} files)."
    )
    if errors:
        lines.append(f"- Spec errors (recorded, not hidden): {errors}")
    lines.append("- Promoted: false. LLM calls: 0.")
    lines.append("")
    args.evidence_out.with_suffix(".md").write_text(
        "\n".join(lines), encoding="utf-8"
    )
    print(f"wrote {args.evidence_out} sha={results_sha256}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
