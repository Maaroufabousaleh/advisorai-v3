#!/usr/bin/env python3
"""Offline CVXPY optimizer bake-off: real solve, independent recheck, baselines.

Runs problem #1 of the portfolio-optimization evaluation plan end to end on a
frozen SYNTHETIC BTC/ETH fixture (past-only by construction: no market data,
no network, no credentials, no future labels): solves with both the CLARABEL
and OSQP backends through the real upstream CVXPY model, determinism-checks a
repeat run, independently rechecks feasibility outside the solver, compares the
candidate against every required benchmark through the existing
``PortfolioComparator``, and prints the immutable manifest as JSON.

Disabled by default: requires --enable-optimizer (the research-trial opt-in).
Writes nothing to canonical stores and submits no orders.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

if __package__ in {None, ""}:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from advisorai.portfolio.optimizer import (
    CVXPY_PIN,
    OptimizerInfeasible,
    OptimizerInput,
    candidate_manifest,
    compare_bakeoff,
    cvxpy_version,
    problem_hash,
    recheck_candidate,
    solve_mean_variance,
)


def build_problem(solver: str) -> OptimizerInput:
    return OptimizerInput(
        symbols=("BTC", "ETH"),
        expected_returns=(0.0008, 0.0005),
        covariance=((0.0016, 0.0006), (0.0006, 0.0011)),
        current_weights=(0.5, 0.5),
        risk_aversion=5.0,
        max_weight=0.8,
        max_turnover=0.4,
        cost_bps=10.0,
        solver=solver,  # type: ignore[arg-type]
        snapshot_id="optimizer-bakeoff-fixture-v1",
        as_of="2026-12-01T00:00:00+00:00",
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--enable-optimizer", action="store_true")
    parser.add_argument("--manifest-out", type=Path, default=None)
    args = parser.parse_args()
    if not args.enable_optimizer:
        print("optimizer trial is disabled by default; pass --enable-optimizer", file=sys.stderr)
        return 2

    import psutil

    process = psutil.Process()
    started = time.perf_counter()
    rss_before = process.memory_info().rss
    results: dict = {
        "schema": "advisorai.portfolio.optimizer-bakeoff.v1",
        "data_label": "SYNTHETIC",
        "upstream_pin": CVXPY_PIN,
        "cvxpy_version": cvxpy_version(),
    }
    try:
        for solver in ("CLARABEL", "OSQP"):
            problem = build_problem(solver)
            first = solve_mean_variance(problem, enabled=True)
            second = solve_mean_variance(problem, enabled=True)
            if first.weights != second.weights:
                raise OptimizerInfeasible(f"{solver} repeat run diverged: not deterministic")
            manifest = candidate_manifest(first, problem)
            if manifest["recheck"]:
                raise OptimizerInfeasible(
                    f"{solver} failed independent recheck: {manifest['recheck']}"
                )
            results[solver.lower()] = manifest
        clarabel = results["clarabel"]["weights"]
        osqp = results["osqp"]["weights"]
        results["backend_agreement"] = {
            symbol: abs(clarabel[symbol] - osqp[symbol]) for symbol in clarabel
        }
        problem = build_problem("CLARABEL")
        candidate = solve_mean_variance(problem, enabled=True)
        benchmark_recheck = recheck_candidate(candidate, problem)
        if benchmark_recheck:
            raise OptimizerInfeasible(
                f"benchmark candidate failed independent recheck: {list(benchmark_recheck)}"
            )
        results["benchmarks"] = [
            {
                "name": item.name,
                "expected_net_utility": str(item.expected_net_utility),
                "admitted": item.admitted,
                "rejection_reasons": list(item.rejection_reasons),
            }
            for item in compare_bakeoff(candidate, problem)
        ]
        results["input_hash"] = problem_hash(problem)
        results["verdict"] = "candidate rechecked clean and compared; RESEARCH ONLY, not admitted"
    except OptimizerInfeasible as exc:
        results["verdict"] = f"rejected: {exc}"
        print(json.dumps(results, indent=2, sort_keys=True))
        return 1
    results["wall_ms"] = round((time.perf_counter() - started) * 1000.0, 1)
    results["peak_rss_mib"] = round((process.memory_info().rss - rss_before) / 2**20, 3)
    rendered = json.dumps(results, indent=2, sort_keys=True)
    if args.manifest_out is not None:
        args.manifest_out.write_text(rendered + "\n", encoding="utf-8")
    print(rendered)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
