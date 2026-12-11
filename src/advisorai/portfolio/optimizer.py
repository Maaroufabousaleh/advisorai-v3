"""Constrained mean-variance optimizer port: real CVXPY solve, disabled by default.

Implements problem #1 of the portfolio-optimization evaluation plan (continuous
constrained allocation on a frozen point-in-time snapshot): the deterministic
``TargetPortfolioBuilder`` validates allocations but never solves for optimal
weights. This module adds one bounded, side-effect-free ``PortfolioOptimizerPort``
whose first native implementation expresses the convex formulation through CVXPY
(CVXPY is modeling only; CLARABEL/OSQP are the numerical backends).

Admission: RESEARCH ONLY. The port runs only with explicit opt-in
(``enabled=True``), never reads credentials, never submits orders, never edits
risk policy, and never writes canonical records. Invalid, infeasible,
non-convergent, or missing-data inputs are rejected with a typed error and the
caller falls back to the existing no-trade/baseline path. Independent
feasibility is rechecked outside the solver before any downstream use.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import math
import time
from dataclasses import dataclass
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from advisorai.capabilities import CapabilityPermissionError
from advisorai.portfolio.comparison import PortfolioComparator

OPTIMIZER_SCHEMA_VERSION = "advisorai.portfolio.optimizer.v1"
# Pinned upstream trial revision. The solver backend identity and exact
# installed versions are recorded in every manifest at runtime.
CVXPY_PIN = "cvxpy==1.9.4"
SUPPORTED_SOLVERS = ("CLARABEL", "OSQP")
DEFAULT_SOLVER = "CLARABEL"
# Tolerance for the independent feasibility recheck (weight space).
RESIDUAL_TOLERANCE = 1e-6


class OptimizerUnavailable(RuntimeError):
    """Raised when the pinned optimizer dependency is not installed."""


class OptimizerInfeasible(ValueError):
    """Typed rejection: the solver reports non-optimal status or bad inputs."""


def require_optimizer_scope(*, enabled: bool, component: str = "portfolio optimizer") -> None:
    """Fail closed unless the caller explicitly opts into the optimizer trial."""
    if not enabled:
        raise CapabilityPermissionError(
            f"{component} is disabled by default; pass enabled=True for the research trial"
        )


def cvxpy_version() -> str:
    """Installed CVXPY version; raises OptimizerUnavailable when missing."""
    if importlib.util.find_spec("cvxpy") is None:
        raise OptimizerUnavailable("cvxpy is not installed; optimizer trial is quarantined")
    import cvxpy

    return str(cvxpy.__version__)


class OptimizerInput(BaseModel):
    """Frozen point-in-time optimization problem (problem #1, long-only)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    symbols: tuple[str, ...]
    expected_returns: tuple[float, ...]
    covariance: tuple[tuple[float, ...], ...]
    current_weights: tuple[float, ...]
    risk_aversion: float = Field(gt=0)
    max_weight: float = Field(gt=0, le=1)
    max_turnover: float = Field(ge=0)
    cost_bps: float = Field(ge=0)
    solver: Literal["CLARABEL", "OSQP"] = DEFAULT_SOLVER
    snapshot_id: str = Field(min_length=1)
    as_of: str = Field(min_length=1)

    @model_validator(mode="after")
    def validate_problem(self) -> OptimizerInput:
        n = len(self.symbols)
        if n == 0:
            raise ValueError("optimizer requires at least one symbol")
        if len(set(self.symbols)) != n:
            raise ValueError("optimizer symbols must be unique")
        if not all(symbol.strip() for symbol in self.symbols):
            raise ValueError("optimizer symbols must be non-blank")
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
                raise ValueError("optimizer inputs must be finite")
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


def problem_hash(problem: OptimizerInput) -> str:
    """Canonical SHA-256 over the frozen problem (solver choice included)."""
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
            "solver": problem.solver,
            "snapshot_id": problem.snapshot_id,
            "as_of": problem.as_of,
        },
        sort_keys=True,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class OptimizationCandidate(BaseModel):
    """One solver-produced allocation plus independently verifiable facts."""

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
    cvxpy_version: str
    backend_versions: tuple[tuple[str, str], ...]
    solve_ms: float
    dcp_valid: bool

    @model_validator(mode="after")
    def validate_candidate(self) -> OptimizationCandidate:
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


def _backend_versions() -> tuple[tuple[str, str], ...]:
    versions: list[tuple[str, str]] = []
    for package in ("clarabel", "osqp", "scs", "scipy", "numpy"):
        spec = importlib.util.find_spec(package)
        if spec is None:
            continue
        module = importlib.import_module(package)
        versions.append((package, str(getattr(module, "__version__", "unknown"))))
    return tuple(versions)


def solve_mean_variance(problem: OptimizerInput, *, enabled: bool) -> OptimizationCandidate:
    """Solve problem #1 with the real CVXPY model; fail closed when disabled.

    Objective: ``mu @ w - risk_aversion * quad_form(w, Sigma)
    - cost_bps/1e4 * ||w - w0||_1`` subject to full investment, long-only
    bounds, per-name concentration, and a turnover budget. Non-optimal solver
    status raises :class:`OptimizerInfeasible`; no candidate is returned.
    """
    require_optimizer_scope(enabled=enabled)
    version = cvxpy_version()
    import cvxpy as cp

    if problem.solver not in SUPPORTED_SOLVERS:
        raise OptimizerInfeasible(f"unsupported solver for this trial: {problem.solver}")

    weights = cp.Variable(len(problem.symbols))
    mu = list(problem.expected_returns)
    sigma = [list(row) for row in problem.covariance]
    current = list(problem.current_weights)
    trade = weights - current
    objective = (
        mu @ weights
        - problem.risk_aversion * cp.quad_form(weights, sigma)
        - (problem.cost_bps / 10_000.0) * cp.norm1(trade)
    )
    constraints = [
        cp.sum(weights) == 1.0,
        weights >= 0.0,
        weights <= problem.max_weight,
        cp.norm1(trade) <= problem.max_turnover,
    ]
    program = cp.Problem(cp.Maximize(objective), constraints)
    dcp_valid = bool(program.is_dcp())
    if not dcp_valid:
        raise OptimizerInfeasible("problem is not DCP; refusing to solve")
    started = time.perf_counter()
    program.solve(solver=problem.solver)
    solve_ms = (time.perf_counter() - started) * 1000.0
    status = str(program.status)
    if status != "optimal" or weights.value is None:
        raise OptimizerInfeasible(f"solver {problem.solver} reported non-optimal status: {status}")
    solved = tuple(float(value) for value in weights.value)
    residual = abs(sum(solved) - 1.0)
    turnover = sum(abs(a - b) for a, b in zip(solved, current, strict=True))
    expected_return = sum(m * w for m, w in zip(mu, solved, strict=True))
    variance = sum(
        solved[i] * solved[j] * sigma[i][j] for i in range(len(solved)) for j in range(len(solved))
    )
    expected_cost = (problem.cost_bps / 10_000.0) * turnover
    net = expected_return - problem.risk_aversion * variance - expected_cost
    return OptimizationCandidate(
        schema_version=OPTIMIZER_SCHEMA_VERSION,
        symbols=problem.symbols,
        weights=solved,
        expected_return=expected_return,
        expected_risk=math.sqrt(max(variance, 0.0)),
        expected_cost=expected_cost,
        expected_net_utility=net,
        turnover=turnover,
        max_concentration=max(solved) if solved else 0.0,
        solver=problem.solver,
        solver_status=status,
        sum_to_one_residual=residual,
        input_hash=problem_hash(problem),
        cvxpy_version=version,
        backend_versions=_backend_versions(),
        solve_ms=solve_ms,
        dcp_valid=dcp_valid,
    )


@dataclass(frozen=True, slots=True)
class GatedOptimizationOutcome:
    """Typed result of the replay-gated optimizer invocation.

    ``invoked=False`` is a typed no-trade: the replay verdict rejected the
    candidate, the solver was never called, and ``candidate`` is ``None``.
    """

    invoked: bool
    candidate: OptimizationCandidate | None
    replay_approved: bool
    replay_hash: str
    no_trade_reason: str | None

    def __post_init__(self) -> None:
        if len(self.replay_hash) != 64 or any(
            c not in "0123456789abcdef" for c in self.replay_hash
        ):
            raise ValueError("replay_hash must be a 64-char lowercase hex digest")
        if self.invoked and (self.candidate is None or self.no_trade_reason is not None):
            raise ValueError("invoked outcome requires a candidate and no no-trade reason")
        if not self.invoked and (self.candidate is not None or not self.no_trade_reason):
            raise ValueError("no-trade outcome requires a reason and no candidate")


def solve_if_replay_accepted(
    problem: OptimizerInput,
    *,
    enabled: bool,
    replay_approved: bool,
    replay_hash: str,
) -> GatedOptimizationOutcome:
    """Production DSL->optimizer gate (promoted from the I9 demo glue).

    Only an accepted replay verdict may invoke the solver. A rejected
    verdict returns a typed no-trade outcome WITHOUT calling
    ``solve_mean_variance`` at all (the disabled-by-default scope check
    inside the solver is therefore never reached on the reject path).
    An accepted verdict delegates to the solver unchanged, including
    its fail-closed scope requirement.
    """
    if len(replay_hash) != 64 or any(c not in "0123456789abcdef" for c in replay_hash):
        raise ValueError("replay_hash must be a 64-char lowercase hex digest")
    if not replay_approved:
        return GatedOptimizationOutcome(
            invoked=False,
            candidate=None,
            replay_approved=False,
            replay_hash=replay_hash,
            no_trade_reason=(
                f"replay verdict rejected candidate {replay_hash}; "
                "optimizer not invoked (typed no-trade)"
            ),
        )
    candidate = solve_mean_variance(problem, enabled=enabled)
    return GatedOptimizationOutcome(
        invoked=True,
        candidate=candidate,
        replay_approved=True,
        replay_hash=replay_hash,
        no_trade_reason=None,
    )


def recheck_candidate(candidate: OptimizationCandidate, problem: OptimizerInput) -> tuple[str, ...]:
    """Independently recheck feasibility outside the solver's own report.

    Returns rejection reasons; empty means the candidate passes. Checks the
    full-investment residual, long-only bounds, concentration and turnover
    budgets, cost arithmetic, input-hash binding, and symbol alignment.
    """
    reasons: list[str] = []
    if candidate.symbols != problem.symbols:
        reasons.append("symbol_mismatch")
        return tuple(reasons)
    if candidate.input_hash != problem_hash(problem):
        reasons.append("input_hash_mismatch")
    if candidate.solver_status != "optimal" or not candidate.dcp_valid:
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


def baseline_weights(kind: str, problem: OptimizerInput) -> tuple[float, ...]:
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
        # Equal risk-budget proxy on the frozen snapshot: inverse variance.
        variances = [max(problem.covariance[i][i], 1e-12) for i in range(count)]
        inverse = [1.0 / var for var in variances]
        total = sum(inverse)
        return tuple(value / total for value in inverse)
    if kind == "prior_champion":
        # Prior champion is the existing deterministic default: hold current.
        return problem.current_weights
    raise ValueError(f"unknown benchmark kind: {kind}")


def candidate_manifest(candidate: OptimizationCandidate, problem: OptimizerInput) -> dict[str, Any]:
    """Immutable manifest describing exactly what was solved and with what."""
    return {
        "schema": candidate.schema_version,
        "snapshot_id": problem.snapshot_id,
        "as_of": problem.as_of,
        "data_label": "SYNTHETIC",
        "upstream_pin": CVXPY_PIN,
        "cvxpy_version": candidate.cvxpy_version,
        "backend_versions": dict(candidate.backend_versions),
        "solver": candidate.solver,
        "solver_status": candidate.solver_status,
        "dcp_valid": candidate.dcp_valid,
        "input_hash": candidate.input_hash,
        "weights": {s: round(w, 9) for s, w in zip(candidate.symbols, candidate.weights, strict=True)},
        "expected_net_utility": round(candidate.expected_net_utility, 9),
        "turnover": round(candidate.turnover, 9),
        "max_concentration": round(candidate.max_concentration, 9),
        "solve_ms": round(candidate.solve_ms, 3),
        "recheck": list(recheck_candidate(candidate, problem)),
    }


def compare_bakeoff(
    candidate: OptimizationCandidate,
    problem: OptimizerInput,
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
            name="cvxpy_mean_variance",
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


__all__ = [
    "CVXPY_PIN",
    "DEFAULT_SOLVER",
    "OPTIMIZER_SCHEMA_VERSION",
    "RESIDUAL_TOLERANCE",
    "SUPPORTED_SOLVERS",
    "OptimizationCandidate",
    "OptimizerInfeasible",
    "OptimizerInput",
    "OptimizerUnavailable",
    "baseline_weights",
    "candidate_manifest",
    "compare_bakeoff",
    "cvxpy_version",
    "problem_hash",
    "recheck_candidate",
    "require_optimizer_scope",
    "solve_mean_variance",
]
