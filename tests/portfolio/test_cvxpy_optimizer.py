"""CVXPY mean-variance trial: real solve, determinism, fail-closed admission.

Proves the optimizer port stays disabled by default, solves problem #1 of the
portfolio-optimization evaluation plan with the real upstream CVXPY model on a
frozen SYNTHETIC fixture (BTC/ETH research profile, past-only by construction:
no market data, no network, no future labels), reproduces identical weights on
repeat runs, agrees across the CLARABEL and OSQP backends, rejects infeasible
problems with a typed error and zero downstream effect, and passes the
independent feasibility recheck before any benchmark comparison.

Real-solve tests require the research-env cvxpy install and skip cleanly
without it, following the LightGBM-runner pattern.
"""

from __future__ import annotations

import importlib.util

import pytest

from advisorai.capabilities import CapabilityPermissionError
from advisorai.portfolio import PortfolioComparator
from advisorai.portfolio.optimizer import (
    CVXPY_PIN,
    OptimizationCandidate,
    OptimizerInfeasible,
    OptimizerInput,
    baseline_weights,
    candidate_manifest,
    compare_bakeoff,
    cvxpy_version,
    problem_hash,
    recheck_candidate,
    require_optimizer_scope,
    solve_mean_variance,
)

HAS_CVXPY = importlib.util.find_spec("cvxpy") is not None
needs_cvxpy = pytest.mark.skipif(not HAS_CVXPY, reason="research-env cvxpy not installed")


def _problem(**overrides) -> OptimizerInput:
    base: dict = {
        "symbols": ("BTC", "ETH"),
        "expected_returns": (0.0008, 0.0005),
        "covariance": ((0.0016, 0.0006), (0.0006, 0.0011)),
        "current_weights": (0.5, 0.5),
        "risk_aversion": 5.0,
        "max_weight": 0.8,
        "max_turnover": 0.4,
        "cost_bps": 10.0,
        "solver": "CLARABEL",
        "snapshot_id": "optimizer-bakeoff-fixture-v1",
        "as_of": "2026-12-01T00:00:00+00:00",
    }
    base.update(overrides)
    return OptimizerInput(**base)


def test_optimizer_is_disabled_by_default():
    with pytest.raises(CapabilityPermissionError, match="disabled by default"):
        require_optimizer_scope(enabled=False)


def test_solve_is_gated_even_with_valid_problem():
    with pytest.raises(CapabilityPermissionError, match="disabled by default"):
        solve_mean_variance(_problem(), enabled=False)


def test_problem_rejects_bad_inputs():
    with pytest.raises(ValueError, match="square matrix"):
        _problem(covariance=((0.0016, 0.0006),))
    with pytest.raises(ValueError, match="symmetric"):
        _problem(covariance=((0.0016, 0.0), (0.0006, 0.0011)))
    with pytest.raises(ValueError, match="finite"):
        _problem(expected_returns=(float("nan"), 0.0005))
    with pytest.raises(ValueError, match="sum to one"):
        _problem(current_weights=(0.5, 0.6))


@needs_cvxpy
def test_pinned_upstream_is_recorded():
    assert cvxpy_version()
    assert CVXPY_PIN.startswith("cvxpy==")


@needs_cvxpy
def test_real_solve_is_deterministic():
    problem = _problem()
    first = solve_mean_variance(problem, enabled=True)
    second = solve_mean_variance(problem, enabled=True)
    assert first.solver_status == "optimal"
    assert first.dcp_valid
    assert first.weights == second.weights
    assert first.sum_to_one_residual < 1e-6
    assert abs(sum(first.weights) - 1.0) < 1e-6
    assert all(0.0 <= weight <= problem.max_weight for weight in first.weights)
    assert first.input_hash == problem_hash(problem)


@needs_cvxpy
def test_backends_agree_on_frozen_problem():
    clarabel = solve_mean_variance(_problem(solver="CLARABEL"), enabled=True)
    osqp = solve_mean_variance(_problem(solver="OSQP"), enabled=True)
    assert osqp.solver_status == "optimal"
    assert clarabel.input_hash != osqp.input_hash  # solver choice is hashed
    for a, b in zip(clarabel.weights, osqp.weights, strict=True):
        assert abs(a - b) < 1e-4
    assert abs(clarabel.expected_net_utility - osqp.expected_net_utility) < 1e-6


@needs_cvxpy
def test_independent_recheck_passes_valid_candidate():
    problem = _problem()
    candidate = solve_mean_variance(problem, enabled=True)
    assert recheck_candidate(candidate, problem) == ()


@needs_cvxpy
def test_infeasible_problem_is_rejected_without_candidate():
    # Long-only weights capped at 0.4 can never sum to one: must fail closed.
    with pytest.raises(OptimizerInfeasible, match="non-optimal status"):
        solve_mean_variance(_problem(max_weight=0.4), enabled=True)


@needs_cvxpy
def test_bakeoff_compares_candidate_against_all_benchmarks():
    problem = _problem()
    candidate = solve_mean_variance(problem, enabled=True)
    ordered = compare_bakeoff(candidate, problem)
    by_name = {item.name: item for item in ordered}
    assert set(by_name) == set(PortfolioComparator.REQUIRED_BENCHMARKS) | {"cvxpy_mean_variance"}
    ours = by_name["cvxpy_mean_variance"]
    assert ours.expected_net_utility == ours.expected_return - ours.expected_cost
    assert ours.admitted and ours.rejection_reasons == ()

    # The optimizer maximizes risk-adjusted utility (return - gamma*variance -
    # costs), so dominance is asserted in its own objective, not raw return.
    def risk_adjusted(name: str) -> float:
        weights = baseline_weights(name, problem)
        ret = sum(m * w for m, w in zip(problem.expected_returns, weights, strict=True))
        var = sum(
            weights[i] * weights[j] * problem.covariance[i][j]
            for i in range(len(weights))
            for j in range(len(weights))
        )
        turnover = sum(abs(a - b) for a, b in zip(weights, problem.current_weights, strict=True))
        return ret - problem.risk_aversion * var - (problem.cost_bps / 10_000.0) * turnover

    for name in PortfolioComparator.REQUIRED_BENCHMARKS:
        assert candidate.expected_net_utility >= risk_adjusted(name) - 1e-9


@needs_cvxpy
def test_manifest_binds_code_config_and_data():
    problem = _problem()
    candidate = solve_mean_variance(problem, enabled=True)
    manifest = candidate_manifest(candidate, problem)
    assert manifest["data_label"] == "SYNTHETIC"
    assert manifest["upstream_pin"] == CVXPY_PIN
    assert manifest["input_hash"] == problem_hash(problem)
    assert manifest["recheck"] == []
    assert set(manifest["weights"]) == {"BTC", "ETH"}


def test_baseline_weights_cover_required_benchmarks():
    problem = _problem()
    for name in PortfolioComparator.REQUIRED_BENCHMARKS:
        weights = baseline_weights(name, problem)
        assert abs(sum(weights) - 1.0) < 1e-9
        assert all(weight >= 0.0 for weight in weights)


@needs_cvxpy
def test_committed_manifest_matches_fresh_solve():
    import json
    from pathlib import Path

    manifest = json.loads(
        (Path(__file__).parent / "fixtures" / "optimizer_bakeoff_manifest.json").read_text()
    )
    problem = _problem()
    assert manifest["input_hash"] == problem_hash(problem)
    candidate = solve_mean_variance(problem, enabled=True)
    for symbol, weight in manifest["clarabel"]["weights"].items():
        index = problem.symbols.index(symbol)
        assert candidate.weights[index] == pytest.approx(weight, abs=1e-6)


@needs_cvxpy
def test_bakeoff_fails_closed_on_recheck_failure(monkeypatch, capsys):
    import sys

    import scripts.run_optimizer_bakeoff as bakeoff

    real_solve = bakeoff.solve_mean_variance

    def tampered(problem, *, enabled):
        candidate = real_solve(problem, enabled=enabled)
        return OptimizationCandidate(
            **{**candidate.model_dump(), "weights": (0.95, 0.05), "max_concentration": 0.95}
        )

    monkeypatch.setattr(bakeoff, "solve_mean_variance", tampered)
    monkeypatch.setattr(sys, "argv", ["run_optimizer_bakeoff.py", "--enable-optimizer"])
    assert bakeoff.main() == 1
    out = capsys.readouterr().out
    assert "rechecked clean" not in out
    assert "independent recheck" in out
