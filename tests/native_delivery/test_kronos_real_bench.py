"""Kronos real-market bench: CPU-safe protocol + metric invariants.

No torch/GPU/provider touched: handcrafted arrays pin the metric, origin
selection, eligibility, utility-cost and verdict rules.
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
    "run_kronos_real_bench", REPO_ROOT / "scripts" / "run_kronos_real_bench.py"
)
assert _spec is not None and _spec.loader is not None
bench = importlib.util.module_from_spec(_spec)
sys.modules["run_kronos_real_bench"] = bench
_spec.loader.exec_module(bench)


def test_metrics_on_handcrafted_arrays() -> None:
    pred, realized = [101.0, 102.0, 103.0], [101.0, 99.0, 104.0]
    assert bench.mae_bps(pred, realized, 100.0) == pytest.approx(400 / 3)
    assert bench.directional_accuracy(pred, realized, 100.0) == pytest.approx(2 / 3)
    assert bench.spearman([1.0, 2.0, 3.0], [10.0, 20.0, 30.0]) == pytest.approx(1.0)
    assert bench.spearman([1.0, 2.0, 3.0], [30.0, 20.0, 10.0]) == pytest.approx(-1.0)
    assert bench.spearman([1.0, 1.0, 1.0], [1.0, 2.0, 3.0]) is None
    assert bench.summed_log_return(pred, 100.0) == pytest.approx(math.log(1.03))
    assert bench.percentile([1.0, 2.0, 3.0, 4.0], 0.25) == pytest.approx(1.75)
    assert bench.percentile([5.0], 0.9) == 5.0


def test_seed_envelope_and_quantile_coverage() -> None:
    seed_paths = [[100.0, 110.0], [102.0, 108.0], [98.0, 112.0], [101.0, 109.0]]
    realized = [100.0, 109.5]
    cov = bench.seed_envelope_coverage(seed_paths, realized)
    assert cov["coverage50"] == pytest.approx(1.0)
    assert cov["coverage80"] == pytest.approx(1.0)
    cov2 = bench.seed_envelope_coverage(seed_paths, [130.0, 130.0])
    assert cov2["coverage80"] == 0.0
    qc = bench.quantile_coverage(
        {0.25: [99.0, 100.0], 0.75: [101.0, 115.0], 0.10: [98.0, 99.0], 0.90: [102.0, 116.0]},
        realized,
    )
    assert qc == {"coverage50": 1.0, "coverage80": 1.0}


def test_daily_rebalance_utility_costs() -> None:
    # Asset A predicts up every day, B down; realized moves with A up, B down.
    pred = [[101.0, 102.0], [99.0, 98.0]]
    realized = [[101.0, 102.01], [99.0, 98.01]]
    cuts = [100.0, 100.0]
    u = bench.daily_rebalance_utility(pred, realized, cuts, cost_bps=10.0)
    # Day1: targets (+1,-1) from flat -> turnover 1.0; day2 unchanged -> 0.
    # Liquidation turnover 1.0. Total turnover 2.0, cost 2*10bps.
    assert u["total_turnover"] == pytest.approx(2.0)
    assert u["gross_return"] > 0
    assert u["net_return"] == pytest.approx(u["gross_return"] - 2.0 * 10 / 10_000)
    # Flat predictions -> no position, no cost.
    flat = bench.daily_rebalance_utility([[100.0, 100.0]], [[101.0, 102.0]], [100.0])
    assert flat["net_return"] == 0.0 and flat["total_turnover"] == 0.0


def test_origin_selection_and_dev_bound() -> None:
    calendar = [f"20{10 + i // 250:02d}-{(i // 21) % 12 + 1:02d}-{(i % 21) + 1:02d}" for i in range(4000)]
    # Build a strictly increasing synthetic calendar instead of formatted dates.
    calendar = []
    y, m, d = 2010, 1, 4
    for _ in range(4800):
        calendar.append(f"{y:04d}-{m:02d}-{d:02d}")
        d += 1
        if d > 28:
            d = 1
            m += 1
            if m > 12:
                m = 1
                y += 1
    origins = bench.select_origin_indices(calendar, ("2016-06-30", "2022-06-30"))
    assert origins[0]["cutoff_date"] <= "2016-06-30"
    assert origins[1]["realized_end_date"] <= "2022-12-31"
    with pytest.raises(ValueError):
        bench.select_origin_indices(calendar, ("2010-06-30",))


def test_baseline_paths() -> None:
    ctx = [100.0 * (1.01**i) for i in range(512)]
    paths = bench.baseline_paths(ctx, ctx[-1])
    assert paths["naive-flat"] == [ctx[-1]] * 64
    assert paths["momentum-sign"][-1] > ctx[-1]
    assert paths["naive-drift"][-1] == pytest.approx(paths["momentum-sign"][-1])


def test_verdict_rule_majority_and_seed_stability() -> None:
    def row(ic_k: float, util_k: float, ic_b: float, util_b: float, seed_ics=None, seed_utils=None):
        pm = {
            "momentum-sign": {"rank_ic": ic_b, "utility": {"net_return": util_b}},
            "kronos-small": {"rank_ic": ic_k, "utility": {"net_return": util_k}},
            "kronos-base": {"rank_ic": ic_k, "utility": {"net_return": util_k}},
            "chronos-2-small": {"rank_ic": ic_k, "utility": {"net_return": util_k}},
        }
        if seed_ics is not None:
            for k in ("kronos-small", "kronos-base"):
                pm[k]["seed_rank_ics"] = seed_ics
                pm[k]["seed_net_utilities"] = seed_utils
        return {"per_model": pm}

    # 8 origins, kronos wins IC+utility 5/8 (>=6 seed-sign agreement) -> superior.
    good = [row(0.2, 0.01, 0.0, 0.0, [0.2] * 8, [0.01] * 8) for _ in range(5)]
    bad = [row(-0.1, -0.01, 0.0, 0.0, [-0.1] * 8, [-0.01] * 8) for _ in range(3)]
    v = bench.build_verdict(good + bad)
    assert v["per_model"]["kronos-small"]["superior"] is True
    # Same wins but seed-unstable (3/8 agree) -> not superior.
    unstable = [row(0.2, 0.01, 0.0, 0.0, [0.2, 0.2, 0.2, -0.2, -0.2, -0.2, -0.2, -0.2], [0.01] * 3 + [-0.01] * 5) for _ in range(5)]
    v2 = bench.build_verdict(unstable + bad)
    assert v2["per_model"]["kronos-small"]["superior"] is False
    assert len(bench.SEEDS) == 8
    assert len(bench.ORIGIN_TARGETS) >= 6
    assert bench.HORIZON == 64 and bench.CONTEXT_BARS == 512


def test_verdict_requires_joint_dual_wins_not_separate_majorities() -> None:
    """IC wins origins 0-4, utility wins 3-7: separate 5/8 majorities on
    both metrics, but joint dual-wins only 2/8 (origins 3,4) -> NOT superior,
    even with perfect seed agreement. (PR #340 regression probe.)"""
    def row(ic_k: float, util_k: float):
        pm = {
            "momentum-sign": {"rank_ic": 0.0, "utility": {"net_return": 0.0}},
            "kronos-small": {"rank_ic": ic_k, "utility": {"net_return": util_k}},
            "kronos-base": {"rank_ic": ic_k, "utility": {"net_return": util_k}},
            "chronos-2-small": {"rank_ic": ic_k, "utility": {"net_return": util_k}},
        }
        for k in ("kronos-small", "kronos-base"):
            pm[k]["seed_rank_ics"] = [ic_k] * 8
            pm[k]["seed_net_utilities"] = [util_k] * 8
        return {"per_model": pm}

    # Origins 0-4: IC win only. Origins 5-7: utility win only.
    # Origin 3-4 overlap handled below by construction: indices 0..7.
    rows = []
    for i in range(8):
        ic_win = i <= 4
        util_win = i >= 3
        rows.append(row(0.2 if ic_win else -0.1, 0.01 if util_win else -0.01))
    v = bench.build_verdict(rows)
    for model in ("kronos-small", "kronos-base", "chronos-2-small"):
        m = v["per_model"][model]
        assert m["rank_ic_wins_vs_momentum"] == 5
        assert m["utility_wins_vs_momentum"] == 5
        assert m["joint_dual_wins_vs_momentum"] == 2
        assert m["superior"] is False


def test_verdict_chronos_gets_no_seed_auto_credit() -> None:
    """Joint-win majority without seed data must not be auto-credited
    seed agreement: superior stays False and seed counts stay 0."""
    def row():
        return {"per_model": {
            "momentum-sign": {"rank_ic": 0.0, "utility": {"net_return": 0.0}},
            "chronos-2-small": {"rank_ic": 0.2, "utility": {"net_return": 0.01}},
        }}

    v = bench.build_verdict([row() for _ in range(8)])
    m = v["per_model"]["chronos-2-small"]
    assert m["joint_dual_wins_vs_momentum"] == 8
    assert m["ic_seed_sign_agree_origins"] == 0
    assert m["utility_seed_sign_agree_origins"] == 0
    assert m["seed_stable_origins"] == 0
    assert m["superior"] is False


def test_verdict_seed_thresholds_derived_from_actual_seed_count() -> None:
    """4 seeds (not the config 8): 3/4 agreement is stable, 2/4 is not.
    Threshold must derive from the scored list length, not a hardcoded 6."""
    def row(n_agree: int):
        seed_ics = [0.2] * n_agree + [-0.2] * (4 - n_agree)
        seed_utils = [0.01] * n_agree + [-0.01] * (4 - n_agree)
        return {"per_model": {
            "momentum-sign": {"rank_ic": 0.0, "utility": {"net_return": 0.0}},
            "kronos-small": {
                "rank_ic": 0.2, "utility": {"net_return": 0.01},
                "seed_rank_ics": seed_ics, "seed_net_utilities": seed_utils,
            },
        }}

    v = bench.build_verdict([row(3) for _ in range(8)])
    m = v["per_model"]["kronos-small"]
    assert m["seed_agree_threshold_per_origin"] == 3
    assert m["superior"] is True
    v2 = bench.build_verdict([row(2) for _ in range(8)])
    assert v2["per_model"]["kronos-small"]["seed_stable_origins"] == 0
    assert v2["per_model"]["kronos-small"]["superior"] is False
