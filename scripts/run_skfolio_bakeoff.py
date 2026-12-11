#!/usr/bin/env python3
"""Offline skfolio challenger bake-off: real fit, independent recheck, baselines.

Second leg of the portfolio-optimization bakeoff. Runs problem #1 of the
portfolio-optimization evaluation plan end to end on the same frozen
SYNTHETIC BTC/ETH fixture as the CVXPY trial (past-only by construction: no
market data, no network, no credentials, no future labels): fits skfolio
MeanRisk MAXIMIZE_UTILITY on a deterministically seeded SYNTHETIC panel,
determinism-checks a repeat run, independently rechecks feasibility outside
the fitter, asserts numeric agreement against the CVXPY-leg reference values
(copied from PR #230's committed manifest, no dependency on that branch) plus
an optional live CVXPY re-solve when cvxpy is installed, compares the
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

from advisorai.portfolio.skfolio_optimizer import (
    AGREEMENT_TOL_UTILITY,
    AGREEMENT_TOL_WEIGHT,
    CVXPY_REFERENCE,
    SKFOLIO_PIN,
    SkfolioInfeasible,
    SkfolioInput,
    agreement_vs_cvxpy,
    candidate_manifest,
    compare_bakeoff,
    problem_hash,
    recheck_candidate,
    skfolio_version,
    solve_skfolio_utility,
)


def build_problem() -> SkfolioInput:
    # Same frozen fixture values as the CVXPY trial leg.
    return SkfolioInput(
        symbols=("BTC", "ETH"),
        expected_returns=(0.0008, 0.0005),
        covariance=((0.0016, 0.0006), (0.0006, 0.0011)),
        current_weights=(0.5, 0.5),
        risk_aversion=5.0,
        max_weight=0.8,
        max_turnover=0.4,
        cost_bps=10.0,
        snapshot_id="optimizer-bakeoff-fixture-v1",
        as_of="2026-12-01T00:00:00+00:00",
    )


def live_cvxpy_weights(problem: SkfolioInput) -> dict[str, float] | None:
    """Minimal live CVXPY re-solve of the same frozen problem (own code).

    Returns None when cvxpy is not installed; the committed-reference
    assertion below still applies.
    """
    try:
        import cvxpy as cp
        import numpy as np
    except ImportError:
        return None
    weights = cp.Variable(len(problem.symbols))
    mu = np.array(problem.expected_returns)
    sigma = np.array([list(row) for row in problem.covariance])
    current = np.array(problem.current_weights)
    trade = weights - current
    objective = (
        mu @ weights
        - problem.risk_aversion * cp.quad_form(weights, sigma)
        - (problem.cost_bps / 10_000.0) * cp.norm1(trade)
    )
    program = cp.Problem(
        cp.Maximize(objective),
        [
            cp.sum(weights) == 1.0,
            weights >= 0.0,
            weights <= problem.max_weight,
            cp.norm1(trade) <= problem.max_turnover,
        ],
    )
    program.solve(solver="CLARABEL")
    if str(program.status) != "optimal" or weights.value is None:
        return None
    return {s: float(w) for s, w in zip(problem.symbols, weights.value, strict=True)}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--enable-optimizer", action="store_true")
    parser.add_argument("--manifest-out", type=Path, default=None)
    args = parser.parse_args()
    if not args.enable_optimizer:
        print("skfolio trial is disabled by default; pass --enable-optimizer", file=sys.stderr)
        return 2

    import psutil

    process = psutil.Process()
    started = time.perf_counter()
    rss_before = process.memory_info().rss
    results: dict = {
        "schema": "advisorai.portfolio.skfolio-bakeoff.v1",
        "data_label": "SYNTHETIC",
        "upstream_pin": SKFOLIO_PIN,
        "skfolio_version": skfolio_version(),
        "cvxpy_reference_source": CVXPY_REFERENCE["source"],
    }
    try:
        problem = build_problem()
        first = solve_skfolio_utility(problem, enabled=True)
        second = solve_skfolio_utility(problem, enabled=True)
        if first.weights != second.weights:
            raise SkfolioInfeasible("skfolio repeat run diverged: not deterministic")
        recheck = recheck_candidate(first, problem)
        if recheck:
            raise SkfolioInfeasible(f"skfolio candidate failed independent recheck: {recheck}")
        results["skfolio"] = candidate_manifest(first, problem)

        gaps = agreement_vs_cvxpy(first)
        results["cvxpy_reference_weights"] = dict(CVXPY_REFERENCE["weights"])
        results["agreement_vs_cvxpy_reference"] = gaps
        weight_ok = all(
            gap <= AGREEMENT_TOL_WEIGHT
            for key, gap in gaps.items()
            if key != "expected_net_utility"
        )
        utility_ok = gaps["expected_net_utility"] <= AGREEMENT_TOL_UTILITY
        results["agreement_verdict"] = (
            "AGREE" if (weight_ok and utility_ok) else "DIVERGE (see gaps)"
        )
        if not (weight_ok and utility_ok):
            raise SkfolioInfeasible(
                f"skfolio diverges from CVXPY reference beyond tolerance: {gaps}"
            )

        live = live_cvxpy_weights(problem)
        if live is not None:
            results["live_cvxpy_resolve"] = live
            results["live_gaps"] = {
                symbol: abs(first.weights[i] - live[symbol])
                for i, symbol in enumerate(first.symbols)
            }

        results["benchmarks"] = [
            {
                "name": item.name,
                "expected_net_utility": str(item.expected_net_utility),
                "admitted": item.admitted,
                "rejection_reasons": list(item.rejection_reasons),
            }
            for item in compare_bakeoff(first, problem)
        ]
        results["input_hash"] = problem_hash(problem)
        results["verdict"] = (
            "skfolio agrees with CVXPY leg within tolerance, rechecked clean and "
            "compared; RESEARCH ONLY, not admitted"
        )
    except SkfolioInfeasible as exc:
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
