"""I7 RD-Agent spike: fixture/evaluator math always; upstream slice skip-guarded.

Live RD-Agent tests require the isolated spike venv (rdagent==1.0.0,
pandas<3 for QlibFactorRunner/pandarallel — see
scripts/run_i7_rdagent_spike.py). Without it they skip cleanly; no LLM
credential is ever required or accepted by these tests.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location(
    "i7_rdagent_spike", ROOT / "scripts" / "run_i7_rdagent_spike.py"
)
spike = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(spike)


def _has_rdagent() -> bool:
    return importlib.util.find_spec("rdagent") is not None


def _has_runner() -> bool:
    try:
        import rdagent.scenarios.qlib.developer.factor_runner  # noqa: F401

        return True
    except Exception:
        return False


needs_rdagent = pytest.mark.skipif(
    not _has_rdagent(), reason="rdagent not installed (isolated spike venv only)"
)
needs_runner = pytest.mark.skipif(
    not _has_runner(), reason="QlibFactorRunner import needs pandas<3/pandarallel"
)


def test_fixture_deterministic_and_labeled():
    close1, nxt1, syms = spike.make_fixture()
    close2, nxt2, _ = spike.make_fixture()
    assert len(syms) == 30
    assert close1.shape == (600, 30)
    pd.testing.assert_frame_equal(close1, close2)
    pd.testing.assert_frame_equal(nxt1, nxt2)
    assert close1.index[0] == pd.Timestamp("2020-01-02")


def test_candidate_budget_is_16():
    close, _, _ = spike.make_fixture()
    assert len(spike.candidate_factors(close)) == 16


def test_purge_boundary_excluded_from_search():
    # t=SEARCH_END is purged: search window ends the day before.
    assert spike.SEARCH_END == spike.STEP_START - 1
    assert spike.WARMUP == 63


def test_evaluate_factor_compounded_not_summed():
    dates = pd.bdate_range("2020-01-02", periods=8)
    cols = [f"S{i:02d}" for i in range(30)]
    factor = pd.DataFrame(np.tile(np.arange(30, dtype=float), (8, 1)), index=dates, columns=cols)
    # top-6 always S24..S29; give them +10% next-day, rest 0 -> gross/day = (6*0.10)/6=0.10
    nxt = pd.DataFrame(0.0, index=dates, columns=cols)
    nxt.iloc[:, 24:] = 0.10
    m = spike.evaluate_factor(factor, nxt, 0, 4)
    # compounded: (1.10^4 - 1) minus costs on the entry turnover only (day0: w sum=1.0)
    assert m["compounded_gross"] == pytest.approx(1.10**4 - 1.0, rel=1e-9)
    assert m["compounded_net"] < m["compounded_gross"]  # costs bite; gross is not the claim
    assert m["cost_bps_sum"] == pytest.approx(5.0)  # one unit turnover on day 0 only


def test_evaluate_factor_rank_ic_sign():
    dates = pd.bdate_range("2020-01-02", periods=6)
    cols = [f"S{i:02d}" for i in range(30)]
    base = np.arange(30, dtype=float)
    factor = pd.DataFrame(np.tile(base, (6, 1)), index=dates, columns=cols)
    same = pd.DataFrame(np.tile(base * 0.01, (6, 1)), index=dates, columns=cols)
    opp = pd.DataFrame(np.tile(-base * 0.01, (6, 1)), index=dates, columns=cols)
    assert spike.evaluate_factor(factor, same, 0, 3)["mean_rank_ic"] == pytest.approx(1.0)
    assert spike.evaluate_factor(factor, opp, 0, 3)["mean_rank_ic"] == pytest.approx(-1.0)


@needs_rdagent
def test_llm_probe_is_settings_only_and_blocked_without_key(monkeypatch):
    for var in (
        "OPENAI_API_KEY",
        "CHAT_MODEL",
        "EMBEDDING_MODEL",
        "DEEPSEEK_API_KEY",
        "AZURE_API_KEY",
    ):
        monkeypatch.delenv(var, raising=False)
    probe = spike.llm_blocker_probe()
    assert probe["rdagent_importable"] is True
    assert probe["openai_api_key_empty"] is True
    assert probe["core_loop_blocked_no_credentials"] is True


@needs_rdagent
def test_rdagent_evaluators_accept_good_reject_inf():
    from rdagent.components.coder.factor_coder.eva_utils import (
        FactorInfEvaluator,
        FactorSingleColumnEvaluator,
    )

    idx = pd.MultiIndex.from_product(
        [pd.date_range("2020-01-02", periods=5, freq="B"), ["A", "B"]],
        names=["datetime", "instrument"],
    )
    good = pd.DataFrame({"f": np.linspace(0, 1, 10)}, index=idx)
    bad = good.copy()
    bad.iloc[0, 0] = np.inf
    _, ok = FactorInfEvaluator().evaluate(
        implementation=spike._WS(good), gt_implementation=spike._WS(good)
    )
    assert ok is True
    _, ok_bad = FactorInfEvaluator().evaluate(
        implementation=spike._WS(bad), gt_implementation=spike._WS(good)
    )
    assert ok_bad is False
    _, ok_single = FactorSingleColumnEvaluator().evaluate(
        implementation=spike._WS(good), gt_implementation=spike._WS(good)
    )
    assert ok_single is True


@needs_runner
def test_rdagent_dedup_drops_exact_duplicate():
    from rdagent.scenarios.qlib.developer.factor_runner import QlibFactorRunner

    rng = np.random.default_rng(0)
    idx = pd.MultiIndex.from_product(
        [pd.date_range("2020-01-02", periods=30, freq="B"), ["A", "B", "C"]],
        names=["datetime", "instrument"],
    )
    sota = pd.DataFrame({"s": rng.normal(size=90)}, index=idx)
    dup = pd.DataFrame({"d": sota["s"].values * 2.0}, index=idx)
    novel = pd.DataFrame({"n": rng.normal(size=90)}, index=idx)
    out = object.__new__(QlibFactorRunner).deduplicate_new_factors(
        sota, pd.concat([dup, novel], axis=1)
    )
    assert "n" in out.columns
    assert "d" not in out.columns


@needs_rdagent
def test_rdagent_slice_matches_manual_on_small_fixture():
    close, nxt, _ = spike.make_fixture()
    cands = spike.candidate_factors(close)
    rd = spike.run_rdagent_slice(cands, nxt)
    manual_best_step = spike.evaluate_factor(
        cands[rd["best"]], nxt, spike.STEP_START, spike.NDAYS - 1
    )
    assert rd["best"] == "px_dev_ma20"  # preregistered candidate set, frozen seed
    assert rd["step"]["compounded_net"] == pytest.approx(manual_best_step["compounded_net"])
    assert rd["evaluator_rejected"] == []
