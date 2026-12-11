"""I3 native delivery: real Prefect 3 retry recovery + real Hamilton PIT graph.

Fixture-vs-real: every assertion below runs the installed upstream Prefect
(ephemeral server via ``prefect_test_harness``) and Hamilton driver -- the
legacy callable wrappers in ``advisorai.orchestration.runtimes`` are not used.
"""

from __future__ import annotations

import hashlib
import os
import statistics
import sys
import types
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from advisorai.features.hamilton_graph import FEATURE_NAMES, FrozenBar
from advisorai.lake.point_in_time import PointInTimeViolation
from advisorai.orchestration.native import compute_pit_features, research_flow

_T = datetime(2026, 1, 10, tzinfo=UTC)
_CLOSES = (100.0, 102.0, 101.0, 105.0, 107.0)


def _bars(closes: tuple[float, ...] = _CLOSES) -> tuple[FrozenBar, ...]:
    out = []
    for i, close in enumerate(closes):
        close_time = _T - timedelta(days=10 - i)
        out.append(FrozenBar(close_time, close, close_time + timedelta(hours=1)))
    return tuple(out)


def _rows(bars: tuple[FrozenBar, ...]) -> tuple[tuple[str, float, str], ...]:
    return tuple(
        (b.close_time.isoformat(), b.close, b.available_at.isoformat()) for b in bars
    )


_AS_OF = _T - timedelta(days=5)  # all five bars closed strictly before this
_AS_OF_ISO = _AS_OF.isoformat()


# ---------------------------------------------------------------- Hamilton

def test_hamilton_graph_resolves_pit_features_with_exact_values() -> None:
    features = compute_pit_features(_bars(), _AS_OF)

    assert tuple(features) == FEATURE_NAMES or set(features) == set(FEATURE_NAMES)
    assert len(features) >= 5
    assert features["bar_count"] == 5
    assert features["last_close"] == 107.0
    assert features["lagged_close"] == 105.0
    assert features["return_1"] == pytest.approx(107.0 / 105.0 - 1.0)
    assert features["rolling_mean_3"] == pytest.approx(statistics.fmean(_CLOSES[-3:]))
    assert features["momentum_3"] == pytest.approx(_CLOSES[-1] / _CLOSES[-4] - 1.0)
    returns = tuple(_CLOSES[i] / _CLOSES[i - 1] - 1.0 for i in range(1, 5))
    assert features["rolling_volatility_3"] == pytest.approx(statistics.pstdev(returns[-3:]))


def test_hamilton_features_do_not_look_ahead() -> None:
    bars = _bars()
    baseline = compute_pit_features(bars, _AS_OF)

    # A future bar (closed after the cutoff) with an extreme value: no effect.
    future = FrozenBar(_T - timedelta(days=1), 9999.0, _T - timedelta(days=1))
    assert compute_pit_features(bars + (future,), _AS_OF) == baseline

    # A bar closed BEFORE the cutoff (_AS_OF = _T-5d) but only available
    # AFTER it: excluded by the availability predicate (available <= T),
    # even though close_time < T passes the close-time predicate.
    late_close_time = _AS_OF - timedelta(hours=12)
    late = FrozenBar(late_close_time, 555.0, _AS_OF + timedelta(hours=1))
    assert late.close_time < _AS_OF < late.available_at
    assert compute_pit_features(bars + (late,), _AS_OF) == baseline

    # Same bar, available at/before the cutoff: now eligible, and it must
    # change the features (it is the newest eligible bar) -- proving the
    # availability predicate, not the close-time predicate, excluded it above.
    timely = FrozenBar(late_close_time, 555.0, _AS_OF - timedelta(hours=1))
    with_timely = compute_pit_features(bars + (timely,), _AS_OF)
    assert with_timely != baseline
    assert with_timely["bar_count"] == baseline["bar_count"] + 1
    assert with_timely["last_close"] == 555.0
    assert with_timely["lagged_close"] == baseline["last_close"]

    # Mutating a future bar's price cannot leak into features at _AS_OF.
    mutated = FrozenBar(_T - timedelta(days=1), 1.0, _T - timedelta(days=1))
    assert compute_pit_features(bars + (mutated,), _AS_OF) == baseline

    # Determinism: same frozen input -> identical feature dict.
    assert compute_pit_features(bars, _AS_OF) == baseline


def test_hamilton_insufficient_history_and_bad_graphs_fail() -> None:
    with pytest.raises(PointInTimeViolation):
        compute_pit_features(_bars()[:2], _AS_OF)

    from advisorai.orchestration.native import build_hamilton_driver

    driver = build_hamilton_driver()
    with pytest.raises(Exception):  # noqa: B017 - upstream Hamilton error type
        driver.execute(["does_not_exist"], inputs={"bars": _bars(), "as_of": _AS_OF})

    cyclic = types.ModuleType("i3_cyclic_graph")

    def alpha(beta: int) -> int:
        return beta + 1

    def beta(alpha: int) -> int:
        return alpha + 1

    cyclic.alpha = alpha  # type: ignore[attr-defined]
    cyclic.beta = beta  # type: ignore[attr-defined]
    sys.modules[cyclic.__name__] = cyclic
    try:
        from hamilton import driver as hamilton_driver

        cyclic_driver = hamilton_driver.Builder().with_modules(cyclic).build()
        with pytest.raises(Exception):  # noqa: B017 - upstream Hamilton error type
            cyclic_driver.execute(["alpha"], inputs={})
    finally:
        del sys.modules[cyclic.__name__]


# ----------------------------------------------------------------- Prefect

@pytest.fixture(scope="module")
def prefect_harness():
    os.environ.setdefault("PREFECT_TELEMETRY_ENABLED", "false")
    from prefect.testing.utilities import prefect_test_harness

    # Ephemeral-server startup on this host needs well over the 30s default.
    with prefect_test_harness(server_startup_timeout=180):
        yield


def test_prefect_flow_recovers_on_retry_without_duplicate_artifacts(
    tmp_path: Path, prefect_harness
) -> None:
    rows = _rows(_bars())
    expected_features = compute_pit_features(_bars(), _AS_OF)

    result = research_flow(
        job_id="i3-research",
        bar_rows=rows,
        as_of_iso=_AS_OF_ISO,
        output_dir=str(tmp_path),
        fail_first_attempts=1,
    )

    # Native Prefect identities/history (not custom dataclasses).
    assert result["flow_run_id"]
    assert result["task_run_id"]
    assert result["attempt"] == 2
    assert result["prefect_run_count"] == 2  # failed once, recovered on retry
    assert str(result["prefect_version"]).startswith("3.")
    assert str(result["hamilton_version"]).startswith("1.")
    assert {k: result["features"][k] for k in expected_features} == {
        k: expected_features[k] for k in expected_features
    }

    artifact = tmp_path / "i3-research.json"
    assert artifact.read_bytes()
    assert hashlib.sha256(artifact.read_bytes()).hexdigest() == result["artifact_sha256"]
    assert [p.name for p in tmp_path.glob("*.json")] == ["i3-research.json"]
    bytes_after_recovery = artifact.read_bytes()

    # Whole-flow rerun is idempotent: no duplicate/rewrite of the artifact.
    rerun = research_flow(
        job_id="i3-research",
        bar_rows=rows,
        as_of_iso=_AS_OF_ISO,
        output_dir=str(tmp_path),
        fail_first_attempts=0,
    )
    assert rerun["wrote_artifact"] is False
    assert rerun["artifact_sha256"] == result["artifact_sha256"]
    assert artifact.read_bytes() == bytes_after_recovery
    assert [p.name for p in tmp_path.glob("*.json")] == ["i3-research.json"]
    assert not list(tmp_path.rglob("*.tmp"))
