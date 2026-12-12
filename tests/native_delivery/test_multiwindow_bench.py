"""Multiwindow bench harness: CPU-safe protocol + metric invariants.

No torch/GPU/weights are touched: window disjointness and the <=2022 dev
bound are checked on the deterministic synthetic fixture, metrics are
checked on handcrafted arrays, and the TTM class-selection rule is checked
as pure config logic.
"""

from __future__ import annotations

import importlib.util
import math
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "src"))
sys.path.insert(0, str(REPO_ROOT / "scripts"))

_spec = importlib.util.spec_from_file_location(
    "run_multiwindow_bench", REPO_ROOT / "scripts" / "run_multiwindow_bench.py"
)
assert _spec is not None and _spec.loader is not None
bench = importlib.util.module_from_spec(_spec)
sys.modules["run_multiwindow_bench"] = bench
_spec.loader.exec_module(bench)

from advisorai.research.synthetic import materialize  # noqa: E402


@pytest.fixture(scope="module")
def frozen_snapshot(tmp_path_factory: pytest.TempPathFactory) -> Path:
    root = tmp_path_factory.mktemp("multiwindow-bench") / "synthetic-daily-2015-2025-v1"
    materialize(root)
    return root


@pytest.fixture(scope="module")
def windows(frozen_snapshot: Path) -> list[dict]:
    return bench.build_windows(frozen_snapshot)


def test_three_disjoint_dev_windows(windows: list[dict]) -> None:
    assert [w["name"] for w in windows] == ["W1", "W2", "W3"]
    segments = [tuple(w["segment"]) for w in windows]
    for (_a0, a1), (b0, _b1) in zip(segments, segments[1:], strict=False):
        assert b0 > a1  # fully disjoint context+realized segments
    for w in windows:
        assert len(w["context"]) == bench.CONTEXT_BARS == 512
        assert len(w["realized_64"]) == 64
        assert w["realized_end_date"] <= "2022-12-31"
        assert w["context_diagnostics"]["finite"] is True
        assert w["context_diagnostics"]["nonfinite"] == 0


def test_naive_baselines_per_window(windows: list[dict]) -> None:
    for w in windows:
        fc = bench.naive_forecasts(w, 64)
        assert fc["naive-flat"] == [w["cutoff_close"]] * 64
        drift = fc["naive-drift"]
        assert len(drift) == 64
        assert all(math.isfinite(v) for v in drift)
        flat32 = bench.horizon_metrics(fc["naive-flat"][:32], w["realized_64"][:32], w["cutoff_close"])
        assert flat32["summed_log_return_pred"] == 0.0


def test_metrics_on_handcrafted_arrays() -> None:
    pred = [101.0, 102.0, 103.0]
    realized = [101.0, 99.0, 104.0]
    assert bench.mae_bps(pred, realized, 100.0) == pytest.approx((0 + 3 + 1) / 3 / 100 * 10_000)
    # step signs: pred + + ; realized + - +  -> 2/3
    assert bench.directional_accuracy(pred, realized, 100.0) == pytest.approx(2 / 3)
    assert bench.summed_log_return(pred, 100.0) == pytest.approx(math.log(1.03))
    assert bench.spearman([1.0, 2.0, 3.0], [10.0, 20.0, 30.0]) == pytest.approx(1.0)
    assert bench.spearman([1.0, 2.0, 3.0], [30.0, 20.0, 10.0]) == pytest.approx(-1.0)
    assert bench.spearman([5.0, 5.0, 5.0], [1.0, 2.0, 3.0]) is None
    assert bench.path_rank_corr(pred, realized, 100.0) is not None
    assert bench.interval_coverage([100.0, 98.0], [102.0, 100.0], [101.0, 99.0]) == 1.0
    m = bench.horizon_metrics(pred, realized, 100.0, {"q10": [100.0, 98.0, 102.0], "q90": [102.0, 100.0, 105.0]})
    assert m["interval80_coverage"] == 1.0
    assert m["cumulative_direction_hit"] is True


def test_ttm_class_selection_rule() -> None:
    assert bench.ttm_class_name({"decompose": True}, "auto") == "TinyTimeMixerForDecomposedPrediction"
    assert bench.ttm_class_name({"decompose": False}, "auto") == "TinyTimeMixerForPrediction"
    assert bench.ttm_class_name({}, "auto") == "TinyTimeMixerForPrediction"
    assert bench.ttm_class_name({"decompose": True}, "plain") == "TinyTimeMixerForPrediction"
    assert bench.ttm_class_name({"decompose": False}, "decomposed") == "TinyTimeMixerForDecomposedPrediction"


def test_config_table_covers_profiles() -> None:
    names = {c.name for c in bench.CONFIGS}
    for required in (
        "kronos-small/cuda/fp32",
        "kronos-base/cuda/fp32",
        "chronos-2-small/cuda/fp32",
        "chronos-2-small/cuda/fp16",
        "ttm-r2/cuda/fp32",
        "ttm-r3-asmeasured/cuda/fp32",
        "ttm-r3-asmeasured/cpu/fp32",
        "ttm-r3-mitigated/cuda/fp32",
    ):
        assert required in names
    assert bench.SEEDS == (20261211, 20261212, 20261213)
    assert bench.HORIZONS == (32, 64)
