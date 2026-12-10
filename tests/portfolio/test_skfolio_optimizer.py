"""skfolio challenger leg: real fit, determinism, fail-closed admission.

Proves the skfolio port stays disabled by default, fits problem #1 of the
portfolio-optimization evaluation plan with the real upstream skfolio
MeanRisk model on a deterministically seeded SYNTHETIC panel (BTC/ETH
research profile, past-only by construction: no market data, no network, no
future labels), reproduces identical weights on repeat runs, agrees with the
CVXPY-leg reference values within tolerance, rejects bad problems with a
typed error and zero downstream effect, and passes the independent
feasibility recheck before any benchmark comparison.

Real-fit tests require the research-env skfolio install and skip cleanly
without it, following the LightGBM-runner pattern.
"""

from __future__ import annotations

import importlib.util

import pytest

from advisorai.capabilities import CapabilityPermissionError
from advisorai.portfolio import PortfolioComparator
from advisorai.portfolio.skfolio_optimizer import (
    AGREEMENT_TOL_UTILITY,
    AGREEMENT_TOL_WEIGHT,
    CVXPY_REFERENCE,
    SKFOLIO_PIN,
    SkfolioInfeasible,
    SkfolioInput,
    agreement_vs_cvxpy,
    baseline_weights,
    candidate_manifest,
    compare_bakeoff,
    problem_hash,
    recheck_candidate,
    require_skfolio_scope,
    skfolio_version,
    solve_skfolio_utility,
)

HAS_SKFOLIO = importlib.util.find_spec("skfolio") is not None
needs_skfolio = pytest.mark.skipif(not HAS_SKFOLIO, reason="research-env skfolio not installed")


def _problem(**overrides) -> SkfolioInput:
    base: dict = {
        "symbols": ("BTC", "ETH"),
        "expected_returns": (0.0008, 0.0005),
        "covariance": ((0.0016, 0.0006), (0.0006, 0.0011)),
        "current_weights": (0.5, 0.5),
        "risk_aversion": 5.0,
        "max_weight": 0.8,
        "max_turnover": 0.4,
        "cost_bps": 10.0,
        "snapshot_id": "optimizer-bakeoff-fixture-v1",
        "as_of": "2026-12-01T00:00:00+00:00",
    }
    base.update(overrides)
    return SkfolioInput(**base)


def test_challenger_is_disabled_by_default():
    with pytest.raises(CapabilityPermissionError, match="disabled by default"):
        require_skfolio_scope(enabled=False)


def test_solve_is_gated_even_with_valid_problem():
    with pytest.raises(CapabilityPermissionError, match="disabled by default"):
        solve_skfolio_utility(_problem(), enabled=False)


def test_problem_rejects_bad_inputs():
    with pytest.raises(ValueError, match="square matrix"):
        _problem(covariance=((0.0016, 0.0006),))
    with pytest.raises(ValueError, match="symmetric"):
        _problem(covariance=((0.0016, 0.0), (0.0006, 0.0011)))
    with pytest.raises(ValueError, match="finite"):
        _problem(expected_returns=(float("nan"), 0.0005))
    with pytest.raises(ValueError, match="sum to one"):
        _problem(current_weights=(0.5, 0.6))


@needs_skfolio
def test_pinned_upstream_is_recorded():
    assert skfolio_version()
    assert SKFOLIO_PIN.startswith("skfolio==")


@needs_skfolio
def test_real_fit_is_deterministic():
    problem = _problem()
    first = solve_skfolio_utility(problem, enabled=True)
    second = solve_skfolio_utility(problem, enabled=True)
    assert "ptimal" in first.solver_status
    assert first.weights == second.weights
    assert first.sum_to_one_residual < 1e-6
    assert abs(sum(first.weights) - 1.0) < 1e-6
    assert all(0.0 <= weight <= problem.max_weight for weight in first.weights)
    assert first.input_hash == problem_hash(problem)


@needs_skfolio
def test_agrees_with_cvxpy_reference_within_tolerance():
    problem = _problem()
    candidate = solve_skfolio_utility(problem, enabled=True)
    gaps = agreement_vs_cvxpy(candidate)
    for symbol in problem.symbols:
        assert gaps[symbol] <= AGREEMENT_TOL_WEIGHT
    assert gaps["expected_net_utility"] <= AGREEMENT_TOL_UTILITY


@needs_skfolio
def test_independent_recheck_passes_valid_candidate():
    problem = _problem()
    candidate = solve_skfolio_utility(problem, enabled=True)
    assert recheck_candidate(candidate, problem) == ()


@needs_skfolio
def test_recheck_catches_tampered_weights():
    from advisorai.portfolio.skfolio_optimizer import SkfolioCandidate

    problem = _problem()
    candidate = solve_skfolio_utility(problem, enabled=True)
    tampered = SkfolioCandidate(
        **{**candidate.model_dump(), "weights": (0.9, 0.1), "turnover": candidate.turnover}
    )
    reasons = recheck_candidate(tampered, problem)
    assert "concentration_violation" in reasons or "turnover_mismatch" in reasons


@needs_skfolio
def test_inaccuracy_warning_fails_closed_without_candidate(monkeypatch):
    """A 'Solution may be inaccurate' warning is a typed rejection, not a candidate."""
    import warnings

    import skfolio.optimization as skfolio_optimization

    real_fit = skfolio_optimization.MeanRisk.fit

    def fit_with_inaccuracy_warning(self, X, y=None):
        result = real_fit(self, X, y=y)
        warnings.warn(
            "Solution may be inaccurate. Try changing the solver params",
            UserWarning,
            stacklevel=2,
        )
        return result

    monkeypatch.setattr(skfolio_optimization.MeanRisk, "fit", fit_with_inaccuracy_warning)
    with pytest.raises(SkfolioInfeasible, match="non-optimal status"):
        solve_skfolio_utility(_problem(), enabled=True)


def test_recheck_accepts_only_exact_optimal_status():
    """Substring lookalikes ('suboptimal', 'OPTIMAL', '') must be rejected."""
    from advisorai.portfolio.skfolio_optimizer import SKFOLIO_OK_STATUS, SkfolioCandidate

    problem = _problem()
    base = {
        "schema_version": "advisorai.portfolio.skfolio-challenger.v1",
        "symbols": problem.symbols,
        "weights": (0.5, 0.5),
        "expected_return": 0.00065,
        "expected_risk": 0.03,
        "expected_cost": 0.0,
        "expected_net_utility": 0.00065,
        "turnover": 0.0,
        "max_concentration": 0.5,
        "solver": "skfolio-MeanRisk-MAXIMIZE_UTILITY[test]",
        "sum_to_one_residual": 0.0,
        "input_hash": problem_hash(problem),
        "skfolio_version": "test",
        "solve_ms": 1.0,
    }
    assert SKFOLIO_OK_STATUS == "optimal"
    assert (
        recheck_candidate(SkfolioCandidate(**{**base, "solver_status": "optimal"}), problem) == ()
    )
    for bad_status in ("suboptimal", "optimal_inaccurate", "OPTIMAL", "", "unknown"):
        reasons = recheck_candidate(
            SkfolioCandidate(**{**base, "solver_status": bad_status}), problem
        )
        assert "non_optimal_status" in reasons, bad_status


def test_infeasible_panel_is_rejected_without_candidate():
    with pytest.raises(ValueError, match="square matrix"):
        _problem(covariance=((0.0016,),))


@needs_skfolio
def test_bakeoff_compares_candidate_against_all_benchmarks():
    problem = _problem()
    candidate = solve_skfolio_utility(problem, enabled=True)
    ordered = compare_bakeoff(candidate, problem)
    by_name = {item.name: item for item in ordered}
    assert set(by_name) == set(PortfolioComparator.REQUIRED_BENCHMARKS) | {
        "skfolio_mean_risk_utility"
    }
    ours = by_name["skfolio_mean_risk_utility"]
    assert ours.expected_net_utility == ours.expected_return - ours.expected_cost
    assert ours.admitted and ours.rejection_reasons == ()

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


@needs_skfolio
def test_manifest_binds_code_config_and_data():
    problem = _problem()
    candidate = solve_skfolio_utility(problem, enabled=True)
    manifest = candidate_manifest(candidate, problem)
    assert manifest["data_label"] == "SYNTHETIC"
    assert manifest["upstream_pin"] == SKFOLIO_PIN
    assert manifest["input_hash"] == problem_hash(problem)
    assert manifest["panel_seed"] == problem.panel_seed
    assert CVXPY_REFERENCE["weights"]["BTC"] == pytest.approx(0.486666192)
