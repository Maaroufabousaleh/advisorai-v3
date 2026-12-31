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
import sys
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
    # Hermes stage: sandboxed builder emitted the scored DSL candidate.
    hermes = m["hermes"]
    assert hermes["passed"] is True
    assert hermes["builder_kind"] == "native-skill-foundry-harness-not-upstream-hermes-agent"
    assert hermes["gate"] == "PHASE8_LOCAL_TEST_FIXTURE"
    assert hermes["transform"] in ("delta", "negate_delta")
    assert hermes["dsl_ast_hash"] == m["dsl"]["hash"]
    assert len(hermes["packet_sha256"]) == 64 and len(hermes["policy_hash"] or "") == 64
    assert not any(hermes["escape_attempts"].values())
    # Transform is the preregistered function of the SEC-pit momentum sign.
    expected_transform = "delta" if float(m["features"]["momentum_3"]) >= 0 else "negate_delta"
    assert hermes["transform"] == expected_transform
    assert m["stage_labels"]["hermes"] == hermes["builder_kind"]
    assert m["optimizer"]["snapshot_id"] == (
        f"i9:{sec_hash}:{council['proposal_id']}:{m['dsl']['hash']}"
    )
    opt = m["optimizer"]
    assert opt["replay_hash"] == m["dsl"]["hash"]
    assert opt["invoked"] is m["dsl"]["approved"]
    if opt["invoked"]:
        assert opt["input_hash"] == opt["problem_hash"]
        assert opt["solver_status"] == "optimal"
        assert opt["recheck"] == []
        assert abs(sum(opt["weights"]) - 1.0) < 1e-6
        assert opt["sized_quantity"] and Decimal(opt["sized_quantity"]) > 0
        assert opt["target_portfolio_id"]
    else:
        # Typed no-trade: rejected DSL verdict, solver never invoked.
        assert opt["input_hash"] is None and opt["weights"] is None
        assert opt["no_trade_reason"] and m["dsl"]["hash"] in opt["no_trade_reason"]
        assert opt["sized_quantity"] is None and opt["target_portfolio_id"] is None
    assert m["versions"]["cvxpy"] and m["versions"]["nautilus_trader"] == "1.231.0"

    # Execution: oversized probe always rejected by RiskKernel with zero
    # engine submissions; the main order exists only on the invoked path.
    ex = m["execution"]
    planned = ex["planned_order_ids"]
    probe_oid = planned[-1]
    assert ex["gate"][probe_oid] is False
    assert ex["risk_rejected_order_ids"] == [probe_oid]
    assert probe_oid not in ex["submitted_client_order_ids"]
    main_oid: str | None = None
    if opt["invoked"]:
        assert len(planned) == 2
        main_oid = planned[0]
        assert ex["gate"][main_oid] is True
        assert ex["submitted_client_order_ids"] == [main_oid]
        assert [f["client_order_id"] for f in ex["fills"]] == [main_oid]
        assert ex["fills"][0]["venue_fill_id"].startswith("nautilus:")
        assert Decimal(ex["fills"][0]["fee"]) > 0
    else:
        assert len(planned) == 1
        assert ex["submitted_client_order_ids"] == [] and ex["fills"] == []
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
    assert exp.metrics["hermes_packet_sha256"] == hermes["packet_sha256"]
    assert exp.metrics["hermes_transform"] == hermes["transform"]
    assert exp.metrics["optimizer_invoked"] == str(opt["invoked"])
    expected_opt_hash = opt["input_hash"] if opt["invoked"] else "none-replay-rejected"
    assert exp.metrics["optimizer_input_hash"] == expected_opt_hash
    if main_oid is not None:
        assert exp.metrics["main_order_id"] == main_oid
    else:
        # No main order was planned on the no-trade path.
        assert UUID(exp.metrics["main_order_id"]) not in planned
    assert exp.metrics["risk_probe_order_id"] == probe_oid
    assert exp.metrics["reconciliation_id"] == rec["id"]
    assert exp.metrics["venue_fill_ids"] == ",".join(
        f["venue_fill_id"] for f in ex["fills"])
    assert exp.metrics["trading_authority"] == "none"
    kinds = {kind for kind, _ in registry.chain(UUID(reg["validation_id"]))}
    assert {"hypothesis", "factor", "experiment", "validation"} <= kinds
    # Honest verdict: stored approval must exactly match the recomputed
    # conjunction (on the real SEC series the momentum DSL scores below
    # the preregistered 0.6 bar, so the candidate is REJECTED and retained).
    expected_approved = bool(
        m["dsl"]["approved"] and rec["reconciled"]
        and ex["gate"].get(main_oid) is True and ex["gate"][probe_oid] is False
    )
    assert registry.get(UUID(reg["validation_id"])).approved is expected_approved
    assert exp.metrics["dsl_approved"] == str(m["dsl"]["approved"])

    # Stage 4: synthetic ACCEPTED scenario drives the same production
    # joins all the way to a Nautilus fill (labeled fixture, not data).
    acc = m["accepted_scenario"]
    assert acc["label"] == "SYNTHETIC_ACCEPTED_CANDIDATE_SCENARIO_NOT_MARKET_DATA"
    assert acc["approved"] is True
    assert acc["candidate_hit_rate"] >= 0.6 > acc["baseline_hit_rate"]
    assert acc["optimizer"]["invoked"] is True and acc["optimizer"]["input_hash"]
    assert acc["resumed_from_state"] is False
    aex = acc["execution"]
    assert len(aex["planned_order_ids"]) == 2
    amain, aprobe = aex["planned_order_ids"]
    assert aex["gate"][amain] is True and aex["gate"][aprobe] is False
    assert aex["submitted_client_order_ids"] == [amain]
    assert aex["risk_rejected_order_ids"] == [aprobe]
    assert [f["client_order_id"] for f in aex["fills"]] == [amain]
    assert aex["fills"][0]["venue_fill_id"].startswith("nautilus:")
    assert Decimal(aex["fills"][0]["fee"]) > 0
    assert Decimal(aex["final_cash_usdt"]) == Decimal(aex["expected_cash_usdt"])
    assert aex["duplicate_fill_cash_unchanged"] is True
    assert acc["reconciliation"]["reconciled"] is True
    assert acc["reconciliation"]["discrepancies"] == []
    aexp = registry.get(UUID(acc["registry"]["experiment_id"]))
    assert aexp.metrics["label"] == acc["label"]
    assert aexp.metrics["optimizer_input_hash"] == acc["optimizer"]["input_hash"]
    assert aexp.metrics["dsl_hash"] == acc["dsl_hash"]
    assert aexp.metrics["main_order_id"] == amain
    assert registry.get(UUID(acc["registry"]["validation_id"])).approved is True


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
        proposal=abstain_proposal, quantity=Decimal("1"),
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


def test_i9_pit_packet_source_is_leakage_invariant(demo) -> None:
    """Production join: future bars cannot change the packet at as_of.

    Features are computed by the cutoff-safe Hamilton graph at ``T``;
    mutating bars that close/available after ``T`` must leave the
    ``pit_features_packet_source`` text identical, while mutating a
    visible bar must change it (non-tautology).
    """
    from dataclasses import replace as dc_replace
    from datetime import UTC, datetime, timedelta

    from advisorai.agents.pydantic_council import pit_features_packet_source
    from advisorai.features.hamilton_graph import FrozenBar
    from advisorai.orchestration.native import compute_pit_features

    base = datetime(2026, 1, 1, tzinfo=UTC)
    bars = tuple(
        FrozenBar(close_time=base + timedelta(days=i), close=100.0 + i,
                  available_at=base + timedelta(days=i))
        for i in range(6)
    )
    cutoff = base + timedelta(days=4)  # bars 0..3 eligible (close < cutoff)
    digest = "cd" * 32

    def _source(bar_tuple):
        feats = compute_pit_features(bar_tuple, cutoff)
        return pit_features_packet_source(
            features=feats, as_of=cutoff, source_artifact_id=UUID(int=7),
            normalized_sha256=digest, ticker="TEST")

    original = _source(bars)
    # Absurd future bars (close at/after cutoff or available after it).
    mutated_future = bars[:4] + tuple(
        dc_replace(b, close=999_999.0) for b in bars[4:]
    ) + (FrozenBar(close_time=base + timedelta(days=30), close=1.0,
                   available_at=base + timedelta(days=30)),)
    assert _source(mutated_future).text == original.text
    # Visible-bar mutation must change the packet text.
    mutated_visible = (dc_replace(bars[0], close=250.0),) + bars[1:]
    assert _source(mutated_visible).text != original.text
    assert cutoff.isoformat() in original.text and digest in original.text


def _simple_problem(demo):
    from datetime import UTC, datetime

    return demo.build_optimizer_problem(
        ticker="AAPL",
        features={"momentum_3": 0.05, "rolling_volatility_3": 0.02},
        snapshot_id="i9:gate-test",
        as_of=datetime(2026, 12, 1, tzinfo=UTC),
    )


def test_i9_rejected_dsl_gates_optimizer_never_called(demo, monkeypatch) -> None:
    """Production DSL->optimizer gate: rejected verdict = typed no-trade.

    The solver must never be invoked on the reject path (asserted by a
    tripwire patch), and the outcome carries a typed no-trade reason.
    """
    import advisorai.portfolio.optimizer as opt_mod

    def _tripwire(*args, **kwargs):  # noqa: ANN001 - must never run
        raise AssertionError("optimizer invoked despite rejected replay verdict")

    monkeypatch.setattr(opt_mod, "solve_mean_variance", _tripwire)
    outcome = opt_mod.solve_if_replay_accepted(
        _simple_problem(demo), enabled=True, replay_approved=False,
        replay_hash="ab" * 32)
    assert outcome.invoked is False and outcome.candidate is None
    assert outcome.no_trade_reason and "ab" * 32 in outcome.no_trade_reason
    assert outcome.replay_approved is False
    # Demo-level consequence: a gated no-trade sizes nothing -> zero orders.
    assert demo.planned_orders_for(
        proposal=None, quantity=None, main_order_id=UUID(int=1)) == ()


def test_i9_accepted_dsl_invokes_optimizer_and_sizing(demo) -> None:
    """Accepted path: gate delegates to the real solver; production sizing
    (weights -> sized targets -> constrained TargetPortfolioBuilder)
    turns weights into a bounded target quantity, and oversized weights
    are rejected by the risk constraints before any order."""
    from datetime import UTC, datetime

    from advisorai.capabilities import CapabilityPermissionError
    from advisorai.contracts import AssetClass, InstrumentIdentity, Snapshot
    from advisorai.execution.account import AccountState
    from advisorai.execution.portfolio import (
        PortfolioConstraints,
        TargetPortfolioBuilder,
        sized_targets_from_weights,
    )
    from advisorai.portfolio.optimizer import recheck_candidate, solve_if_replay_accepted

    problem = _simple_problem(demo)
    # Accepted but scope-disabled still fails closed inside the solver.
    with pytest.raises(CapabilityPermissionError):
        solve_if_replay_accepted(
            problem, enabled=False, replay_approved=True, replay_hash="cd" * 32)
    outcome = solve_if_replay_accepted(
        problem, enabled=True, replay_approved=True, replay_hash="cd" * 32)
    assert outcome.invoked is True and outcome.candidate is not None
    assert outcome.no_trade_reason is None
    candidate = outcome.candidate
    assert recheck_candidate(candidate, problem) == ()
    assert abs(sum(candidate.weights) - 1.0) < 1e-6

    instrument = InstrumentIdentity(
        canonical_id="crypto:BTC-USDT:approved-venue:spot", asset_class=AssetClass.CRYPTO,
        venue="approved-venue", venue_symbol="BTCUSDT", base_asset="BTC", quote_asset="USDT")
    mark = Decimal("100")
    now = datetime.now(UTC)
    snapshot = Snapshot(as_of=now, purpose="i9-sizing-test")
    targets = sized_targets_from_weights(
        weights={instrument: Decimal(str(candidate.weights[0]))},
        equity=Decimal("100000"), marks={instrument.canonical_id: mark})
    built = TargetPortfolioBuilder().build(
        snapshot=snapshot, account=AccountState(cash=Decimal("100000"), as_of=now),
        targets=targets, marks={instrument.canonical_id: mark},
        constraints=PortfolioConstraints(
            max_position_notional=Decimal("100000"),
            max_gross_notional=Decimal("100000")))
    # Cost-aware scaling: sizing reserves the builder's 10bps default fee.
    raw_qty = Decimal("100000") * Decimal(str(candidate.weights[0])) / mark / Decimal("1.001")
    assert 0 <= raw_qty - built.positions[0].target_quantity < Decimal("0.001")
    assert built.positions[0].target_quantity > 0

    # Oversized weight -> risk-limit reject at construction (no order).
    big = sized_targets_from_weights(
        weights={instrument: Decimal("1.0")}, equity=Decimal("200000"),
        marks={instrument.canonical_id: mark})
    with pytest.raises(ValueError, match="max position notional"):
        TargetPortfolioBuilder().build(
            snapshot=snapshot, account=AccountState(cash=Decimal("300000"), as_of=now),
            targets=big, marks={instrument.canonical_id: mark},
            constraints=PortfolioConstraints(max_position_notional=Decimal("100000")))
    # Weights above the fully-invested bound fail closed in sizing itself.
    with pytest.raises(ValueError, match="fully-invested"):
        sized_targets_from_weights(
            weights={instrument: Decimal("1.5")}, equity=Decimal("100000"),
            marks={instrument.canonical_id: mark})


def test_i9_sizing_cost_aware_full_investment_and_quantum_increment() -> None:
    """Review regressions (PR #257 P1/P2) for sized_targets_from_weights.

    P1: weights summing to one on an all-cash account must build
    successfully — gross notional plus builder-estimated costs must not
    exceed equity.  P2: quantity_quantum is an increment — raw 0.535 at
    quantum 0.05 floors to 0.50, never rounds to 0.53.
    """
    from datetime import UTC, datetime

    from advisorai.contracts import AssetClass, InstrumentIdentity, Snapshot
    from advisorai.execution.account import AccountState
    from advisorai.execution.portfolio import (
        TargetPortfolioBuilder,
        sized_targets_from_weights,
    )

    instrument = InstrumentIdentity(
        canonical_id="crypto:BTC-USDT:approved-venue:spot", asset_class=AssetClass.CRYPTO,
        venue="approved-venue", venue_symbol="BTCUSDT", base_asset="BTC", quote_asset="USDT")
    marks = {instrument.canonical_id: Decimal("100")}
    now = datetime.now(UTC)
    # P1: full investment, all-cash account, default builder costs.
    targets = sized_targets_from_weights(
        weights={instrument: Decimal("1.0")}, equity=Decimal("100000"), marks=marks)
    built = TargetPortfolioBuilder().build(
        snapshot=Snapshot(as_of=now, purpose="i9-sizing-p1-test"),
        account=AccountState(cash=Decimal("100000"), as_of=now),
        targets=targets, marks=marks)
    gross = built.positions[0].target_quantity * marks[instrument.canonical_id]
    assert gross + built.expected_cost <= Decimal("100000")
    assert built.cash_target >= 0
    # P2: quantum is an increment (floor to multiple), cost reserve off.
    sized = sized_targets_from_weights(
        weights={instrument: Decimal("0.535")}, equity=Decimal("100"),
        marks=marks, quantity_quantum=Decimal("0.05"), cost_bps=Decimal("0"))
    assert sized[instrument] == Decimal("0.5")
    assert sized[instrument] % Decimal("0.05") == 0


def test_i9_accepted_scenario_interrupt_resume_no_duplicates(demo, tmp_path) -> None:
    """Fault leg: kill after sizing (state persisted, nothing submitted),
    restart verifies persisted state and executes exactly once."""
    from datetime import UTC, datetime, timedelta

    from advisorai.decision import DecisionProposal, DecisionStance

    proposal = DecisionProposal(
        mission_id=UUID(int=11), snapshot_id=UUID(int=12), model_artifact_id=UUID(int=13),
        stance=DecisionStance.LONG, calibrated_confidence=Decimal("0.6"),
        uncertainty=Decimal("0.3"), horizon="1bar",
        evidence_ids=(UUID(int=99),),
        expires_at=datetime.now(UTC) + timedelta(hours=1), abstained=False,
    )
    work = tmp_path / "acc"
    with pytest.raises(demo.SimulatedInterruptError):
        demo.run_accepted_scenario(work, proposal=proposal, interrupt_after_sizing=True)
    assert (work / "accepted-state.json").exists()
    assert not (work / "ledgers.sqlite3").exists()  # killed before any submit
    result = demo.run_accepted_scenario(work, proposal=proposal)
    assert result["resumed_from_state"] is True
    ex = result["execution"]
    assert len(ex["planned_order_ids"]) == 2
    assert ex["submitted_client_order_ids"] == [ex["planned_order_ids"][0]]
    assert [f["client_order_id"] for f in ex["fills"]] == [ex["planned_order_ids"][0]]
    assert ex["duplicate_fill_cash_unchanged"] is True
    assert result["reconciliation"]["reconciled"] is True


def test_i9_realdata_cli_flag_off_default(monkeypatch) -> None:
    """Default CLI path stays run_i9; I9-REALDATA mode only with both flags."""
    demo = _load_module()
    calls: list[str] = []
    monkeypatch.setattr(
        demo, "run_i9", lambda *a, **k: calls.append("run_i9") or {"ok": True})
    monkeypatch.setattr(
        demo, "run_realdata_join",
        lambda *a, **k: calls.append("run_realdata_join") or {"ok": True},
    )
    monkeypatch.setattr(sys, "argv", ["run_i9_e2e.py", "--work-dir", "/tmp/i9-default"])
    demo.main()
    assert calls == ["run_i9"]

    calls.clear()
    monkeypatch.setattr(sys, "argv", ["run_i9_e2e.py", "--panel-snapshot", "/tmp/p"])
    with pytest.raises(SystemExit):
        demo.main()
    assert calls == []

    calls.clear()
    monkeypatch.setattr(
        sys, "argv",
        ["run_i9_e2e.py", "--panel-snapshot", "/tmp/p", "--hermes-candidate", "/tmp/c"],
    )
    demo.main()
    assert calls == ["run_realdata_join"]
