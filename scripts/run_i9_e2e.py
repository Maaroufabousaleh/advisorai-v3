"""I9 integrated demonstration: one traceable run across existing components.

Stage chain (every stage is a REAL existing component; this script is only
the composition glue, no parallel implementations):

1. SEC PIT facts -- ``verify_snapshot``/``parse_facts``/``asof_frozen_bars``
   over the real PR #245 AAPL snapshot when present locally
   (``$ADVISORAI_I9_SEC_SNAPSHOT_DIR`` or
   ``/tmp/omp-i5b-facts/artifacts/i5_sec_facts_aapl_assets``), otherwise a
   labeled SYNTHETIC fixture written in the identical producer format and
   loaded through the same fail-closed verifier.
2. Hamilton features -- ``compute_pit_features`` (native Hamilton driver)
   over the as-of bars at a cutoff after the latest acceptance.
3. Council -- real ``pydantic_ai.Agent`` runs via ``run_pydantic_council``
   (local deterministic FunctionModel; NO live LLM call).  The production
   ``pit_features_packet_source`` join (``agents.pydantic_council``) turns
   the Hamilton values + snapshot hash into the ``sec-pit-features``
   council packet source.  An abstention scenario (malformed + revoked
   specialists) is run on the same snapshot and must yield a typed
   ABSTAIN with zero planned orders.
4. Hermes builder + Research DSL replay -- a ``MethodPacket`` derived
   from the SEC-pit features (momentum sign selects delta vs
   negate_delta) goes through the merged native Hermes builder
   (``research.hermes_builder``, Skill Foundry sandbox behind the
   Phase 8 gate, same fail-closed semantics as I6) yielding ONE typed
   DSL candidate; the parent replay scores that builder-emitted DSL
   over the SEC as-of series (close = fact value, open = lagged close)
   against the opposite-transform baseline; verdict stored in registry.
5. Optimizer -- production replay gate ``solve_if_replay_accepted``:
   only an accepted DSL verdict invokes CVXPY ``solve_mean_variance``;
   a rejected verdict returns a typed no-trade with the solver never
   called.  The problem's ``snapshot_id`` embeds SEC hash, council
   proposal id and DSL hash.  Disabled-by-default scope is exercised
   in the test.
6. Sizing + RiskKernel + Nautilus -- optimizer weights are sized by the
   production join ``sized_targets_from_weights`` +
   ``TargetPortfolioBuilder`` under ``PortfolioConstraints`` risk
   limits (no weight arithmetic in this script);
   ``RiskKernel.check_order`` gates submission to the real
   NautilusTrader 1.231.0 ``BacktestEngine`` (qualified BTCUSDT snapshot
   when present, else a labeled deterministic fixture through the same
   ``build_snapshot`` tooling).  An oversized probe order exercises the
   risk-reject path (zero engine submissions for it).
7. OMS/ledger/reconciliation -- fills recorded once in ``OrderManager`` +
   ``AccountLedger``; ``ReconciliationService`` compares against an
   independent venue projection built from engine finals.
8. Registry/outcome -- hypothesis -> factor -> experiment -> validation
   stored in ``ResearchRegistry`` with every upstream id in metrics and
   lineage; retrievable via the existing record chain.
9. Synthetic ACCEPTED scenario (stage 4, clearly labeled fixture, NOT
   market data) -- a synthetic series whose candidate ACCEPTS through
   the same scoring/gate/sizing/execution/reconciliation/registry
   production code, driving real Nautilus fills; plus an in-process
   interruption fault leg (kill after sizing, before submit; state
   file persisted; resume verifies state and executes exactly once).

Honest gaps (see roadmap I9 presentation): all three joins are now
production code (``pit_features_packet_source``,
``solve_if_replay_accepted``, ``sized_targets_from_weights`` +
``TargetPortfolioBuilder``).  The council text sources beyond the SEC
packet entry remain the I2 frozen packet (FunctionModel, no live LLM);
the DSL series and BTC bars may be labeled fixtures; the accepted
scenario is a labeled synthetic fixture (its candidate is constructed
directly, not builder-emitted); the fault leg is an in-process
simulated interruption, not an OS process kill; the Hermes Phase 8
gate is admitted with LOCAL_TEST fixture evidence (same pattern as I6
tests), and no venue or PAPER admission is claimed.

Usage:
    PYTHONPATH=src .venv/bin/python scripts/run_i9_e2e.py --work-dir /tmp/i9-evidence
Prints one JSON manifest and writes it to ``<work-dir>/manifest.json``.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import json
import resource
import sys
import time
import uuid
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import ROUND_DOWN, Decimal
from pathlib import Path
from uuid import UUID, uuid5

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from advisorai.agents.pydantic_council import (  # noqa: E402
    SpecialistOutput,
    default_specs,
    frozen_packet,
    pit_features_packet_source,
    run_pydantic_council,
)
from advisorai.capabilities.foundry import HermesSandboxPolicy  # noqa: E402
from advisorai.contracts import (  # noqa: E402
    AssetClass,
    ExecutionPlan,
    InstrumentIdentity,
    Order,
    OrderState,
    RiskDecision,
    RiskLimit,
    RiskOutcome,
    RiskPolicy,
    Snapshot,
)
from advisorai.decision import DecisionStance  # noqa: E402
from advisorai.execution.account import AccountLedger, AccountState  # noqa: E402
from advisorai.execution.nautilus_backtest import (  # noqa: E402
    PlannedNativeOrder,
    expected_cash_after_fills,
    run_nautilus_backtest,
)
from advisorai.execution.oms import OrderManager  # noqa: E402
from advisorai.execution.paper import PaperVenueAdapter  # noqa: E402
from advisorai.execution.portfolio import (  # noqa: E402
    PortfolioConstraints,
    TargetPortfolioBuilder,
    sized_targets_from_weights,
)
from advisorai.execution.reconciliation import (  # noqa: E402
    ReconciliationService,
    VenueAccountSnapshot,
)
from advisorai.execution.risk import KillSwitch, RiskKernel, RiskMarketState  # noqa: E402
from advisorai.features.sec_pit import (  # noqa: E402
    asof_frozen_bars,
    canonical_normalized_sha256,
    parse_facts,
    resolve_asof_facts,
    verify_snapshot,
)
from advisorai.gates import (  # noqa: E402
    GateDecision,
    GateEvidence,
    GateEvidenceKind,
    PhaseGateRecord,
    PhaseGateRegistry,
)
from advisorai.ledger.sqlite import SqliteLedgers  # noqa: E402
from advisorai.orchestration.native import compute_pit_features  # noqa: E402
from advisorai.portfolio.optimizer import (  # noqa: E402
    OptimizerInput,
    problem_hash,
    recheck_candidate,
    solve_if_replay_accepted,
)
from advisorai.research import factors as dsl  # noqa: E402
from advisorai.research.cards import (  # noqa: E402
    ArtifactStatus,
    CandidateFactorArtifact,
    ExperimentArtifact,
    HypothesisCard,
    ValidationReport,
)
from advisorai.research.hermes_builder import (  # noqa: E402
    BUILDER_KIND,
    MethodPacket,
    expected_dsl,
    run_hermes_builder,
)
from advisorai.research.registry import ResearchRegistry  # noqa: E402
from advisorai.research.replay import load_snapshot_bars  # noqa: E402

_NS = uuid5(uuid.NAMESPACE_URL, "advisorai-v3/i9-e2e/v1")
QUALIFIED_BARS_SHA256 = "1ee07b5b24a5640da47e8be89964daf63a9bee86e18e8488fbf7136a10e53dce"
REAL_SEC_PIN = "f54d21861643814b9db52c571f64b3d2bbcab710e533162181189eed50b82b46"
STARTING_CASH = Decimal("100000")
MAX_ORDER_NOTIONAL = Decimal("100000")
INSTRUMENT_ID = "crypto:BTC-USDT:approved-venue:spot"


def _uid(run_key: str, tag: str) -> UUID:
    return uuid5(_NS, f"{run_key}:{tag}")


def _sha256(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def _admitted_gates(work_dir: Path) -> PhaseGateRegistry:
    """Phase 8 admission with LOCAL_TEST fixture evidence (I6 pattern).

    Honestly labeled fixture admission: gates record LOCAL_TEST evidence
    exactly as the I6 Hermes tests do; this admits the sandbox task
    locally and claims no production/exterior gate verdict.
    """
    gates = PhaseGateRegistry(SqliteLedgers(work_dir / "gates.sqlite3"))
    now = datetime.now(UTC)
    for phase in range(9):
        kind = GateEvidenceKind.EXTERNAL_TIMED if phase in (0, 7) else GateEvidenceKind.LOCAL_TEST
        gates.record(PhaseGateRecord(
            phase=phase, name=f"phase-{phase}", decision=GateDecision.PASSED,
            required_evidence=(f"evidence-{phase}",),
            evidence=(GateEvidence(
                name=f"evidence-{phase}", kind=kind, passed=True,
                artifact_hash="ab" * 32, source=f"command-{phase}",
                verified_by="i9-hermes-stage", observed_at=now),),
            recorded_by="i9-hermes-stage"))
    assert gates.is_admitted(8)
    return gates


# ---------------------------------------------------------------- stage 1
def _synthetic_sec_snapshot(root: Path) -> Path:
    """Labeled synthetic fixture in the exact producer snapshot format."""
    root.mkdir(parents=True, exist_ok=True)
    values = (300_000_000_000.0, 310_000_000_000.0, 305_000_000_000.0,
              320_000_000_000.0, 335_000_000_000.0, 350_000_000_000.0)
    periods = ("2024-09-30", "2024-12-31", "2025-03-31", "2025-06-30",
               "2025-09-30", "2025-12-31")
    facts = []
    for i, (period, val) in enumerate(zip(periods, values, strict=True)):
        eff = datetime.fromisoformat(period).replace(tzinfo=UTC)
        avail = eff + timedelta(days=40)
        facts.append({
            "period_end": period,
            "effective_at": eff.isoformat(),
            "first_available_at": avail.isoformat(),
            "val": val,
            "accession_number": f"0000000000-25-00000{i + 1}",
            "form": "10-Q",
            "vintage": f"0000000000-25-00000{i + 1}",
            "unit": "USD",
        })
    payload = {"facts": facts}
    raw = b"i9-synthetic-raw-companyconcept-fixture-not-sec-data"
    subs = b"i9-synthetic-raw-submissions-fixture-not-sec-data"
    (root / "normalized_facts.json").write_text(json.dumps(payload, sort_keys=True))
    (root / "raw_companyconcept.json").write_bytes(raw)
    (root / "raw_submissions.json").write_bytes(subs)
    manifest = {
        "ticker": "SYNTH",
        "concept": "Assets",
        "taxonomy": "us-gaap",
        "unit": "USD",
        "source": "synthetic-fixture-labeled-not-sec",
        "fact_count": len(facts),
        "normalized_sha256": canonical_normalized_sha256(payload),
        "raw_sha256": _sha256(raw),
        "submissions_raw_sha256": _sha256(subs),
    }
    (root / "manifest.json").write_text(json.dumps(manifest, sort_keys=True, indent=2))
    return root


def _sec_stage(work_dir: Path, sec_dir: Path | None) -> dict:
    import os

    candidates = [
        sec_dir,
        Path(os.environ["ADVISORAI_I9_SEC_SNAPSHOT_DIR"]) if os.environ.get("ADVISORAI_I9_SEC_SNAPSHOT_DIR") else None,
        Path("/tmp/omp-i5b-facts/artifacts/i5_sec_facts_aapl_assets"),
        Path(__file__).resolve().parents[1] / "artifacts" / "i5_sec_facts_aapl_assets",
    ]
    if os.environ.get("ADVISORAI_I9_FORCE_FIXTURE") == "1":
        candidates = [sec_dir]
    label = "SYNTHETIC_FIXTURE_THROUGH_SAME_LOADER"
    snapshot_dir = next(
        (p for p in candidates if p is not None and (p / "normalized_facts.json").exists()), None
    )
    if snapshot_dir is None:
        snapshot_dir = _synthetic_sec_snapshot(work_dir / "sec_fixture")
    else:
        label = "REAL_SEC_SNAPSHOT"
    pin = REAL_SEC_PIN if label == "REAL_SEC_SNAPSHOT" else None
    payload, manifest = verify_snapshot(snapshot_dir, expected_normalized_sha256=pin)
    facts = parse_facts(payload)
    as_of = max(f.first_available_at for f in facts) + timedelta(days=1)
    resolved = resolve_asof_facts(facts, as_of)
    bars = asof_frozen_bars(facts, as_of)
    return {
        "label": label,
        "snapshot_dir": str(snapshot_dir),
        "ticker": str(manifest.get("ticker", "SYNTH")),
        "normalized_sha256": str(manifest["normalized_sha256"]),
        "fact_count": len(facts),
        "resolved_periods": [f.period_end for f in resolved],
        "facts": facts,
        "as_of": as_of,
        "bars": bars,
    }


# ---------------------------------------------------------------- stage 3
def _council(snap: Snapshot, packet, specs):
    return run_pydantic_council(snapshot=snap, mission_id=_uid(str(snap.artifact_id), "mission"),
                                packet=packet, specs=specs)


def planned_orders_for(*, proposal, quantity: Decimal | None,
                       main_order_id: UUID) -> tuple[PlannedNativeOrder, ...]:
    """Join: ABSTAIN/non-LONG or unsized (None/zero) -> zero orders.

    Quantity comes from the production sizing join
    (``sized_targets_from_weights`` + ``TargetPortfolioBuilder``), never
    from weight arithmetic in this script.
    """
    if (proposal is None or proposal.abstained
            or proposal.stance is not DecisionStance.LONG
            or quantity is None or quantity <= 0):
        return ()
    return (PlannedNativeOrder(advisor_order_id=main_order_id, side="buy",
                               quantity=quantity, trigger_bar_index=10),)


# ---------------------------------------------------------------- stage 5
def build_optimizer_problem(*, ticker: str, features: dict, snapshot_id: str, as_of: datetime) -> OptimizerInput:
    momentum = float(features["momentum_3"])
    vol = max(float(features["rolling_volatility_3"]), 0.01)
    mu = max(min(momentum, 0.5), -0.5)
    return OptimizerInput(
        symbols=(ticker, "CASH_PROXY_SYNTHETIC"),
        expected_returns=(mu, 0.0),
        covariance=((vol * vol, 0.0), (0.0, 0.0001)),
        current_weights=(0.5, 0.5),
        risk_aversion=1.0,
        max_weight=0.9,
        max_turnover=1.0,
        cost_bps=10.0,
        snapshot_id=snapshot_id,
        as_of=as_of.isoformat(),
    )


# ---------------------------------------------------------------- stage 6
def _btc_window(work_dir: Path, btc_dir: Path | None):
    import os

    candidates = [btc_dir,
                  Path(os.environ["ADVISORAI_BTC_SNAPSHOT_DIR"]) if os.environ.get("ADVISORAI_BTC_SNAPSHOT_DIR") else None,
                  Path("/tmp/p06-evidence/snapshot")]
    if os.environ.get("ADVISORAI_I9_FORCE_FIXTURE") == "1":
        candidates = [btc_dir]
    label = "FIXTURE"
    root = next((p for p in candidates if p is not None and (p / "bars.json").exists()), None)
    if root is None:
        from advisorai.research.btc_spot import build_snapshot

        base = datetime(2024, 1, 1, tzinfo=UTC)
        rows = []
        for i in range(60):
            open_ms = int((base + timedelta(days=i)).timestamp() * 1000)
            price = Decimal("100") + i
            rows.append([str(open_ms), str(price), str(price + 2), str(price - 1),
                         str(price + 1), "10.0", str(open_ms + 86_400_000 - 1),
                         "1000.0", "10", "50.0", "500.0", "0"])
        root = work_dir / "btc_fixture"
        build_snapshot(rows, root, fetched_at="2024-03-01T00:00:00Z")
    bars_by_symbol, snap_hash = load_snapshot_bars(root)
    if snap_hash == QUALIFIED_BARS_SHA256:
        label = "QUALIFIED"
    window = [
        {**b, "_close_dt": datetime.fromisoformat(str(b["date"])).replace(tzinfo=UTC) + timedelta(days=1)}
        for b in list(bars_by_symbol["BTCUSDT"])[-60:]
    ]
    return window, snap_hash, label


def _make_order(*, oid: UUID, run_key: str, side: str, qty: Decimal, price: Decimal,
                ts: datetime, instrument: InstrumentIdentity) -> Order:
    plan = ExecutionPlan(created_at=ts, risk_decision_id=_uid(run_key, "risk-decision"),
                         target_portfolio_id=_uid(run_key, "target"), policy_version="risk-v1",
                         instructions=("market",), expires_at=ts + timedelta(minutes=5))
    order = Order(parent_intent_id=_uid(run_key, "intent"), execution_plan_id=plan.artifact_id,
                  instrument=instrument, side=side, quantity=qty, order_type="market",
                  price=price, time_in_force="GTC", idempotency_key=f"i9-{oid}")
    return order.model_copy(update={"artifact_id": oid})


class SimulatedInterruptError(RuntimeError):
    """Raised by the accepted-scenario fault leg after sizing, before submit."""


def _hit_rate(source: str, closes: tuple[Decimal, ...], opens: tuple[Decimal, ...]) -> tuple[float, int, int]:
    """Score a DSL candidate's sign vs next-bar delta (shared replay code)."""
    series = {"close": closes, "open": opens}
    values = dsl.evaluate(dsl.parse(source), series).values
    correct = total = 0
    for i in range(len(values) - 1):
        nxt = closes[i + 1] - opens[i + 1]
        if values[i] == 0 or nxt == 0:
            continue
        total += 1
        correct += int((values[i] > 0) == (nxt > 0))
    return (correct / total if total else 0.0, correct, total)


def _run_execution(work_dir: Path, *, window, planned, orders: dict[UUID, Order],
                   run_key: str) -> dict:
    """RiskKernel-gated Nautilus run + OMS/ledger recording + reconciliation.

    Shared by the real-data scenario and the synthetic accepted scenario.
    Re-presenting the first fill after recording must not change cash
    (duplicate-fill idempotency, as in the I1 demo).
    """
    ledgers = SqliteLedgers(work_dir / "ledgers.sqlite3")
    oms = OrderManager(ledgers, PaperVenueAdapter())
    policy = RiskPolicy(policy_version="risk-v1",
                        effective_at=window[0]["_close_dt"] - timedelta(days=1),
                        hard_limits=(RiskLimit(name="max_order_notional", limit=MAX_ORDER_NOTIONAL, unit="USD"),),
                        approved_by="i9-integrated-demonstration")
    gate: dict[UUID, bool] = {}
    gate_reasons: dict[UUID, str] = {}

    def risk_gate(order_id: UUID, prior_close: Decimal, ts) -> bool:
        order = orders[order_id]
        check = RiskKernel(KillSwitch()).check_order(
            order=order, account=AccountState(cash=STARTING_CASH, as_of=ts),
            market=RiskMarketState(marks={INSTRUMENT_ID: prior_close}), policy=policy)
        gate[order_id] = check.approved
        gate_reasons[order_id] = ";".join(check.reasons)
        if check.approved:
            oms.create(order)
            oms.approve_risk(order.artifact_id, RiskDecision(
                target_portfolio_id=_uid(run_key, "target"), risk_policy_id=policy.artifact_id,
                outcome=RiskOutcome.APPROVED,
                authoritative_state_hash=check.authoritative_state_hash or ""), order_check=check)
        return check.approved

    result = run_nautilus_backtest(window, planned_orders=planned, risk_gate=risk_gate,
                                   starting_cash_usdt=STARTING_CASH)
    account_ledger = AccountLedger(ledgers, AccountState(cash=STARTING_CASH, as_of=window[0]["_close_dt"]))
    for oid in result.risk_rejected_order_ids:
        oms.create(orders[oid])
        oms.transition(oid, OrderState.REJECTED)
    contract_fill_ids: list[str] = []
    contract_fills: dict[str, tuple] = {}
    for fill in result.fills:
        oid = UUID(fill.client_order_id)
        oms.transition(oid, OrderState.ROUTED)
        oms.transition(oid, OrderState.ACKNOWLEDGED)
        contract_fill = fill.to_contract_fill(order_id=oid)
        contract_fill_ids.append(str(contract_fill.artifact_id))
        contract_fills[fill.venue_fill_id] = (contract_fill, fill.side)
        oms.record_fill(contract_fill, fill.side)
        account_ledger.apply_fill(contract_fill, fill.side, INSTRUMENT_ID)
    duplicate_fill_cash_unchanged = True
    if result.fills:
        first_fill, first_side = contract_fills[result.fills[0].venue_fill_id]
        cash_before_dup = account_ledger.account.cash
        account_ledger.apply_fill(first_fill, first_side, INSTRUMENT_ID)
        oms.record_fill(first_fill, first_side)
        duplicate_fill_cash_unchanged = account_ledger.account.cash == cash_before_dup
    for oid in orders:
        if oid in oms.orders and oms.orders[oid].state in {OrderState.FILLED, OrderState.REJECTED}:
            oms.reconcile(oid)
    expected_cash = expected_cash_after_fills(STARTING_CASH, result.fills)
    assert result.final_cash_usdt == expected_cash
    local_snap = account_ledger.account.snapshot()
    reconciliation = ReconciliationService(ledgers).run(
        account=account_ledger.account, orders=oms, account_ledger=account_ledger,
        venue_snapshot=VenueAccountSnapshot(
            as_of=window[-1]["_close_dt"] + timedelta(days=1),
            cash=result.final_cash_usdt or Decimal("0"),
            positions={INSTRUMENT_ID: result.final_base_asset or Decimal("0")},
        ),
    )
    return {"result": result, "gate": gate, "gate_reasons": gate_reasons,
            "contract_fill_ids": contract_fill_ids, "expected_cash": expected_cash,
            "local_snap": local_snap, "reconciliation": reconciliation,
            "duplicate_fill_cash_unchanged": duplicate_fill_cash_unchanged}


# ------------------------------------------------------------------- run
def run_i9(work_dir: Path, *, sec_dir: Path | None = None, btc_dir: Path | None = None) -> dict:
    started = time.perf_counter()
    work_dir.mkdir(parents=True, exist_ok=True)

    # 1-2. SEC PIT -> Hamilton
    sec = _sec_stage(work_dir, sec_dir)
    run_key = sec["normalized_sha256"]
    features = compute_pit_features(sec["bars"], sec["as_of"])

    # 3. Council (proposal + abstention scenario on the same snapshot)
    obs = tuple(_uid(run_key, f"obs{i}") for i in range(5))
    snap = Snapshot(as_of=sec["as_of"], purpose="i9-e2e", observation_ids=obs)
    packet = frozen_packet(snap)
    packet["sec-pit-features"] = pit_features_packet_source(
        features=features, as_of=sec["as_of"], source_artifact_id=obs[4],
        normalized_sha256=run_key, ticker=sec["ticker"])
    specs = list(default_specs(packet))
    mom = float(features["momentum_3"])
    specs[1] = replace(
        specs[1], source_id="sec-pit-features",
        output=SpecialistOutput(
            stance="support" if mom > -0.2 else "oppose",
            claim=f"SEC PIT momentum_3={mom:.4f} over {features['bar_count']} resolved periods.",
            source_family="sec_edgar_pit", origin=packet["sec-pit-features"].origin,
            uncertainty=0.3),
    )
    council = _council(snap, packet, tuple(specs))
    proposal = council.proposal
    assert proposal is not None

    abstain_specs = (specs[0], replace(specs[1], malformed=True), replace(specs[2], tool_enabled=False))
    abstain = _council(snap, packet, abstain_specs)
    assert abstain.proposal is not None and abstain.proposal.abstained

    # 4. DSL candidate + replay verdict over the SEC as-of series
    resolved = resolve_asof_facts(sec["facts"], sec["as_of"])
    closes = tuple(Decimal(str(f.val)) for f in resolved)
    opens = (closes[0],) + closes[:-1]

    def _hit(source: str) -> tuple[float, int, int]:
        return _hit_rate(source, closes, opens)

    # 4a. Hermes builder (merged #250): MethodPacket derived from the
    # SEC-pit features -> ONE sandboxed DSL candidate (Phase 8 gate,
    # fail-closed; CI-safe 1536MiB policy as in I6 tests because the
    # child imports the advisorai stack).  Parent replay below scores
    # the builder-emitted DSL, never a hardcoded constant.
    hyp_id = _uid(run_key, "hypothesis")
    transform = "delta" if mom >= 0 else "negate_delta"
    method_packet = MethodPacket(
        method_id=f"i9-sec-pit-{transform.replace('_', '-')}", transform=transform)  # type: ignore[arg-type]
    hermes_policy = HermesSandboxPolicy(
        mode="builder", cpu_seconds=30, memory_mib=1536, wall_time_seconds=30)
    hermes = run_hermes_builder(
        packet=method_packet, workdir=work_dir / "hermes-builder",
        gate_registry=_admitted_gates(work_dir), paper_card_id=obs[4],
        hypothesis_card_id=hyp_id, policy=hermes_policy)
    if not hermes.passed or hermes.candidate is None:
        raise RuntimeError(
            f"Hermes builder stage failed closed: error={hermes.error}")
    assert not (
        hermes.network_access_attempted or hermes.filesystem_write_attempted
        or hermes.sensitive_path_access_attempted or hermes.process_spawn_attempted
    ), "Hermes sandbox escape attempt recorded; failing closed"
    hermes_candidate = hermes.candidate
    baseline_source = json.dumps(expected_dsl(MethodPacket(
        method_id="i9-baseline-opposite",
        transform="negate_delta" if transform == "delta" else "delta")),  # type: ignore[arg-type]
        separators=(",", ":"))

    cand_rate, cand_correct, cand_total = _hit(hermes_candidate.dsl_source)
    base_rate, _, _ = _hit(baseline_source)
    dsl_hash = hermes_candidate.dsl_ast_hash
    assert dsl_hash == dsl.canonical_hash(dsl.parse(hermes_candidate.dsl_source))
    dsl_approved = cand_rate >= 0.6 and cand_rate > base_rate

    # 5. Optimizer through the production replay gate: a rejected DSL
    # verdict returns a typed no-trade and the solver is never called.
    opt_snapshot_id = f"i9:{run_key}:{proposal.artifact_id}:{dsl_hash}"
    problem = build_optimizer_problem(ticker=sec["ticker"], features=features,
                                      snapshot_id=opt_snapshot_id, as_of=sec["as_of"])
    gated = solve_if_replay_accepted(
        problem, enabled=True, replay_approved=dsl_approved, replay_hash=dsl_hash)
    candidate = gated.candidate
    recheck = recheck_candidate(candidate, problem) if candidate is not None else ()
    assert not recheck, recheck

    # 6. RiskKernel-gated Nautilus backtest (main buy + oversized probe)
    window, bars_hash, bars_label = _btc_window(work_dir, btc_dir)
    instrument = InstrumentIdentity(canonical_id=INSTRUMENT_ID, asset_class=AssetClass.CRYPTO,
                                   venue="approved-venue", venue_symbol="BTCUSDT",
                                   base_asset="BTC", quote_asset="USDT")
    main_oid = _uid(run_key, "order:main")
    probe_oid = _uid(run_key, "order:risk-reject-probe")

    def _prior_close(trigger: int) -> Decimal:
        return Decimal(str(window[trigger - 1]["adj_close"])).quantize(Decimal("0.01"))

    # Production sizing join: optimizer weights -> sized targets ->
    # TargetPortfolioBuilder under PortfolioConstraints risk limits.
    # No weight arithmetic lives in this script.  A gated no-trade
    # (replay rejected) sizes nothing and plans zero main orders.
    sized_quantity: Decimal | None = None
    target_portfolio_id: UUID | None = None
    if candidate is not None:
        trigger_price = _prior_close(10)
        portfolio_builder = TargetPortfolioBuilder()
        targets = sized_targets_from_weights(
            weights={instrument: Decimal(str(candidate.weights[0]))},
            equity=STARTING_CASH, marks={INSTRUMENT_ID: trigger_price},
            cost_bps=(portfolio_builder.fee_bps + portfolio_builder.spread_bps
                      + portfolio_builder.impact_bps))
        built_portfolio = portfolio_builder.build(
            snapshot=snap,
            account=AccountState(cash=STARTING_CASH, as_of=window[9]["_close_dt"]),
            targets=targets, marks={INSTRUMENT_ID: trigger_price},
            constraints=PortfolioConstraints(
                max_position_notional=MAX_ORDER_NOTIONAL,
                max_gross_notional=MAX_ORDER_NOTIONAL),
            construction_method="i9-optimizer-weights-v1",
            risk_constraints_version="risk-v1")
        target_portfolio_id = built_portfolio.artifact_id
        sized_quantity = built_portfolio.positions[0].target_quantity
    planned_main = planned_orders_for(
        proposal=proposal, quantity=sized_quantity, main_order_id=main_oid)
    # Real-code abstention path: the typed ABSTAIN proposal goes through
    # the same planned_orders_for join with a nonzero quantity and must
    # still produce zero planned orders.
    abstain_planned = planned_orders_for(
        proposal=abstain.proposal, quantity=Decimal("1"), main_order_id=main_oid)
    assert not abstain_planned, "abstained proposal must plan zero native orders"
    if candidate is not None and not planned_main:
        raise RuntimeError(
            "I9 demo sized an order but planned_orders_for returned none: "
            f"proposal stance={proposal.stance.value} abstained={proposal.abstained} "
            f"sized_quantity={sized_quantity}; refusing to index an empty plan")
    probe_price = _prior_close(20)
    probe_qty = ((MAX_ORDER_NOTIONAL * 3) / probe_price).quantize(Decimal("0.0001"), rounding=ROUND_DOWN)
    planned_probe = PlannedNativeOrder(advisor_order_id=probe_oid, side="buy",
                                       quantity=probe_qty, trigger_bar_index=20)
    planned = (*planned_main, planned_probe)
    orders = {
        probe_oid: _make_order(oid=probe_oid, run_key=run_key, side="buy", qty=probe_qty,
                               price=probe_price, ts=window[19]["_close_dt"], instrument=instrument),
    }
    if planned_main:
        orders[main_oid] = _make_order(
            oid=main_oid, run_key=run_key, side="buy",
            qty=planned_main[0].quantity, price=_prior_close(10),
            ts=window[9]["_close_dt"], instrument=instrument)

    exec_out = _run_execution(work_dir, window=window, planned=planned,
                              orders=orders, run_key=run_key)
    result = exec_out["result"]
    gate = exec_out["gate"]
    gate_reasons = exec_out["gate_reasons"]
    contract_fill_ids = exec_out["contract_fill_ids"]
    expected_cash = exec_out["expected_cash"]
    local_snap = exec_out["local_snap"]
    reconciliation = exec_out["reconciliation"]
    duplicate_fill_cash_unchanged = exec_out["duplicate_fill_cash_unchanged"]

    # 8. Registry outcome record linking every stage
    token = f"i9e2e-{run_key[:12]}"
    registry = ResearchRegistry(work_dir / "research.sqlite3")
    factor_id = _uid(run_key, "factor")
    exp_id, val_id = _uid(run_key, "experiment"), _uid(run_key, "validation")
    fixed = sec["as_of"]
    registry.store(HypothesisCard(
        artifact_id=hyp_id, created_at=fixed,
        economic_rationale=f"{token}: SEC PIT momentum proposal {proposal.artifact_id} "
                            f"drives bounded optimizer sizing; DSL verdict recorded.",
        universe=f"SEC:{sec['ticker']}+BTCUSDT-{bars_label}",
        horizon="1bar-fixture-replay",
        point_in_time_inputs=("sec_pit_assets", "hamilton_features"),
        baseline="negated momentum DSL",
        preregistered_plan="candidate hit-rate >= 0.6 and beats negated baseline on SEC as-of series",
        failure_modes=("fixture labels where stated", "no trading authority"),
        owner="i9-integrated-demo", expires_at=datetime(2027, 6, 1, tzinfo=UTC)), record_type="hypothesis")
    registry.store(CandidateFactorArtifact(
        artifact_id=factor_id, created_at=fixed, dsl_ast_hash=dsl_hash, dsl_source=hermes_candidate.dsl_source,
        lineage=(f"sec:{run_key}", f"council-proposal:{proposal.artifact_id}", f"hypothesis:{hyp_id}",
                 f"hermes-builder:{BUILDER_KIND}", f"hermes-packet:{hermes_candidate.packet_sha256}"),
        feature_versions=("hamilton-i9-v1",), lookbacks=(1,),
        universe=f"SEC:{sec['ticker']}", hypothesis_card_id=hyp_id,
        status=ArtifactStatus.PROPOSED), record_type="factor")
    registry.link(hyp_id, factor_id, "hypothesis_proposes_factor")
    env_hash = _sha256(f"i9:{result.nautilus_version}:{gated.invoked}".encode())
    stage_labels = {"sec": sec["label"], "btc_bars": bars_label,
                    "dsl_series": "SEC_ASOF_SERIES", "council_model": council.model_kind,
                    "hermes": BUILDER_KIND, "hermes_gate": "PHASE8_LOCAL_TEST_FIXTURE"}
    experiment = ExperimentArtifact(
        artifact_id=exp_id, created_at=fixed, candidate_id=factor_id,
        code_hash=_sha256(Path(__file__).read_bytes()), data_snapshot_hash=run_key,
        environment_hash=env_hash, windows=("sec-asof-all-resolved", "btc-60bar-window"),
        trial_count=1,
        status=ArtifactStatus.VALIDATED if (dsl_approved and reconciliation.reconciled) else ArtifactStatus.REJECTED,
        metrics={
            "token": token,
            "sec_normalized_sha256": run_key,
            "council_proposal_id": str(proposal.artifact_id),
            "council_snapshot_id": str(proposal.snapshot_id),
            "sec_observation_id": str(obs[4]),
            "dsl_hash": dsl_hash, "dsl_approved": str(dsl_approved),
            "hermes_packet_sha256": hermes_candidate.packet_sha256,
            "hermes_transform": transform,
            "hermes_policy_hash": hermes.policy_hash,
            "candidate_hit_rate": f"{cand_rate:.4f}", "baseline_hit_rate": f"{base_rate:.4f}",
            "optimizer_invoked": str(gated.invoked),
            "optimizer_no_trade_reason": gated.no_trade_reason or "",
            "optimizer_input_hash": candidate.input_hash if candidate else "none-replay-rejected",
            "optimizer_weights": (",".join(f"{w:.8f}" for w in candidate.weights)
                                  if candidate else "none-replay-rejected"),
            "sized_target_portfolio_id": str(target_portfolio_id or "none"),
            "optimizer_snapshot_id": opt_snapshot_id,
            "main_order_id": str(main_oid), "risk_probe_order_id": str(probe_oid),
            "risk_main_approved": str(gate.get(main_oid)),
            "risk_probe_approved": str(gate.get(probe_oid)),
            "venue_fill_ids": ",".join(f.venue_fill_id for f in result.fills),
            "reconciliation_id": str(reconciliation.artifact_id),
            "reconciliation_reconciled": str(reconciliation.reconciled),
            "stage_labels": json.dumps(stage_labels, sort_keys=True),
            "trading_authority": "none",
        })
    registry.store(experiment, record_type="experiment")
    registry.link(factor_id, exp_id, "factor_tested_by_experiment")
    approved = bool(dsl_approved and reconciliation.reconciled and gate.get(main_oid) is True
                    and gate.get(probe_oid) is False)
    registry.store(ValidationReport(
        artifact_id=val_id, created_at=fixed, experiment_id=exp_id,
        leakage_check="Hamilton/SEC as-of resolution is past-only by construction",
        temporal_validation="DSL scored vs next resolved period only",
        multiple_testing="one preregistered candidate + negated baseline, both retained",
        independent_replay=f"optimizer recheck={list(recheck)}; engine cash == expected cash; "
                           f"reconciliation={reconciliation.reconciled}",
        stability="deterministic ids from SEC normalized hash; Nautilus deterministic seed path",
        portfolio_incrementality="CVXPY candidate rechecked independently; no trading authority",
        approved=approved,
        rationale=f"{token} approved={approved}: dsl={dsl_approved} reconciled={reconciliation.reconciled}"),
        record_type="validation")
    registry.link(exp_id, val_id, "experiment_validated_by")

    # 9. Synthetic ACCEPTED scenario through the same production joins
    # (clearly labeled fixture; the real-data scenario above no-trades).
    accepted_scenario = run_accepted_scenario(
        work_dir / "accepted-scenario", proposal=proposal, btc_dir=btc_dir,
        registry=registry, main_run_key=run_key)

    def _ver(pkg: str) -> str:
        try:
            return str(importlib.metadata.version(pkg))
        except importlib.metadata.PackageNotFoundError:
            return "unknown"

    manifest = {
        "run_key_sec_normalized_sha256": run_key,
        "stage_labels": stage_labels,
        "sec": {"ticker": sec["ticker"], "fact_count": sec["fact_count"],
                "resolved_periods": sec["resolved_periods"], "as_of": sec["as_of"].isoformat()},
        "features": {k: (float(v) if isinstance(v, (int, float)) else v) for k, v in features.items()},
        "council": {
            "proposal_id": str(proposal.artifact_id), "snapshot_id": str(proposal.snapshot_id),
            "stance": proposal.stance.value, "abstained": proposal.abstained,
            "evidence_ids": [str(e) for e in proposal.evidence_ids],
            "sec_observation_id": str(obs[4]),
            "model_kind": council.model_kind, "live_llm_call": council.live_llm_call,
            "pydantic_ai_version": _ver("pydantic-ai"),
            "abstain_scenario": {"stance": abstain.proposal.stance.value if abstain.proposal else None,
                                 "abstained": abstain.proposal.abstained if abstain.proposal else None,
                                 "planned_orders": len(abstain_planned)},
        },
        "dsl": {"hash": dsl_hash, "approved": dsl_approved,
                "candidate_hit_rate": round(cand_rate, 4), "baseline_hit_rate": round(base_rate, 4),
                "correct": cand_correct, "predictions": cand_total},
        "hermes": {"passed": hermes.passed, "builder_kind": BUILDER_KIND,
                   "method_id": hermes_candidate.method_id, "transform": transform,
                   "packet_sha256": hermes_candidate.packet_sha256,
                   "dsl_source": hermes_candidate.dsl_source,
                   "dsl_ast_hash": hermes_candidate.dsl_ast_hash,
                   "policy_hash": hermes.policy_hash, "output_hash": hermes.output_hash,
                   "elapsed_ms": hermes.elapsed_ms,
                   "escape_attempts": {"network": hermes.network_access_attempted,
                                       "filesystem_write": hermes.filesystem_write_attempted,
                                       "sensitive_path": hermes.sensitive_path_access_attempted,
                                       "process_spawn": hermes.process_spawn_attempted},
                   "gate": "PHASE8_LOCAL_TEST_FIXTURE",
                   "policy_memory_mib": hermes_policy.memory_mib},
        "optimizer": {
            "invoked": gated.invoked, "replay_approved": gated.replay_approved,
            "replay_hash": gated.replay_hash, "no_trade_reason": gated.no_trade_reason,
            "input_hash": candidate.input_hash if candidate else None,
            "problem_hash": problem_hash(problem),
            "snapshot_id": opt_snapshot_id,
            "weights": list(candidate.weights) if candidate else None,
            "solver": candidate.solver if candidate else None,
            "solver_status": candidate.solver_status if candidate else None,
            "cvxpy_version": candidate.cvxpy_version if candidate else _ver("cvxpy"),
            "recheck": list(recheck),
            "sized_quantity": str(sized_quantity) if sized_quantity is not None else None,
            "target_portfolio_id": str(target_portfolio_id) if target_portfolio_id else None},
        "execution": {
            "nautilus_version": result.nautilus_version, "engine_class": result.engine_class,
            "bars_hash": bars_hash, "bars_processed": result.bars_processed,
            "planned_order_ids": [str(p) for p in result.planned_order_ids],
            "submitted_client_order_ids": list(result.submitted_client_order_ids),
            "risk_rejected_order_ids": [str(p) for p in result.risk_rejected_order_ids],
            "gate": {str(k): v for k, v in gate.items()},
            "gate_reasons": {str(k): v for k, v in gate_reasons.items()},
            "fills": [{"venue_fill_id": f.venue_fill_id, "client_order_id": f.client_order_id,
                       "side": f.side, "quantity": str(f.quantity), "price": str(f.price),
                       "fee": str(f.fee)} for f in result.fills],
            "contract_fill_ids": contract_fill_ids,
            "duplicate_fill_cash_unchanged": duplicate_fill_cash_unchanged,
            "final_cash_usdt": str(result.final_cash_usdt), "expected_cash_usdt": str(expected_cash),
            "ledger_cash_usdt": str(local_snap.cash),
            "final_base_asset": str(result.final_base_asset),
        },
        "reconciliation": {"id": str(reconciliation.artifact_id),
                           "account_state_hash": reconciliation.account_state_hash,
                           "reconciled": reconciliation.reconciled,
                           "discrepancies": list(reconciliation.discrepancies),
                           "order_ids": [str(o) for o in reconciliation.order_ids],
                           "fill_ids": [str(f) for f in reconciliation.fill_ids]},
        "registry": {"hypothesis_id": str(hyp_id), "factor_id": str(factor_id),
                     "experiment_id": str(exp_id), "validation_id": str(val_id),
                     "validation_approved": approved, "token": token},
        "accepted_scenario": accepted_scenario,
        "versions": {"cvxpy": _ver("cvxpy"), "nautilus_trader": result.nautilus_version,
                     "pydantic_ai": _ver("pydantic-ai"), "sf-hamilton": _ver("sf-hamilton")},
        "resources": {"elapsed_s": round(time.perf_counter() - started, 3),
                      "max_rss_kb": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss},
        "gaps": [
            "council non-SEC sources remain I2 frozen packet; FunctionModel, no live LLM",
            "Hermes Phase 8 gate admitted with LOCAL_TEST fixture evidence; CI-safe 1536MiB sandbox policy (not production POLICY)",
            "Nautilus venue is simulated exchange on labeled BTC bars; no venue/paper admission",
            "accepted scenario is a labeled synthetic fixture (candidate constructed directly, not builder-emitted)",
            "fault leg is an in-process simulated interruption after sizing (not an OS process kill); no 5-8h owner session or dashboard sequence (I9 tests 1-8 otherwise unproven)",
        ],
    }
    (work_dir / "manifest.json").write_text(json.dumps(manifest, sort_keys=True, indent=2))
    return manifest


_ACCEPTED_CLOSES = (100, 102, 101, 103, 102, 104, 103, 105, 104, 106)


def run_accepted_scenario(
    work_dir: Path,
    *,
    proposal,
    btc_dir: Path | None = None,
    registry: ResearchRegistry | None = None,
    main_run_key: str | None = None,
    interrupt_after_sizing: bool = False,
) -> dict:
    """Synthetic ACCEPTED-candidate path through the same production joins.

    Clearly labeled synthetic scenario (NOT market data): an alternating
    close series where the negate-delta candidate wins the shared replay
    scoring, then flows gate -> optimizer -> sizing -> RiskKernel ->
    Nautilus fills -> reconciliation -> (optional) registry.  With
    ``interrupt_after_sizing`` it persists its state file and raises
    ``SimulatedInterruptError`` before any ledger exists (fault leg);
    a later call with the same workdir verifies the persisted state
    matches the recomputed deterministic ids and resumes execution
    exactly once (in-process simulated crash, not an OS process kill).
    """
    work_dir.mkdir(parents=True, exist_ok=True)
    scenario_key = _sha256(f"i9-accepted-scenario-v1:{main_run_key or 'standalone'}".encode())
    closes = tuple(Decimal(v) for v in _ACCEPTED_CLOSES)
    opens = (closes[0],) + closes[:-1]
    candidate_source = json.dumps(expected_dsl(MethodPacket(
        method_id="i9-accepted-synthetic", transform="negate_delta")),  # type: ignore[arg-type]
        separators=(",", ":"))
    baseline_source = json.dumps(expected_dsl(MethodPacket(
        method_id="i9-accepted-baseline", transform="delta")),  # type: ignore[arg-type]
        separators=(",", ":"))
    cand_rate, cand_correct, cand_total = _hit_rate(candidate_source, closes, opens)
    base_rate, _, _ = _hit_rate(baseline_source, closes, opens)
    dsl_hash = dsl.canonical_hash(dsl.parse(candidate_source))
    if not (cand_rate >= 0.6 and cand_rate > base_rate):
        raise RuntimeError(
            f"synthetic accepted fixture no longer accepts: rate={cand_rate} baseline={base_rate}")
    problem = build_optimizer_problem(
        ticker="SYNTHETIC", features={"momentum_3": 0.05, "rolling_volatility_3": 0.02},
        snapshot_id=f"i9-accepted:{scenario_key[:12]}:{dsl_hash}",
        as_of=datetime(2026, 12, 1, tzinfo=UTC))
    gated = solve_if_replay_accepted(
        problem, enabled=True, replay_approved=True, replay_hash=dsl_hash)
    assert gated.invoked and gated.candidate is not None
    candidate = gated.candidate
    assert not recheck_candidate(candidate, problem)
    window, bars_hash, bars_label = _btc_window(work_dir, btc_dir)
    instrument = InstrumentIdentity(canonical_id=INSTRUMENT_ID, asset_class=AssetClass.CRYPTO,
                                   venue="approved-venue", venue_symbol="BTCUSDT",
                                   base_asset="BTC", quote_asset="USDT")

    def _prior(trigger: int) -> Decimal:
        return Decimal(str(window[trigger - 1]["adj_close"])).quantize(Decimal("0.01"))

    builder = TargetPortfolioBuilder()
    targets = sized_targets_from_weights(
        weights={instrument: Decimal(str(candidate.weights[0]))}, equity=STARTING_CASH,
        marks={INSTRUMENT_ID: _prior(10)},
        cost_bps=builder.fee_bps + builder.spread_bps + builder.impact_bps)
    built = builder.build(
        snapshot=Snapshot(as_of=window[9]["_close_dt"], purpose="i9-accepted-scenario"),
        account=AccountState(cash=STARTING_CASH, as_of=window[9]["_close_dt"]),
        targets=targets, marks={INSTRUMENT_ID: _prior(10)},
        constraints=PortfolioConstraints(max_position_notional=MAX_ORDER_NOTIONAL,
                                         max_gross_notional=MAX_ORDER_NOTIONAL),
        construction_method="i9-accepted-scenario-v1", risk_constraints_version="risk-v1")
    sized_quantity = built.positions[0].target_quantity
    main_oid = _uid(scenario_key, "order:main")
    probe_oid = _uid(scenario_key, "order:risk-reject-probe")
    planned_main = planned_orders_for(
        proposal=proposal, quantity=sized_quantity, main_order_id=main_oid)
    if not planned_main:
        raise RuntimeError(
            "accepted scenario requires a LONG, non-abstained proposal and a "
            f"positive sized quantity (got quantity={sized_quantity})")
    probe_price = _prior(20)
    probe_qty = ((MAX_ORDER_NOTIONAL * 3) / probe_price).quantize(
        Decimal("0.0001"), rounding=ROUND_DOWN)
    planned_probe = PlannedNativeOrder(advisor_order_id=probe_oid, side="buy",
                                       quantity=probe_qty, trigger_bar_index=20)
    state = {
        "scenario_key": scenario_key, "dsl_hash": dsl_hash,
        "optimizer_input_hash": candidate.input_hash,
        "sized_quantity": str(sized_quantity),
        "main_order_id": str(main_oid), "probe_order_id": str(probe_oid),
        "label": "SYNTHETIC_ACCEPTED_CANDIDATE_SCENARIO_NOT_MARKET_DATA",
    }
    state_path = work_dir / "accepted-state.json"
    resumed_from_state = state_path.exists()
    if resumed_from_state:
        prior_state = json.loads(state_path.read_text())
        if prior_state != state:
            raise RuntimeError(
                f"accepted scenario state mismatch on resume: {prior_state} != {state}")
    else:
        state_path.write_text(json.dumps(state, sort_keys=True, indent=2))
    if interrupt_after_sizing:
        raise SimulatedInterruptError(
            "simulated interruption after sizing, before submit; state persisted")
    orders = {
        main_oid: _make_order(oid=main_oid, run_key=scenario_key, side="buy",
                              qty=planned_main[0].quantity, price=_prior(10),
                              ts=window[9]["_close_dt"], instrument=instrument),
        probe_oid: _make_order(oid=probe_oid, run_key=scenario_key, side="buy",
                               qty=probe_qty, price=probe_price,
                               ts=window[19]["_close_dt"], instrument=instrument),
    }
    exec_out = _run_execution(work_dir, window=window,
                              planned=(*planned_main, planned_probe),
                              orders=orders, run_key=scenario_key)
    result = exec_out["result"]
    reconciliation = exec_out["reconciliation"]
    reg_ids: dict[str, str] | None = None
    if registry is not None:
        fixed = datetime(2026, 12, 1, tzinfo=UTC)
        hyp_id = _uid(scenario_key, "hypothesis")
        factor_id = _uid(scenario_key, "factor")
        exp_id = _uid(scenario_key, "experiment")
        val_id = _uid(scenario_key, "validation")
        registry.store(HypothesisCard(
            artifact_id=hyp_id, created_at=fixed,
            economic_rationale="i9-accepted-scenario: synthetic labeled fixture, "
                               "NOT market data; mean-reversion candidate accepted by replay.",
            universe="SYNTHETIC-ACCEPTED-SCENARIO", horizon="1bar-fixture-replay",
            point_in_time_inputs=("synthetic_close", "synthetic_open"),
            baseline="delta (momentum) opposite transform",
            preregistered_plan="candidate hit-rate >= 0.6 and beats opposite baseline on synthetic fixture",
            failure_modes=("fixture is not market data", "no trading authority"),
            owner="i9-accepted-scenario", expires_at=datetime(2027, 6, 1, tzinfo=UTC)),
            record_type="hypothesis")
        registry.store(CandidateFactorArtifact(
            artifact_id=factor_id, created_at=fixed, dsl_ast_hash=dsl_hash,
            dsl_source=candidate_source,
            lineage=(f"scenario:{scenario_key}", f"proposal:{proposal.artifact_id}",
                     "label:synthetic-accepted-candidate-not-market-data"),
            feature_versions=("synthetic-accepted-i9-v1",), lookbacks=(1,),
            universe="SYNTHETIC-ACCEPTED-SCENARIO", hypothesis_card_id=hyp_id,
            status=ArtifactStatus.PROPOSED), record_type="factor")
        registry.link(hyp_id, factor_id, "hypothesis_proposes_factor")
        registry.store(ExperimentArtifact(
            artifact_id=exp_id, created_at=fixed, candidate_id=factor_id,
            code_hash=_sha256(Path(__file__).read_bytes()),
            data_snapshot_hash=scenario_key,
            environment_hash=_sha256(f"i9-accepted:{result.nautilus_version}".encode()),
            windows=("synthetic-fixture-all-bars", "btc-60bar-window"), trial_count=1,
            status=ArtifactStatus.VALIDATED,
            metrics={
                "label": "SYNTHETIC_ACCEPTED_CANDIDATE_SCENARIO_NOT_MARKET_DATA",
                "dsl_hash": dsl_hash, "dsl_approved": "True",
                "candidate_hit_rate": f"{cand_rate:.4f}",
                "baseline_hit_rate": f"{base_rate:.4f}",
                "optimizer_input_hash": candidate.input_hash,
                "optimizer_invoked": "True",
                "sized_quantity": str(sized_quantity),
                "main_order_id": str(main_oid), "probe_order_id": str(probe_oid),
                "venue_fill_ids": ",".join(f.venue_fill_id for f in result.fills),
                "reconciliation_id": str(reconciliation.artifact_id),
                "trading_authority": "none",
            }), record_type="experiment")
        registry.link(factor_id, exp_id, "factor_tested_by_experiment")
        registry.store(ValidationReport(
            artifact_id=val_id, created_at=fixed, experiment_id=exp_id,
            leakage_check="synthetic fixture only; scoring is next-bar-only",
            temporal_validation="sign scored vs next bar only",
            multiple_testing="one synthetic candidate + opposite baseline, both retained",
            independent_replay=f"optimizer recheck=[]; reconciliation={reconciliation.reconciled}",
            stability="deterministic ids from scenario key",
            portfolio_incrementality="production sizing join; no trading authority",
            approved=bool(reconciliation.reconciled
                          and exec_out["gate"].get(main_oid) is True
                          and exec_out["gate"].get(probe_oid) is False),
            rationale="i9-accepted-scenario: synthetic accepted path through production joins"),
            record_type="validation")
        registry.link(exp_id, val_id, "experiment_validated_by")
        reg_ids = {"hypothesis_id": str(hyp_id), "factor_id": str(factor_id),
                   "experiment_id": str(exp_id), "validation_id": str(val_id)}
    return {
        "label": "SYNTHETIC_ACCEPTED_CANDIDATE_SCENARIO_NOT_MARKET_DATA",
        "scenario_key": scenario_key, "bars_label": bars_label, "bars_hash": bars_hash,
        "dsl_hash": dsl_hash, "approved": True,
        "candidate_hit_rate": round(cand_rate, 4), "baseline_hit_rate": round(base_rate, 4),
        "correct": cand_correct, "predictions": cand_total,
        "optimizer": {"invoked": True, "input_hash": candidate.input_hash,
                      "problem_hash": problem_hash(problem),
                      "weights": list(candidate.weights),
                      "sized_quantity": str(sized_quantity),
                      "target_portfolio_id": str(built.artifact_id)},
        "state_file_sha256": _sha256(state_path.read_bytes()),
        "resumed_from_state": resumed_from_state,
        "execution": {
            "planned_order_ids": [str(p) for p in result.planned_order_ids],
            "submitted_client_order_ids": list(result.submitted_client_order_ids),
            "risk_rejected_order_ids": [str(p) for p in result.risk_rejected_order_ids],
            "gate": {str(k): v for k, v in exec_out["gate"].items()},
            "fills": [{"venue_fill_id": f.venue_fill_id, "client_order_id": f.client_order_id,
                       "side": f.side, "quantity": str(f.quantity), "price": str(f.price),
                       "fee": str(f.fee)} for f in result.fills],
            "contract_fill_ids": exec_out["contract_fill_ids"],
            "duplicate_fill_cash_unchanged": exec_out["duplicate_fill_cash_unchanged"],
            "final_cash_usdt": str(result.final_cash_usdt),
            "expected_cash_usdt": str(exec_out["expected_cash"]),
        },
        "reconciliation": {"id": str(reconciliation.artifact_id),
                           "reconciled": reconciliation.reconciled,
                           "discrepancies": list(reconciliation.discrepancies)},
        "registry": reg_ids,
    }

def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work-dir", type=Path, default=Path("/tmp/i9-e2e-evidence"))
    parser.add_argument("--sec-dir", type=Path, default=None)
    parser.add_argument("--btc-dir", type=Path, default=None)
    args = parser.parse_args()
    print(json.dumps(run_i9(args.work_dir, sec_dir=args.sec_dir, btc_dir=args.btc_dir),
                     sort_keys=True, indent=2))


if __name__ == "__main__":
    main()
