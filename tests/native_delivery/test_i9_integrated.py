"""I9 integrated demonstration: one traceable run across existing components.

Drives ``scripts/run_i9_e2e.py`` end to end: hash-verified SEC PIT facts
(real PR #245 snapshot when present locally, else a labeled synthetic
fixture through the same loader) -> native Hamilton features -> real
PydanticAI council (FunctionModel, no live LLM) proposal + abstention
scenario -> Factor DSL candidate/replay verdict -> CVXPY optimizer
(explicitly scope-enabled here) -> RiskKernel-gated real NautilusTrader
backtest with an oversized risk-reject probe -> OMS/AccountLedger ->
ReconciliationService -> ResearchRegistry outcome record.

Asserts traceable-ID linkage between stages (SEC hash, council snapshot/
proposal, DSL hash, optimizer input hash, order ids, venue fill ids,
reconciliation id) rather than merely that each stage ran.  Fixture vs
real is asserted per stage via the manifest ``stage_labels``.
"""

from __future__ import annotations

import importlib.util
from decimal import Decimal
from pathlib import Path
from uuid import UUID

import pytest

pytest.importorskip("pydantic_ai")
pytest.importorskip("nautilus_trader")
pytest.importorskip("cvxpy")

WORKTREE = Path(__file__).resolve().parents[2]


def _load_module():
    path = WORKTREE / "scripts" / "run_i9_e2e.py"
    spec = importlib.util.spec_from_file_location("i9_demo", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def demo():
    return _load_module()


@pytest.fixture(scope="module")
def manifest(demo, tmp_path_factory):
    work = tmp_path_factory.mktemp("i9-evidence")
    return demo.run_i9(work), work


def test_i9_end_to_end_traceable_ids(manifest) -> None:
    m, work = manifest
    sec_hash = m["run_key_sec_normalized_sha256"]
    assert len(sec_hash) == 64
    assert m["stage_labels"]["sec"] in (
        "REAL_SEC_SNAPSHOT",
        "SYNTHETIC_FIXTURE_THROUGH_SAME_LOADER",
    )
    assert m["stage_labels"]["btc_bars"] in ("QUALIFIED", "FIXTURE")
    assert m["stage_labels"]["council_model"] == "function_model_local_deterministic"
    assert m["features"]["bar_count"] >= 4

    # Council: LONG proposal bound to its snapshot; live LLM honestly absent.
    council = m["council"]
    assert council["live_llm_call"] is False
    assert council["stance"] == "long" and council["abstained"] is False
    assert UUID(council["proposal_id"]) and UUID(council["snapshot_id"])
    assert council["evidence_ids"] and council["sec_observation_id"]

    # DSL verdict recorded with hash; optimizer problem embeds upstream ids.
    assert len(m["dsl"]["hash"]) == 64
    assert m["optimizer"]["snapshot_id"] == (
        f"i9:{sec_hash}:{council['proposal_id']}:{m['dsl']['hash']}"
    )
    assert m["optimizer"]["input_hash"] == m["optimizer"]["problem_hash"]
    assert m["optimizer"]["solver_status"] == "optimal"
    assert m["optimizer"]["recheck"] == []
    assert abs(sum(m["optimizer"]["weights"]) - 1.0) < 1e-6
    assert m["versions"]["cvxpy"] and m["versions"]["nautilus_trader"] == "1.231.0"

    # Execution: main order submitted exactly once and filled; probe rejected
    # by RiskKernel with zero engine submissions.
    ex = m["execution"]
    planned = ex["planned_order_ids"]
    assert len(planned) == 2
    main_oid = planned[0]
    probe_oid = planned[1]
    assert ex["gate"][main_oid] is True
    assert ex["gate"][probe_oid] is False
    assert ex["submitted_client_order_ids"] == [main_oid]
    assert ex["risk_rejected_order_ids"] == [probe_oid]
    assert [f["client_order_id"] for f in ex["fills"]] == [main_oid]
    assert ex["fills"][0]["venue_fill_id"].startswith("nautilus:")
    assert Decimal(ex["fills"][0]["fee"]) > 0
    # Independent cash expectation == engine == ledger (exact Decimal).
    assert Decimal(ex["final_cash_usdt"]) == Decimal(ex["expected_cash_usdt"])
    assert Decimal(ex["ledger_cash_usdt"]) == Decimal(ex["expected_cash_usdt"])

    # Reconciliation covers exactly the planned orders and recorded fills.
    rec = m["reconciliation"]
    assert rec["reconciled"] is True and rec["discrepancies"] == []
    assert sorted(rec["order_ids"]) == sorted(planned)
    assert sorted(rec["fill_ids"]) == sorted(ex["contract_fill_ids"])

    # Registry outcome links back to every stage id.
    reg = m["registry"]
    from advisorai.research.registry import ResearchRegistry

    registry = ResearchRegistry(work / "research.sqlite3")
    exp = registry.get(UUID(reg["experiment_id"]))
    assert exp.metrics["sec_normalized_sha256"] == sec_hash
    assert exp.metrics["council_proposal_id"] == council["proposal_id"]
    assert exp.metrics["dsl_hash"] == m["dsl"]["hash"]
    assert exp.metrics["optimizer_input_hash"] == m["optimizer"]["input_hash"]
    assert exp.metrics["main_order_id"] == main_oid
    assert exp.metrics["risk_probe_order_id"] == probe_oid
    assert exp.metrics["reconciliation_id"] == rec["id"]
    assert exp.metrics["venue_fill_ids"] == ex["fills"][0]["venue_fill_id"]
    assert exp.metrics["trading_authority"] == "none"
    kinds = {kind for kind, _ in registry.chain(UUID(reg["validation_id"]))}
    assert {"hypothesis", "factor", "experiment", "validation"} <= kinds
    # Honest verdict: stored approval must exactly match the recomputed
    # conjunction (on the real SEC series the momentum DSL scores below
    # the preregistered 0.6 bar, so the candidate is REJECTED and retained).
    expected_approved = bool(
        m["dsl"]["approved"] and rec["reconciled"]
        and ex["gate"][main_oid] is True and ex["gate"][probe_oid] is False
    )
    assert registry.get(UUID(reg["validation_id"])).approved is expected_approved
    assert exp.metrics["dsl_approved"] == str(m["dsl"]["approved"])


def test_i9_abstention_plans_zero_orders(manifest, demo) -> None:
    m, _work = manifest
    abstain = m["council"]["abstain_scenario"]
    assert abstain["abstained"] is True and abstain["stance"] == "abstain"
    assert abstain["planned_orders"] == 0
    # The join itself, through real executable code: a typed ABSTAIN
    # proposal (same model the council emits) yields no planned native
    # orders even with a nonzero optimizer weight available.  The
    # manifest count above is likewise computed in-script by running
    # the run's own ABSTAIN proposal through planned_orders_for.
    from datetime import UTC, datetime, timedelta

    from advisorai.decision import DecisionProposal, DecisionStance

    abstain_proposal = DecisionProposal(
        mission_id=UUID(int=1), snapshot_id=UUID(int=2), model_artifact_id=UUID(int=3),
        stance=DecisionStance.ABSTAIN, calibrated_confidence=Decimal("0"),
        uncertainty=Decimal("1"), horizon="1bar",
        expires_at=datetime.now(UTC) + timedelta(hours=1), abstained=True,
    )
    assert demo.planned_orders_for(
        proposal=abstain_proposal, weight=Decimal("0.5"), trigger_price=Decimal("100"),
        main_order_id=UUID(int=1),
    ) == ()


def test_i9_optimizer_disabled_by_default(manifest, demo) -> None:
    from advisorai.capabilities import CapabilityPermissionError
    from advisorai.portfolio.optimizer import solve_mean_variance

    m, _work = manifest
    problem = demo.build_optimizer_problem(
        ticker=m["sec"]["ticker"], features=m["features"],
        snapshot_id="i9:disabled-check", as_of=_work_manifest_as_of(m),
    )
    with pytest.raises(CapabilityPermissionError):
        solve_mean_variance(problem, enabled=False)


def _work_manifest_as_of(m):
    from datetime import datetime

    return datetime.fromisoformat(m["sec"]["as_of"])
