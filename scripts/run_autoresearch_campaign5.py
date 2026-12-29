"""Autoresearch Campaign 5 executor (preregistered 2026-12-29).

Formal closure trial of the #377 sticky-Qlib variant: the single
frozen rule (K=20, retain held names ranked <=30, fill only from the
current Top-20) evaluated as campaign trial 0 through the frozen
autoresearch gates (decide_verdict: IC >= 0.03 + 0.001*trial,
IC >= incumbent + 0.005, net > EW, folds >= 4/7). Signals are
regenerated via the identical #375/#377 path
(run_qlib_alpha158_screen.run_qlib_path); sticky weights come from
run_qlib_alpha158_sticky.sticky_evaluate by import, never
re-implemented. The same-run non-sticky control must reproduce #375
IC 0.021544954659850776 to <1e-9 (harness sanity, fail-closed).

Refuses to run unless the preregistration
(docs/plans/autoresearch-campaign5-preregistration-2026-12-29.md) is
in HEAD, ADVISORAI_RUN_CAMPAIGN5=1, and the campaign-5 evidence does
not yet exist (execute-once guard; campaigns 1-4 / #351 pattern).

Safety: CPU-only serial, e.g.
  CUDA_VISIBLE_DEVICES="" OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 \
  OPENBLAS_NUM_THREADS=1 nice -n 15 /tmp/omp-qlib-venv/bin/python \
    scripts/run_autoresearch_campaign5.py \
    --provider-root /home/maaro/omp-campaign3-data/qlib-universe \
    --manifest docs/evidence/qlib-universe-manifest-rebuilt-2026-12-13.json
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import inspect
import json
import os
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

# Thread caps must be set before numpy/lightgbm/qlib load their pools.
for _v in ("OMP_NUM_THREADS", "MKL_NUM_THREADS", "OPENBLAS_NUM_THREADS"):
    os.environ[_v] = "1"
os.environ["CUDA_VISIBLE_DEVICES"] = ""

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

PREREG_PATH = "docs/plans/autoresearch-campaign5-preregistration-2026-12-29.md"
SCHEMA = "advisorai.autoresearch-campaign5/v1"
IC_375 = 0.021544954659850776  # docs/evidence/qlib-alpha158-screen-sidecar-2026-12-29.json
INCUMBENT_IC_375 = 0.017849379935796203
TOL = 1e-9
HYPOTHESIS = (
    "Qlib Alpha158 + LightGBM weekly signals (#375/#377 path) with "
    "sticky Top20 holdings selection: K=20, retain held names ranked "
    "<=30, fill only from current Top-20, equal-weight (frozen #377 rule)"
)


def _load(name: str, rel: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / rel)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {rel}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _registry_counts(registry) -> dict[str, object]:
    counts: dict[str, object] = {}
    for record_type in ("factor", "experiment", "validation", "promotion"):
        try:
            counts[record_type] = registry.count(record_type)
        except Exception as exc:  # recorded, never hidden
            counts[record_type] = f"error:{type(exc).__name__}:{exc}"[:300]
    return counts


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
        "--work-dir", type=Path, default=ROOT / "var/research-campaign5"
    )
    parser.add_argument(
        "--evidence-out",
        type=Path,
        default=ROOT / "docs/evidence/autoresearch-campaign5-2026-12-29.json",
    )
    parser.add_argument("--wall-clock-cap-s", type=int, default=900)
    args = parser.parse_args()

    if os.environ.get("ADVISORAI_RUN_CAMPAIGN5") != "1":
        print("refused: set ADVISORAI_RUN_CAMPAIGN5=1 to run campaign 5")
        return 2
    if args.evidence_out.exists():
        print("refused: evidence already exists (campaign executes ONCE)")
        return 2
    for name, path in (
        ("provider_root", args.provider_root),
        ("manifest", args.manifest),
    ):
        if not path.is_dir() and not path.is_file():
            print(f"refused: {name} missing: {path}")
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

    from advisorai.research.autoresearch import (
        BarsData,
        CampaignSpec,
        TrialRecord,
        _store_trial,
        _trial_uid,
        decide_verdict,
        evaluate_incumbent,
        evaluate_scores,
    )
    from advisorai.research.registry import ResearchRegistry

    spec = CampaignSpec(
        campaign_id="campaign5-2026-12-29",
        hypothesis_families=("sticky-qlib",),
        trial_budget=1,
        call_budget=1,
        wall_budget_seconds=float(args.wall_clock_cap_s),
        ic_min=0.03,
        ic_tightening_per_trial=0.001,
        min_delta=0.005,
        min_fold_wins=4,
        dev_years=tuple(range(2016, 2023)),
        window_end="2022-12-31",
        seeds=(12345,),
        top_k=20,
        trial_timeout_seconds=float(args.wall_clock_cap_s),
        incumbent_name="mom12_1",
        feature_contract_version=1,
    )

    t0 = time.time()
    trial_started = time.monotonic()
    created = datetime.now(UTC)

    screen = _load("qlib_alpha158_screen", "scripts/run_qlib_alpha158_screen.py")
    sticky_mod = _load("qlib_alpha158_sticky", "scripts/run_qlib_alpha158_sticky.py")
    exp = screen.load_corrected()
    root = args.provider_root
    manifest = exp.verify_provider_manifest(root, args.manifest)
    manifest_sha256 = hashlib.sha256(args.manifest.read_bytes()).hexdigest()
    provider = root / "qlib_provider"
    full_calendar = exp.read_calendar(provider)
    calendar_dev = [d for d in full_calendar if d <= spec.window_end]
    if not calendar_dev or calendar_dev[-1] > spec.window_end:
        print("refused: dev truncation failed (fail closed)")
        return 2

    bars = BarsData.from_provider(root, window_end=spec.window_end)
    assert bars.max_date is not None and bars.max_date <= spec.window_end
    incumbent = evaluate_incumbent(bars, spec)
    incumbent_ic = incumbent.get("mean_ic")

    registry = ResearchRegistry(args.work_dir / "research-registry.sqlite3")
    counts_before = _registry_counts(registry)

    metrics: dict | None = None
    control: dict | None = None
    qdiag: dict = {}
    completed: list[int] = []
    verdict = "crash"
    reasons: tuple[str, ...] = ()
    harness_error: str | None = None
    try:
        scores, qdiag = screen.run_qlib_path(
            exp, root, provider, calendar_dev, t0, args.wall_clock_cap_s
        )
        completed = list(qdiag.pop("completed_years"))
        eval_spec = (
            CampaignSpec(
                campaign_id=spec.campaign_id,
                hypothesis_families=spec.hypothesis_families,
                trial_budget=spec.trial_budget,
                call_budget=spec.call_budget,
                wall_budget_seconds=spec.wall_budget_seconds,
                ic_min=spec.ic_min,
                ic_tightening_per_trial=spec.ic_tightening_per_trial,
                min_delta=spec.min_delta,
                min_fold_wins=spec.min_fold_wins,
                dev_years=tuple(completed),
                window_end=spec.window_end,
                seeds=spec.seeds,
                top_k=spec.top_k,
                trial_timeout_seconds=spec.trial_timeout_seconds,
                incumbent_name=spec.incumbent_name,
                feature_contract_version=spec.feature_contract_version,
            )
            if completed
            else spec
        )
        control = evaluate_scores(dict(scores), bars, eval_spec)
        metrics = sticky_mod.sticky_evaluate(dict(scores), bars, eval_spec)
        # Fail-closed harness invariants (preregistration).
        if control["mean_ic"] is None or abs(control["mean_ic"] - IC_375) > TOL:
            raise ValueError(
                f"control_ic_sanity_failed:{control['mean_ic']}!={IC_375}"
            )
        if metrics["mean_ic"] is None or abs(metrics["mean_ic"] - control["mean_ic"]) > TOL:
            raise ValueError(
                f"sticky_control_ic_mismatch:{metrics['mean_ic']}!={control['mean_ic']}"
            )
        if metrics["n_intervals"] != control["n_intervals"]:
            raise ValueError("sticky_control_interval_count_mismatch")
        verdict, reasons, _adjusted = decide_verdict(
            metrics,
            float(incumbent_ic) if incumbent_ic is not None else None,
            spec,
            0,
        )
    except Exception as exc:  # crash is a first-class logged trial
        harness_error = f"{type(exc).__name__}: {exc}"
        verdict, reasons, metrics = "crash", (harness_error,), metrics

    code = (
        "# Campaign 5 candidate: frozen #377 sticky rule (K=20, retain <=30, "
        "fill Top20)\n"
        + inspect.getsource(sticky_mod.sticky_weights)
        + "\n# Signals: run_qlib_alpha158_screen.run_qlib_path "
        "(identical #375/#377 path, seed 20261210, pyqlib 0.9.7)\n"
    )
    code_sha = hashlib.sha256(code.encode()).hexdigest()
    record = TrialRecord(
        trial_id=str(_trial_uid(spec, 0, code_sha, "trial")),
        campaign_id=spec.campaign_id,
        trial_index=0,
        hypothesis_summary=HYPOTHESIS,
        family="sticky-qlib",
        code_sha256=code_sha,
        verdict=verdict,
        metrics=metrics,
        adjusted_ic_min=spec.adjusted_ic_min(0),
        incumbent_mean_ic=float(incumbent_ic) if incumbent_ic is not None else None,
        reasons=reasons,
        calls_used=0,
        wall_seconds=time.monotonic() - trial_started,
        promoted=False,
    )
    assert record.promoted is False
    _store_trial(registry, spec, record, code, metrics, created)
    counts_after = _registry_counts(registry)

    factor_id = _trial_uid(spec, 0, code_sha, "factor")
    experiment_id = _trial_uid(spec, 0, code_sha, "experiment")
    factor_retrieved = registry.get(factor_id)
    experiment_retrieved = registry.get(experiment_id)
    persistence = {
        "registry_path": str(args.work_dir / "research-registry.sqlite3"),
        "counts_before": counts_before,
        "counts_after": counts_after,
        "factor_id": str(factor_id),
        "factor_status": str(getattr(factor_retrieved, "status", None)),
        "experiment_id": str(experiment_id),
        "experiment_status": str(getattr(experiment_retrieved, "status", None)),
        "retrieval_all_true": factor_retrieved is not None and experiment_retrieved is not None,
        "promotion_count_unchanged": counts_after.get("promotion") == counts_before.get("promotion"),
    }

    gate_legs = None
    if metrics is not None:
        mean_ic = metrics.get("mean_ic")
        gate_legs = {
            "ic_ge_adjusted_floor_0.030": bool(
                mean_ic is not None and float(mean_ic) >= spec.adjusted_ic_min(0)
            ),
            "ic_ge_incumbent_plus_0.005": bool(
                mean_ic is not None
                and incumbent_ic is not None
                and float(mean_ic) >= float(incumbent_ic) + spec.min_delta
            ),
            "net_gt_ew": bool(
                metrics.get("pooled_net_pct") is not None
                and metrics.get("ew_net_pct") is not None
                and float(metrics["pooled_net_pct"]) > float(metrics["ew_net_pct"])
            ),
            "folds_ge_4_of_7": bool(int(metrics.get("fold_wins_vs_ew") or 0) >= 4),
        }

    evidence = {
        "schema": SCHEMA,
        "started_at": datetime.fromtimestamp(t0, UTC).isoformat(),
        "finished_at": datetime.now(UTC).isoformat(),
        "head_at_run_start": head,
        "preregistration": PREREG_PATH,
        "preregistration_in_head_before_trials": prereg_in_head,
        "campaign_id": spec.campaign_id,
        "trial_index": 0,
        "adjusted_ic_floor": spec.adjusted_ic_min(0),
        "incumbent_threshold_ic_plus_0.005": (
            float(incumbent_ic) + spec.min_delta if incumbent_ic is not None else None
        ),
        "expected_verdict_preregistered": "discard",
        "hypothesis": HYPOTHESIS,
        "sticky_rule": {"k": 20, "retention_rank": 30, "fill": "Top20"},
        "signal_provenance": (
            "regenerated via identical #375/#377 path "
            "(run_qlib_alpha158_screen.run_qlib_path, seed/config/folds "
            "unchanged); #375 saved no score series to reuse"
        ),
        "provider": {
            "root": str(root),
            "manifest": str(args.manifest),
            "manifest_sha256": manifest_sha256,
            "manifest_verified_files": len(manifest.get("provider_files") or {}),
            "instruments": len(exp.read_instruments(provider)),
            "calendar_dev": [calendar_dev[0], calendar_dev[-1], len(calendar_dev)],
            "bars_max_date": bars.max_date,
            "sealed_2023plus": bars.max_date is not None and bars.max_date <= "2022-12-31",
        },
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
        "incumbent_reevaluated": incumbent,
        "control_nonsticky_same_run": control,
        "control_ic_375_exact": IC_375,
        "control_ic_delta_vs_375": (
            float(control["mean_ic"]) - IC_375 if control and control.get("mean_ic") is not None else None
        ),
        "harness_error": harness_error,
        "qlib_diag": qdiag,
        "completed_years": completed,
        "partial_folds": len(completed) < 7,
        "trial": record.to_dict(),
        "gate_legs": gate_legs,
        "persistence": persistence,
        "promoted": False,
        "elapsed_s": time.time() - t0,
    }
    args.evidence_out.parent.mkdir(parents=True, exist_ok=True)
    args.evidence_out.write_text(
        json.dumps(evidence, indent=1, sort_keys=True, default=str) + "\n"
    )
    print(
        json.dumps(
            {
                "verdict": verdict,
                "reasons": list(reasons),
                "gate_legs": gate_legs,
                "mean_ic": (metrics or {}).get("mean_ic"),
                "control_mean_ic": (control or {}).get("mean_ic"),
                "pooled_net_pct": (metrics or {}).get("pooled_net_pct"),
                "ew_net_pct": (metrics or {}).get("ew_net_pct"),
                "fold_wins_vs_ew": (metrics or {}).get("fold_wins_vs_ew"),
                "factor_status": persistence["factor_status"],
                "experiment_status": persistence["experiment_status"],
                "elapsed_s": evidence["elapsed_s"],
            },
            indent=1,
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
