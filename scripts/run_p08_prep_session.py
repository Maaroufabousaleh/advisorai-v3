"""P08 prep session: end-to-end paper run on the pinned revision (NOT qualification).

Runs the real integrated stack (supervisor + runtime + reference decision
model + RiskKernel + OMS + paper venue + reconciliation) through clean
cycles, a clean stop, a restart, and more cycles, then writes a per-session
evidence report following the P10 checklist format.

Explicitly LABELED REHEARSAL, never qualification evidence: the decision
model is the `reference` adapter, not an approved strategy (P06 open), and
inputs are fixtures. Asserts only structural invariants: terminal stages,
no duplicate order ids, reconciliation clean after every cycle, no open
orders at the end, leases released, restart links the prior end.
Optional `--route-cycles N` adds a third phase after the restart: LONG-stance
decisions through a passing fixture council with the reference adapter
explicitly approved (rehearsal-only; NOT a strategy approval), exercising
`orders_routed`/`risk_rejected` plus cancel → acknowledge → reconcile to a
clean close. Default 0 preserves the abstain-only rehearsal.
`--strategy-descriptor` accepts a P06-candidate-shaped JSON document
(`adapter_name`, `model_id`, optional `score_window`/`formation_bars`;
inline JSON or a path); the harness stamps it NON-APPROVED and uses its
adapter name as the rehearsal-only route approval. `--risk-reject-cycles N`
exercises explicit RiskKernel rejection with a dust limit. `--fault NAME`
(stale, outage, ambiguous-ack, mismatch, estop) injects one integrated P09
fault into the route leg and records trigger → detection → recovery with a
clean closing reconcile. `--unapproved-attempts N` proves unapproved routing
attempts abstain fail-closed with zero orders.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPOSITORY_ROOT / "src"))

from advisorai.agents import EvidenceCouncil, MissionRequest  # noqa: E402
from advisorai.agents.router import MissionKind  # noqa: E402
from advisorai.api.service import AdvisorService  # noqa: E402
from advisorai.contracts import (  # noqa: E402
    AssetClass,
    InstrumentIdentity,
    RiskLimit,
    RiskPolicy,
    Snapshot,
)
from advisorai.decision import (  # noqa: E402
    DecisionModelArtifact,
    DecisionStance,
    ReferenceDecisionAdapter,
)
from advisorai.execution import (  # noqa: E402
    AccountState,
    OrderManager,
    PaperVenueAdapter,
    RiskMarketState,
    VenueAccountSnapshot,
)
from advisorai.ledger import SqliteLedgers  # noqa: E402
from advisorai.runtime import CadenceGate, PaperRuntime, PaperRuntimeConfig  # noqa: E402
from advisorai.runtime.paper import build_default_orders  # noqa: E402
from advisorai.session import SessionStopChecks, SessionSupervisor  # noqa: E402
from advisorai.session.application import PaperOwnerApplication  # noqa: E402

STRATEGY_LABEL = "reference-v1-NOT-APPROVED (P06 open; rehearsal only)"
TERMINAL_STAGES = {"abstained", "no_trade", "orders_routed", "risk_rejected"}
FAULT_STAGES = TERMINAL_STAGES | {"failed", "reconciliation_failed"}
FAULT_CHOICES = ("stale", "outage", "ambiguous-ack", "mismatch", "estop")
DESCRIPTOR_REQUIRED_KEYS = ("adapter_name", "model_id")


def _load_strategy_descriptor(raw: str | None) -> dict | None:
    """Parse a P06-candidate-shaped strategy descriptor (placeholder OK).

    Fail-closed: the harness stamps every descriptor NON-APPROVED (P06
    open). A descriptor that claims approval is refused outright.
    """
    if raw is None:
        return None
    text = raw
    candidate = Path(raw)
    if candidate.is_file():
        text = candidate.read_text(encoding="utf-8")
    try:
        descriptor = json.loads(text)
    except json.JSONDecodeError as exc:
        raise SystemExit(f"error: --strategy-descriptor is not valid JSON: {exc}") from exc
    if not isinstance(descriptor, dict):
        raise SystemExit("error: --strategy-descriptor must be a JSON object")
    missing = [key for key in DESCRIPTOR_REQUIRED_KEYS if not descriptor.get(key)]
    if missing:
        raise SystemExit(
            f"error: --strategy-descriptor missing required keys: {', '.join(missing)}"
        )
    _refuse_approval_claims(descriptor)
    stamped = dict(descriptor)
    stamped["approval_status"] = "NON-APPROVED (P06 open; rehearsal only)"
    return stamped


def _refuse_approval_claims(descriptor: dict) -> None:
    """Refuse any approval-claiming key/value anywhere in the descriptor.

    Fail-closed (P06 open): the harness is the sole authority that stamps
    NON-APPROVED, so a descriptor smuggling approval in under any key
    (``approved``, ``approval``, ``authorized``, ...) is refused outright
    instead of being preserved alongside the stamp. Only explicitly
    negative values (``NON-APPROVED``/``proposed``/``none``, ``false``,
    null) pass; anything else approval-sounding refuses.
    """
    negative = {"non-approved", "not-approved", "proposed", "none", "pending", "no", "false", ""}

    def _claiming(key: str) -> bool:
        name = str(key).strip().lower()
        return "approv" in name or "authoriz" in name

    def _negative(value) -> bool:
        if value is None or value is False:
            return True
        if isinstance(value, str) and value.strip().lower() in negative:
            return True
        return False

    def _scan(node, path: str) -> None:
        if isinstance(node, dict):
            for key, value in node.items():
                if _claiming(key):
                    if not _negative(value):
                        raise SystemExit(
                            "error: --strategy-descriptor claims approval "
                            f"({path}{key}={value!r}); P06 is open, refusing"
                        )
                    if isinstance(value, dict):
                        _scan(value, f"{path}{key}.")
                elif isinstance(value, (dict, list)):
                    _scan(value, f"{path}{key}.")
        elif isinstance(node, list):
            for index, value in enumerate(node):
                if isinstance(value, (dict, list)):
                    _scan(value, f"{path}{index}.")

    _scan(descriptor, "")


def _ledgers_and_supervisor(state_dir: Path, label: str, code_hash: str, config_hash: str):
    ledger_path = state_dir / f"{label}.sqlite3"
    ledgers = SqliteLedgers(ledger_path)
    supervisor = SessionSupervisor(
        ledgers,
        state_dir=state_dir / "supervisor",
        lock_identity="p08-prep",
        code_hash=code_hash,
        config_hash=config_hash,
    )
    return supervisor, ledgers, ledger_path


def _runtime(
    ledgers,
    run_id: str,
    code_hash: str,
    config_hash: str,
    *,
    council=None,
    stance=None,
    mission_kind=MissionKind.TRADE,
    user_text="p08 prep session",
    approved_strategy_adapter: str | None = None,
    risk_limits: tuple | None = None,
    orders=None,
):
    btc = InstrumentIdentity(canonical_id="BTC", asset_class=AssetClass.CRYPTO, venue="paper")
    cutoff = datetime(2026, 8, 5, 15, 0, tzinfo=UTC)
    snapshot = Snapshot(as_of=cutoff, purpose="p08-prep-fixture")
    account = AccountState(cash=Decimal("100000"), as_of=cutoff, marks={"BTC": Decimal("50000")})
    market = RiskMarketState(marks={"BTC": Decimal("50000")})
    artifact = DecisionModelArtifact(
        model_name="reference",
        adapter_name="reference-v1",
        code_hash=code_hash,
        config_hash=config_hash,
        snapshot_id=snapshot.artifact_id,
    )
    service = AdvisorService(
        council if council is not None else EvidenceCouncil({}),
        ledgers,
        decision_model=ReferenceDecisionAdapter(artifact, directional_stance=stance),
    )
    assert isinstance(service.decision_model, ReferenceDecisionAdapter)
    policy = RiskPolicy(
        policy_version="risk-v1",
        effective_at=cutoff,
        hard_limits=(
            risk_limits
            if risk_limits is not None
            else (RiskLimit(name="gross", limit=Decimal("50000"), unit="USD"),)
        ),
        approved_by="owner",
    )
    if orders is None:
        orders = OrderManager(ledgers, PaperVenueAdapter())
    return PaperRuntime(
        config=PaperRuntimeConfig(
            run_id=run_id,
            environment="paper",
            approved_strategy_adapter=approved_strategy_adapter,
        ),
        snapshot_provider=lambda cutoff: snapshot,
        market_provider=lambda snapshot: market,
        decision_builder=lambda snapshot, account, market: service.build_decision(
            request=MissionRequest(kind=mission_kind, user_text=user_text),
            snapshot=snapshot,
            account=account,
            market=market,
            targets={btc: Decimal("0")},
            risk_policy_version="risk-v1",
        ),
        account=account,
        risk_policy=policy,
        orders=orders,
        ledgers=ledgers,
    )


def _route_runtime(
    ledgers,
    run_id: str,
    code_hash: str,
    config_hash: str,
    *,
    adapter_name: str,
    risk_limits: tuple | None = None,
    order_factory=None,
    cadence=None,
    observation_cutoff_provider=None,
    snapshot=None,
    orders=None,
):
    """LONG-stance route-shaped runtime with the named adapter approved."""
    btc = InstrumentIdentity(canonical_id="BTC", asset_class=AssetClass.CRYPTO, venue="paper")
    cutoff = datetime(2026, 8, 5, 15, 0, tzinfo=UTC)
    snapshot = (
        snapshot if snapshot is not None else Snapshot(as_of=cutoff, purpose="p08-prep-fixture")
    )
    account = AccountState(cash=Decimal("100000"), as_of=cutoff, marks={"BTC": Decimal("50000")})
    market = RiskMarketState(marks={"BTC": Decimal("50000")})
    artifact = DecisionModelArtifact(
        model_name="reference",
        adapter_name=adapter_name,
        code_hash=code_hash,
        config_hash=config_hash,
        snapshot_id=snapshot.artifact_id,
    )
    service = AdvisorService(
        PaperOwnerApplication._council(),
        ledgers,
        decision_model=ReferenceDecisionAdapter(artifact, directional_stance=DecisionStance.LONG),
    )
    policy = RiskPolicy(
        policy_version="risk-v1",
        effective_at=cutoff,
        hard_limits=(
            risk_limits
            if risk_limits is not None
            else (
                RiskLimit(name="max_gross_notional", limit=Decimal("500000"), unit="USD"),
                RiskLimit(name="max_order_notional", limit=Decimal("500000"), unit="USD"),
            )
        ),
        approved_by="owner",
    )
    if orders is None:
        orders = OrderManager(ledgers, PaperVenueAdapter())
    kwargs: dict = {}
    if order_factory is not None:
        kwargs["order_factory"] = order_factory
    if cadence is not None or observation_cutoff_provider is not None:
        kwargs["cadence"] = cadence
        kwargs["observation_cutoff_provider"] = observation_cutoff_provider
    return PaperRuntime(
        config=PaperRuntimeConfig(
            run_id=run_id,
            environment="paper",
            approved_strategy_adapter=adapter_name,
        ),
        snapshot_provider=lambda cutoff: snapshot,
        market_provider=lambda snapshot: market,
        decision_builder=lambda snapshot, account, market: service.build_decision(
            request=MissionRequest(
                kind=MissionKind.RECOMMENDATION, user_text="scheduled owner paper evaluation"
            ),
            snapshot=snapshot,
            account=account,
            market=market,
            targets={btc: Decimal("0")},
            risk_policy_version="risk-v1",
        ),
        account=account,
        risk_policy=policy,
        orders=orders,
        ledgers=ledgers,
        **kwargs,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state-dir", required=True, help="Out-of-tree evidence root.")
    parser.add_argument("--cycles", type=int, default=3, help="Cycles per leg (pre/post restart).")
    parser.add_argument(
        "--route-cycles",
        type=int,
        default=0,
        help=(
            "Optional third phase: LONG-stance route rehearsal with the "
            "reference adapter explicitly approved (rehearsal-only, NOT a "
            "strategy approval). Exercises orders_routed/risk_rejected plus "
            "cancel-to-clean through the same stack. Default 0 preserves the "
            "abstain-only rehearsal."
        ),
    )
    parser.add_argument(
        "--strategy-descriptor",
        default=None,
        help=(
            "P06-candidate-shaped strategy descriptor (JSON object or path to "
            "a JSON file with adapter_name + model_id). Stamped NON-APPROVED; "
            "its adapter name becomes the rehearsal-only route approval."
        ),
    )
    parser.add_argument(
        "--risk-reject-cycles",
        type=int,
        default=0,
        help=(
            "LONG-stance cycles under a dust order limit so RiskKernel "
            "explicitly rejects (risk_rejected with traceable ids)."
        ),
    )
    parser.add_argument(
        "--unapproved-attempts",
        type=int,
        default=0,
        help=(
            "LONG-stance cycles with no strategy approval configured, proving "
            "unapproved routing attempts abstain fail-closed with zero orders."
        ),
    )
    parser.add_argument(
        "--fault",
        default=None,
        choices=FAULT_CHOICES,
        help=(
            "Inject one integrated P09 fault into the route leg (requires "
            "--route-cycles >= 1): stale, outage, ambiguous-ack, mismatch, or "
            "estop. Records trigger, detection, recovery, and closing reconcile."
        ),
    )
    args = parser.parse_args()
    state_dir = Path(args.state_dir)
    state_dir.mkdir(parents=True, exist_ok=True)
    wall_start = datetime.now(UTC)
    if args.fault is not None and args.route_cycles < 1:
        parser.error("--fault requires --route-cycles >= 1 (faults inject into the route leg)")
    descriptor = _load_strategy_descriptor(args.strategy_descriptor)
    route_adapter = descriptor["adapter_name"] if descriptor is not None else "reference-v1"

    revision = subprocess.run(
        ["git", "-C", str(REPOSITORY_ROOT), "rev-parse", "HEAD"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    config_seed = "risk-v1|gross=50000USD|reference-v1|paper|BTC=0-targets"
    if descriptor is not None:
        descriptor_hash = hashlib.sha256(
            json.dumps(descriptor, sort_keys=True).encode()
        ).hexdigest()
        config_seed = f"{config_seed}|descriptor={descriptor_hash}"
    config_hash = hashlib.sha256(config_seed.encode()).hexdigest()
    code_hash = hashlib.sha256(f"p08-prep:{revision}".encode()).hexdigest()

    supervisor, ledgers, ledger_path = _ledgers_and_supervisor(
        state_dir, "p08-prep", code_hash, config_hash
    )
    start, _recovery = supervisor.start(reason="p08 prep session")
    cycles: list[dict] = []
    order_ids: list[str] = []
    base_cutoff = datetime(2026, 8, 5, 15, 0, tzinfo=UTC)
    for leg in (0, 1):
        runtime = _runtime(ledgers, "p08-prep-run", code_hash, config_hash)
        for i in range(args.cycles):
            cutoff = base_cutoff + timedelta(hours=leg * args.cycles + i)
            cycle = runtime.run_once(cutoff)
            assert cycle.stage.value in TERMINAL_STAGES, cycle.stage.value
            recon = runtime.reconcile_once()
            assert recon.reconciled, recon.discrepancies
            order_ids.extend(str(item) for item in cycle.order_ids)
            cycles.append(
                {
                    "leg": leg,
                    "cycle_id": str(cycle.cycle_id),
                    "stage": cycle.stage.value,
                    "decision_id": str(cycle.decision_id) if cycle.decision_id else None,
                    "risk_decision_id": str(cycle.risk_decision_id)
                    if cycle.risk_decision_id
                    else None,
                    "order_ids": [str(item) for item in cycle.order_ids],
                    "reconciliation_id": str(recon.artifact_id),
                    "reconciled": recon.reconciled,
                }
            )
        if leg == 0:
            supervisor.checkpoint()
            end = supervisor.stop()
            assert end.outcome.value == "clean", end.outcome.value
            supervisor2 = SessionSupervisor(
                SqliteLedgers(ledger_path),
                state_dir=state_dir / "supervisor",
                lock_identity="p08-prep",
                code_hash=code_hash,
                config_hash=config_hash,
            )
            start2, recovery = supervisor2.start(reason="p08 prep restart")
            assert start2.prior_end_record_id == end.artifact_id
            assert recovery.recovery_mode.value == "normal", recovery.recovery_mode.value
            supervisor = supervisor2
    route_cycles: list[dict] = []
    route_order_ids: list[str] = []
    reject_cycles: list[dict] = []
    blocked_attempts: list[dict] = []
    fault_records: list[dict] = []
    closable: list = []
    route_runtime = None
    hour = 2 * args.cycles
    # One shared OMS + venue adapter across every live leg: each OrderManager
    # hydrates prior legs' orders from the shared ledgers, so separate
    # managers would cancel through the wrong venue adapter. Sharing keeps a
    # single fresh projection (abstain legs run first, order-free).
    live_orders = OrderManager(ledgers, PaperVenueAdapter())

    def _record(entry_list: list, leg, cycle, recon) -> None:
        order_ids.extend(str(item) for item in cycle.order_ids)
        entry_list.append(
            {
                "leg": leg,
                "cycle_id": str(cycle.cycle_id),
                "stage": cycle.stage.value,
                "reasons": list(cycle.reasons),
                "decision_id": str(cycle.decision_id) if cycle.decision_id else None,
                "risk_decision_id": str(cycle.risk_decision_id) if cycle.risk_decision_id else None,
                "order_ids": [str(item) for item in cycle.order_ids],
                "reconciliation_id": str(recon.artifact_id),
                "reconciled": recon.reconciled,
            }
        )

    if args.route_cycles > 0:
        # Rehearsal-only route leg: the descriptor (or reference) adapter is
        # explicitly approved here so the run exercises routing, risk
        # decisions, and cancel-to-clean. This is NOT a strategy approval
        # (P06 open); the descriptor is stamped NON-APPROVED above.
        route_runtime = _route_runtime(
            ledgers,
            "p08-prep-route-run",
            code_hash,
            config_hash,
            adapter_name=route_adapter,
            orders=live_orders,
        )
        route_base = base_cutoff + timedelta(hours=hour)
        for i in range(args.route_cycles):
            cutoff = route_base + timedelta(hours=i)
            cycle = route_runtime.run_once(cutoff)
            assert cycle.stage.value in TERMINAL_STAGES, cycle.stage.value
            recon = route_runtime.reconcile_once()
            assert recon.reconciled, recon.discrepancies
            route_order_ids.extend(str(item) for item in cycle.order_ids)
            _record(route_cycles, "route", cycle, recon)
        hour += args.route_cycles
        closable.append(route_runtime)
    if args.risk_reject_cycles > 0:
        # Explicit RiskKernel rejection: LONG stance under a dust order
        # limit, proving the reject path carries traceable ids and a clean
        # reconcile without reaching the venue.
        reject_runtime = _route_runtime(
            ledgers,
            "p08-prep-reject-run",
            code_hash,
            config_hash,
            adapter_name=route_adapter,
            risk_limits=(RiskLimit(name="max_order_notional", limit=Decimal("1"), unit="USD"),),
            orders=live_orders,
        )
        for _i in range(args.risk_reject_cycles):
            cutoff = base_cutoff + timedelta(hours=hour)
            hour += 1
            cycle = reject_runtime.run_once(cutoff)
            assert cycle.stage.value == "risk_rejected", (cycle.stage.value, cycle.reasons)
            recon = reject_runtime.reconcile_once()
            assert recon.reconciled, recon.discrepancies
            _record(reject_cycles, "risk-reject", cycle, recon)
        closable.append(reject_runtime)
    if args.unapproved_attempts > 0:
        # The gate, exercised: LONG stance with NO approval configured must
        # abstain as unapproved_strategy with zero orders, then reconcile.
        for _i in range(args.unapproved_attempts):
            cutoff = base_cutoff + timedelta(hours=hour)
            hour += 1
            attempt_runtime = _runtime(
                ledgers,
                "p08-prep-blocked-run",
                code_hash,
                config_hash,
                council=PaperOwnerApplication._council(),
                stance=DecisionStance.LONG,
                mission_kind=MissionKind.RECOMMENDATION,
                user_text="scheduled owner paper evaluation",
                approved_strategy_adapter=None,
                orders=live_orders,
            )
            cycle = attempt_runtime.run_once(cutoff)
            assert cycle.stage.value == "abstained", cycle.stage.value
            assert any(reason.startswith("unapproved_strategy:") for reason in cycle.reasons), (
                cycle.reasons
            )
            assert cycle.order_ids == ()
            recon = attempt_runtime.reconcile_once()
            assert recon.reconciled, recon.discrepancies
            _record(blocked_attempts, "unapproved-attempt", cycle, recon)
    if args.fault is not None:
        assert route_runtime is not None
        fault_cutoff = base_cutoff + timedelta(hours=hour)
        if args.fault == "stale":
            gate = CadenceGate()
            stale_runtime = _route_runtime(
                ledgers,
                "p08-prep-fault-run",
                code_hash,
                config_hash,
                adapter_name=route_adapter,
                cadence=gate,
                observation_cutoff_provider=lambda cutoff: (),
                orders=live_orders,
            )
            cycle = stale_runtime.run_once(fault_cutoff)
            assert cycle.stage.value == "abstained", cycle.stage.value
            assert "missing_closed_observation_data" in cycle.reasons, cycle.reasons
            assert cycle.order_ids == ()
            recon = stale_runtime.reconcile_once()
            assert recon.reconciled, recon.discrepancies
            recovery_runtime = _route_runtime(
                ledgers,
                "p08-prep-fault-recovery-run",
                code_hash,
                config_hash,
                adapter_name=route_adapter,
                orders=live_orders,
            )
            recovered = recovery_runtime.run_once(fault_cutoff + timedelta(hours=1))
            assert recovered.stage.value == "orders_routed", recovered.stage.value
            recovery_recon = recovery_runtime.reconcile_once()
            assert recovery_recon.reconciled, recovery_recon.discrepancies
            closable.append(recovery_runtime)
            fault_records.append(
                {
                    "name": "stale",
                    "trigger": "empty observation cutoffs (no closed bars)",
                    "detected": {"stage": cycle.stage.value, "reasons": list(cycle.reasons)},
                    "recovery": {
                        "stage": recovered.stage.value,
                        "reasons": list(recovered.reasons),
                    },
                    "reconciled": recovery_recon.reconciled,
                }
            )
            _record(route_cycles, "fault-stale", recovered, recovery_recon)
            hour += 2
        elif args.fault == "outage":
            route_runtime.orders.adapter.inject_outage_once()
            failed = route_runtime.run_once(fault_cutoff)
            assert failed.stage.value == "failed", failed.stage.value
            orphaned = [
                order_id
                for order_id, order in route_runtime.orders.orders.items()
                if order.state.value == "routed"
            ]
            assert len(orphaned) == 1
            route_runtime.orders.expire_unacknowledged(orphaned[0])
            route_runtime.orders.reconcile(orphaned[0])
            assert route_runtime.reconcile_once().reconciled
            healthy = route_runtime.run_once(fault_cutoff + timedelta(hours=1))
            assert healthy.stage.value == "orders_routed", healthy.stage.value
            assert healthy.order_ids != tuple(orphaned)
            recovery_recon = route_runtime.reconcile_once()
            assert recovery_recon.reconciled, recovery_recon.discrepancies
            fault_records.append(
                {
                    "name": "outage",
                    "trigger": "venue outage injected once (no duplicate resubmission)",
                    "detected": {"stage": failed.stage.value, "reasons": list(failed.reasons)},
                    "recovery": {
                        "stage": healthy.stage.value,
                        "reasons": list(healthy.reasons),
                    },
                    "reconciled": recovery_recon.reconciled,
                }
            )
            _record(route_cycles, "fault-outage", healthy, recovery_recon)
            hour += 2
        elif args.fault == "ambiguous-ack":
            adapter = route_runtime.orders.adapter

            def _arming_factory(result, account, market):
                built = build_default_orders(result, account, market)
                for order in built:
                    adapter.inject_ambiguous_ack_once(order.idempotency_key)
                return built

            route_runtime.order_factory = _arming_factory
            pending = route_runtime.run_once(fault_cutoff)
            assert pending.stage.value == "reconciliation_failed", pending.stage.value
            assert pending.reasons == ("ambiguous_order_acknowledgement_pending",)
            (ambiguous_id,) = pending.order_ids
            try:
                route_runtime.orders.route(ambiguous_id)
            except RuntimeError as exc:
                assert "before retry" in str(exc), str(exc)
            else:
                raise AssertionError("ambiguous order was resubmitted blindly")
            acknowledgement = route_runtime.orders.reconcile_ambiguous(ambiguous_id)
            assert acknowledgement.accepted is True
            assert route_runtime.reconcile_once().reconciled is True
            route_runtime.order_factory = build_default_orders
            recovered = route_runtime.run_once(fault_cutoff + timedelta(hours=1))
            assert recovered.stage.value == "orders_routed", recovered.stage.value
            recovery_recon = route_runtime.reconcile_once()
            assert recovery_recon.reconciled, recovery_recon.discrepancies
            fault_records.append(
                {
                    "name": "ambiguous-ack",
                    "trigger": "ambiguous venue acknowledgement injected once",
                    "detected": {"stage": pending.stage.value, "reasons": list(pending.reasons)},
                    "recovery": {
                        "stage": recovered.stage.value,
                        "reasons": list(recovered.reasons),
                    },
                    "reconciled": recovery_recon.reconciled,
                }
            )
            _record(route_cycles, "fault-ambiguous-ack", recovered, recovery_recon)
            hour += 2
        elif args.fault == "mismatch":
            first = route_runtime.run_once(fault_cutoff)
            assert first.stage.value == "orders_routed", first.stage.value
            _record(route_cycles, "fault-mismatch-setup", first, route_runtime.reconcile_once())
            tampered = VenueAccountSnapshot(
                as_of=route_runtime.account.as_of,
                cash=route_runtime.account.cash + Decimal("1"),
                positions={},
            )
            mismatch = route_runtime.reconcile_once(venue_snapshot=tampered)
            assert mismatch.reconciled is False
            assert route_runtime.risk_kernel.kill_switch.tripped is True
            blocked = route_runtime.run_once(fault_cutoff + timedelta(hours=1))
            assert blocked.stage.value == "abstained", blocked.stage.value
            assert blocked.reasons[0].startswith("kill_switch:"), blocked.reasons
            route_runtime.resume(approved_by="owner")
            recovered = route_runtime.run_once(fault_cutoff + timedelta(hours=2))
            assert recovered.stage.value == "orders_routed", recovered.stage.value
            recovery_recon = route_runtime.reconcile_once()
            assert recovery_recon.reconciled, recovery_recon.discrepancies
            fault_records.append(
                {
                    "name": "mismatch",
                    "trigger": "tampered venue cash snapshot (+1 USD)",
                    "detected": {
                        "reconciled": mismatch.reconciled,
                        "discrepancies": list(mismatch.discrepancies),
                        "kill_switch_tripped": True,
                    },
                    "recovery": {
                        "stage": recovered.stage.value,
                        "reasons": list(recovered.reasons),
                        "resumed_by": "owner",
                    },
                    "reconciled": recovery_recon.reconciled,
                }
            )
            _record(route_cycles, "fault-mismatch", recovered, recovery_recon)
            hour += 3
        elif args.fault == "estop":
            route_runtime.halt("p08 prep e-stop drill")
            halted = route_runtime.run_once(fault_cutoff)
            assert halted.stage.value == "abstained", halted.stage.value
            assert halted.reasons == ("kill_switch:p08 prep e-stop drill",), halted.reasons
            assert halted.order_ids == ()
            route_runtime.resume(approved_by="owner")
            recovered = route_runtime.run_once(fault_cutoff + timedelta(hours=1))
            assert recovered.stage.value == "orders_routed", recovered.stage.value
            recovery_recon = route_runtime.reconcile_once()
            assert recovery_recon.reconciled, recovery_recon.discrepancies
            fault_records.append(
                {
                    "name": "estop",
                    "trigger": "operator halt (e-stop drill)",
                    "detected": {"stage": halted.stage.value, "reasons": list(halted.reasons)},
                    "recovery": {
                        "stage": recovered.stage.value,
                        "reasons": list(recovered.reasons),
                        "resumed_by": "owner",
                    },
                    "reconciled": recovery_recon.reconciled,
                }
            )
            _record(route_cycles, "fault-estop", recovered, recovery_recon)
            hour += 2
    # Close every live order through the shared OMS: cancel → acknowledge →
    # reconcile for venue-held orders, straight reconcile for terminal ones
    # (rejected/expired), so the session ends with no open OMS orders, then
    # verify clean reconciles.
    for order_id, order in live_orders.orders.items():
        state = order.state.value
        if state == "reconciled":
            continue
        if state in ("routed", "acknowledged"):
            live_orders.cancel(order_id)
            live_orders.acknowledge_cancel(order_id)
            live_orders.reconcile(order_id)
        else:
            live_orders.reconcile(order_id)
    for closable_runtime in closable:
        closing = closable_runtime.reconcile_once()
        assert closing.reconciled, closing.discrepancies
    assert all(order.state.value == "reconciled" for order in live_orders.orders.values()), [
        order.state.value for order in live_orders.orders.values()
    ]
    assert len(set(order_ids)) == len(order_ids), "duplicate order ids"
    supervisor.checkpoint()
    # With live orders in the ledger, the default stop checks require an
    # explicit current order/account verifier; verify against the first live
    # runtime (absent in the default abstain-only path, where it stays None).
    stop_checks = None
    if closable:
        verifier_runtime = closable[0]
        stop_checks = SessionStopChecks(
            current_order_account_verifier=lambda ledgers: (
                verifier_runtime.reconcile_once().reconciled
            )
        )
    final_end = supervisor.stop(stop_checks=stop_checks)
    assert final_end.leases_released is True

    stages: dict[str, int] = {}
    for entry in cycles:
        stages[entry["stage"]] = stages.get(entry["stage"], 0) + 1
    route_stages: dict[str, int] = {}
    for entry in route_cycles:
        route_stages[entry["stage"]] = route_stages.get(entry["stage"], 0) + 1
    reject_stages: dict[str, int] = {}
    for entry in reject_cycles:
        reject_stages[entry["stage"]] = reject_stages.get(entry["stage"], 0) + 1
    report = {
        "label": "P08-PREP-REHEARSAL (not qualification evidence)",
        "strategy": STRATEGY_LABEL,
        "strategy_descriptor": descriptor,
        "route_phase_approval": (
            f"{route_adapter} (rehearsal-only explicit approval; NOT a strategy approval)"
            if args.route_cycles > 0
            else None
        ),
        "revision": revision,
        "config_hash": config_hash,
        "venue_profile": "paper (PaperVenueAdapter, in-memory)",
        "session_id": str(start.session_id),
        "run_id": "p08-prep-run",
        "wall_start": wall_start.isoformat(),
        "wall_end": datetime.now(UTC).isoformat(),
        "operator": "integration-lead-agent",
        "stage_counts": stages,
        "cycles": cycles,
        "route_stage_counts": route_stages,
        "route_cycles": route_cycles,
        "reject_stage_counts": reject_stages,
        "reject_cycles": reject_cycles,
        "blocked_attempts": blocked_attempts,
        "fault": args.fault,
        "faults": fault_records,
        "order_ids": order_ids,
        "end_outcome": final_end.outcome.value,
        "leases_released": final_end.leases_released,
        "ledger_sha256": hashlib.sha256(ledger_path.read_bytes()).hexdigest(),
    }
    (state_dir / "report.json").write_text(json.dumps(report, indent=1, sort_keys=True) + "\n")
    print(json.dumps(report, indent=1, sort_keys=True))


if __name__ == "__main__":
    main()
