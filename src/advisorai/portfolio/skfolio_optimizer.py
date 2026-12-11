"""skfolio challenger leg: mean-risk utility on a frozen SYNTHETIC fixture.

Second leg of the portfolio-optimization bakeoff. Mirrors the frozen
``OptimizerInput``/port pattern of the CVXPY trial (problem #1 of the
portfolio-optimization evaluation plan) with independent code and no
dependency on that branch: same frozen BTC/ETH snapshot, same full-investment,
long-only, concentration, turnover-budget and linear-cost structure, same
required benchmark set through the existing ``PortfolioComparator``.

Method difference under test: the CVXPY leg optimizes the closed-form
frozen moments directly, while this leg fits skfolio ``MeanRisk`` with
``MAXIMIZE_UTILITY`` on a deterministically seeded SYNTHETIC panel
drawn from those same moments (past-only by construction: no market data, no
network, no credentials, no future labels). Estimation noise is therefore
part of what is measured, and the bakeoff asserts agreement/divergence with
numbers instead of assuming it.

Admission: RESEARCH ONLY. Disabled by default (``enabled=True`` opt-in),
never reads credentials, never submits orders, never edits risk policy, never
writes canonical records. Rejected inputs raise a typed error and the caller
falls back to the existing no-trade/baseline path.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import math
import time
import warnings
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from advisorai.capabilities import CapabilityPermissionError
from advisorai.portfolio.comparison import PortfolioComparator

SKFOLIO_SCHEMA_VERSION = "advisorai.portfolio.skfolio-challenger.v1"
# Pinned upstream trial revisions. Exact installed versions are recorded in
# every manifest at runtime.
SKFOLIO_PIN = "skfolio==1.15.10"
# Only exact status value ever accepted or recorded. skfolio raises on hard
# solver failure and warns "Solution may be inaccurate" otherwise; solve()
# converts that warning into a typed rejection, so a recorded candidate means
# the upstream reported no failure signal.
SKFOLIO_OK_STATUS = "optimal"
# CVXPY-leg reference values, read from the committed manifest of PR #230
# (CLARABEL solve on the same frozen fixture). Copied here as plain numbers
# so this leg has no dependency on that branch; the bakeoff script asserts
# agreement against them explicitly.
CVXPY_REFERENCE = {
    "source": "PR #230 committed bakeoff manifest (CLARABEL leg, same fixture)",
    "weights": {"BTC": 0.486666192, "ETH": 0.513333808},
    "expected_net_utility": -0.004223667,
    "turnover": 0.026667615,
    "max_concentration": 0.513333808,
}
# Agreement tolerances for the cross-leg assertion (weight space / utility).
AGREEMENT_TOL_WEIGHT = 5e-3
AGREEMENT_TOL_UTILITY = 2e-4
# Deterministic SYNTHETIC panel: seed and size are part of the frozen problem.
PANEL_SEED = 7
PANEL_N_OBSERVATIONS = 50_000
# Tolerance for the independent feasibility recheck (weight space).
RESIDUAL_TOLERANCE = 1e-6


class SkfolioUnavailable(RuntimeError):
    """Raised when the pinned skfolio dependency is not installed."""


class SkfolioInfeasible(ValueError):
    """Typed rejection: bad inputs or a non-optimal fit."""


def require_skfolio_scope(*, enabled: bool, component: str = "skfolio challenger") -> None:
    """Fail closed unless the caller explicitly opts into the skfolio trial."""
    if not enabled:
        raise CapabilityPermissionError(
            f"{component} is disabled by default; pass enabled=True for the research trial"
        )


def skfolio_version() -> str:
    """Installed skfolio version; raises SkfolioUnavailable when missing."""
    if importlib.util.find_spec("skfolio") is None:
        raise SkfolioUnavailable("skfolio is not installed; challenger trial is quarantined")
    import skfolio

    return str(skfolio.__version__)


class SkfolioInput(BaseModel):
    """Frozen point-in-time problem #1 plus the deterministic panel recipe."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    symbols: tuple[str, ...]
    expected_returns: tuple[float, ...]
    covariance: tuple[tuple[float, ...], ...]
    current_weights: tuple[float, ...]
    risk_aversion: float = Field(gt=0)
    max_weight: float = Field(gt=0, le=1)
    max_turnover: float = Field(ge=0)
    cost_bps: float = Field(ge=0)
    panel_seed: int = Field(ge=0, default=PANEL_SEED)
    panel_n_observations: int = Field(gt=0, default=PANEL_N_OBSERVATIONS)
    snapshot_id: str = Field(min_length=1)
    as_of: str = Field(min_length=1)

    @model_validator(mode="after")
    def validate_problem(self) -> SkfolioInput:
        n = len(self.symbols)
        if n == 0:
            raise ValueError("skfolio challenger requires at least one symbol")
        if len(set(self.symbols)) != n:
            raise ValueError("challenger symbols must be unique")
        if not all(symbol.strip() for symbol in self.symbols):
            raise ValueError("challenger symbols must be non-blank")
        if len(self.expected_returns) != n or len(self.current_weights) != n:
            raise ValueError("expected returns and current weights must match symbols")
        if len(self.covariance) != n or any(len(row) != n for row in self.covariance):
            raise ValueError("covariance must be a square matrix matching symbols")
        for value in (
            *self.expected_returns,
            *self.current_weights,
            *(entry for row in self.covariance for entry in row),
        ):
            if not math.isfinite(value):
                raise ValueError("challenger inputs must be finite")
        for first in range(n):
            for second in range(n):
                if self.covariance[first][second] != self.covariance[second][first]:
                    raise ValueError("covariance must be symmetric")
        if abs(sum(self.current_weights) - 1.0) > 1e-9:
            raise ValueError("current weights must sum to one")
        if any(weight < 0.0 for weight in self.current_weights):
            raise ValueError("problem #1 is long-only; current weights must be non-negative")
        return self

    @field_validator("symbols", mode="before")
    @classmethod
    def coerce_symbols(cls, value: Any) -> Any:
        return tuple(value) if isinstance(value, list) else value


def problem_hash(problem: SkfolioInput) -> str:
    """Canonical SHA-256 over the frozen problem (panel recipe included)."""
    canonical = json.dumps(
        {
            "symbols": list(problem.symbols),
            "expected_returns": list(problem.expected_returns),
            "covariance": [list(row) for row in problem.covariance],
            "current_weights": list(problem.current_weights),
            "risk_aversion": problem.risk_aversion,
            "max_weight": problem.max_weight,
            "max_turnover": problem.max_turnover,
            "cost_bps": problem.cost_bps,
            "panel_seed": problem.panel_seed,
            "panel_n_observations": problem.panel_n_observations,
            "snapshot_id": problem.snapshot_id,
            "as_of": problem.as_of,
        },
        sort_keys=True,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class SkfolioCandidate(BaseModel):
    """One skfolio-fitted allocation plus independently verifiable facts."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_version: str
    symbols: tuple[str, ...]
    weights: tuple[float, ...]
    expected_return: float
    expected_risk: float
    expected_cost: float
    expected_net_utility: float
    turnover: float
    max_concentration: float
    solver: str
    solver_status: str
    sum_to_one_residual: float
    input_hash: str
    skfolio_version: str
    solve_ms: float

    @model_validator(mode="after")
    def validate_candidate(self) -> SkfolioCandidate:
        if len(self.symbols) != len(self.weights):
            raise ValueError("candidate weights must match symbols")
        for value in (
            *self.weights,
            self.expected_return,
            self.expected_risk,
            self.expected_cost,
            self.expected_net_utility,
            self.turnover,
            self.max_concentration,
            self.sum_to_one_residual,
        ):
            if not math.isfinite(value):
                raise ValueError("candidate metrics must be finite")
        if self.turnover < 0 or self.max_concentration < 0:
            raise ValueError("candidate turnover and concentration cannot be negative")
        return self


def synthetic_panel(problem: SkfolioInput):
    """Deterministic SYNTHETIC return panel drawn from the frozen moments."""
    import numpy as np
    import pandas as pd

    rng = np.random.default_rng(problem.panel_seed)
    draws = rng.multivariate_normal(
        list(problem.expected_returns),
        [list(row) for row in problem.covariance],
        size=problem.panel_n_observations,
    )
    return pd.DataFrame(draws, columns=list(problem.symbols))


def solve_skfolio_utility(problem: SkfolioInput, *, enabled: bool) -> SkfolioCandidate:
    """Fit skfolio MeanRisk MAXIMIZE_UTILITY; fail closed when disabled.

    Objective mirror of the CVXPY leg: ``mu @ w - risk_aversion * variance -
    cost * turnover`` subject to full investment, long-only bounds,
    per-name concentration and a turnover budget. Metrics are evaluated on
    the *frozen* moments (like-for-like with the CVXPY leg); the fitted
    weights come from the seeded SYNTHETIC panel, so estimation noise is
    measured, not assumed away. A non-optimal fit raises
    :class:`SkfolioInfeasible`; no candidate is returned.
    """
    require_skfolio_scope(enabled=enabled)
    version = skfolio_version()
    import numpy as np
    from skfolio.optimization import MeanRisk, ObjectiveFunction

    panel = synthetic_panel(problem)
    model = MeanRisk(
        objective_function=ObjectiveFunction.MAXIMIZE_UTILITY,
        risk_aversion=problem.risk_aversion,
        max_weights=problem.max_weight,
        max_turnover=problem.max_turnover,
        transaction_costs=problem.cost_bps / 10_000.0,
        previous_weights=np.array(problem.current_weights),
    )
    started = time.perf_counter()
    # skfolio exposes no per-solve status string: hard solver failures raise
    # (ConvexOptimizationError and friends), while a usable solution with a
    # non-optimal cvxpy status surfaces only as a "Solution may be inaccurate"
    # UserWarning. Capture warnings and treat that signal as a rejection, so
    # the "optimal" recorded below is derived from the absence of any
    # upstream failure signal — never a default, never a substring match.
    try:
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            model.fit(panel)
    except Exception as exc:
        raise SkfolioInfeasible(f"skfolio fit failed: {exc}") from exc
    solve_ms = (time.perf_counter() - started) * 1000.0
    weights = getattr(model, "weights_", None)
    if weights is None:
        raise SkfolioInfeasible("skfolio fit returned no weights")
    solved = tuple(float(value) for value in weights)
    mu = list(problem.expected_returns)
    sigma = [list(row) for row in problem.covariance]
    current = list(problem.current_weights)
    residual = abs(sum(solved) - 1.0)
    turnover = sum(abs(a - b) for a, b in zip(solved, current, strict=True))
    expected_return = sum(m * w for m, w in zip(mu, solved, strict=True))
    variance = sum(
        solved[i] * solved[j] * sigma[i][j] for i in range(len(solved)) for j in range(len(solved))
    )
    expected_cost = (problem.cost_bps / 10_000.0) * turnover
    net = expected_return - problem.risk_aversion * variance - expected_cost
    hits = [str(item.message) for item in caught if "may be inaccurate" in str(item.message)]
    if hits:
        raise SkfolioInfeasible(f"skfolio reported non-optimal status: {hits[0]}")
    status = SKFOLIO_OK_STATUS
    return SkfolioCandidate(
        schema_version=SKFOLIO_SCHEMA_VERSION,
        symbols=problem.symbols,
        weights=solved,
        expected_return=expected_return,
        expected_risk=math.sqrt(max(variance, 0.0)),
        expected_cost=expected_cost,
        expected_net_utility=net,
        turnover=turnover,
        max_concentration=max(solved) if solved else 0.0,
        solver=f"skfolio-MeanRisk-MAXIMIZE_UTILITY[{version}]",
        solver_status=status,
        sum_to_one_residual=residual,
        input_hash=problem_hash(problem),
        skfolio_version=version,
        solve_ms=solve_ms,
    )


def recheck_candidate(candidate: SkfolioCandidate, problem: SkfolioInput) -> tuple[str, ...]:
    """Independently recheck feasibility outside the fitter's own report."""
    reasons: list[str] = []
    if candidate.symbols != problem.symbols:
        reasons.append("symbol_mismatch")
        return tuple(reasons)
    if candidate.input_hash != problem_hash(problem):
        reasons.append("input_hash_mismatch")
    if candidate.solver_status != SKFOLIO_OK_STATUS:
        reasons.append("non_optimal_status")
    if candidate.sum_to_one_residual > RESIDUAL_TOLERANCE:
        reasons.append("full_investment_residual")
    if any(weight < -RESIDUAL_TOLERANCE for weight in candidate.weights):
        reasons.append("long_only_violation")
    if any(weight - problem.max_weight > RESIDUAL_TOLERANCE for weight in candidate.weights):
        reasons.append("concentration_violation")
    turnover = sum(
        abs(a - b) for a, b in zip(candidate.weights, problem.current_weights, strict=True)
    )
    if abs(turnover - candidate.turnover) > RESIDUAL_TOLERANCE:
        reasons.append("turnover_mismatch")
    if turnover - problem.max_turnover > RESIDUAL_TOLERANCE:
        reasons.append("turnover_budget_violation")
    expected_cost = (problem.cost_bps / 10_000.0) * turnover
    if abs(expected_cost - candidate.expected_cost) > RESIDUAL_TOLERANCE:
        reasons.append("cost_mismatch")
    return tuple(reasons)


def baseline_weights(kind: str, problem: SkfolioInput) -> tuple[float, ...]:
    """Deterministic benchmark allocations for the no-trade-first comparison."""
    count = len(problem.symbols)
    if kind == "no_trade":
        return problem.current_weights
    if kind == "equal_weight":
        return tuple(1.0 / count for _ in range(count))
    if kind == "inverse_volatility":
        vols = [math.sqrt(max(problem.covariance[i][i], 1e-12)) for i in range(count)]
        inverse = [1.0 / vol for vol in vols]
        total = sum(inverse)
        return tuple(value / total for value in inverse)
    if kind == "simple_risk_budget":
        variances = [max(problem.covariance[i][i], 1e-12) for i in range(count)]
        inverse = [1.0 / var for var in variances]
        total = sum(inverse)
        return tuple(value / total for value in inverse)
    if kind == "prior_champion":
        return problem.current_weights
    raise ValueError(f"unknown benchmark kind: {kind}")


def candidate_manifest(candidate: SkfolioCandidate, problem: SkfolioInput) -> dict[str, Any]:
    """Immutable manifest describing exactly what was fitted and with what."""
    return {
        "schema": candidate.schema_version,
        "snapshot_id": problem.snapshot_id,
        "as_of": problem.as_of,
        "data_label": "SYNTHETIC",
        "upstream_pin": SKFOLIO_PIN,
        "skfolio_version": candidate.skfolio_version,
        "panel_seed": problem.panel_seed,
        "panel_n_observations": problem.panel_n_observations,
        "solver": candidate.solver,
        "solver_status": candidate.solver_status,
        "input_hash": candidate.input_hash,
        "weights": {
            s: round(w, 9) for s, w in zip(candidate.symbols, candidate.weights, strict=True)
        },
        "expected_net_utility": round(candidate.expected_net_utility, 9),
        "turnover": round(candidate.turnover, 9),
        "max_concentration": round(candidate.max_concentration, 9),
        "solve_ms": round(candidate.solve_ms, 3),
        "recheck": list(recheck_candidate(candidate, problem)),
    }


def compare_bakeoff(
    candidate: SkfolioCandidate,
    problem: SkfolioInput,
    comparator: PortfolioComparator | None = None,
) -> tuple[Any, ...]:
    """Compare the candidate against every required benchmark (Decimal path)."""
    from decimal import Decimal

    comparator = comparator or PortfolioComparator()

    def metrics(weights: tuple[float, ...]) -> tuple[Decimal, Decimal, Decimal, Decimal]:
        turnover = sum(abs(a - b) for a, b in zip(weights, problem.current_weights, strict=True))
        expected_return = sum(m * w for m, w in zip(problem.expected_returns, weights, strict=True))
        expected_cost = (problem.cost_bps / 10_000.0) * turnover
        concentration = max(weights) if weights else 0.0
        quant = Decimal("0.000000001")
        return (
            Decimal(str(expected_return)).quantize(quant),
            Decimal(str(expected_cost)).quantize(quant),
            Decimal(str(turnover)).quantize(quant),
            Decimal(str(concentration)).quantize(quant),
        )

    comparisons = []
    ret, cost, turnover, concentration = (
        Decimal(str(candidate.expected_return)).quantize(Decimal("0.000000001")),
        Decimal(str(candidate.expected_cost)).quantize(Decimal("0.000000001")),
        Decimal(str(candidate.turnover)).quantize(Decimal("0.000000001")),
        Decimal(str(candidate.max_concentration)).quantize(Decimal("0.000000001")),
    )
    recheck = recheck_candidate(candidate, problem)
    comparisons.append(
        comparator.compare(
            name="skfolio_mean_risk_utility",
            expected_return=ret,
            expected_cost=cost,
            turnover=turnover,
            max_concentration=concentration,
            stable_out_of_sample=not recheck,
            risk_limit=Decimal(str(problem.max_weight)),
        )
    )
    for name in PortfolioComparator.REQUIRED_BENCHMARKS:
        ret, cost, turnover, concentration = metrics(baseline_weights(name, problem))
        comparisons.append(
            comparator.compare(
                name=name,
                expected_return=ret,
                expected_cost=cost,
                turnover=turnover,
                max_concentration=concentration,
                stable_out_of_sample=True,
                risk_limit=Decimal(str(problem.max_weight)),
            )
        )
    return comparator.require_benchmark_set(comparisons)


def agreement_vs_cvxpy(candidate: SkfolioCandidate) -> dict[str, float]:
    """Per-symbol and utility gaps vs the CVXPY-leg reference values."""
    ref_weights = CVXPY_REFERENCE["weights"]
    assert isinstance(ref_weights, dict)
    gaps = {
        symbol: abs(candidate.weights[i] - ref_weights[symbol])
        for i, symbol in enumerate(candidate.symbols)
        if symbol in ref_weights
    }
    ref_utility = CVXPY_REFERENCE["expected_net_utility"]
    assert isinstance(ref_utility, float)
    gaps["expected_net_utility"] = abs(candidate.expected_net_utility - ref_utility)
    return gaps


__all__ = [
    "AGREEMENT_TOL_UTILITY",
    "AGREEMENT_TOL_WEIGHT",
    "CVXPY_REFERENCE",
    "PANEL_N_OBSERVATIONS",
    "PANEL_SEED",
    "RESIDUAL_TOLERANCE",
    "SKFOLIO_PIN",
    "SKFOLIO_OK_STATUS",
    "SKFOLIO_SCHEMA_VERSION",
    "SkfolioCandidate",
    "SkfolioInfeasible",
    "SkfolioInput",
    "SkfolioUnavailable",
    "agreement_vs_cvxpy",
    "baseline_weights",
    "candidate_manifest",
    "compare_bakeoff",
    "problem_hash",
    "recheck_candidate",
    "require_skfolio_scope",
    "skfolio_version",
    "solve_skfolio_utility",
    "synthetic_panel",
]
