"""CVXPY-in-loop experiment: deterministic tests for pure helpers.

Covers covariance construction, current-weight mapping across a changing
Top20 universe, and solver-output clipping — no CVXPY solve required.
The live optimizer path is exercised only in the experiment run itself
(shared venv), not here.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location(
    "qlib_cvxpy_experiment", ROOT / "scripts" / "run_qlib_cvxpy_experiment.py"
)
runner = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(runner)


def _closes(calendar, series):
    return {s: {d: v for d, v in zip(calendar, vals, strict=True)} for s, vals in series.items()}


def test_trailing_return_matrix_complete_rows_and_min_rows():
    calendar = [f"2024-01-{d:02d}" for d in range(1, 29)] + [f"2024-02-{d:02d}" for d in range(1, 20)]
    idx = len(calendar) - 1
    closes = _closes(
        calendar,
        {
            "A": [100.0 * (1.01**i) for i in range(len(calendar))],
            "B": [50.0 * (0.99**i) for i in range(len(calendar))],
        },
    )
    mat = runner.trailing_return_matrix(closes, calendar, idx, ["A", "B"], window=45)
    assert mat is not None and mat.shape == (45, 2)
    assert mat[:, 0] == pytest.approx([0.01] * 45)
    broken = _closes(calendar, {"A": [100.0] * len(calendar), "B": [50.0] * len(calendar)})
    for k in range(10):
        del broken["B"][calendar[idx - k]]
    assert runner.trailing_return_matrix(broken, calendar, idx, ["A", "B"], window=45) is None


def test_covariance_from_returns_symmetric_and_scaled():
    rng = np.random.default_rng(7)
    rets = rng.normal(0.0, 0.01, size=(80, 3))
    cov = runner.covariance_from_returns(rets, horizon=5)
    assert cov.shape == (3, 3)
    np.testing.assert_allclose(cov, cov.T)
    expected = np.cov(rets, rowvar=False) * 5.0
    np.testing.assert_allclose(cov, expected)
    assert np.all(np.diag(cov) > 0)


def test_current_weights_for_changing_universe():
    prev = {"A": 0.5, "B": 0.3, "C": 0.2}
    got = runner.current_weights_for(prev, ["B", "D", "A"])
    assert got == pytest.approx([0.3 / 0.8, 0.0, 0.5 / 0.8])
    with pytest.raises(ValueError, match="no mass"):
        runner.current_weights_for(prev, ["Z"])


def test_clip_and_renormalize():
    got = runner.clip_and_renormalize({"A": 0.5, "B": -1e-9, "C": 0.25, "D": 0.0})
    assert got == {"A": pytest.approx(2 / 3), "C": pytest.approx(1 / 3)}
    assert sum(got.values()) == pytest.approx(1.0)
    with pytest.raises(ValueError, match="no positive"):
        runner.clip_and_renormalize({"A": -0.1})


def test_top20_names_tiebreak():
    scores = {"BBB": 0.3, "AAA": 0.3, "CCC": 0.1}
    assert runner.top20_names(scores, k=2) == ["AAA", "BBB"]
    assert runner.exp.TOP_K == 20
