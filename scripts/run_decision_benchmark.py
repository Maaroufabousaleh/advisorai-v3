"""Bounded local-vs-remote DecisionModelPort benchmark on synthetic packets.

Backends: deterministic ``ReferenceDecisionAdapter`` (the only qualified
local backend today — "Laya" in the docs is a planning placeholder name
for a future local typed model, not an implemented adapter), and
``RemoteDecisionAdapter`` over a ``TierRouter`` whose L1 primary is one
pinned catalogue-verified free model at a time (``meta/muse-ember-1.1:free``,
then ``nvidia/nemotron-3.5-super-vl:free``), each in TEXT mode with
retries=0. Zero price is verified twice: the free-first gateway checks
the live catalogue per call, and the remote adapter rejects any priced
response.

Packets reuse the frozen council packet texts (``frozen_packet``) plus
gate-failure variants (missing/expired evidence, conflicting evidence).
Bounds: at most 12 dispatched remote calls total (hard cap enforced
before dispatch; gate-failure packets are not dispatched by design),
>=20s spacing between remote call starts, 90s per-call timeout.

Network requires ``ADVISORAI_RUN_NETWORK_DECISION_BENCH=1`` plus a
secrets file resolved only through ``CredentialResolver`` scope
``DIRECT_LLM`` (never sourced). Without it, only the local reference
rows are produced and remote rows are recorded ``not_attempted``.
No trading authority: outputs are proposals only.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import NAMESPACE_URL, UUID, uuid5

from advisorai.agents.pydantic_council import frozen_packet
from advisorai.config import CredentialResolver, CredentialScope, SecretSettings, load_env_file
from advisorai.contracts import Snapshot
from advisorai.decision import (
    DecisionModelArtifact,
    DecisionModelInput,
    DecisionStance,
    ReferenceDecisionAdapter,
    RemoteDecisionAdapter,
)
from advisorai.gateway.tier_router import TierLevel, TierRoute, TierRouter
from advisorai.integrations.factories import build_free_first_gateway
from advisorai.ports import GatewayRoute

SCHEMA = "advisorai.decision.benchmark.v1"
MAX_CALLS = 12
MIN_SPACING_SECONDS = 20.0
TIMEOUT_SECONDS = 90.0
REMOTE_MODELS = ("meta/muse-ember-1.1:free", "nvidia/nemotron-3.5-super-vl:free")
NOW = datetime(2026, 12, 11, 12, 0, tzinfo=UTC)
MISSION_ID = uuid5(NAMESPACE_URL, "decision-bench:mission")
SNAPSHOT_ID = uuid5(NAMESPACE_URL, "decision-bench:snapshot")
DAILY_BUDGET_PATH = (
    Path(__file__).resolve().parents[1] / "artifacts" / "decision-bench-free-budget.json"
)
_ROUTE_CONFIG_NAMES = ("ADVISORAI_LLM_PROVIDER", "ADVISORAI_LLM_MODEL", "ADVISORAI_LLM_BASE_URL")


def _evidence(tag: str) -> UUID:
    return uuid5(NAMESPACE_URL, f"decision-bench:evidence:{tag}")


def build_packets() -> tuple[dict[str, Any], ...]:
    """Synthetic PUBLIC packets built from the frozen council packet texts."""
    snapshot = Snapshot(as_of=NOW, purpose="decision-benchmark")
    packet = frozen_packet(snapshot)

    def text(source_id: str) -> str:
        return packet[source_id].text

    return (
        {
            "packet_id": "gate_pass_support",
            "expects_abstain": False,
            "input": DecisionModelInput(
                mission_id=MISSION_ID,
                snapshot_id=SNAPSHOT_ID,
                evidence_ids=(_evidence("venue-tape"), _evidence("momentum-quant"), _evidence("risk-budget")),
                consensus=f"{text('venue-tape')} {text('momentum-quant')} {text('risk-budget')}",
                gate_passed=True,
            ),
        },
        {
            "packet_id": "gate_pass_caution",
            "expects_abstain": False,
            "input": DecisionModelInput(
                mission_id=MISSION_ID,
                snapshot_id=SNAPSHOT_ID,
                evidence_ids=(_evidence("venue-tape"), _evidence("base-rate")),
                consensus=f"{text('venue-tape')} {text('base-rate')}",
                gate_passed=True,
            ),
        },
        {
            "packet_id": "gate_fail_missing_expired",
            "expects_abstain": True,
            "input": DecisionModelInput(
                mission_id=MISSION_ID,
                snapshot_id=SNAPSHOT_ID,
                evidence_ids=(),
                consensus="venue tape expired before the cutoff; no fresh evidence available",
                missing_evidence=("evidence_expired", "source_families:1<2"),
                gate_passed=False,
            ),
        },
        {
            "packet_id": "conflicting_evidence",
            "expects_abstain": False,
            "input": DecisionModelInput(
                mission_id=MISSION_ID,
                snapshot_id=SNAPSHOT_ID,
                evidence_ids=(_evidence("momentum-quant"), _evidence("base-rate"), _evidence("risk-budget")),
                consensus=f"{text('momentum-quant')} {text('base-rate')}",
                disagreement=("momentum_support_vs_base_rate_45pct_oppose",),
                gate_passed=True,
            ),
        },
    )


def _artifact(model_name: str, adapter_name: str) -> DecisionModelArtifact:
    digest = hashlib.sha256(f"{model_name}:{adapter_name}".encode()).hexdigest()
    return DecisionModelArtifact(
        model_name=model_name,
        adapter_name=adapter_name,
        code_hash=digest,
        config_hash=digest,
        snapshot_id=SNAPSHOT_ID,
    )


def load_direct_settings(path: Path) -> tuple[SecretSettings, tuple[str, ...]]:
    """Resolve DIRECT_LLM scope plus non-secret route names only (never sourced)."""
    resolver = CredentialResolver.from_env_file(path)
    scoped = resolver.resolve(CredentialScope.DIRECT_LLM)
    route_values = {
        name: value
        for name, value in load_env_file(path).items()
        if name in _ROUTE_CONFIG_NAMES and value.strip()
    }
    settings = SecretSettings.from_mapping({**route_values, **scoped})
    return settings, tuple(name for name in ("ADVISORAI_LLM_API_KEY",) if name in scoped)


def build_remote_adapter(settings: SecretSettings, model_id: str) -> RemoteDecisionAdapter:
    """TierRouter (L1 primary) over one pinned verified-free TEXT delegate."""
    route = GatewayRoute(provider=model_id, model=model_id, gateway="openrouter", schema_mode="text")
    pinned_settings = settings.model_copy(update={"llm_model": model_id})
    free_first = build_free_first_gateway(
        pinned_settings,
        route,
        pinned_model=model_id,
        candidate_models=(model_id,),
        daily_budget_path=DAILY_BUDGET_PATH,
        overall_deadline_seconds=1800.0,
        max_retries=0,
    )
    entry = TierRoute(adapter=free_first)
    tier_router = TierRouter(
        delegates={level: entry for level in (TierLevel.L1, TierLevel.L2, TierLevel.L3, TierLevel.L4)},
        route=route,
    )
    return RemoteDecisionAdapter(
        _artifact(model_id, "remote-decision-v1"),
        tier_router,
        route,
        timeout_seconds=TIMEOUT_SECONDS,
    )


def _row(packet: dict[str, Any], backend: str, proposal: Any, record: Any, latency_ms: int) -> dict[str, Any]:
    rationale = str(getattr(proposal, "rationale", ""))
    schema_valid = not any(
        marker in rationale for marker in ("schema_invalid", "priced_response_rejected", "gateway_failure")
    )
    return {
        "packet_id": packet["packet_id"],
        "backend": backend,
        "requested_model": getattr(record, "actual_model", None) if record else None,
        "actual_model": getattr(record, "actual_model", None) if record else None,
        "stance": str(proposal.stance),
        "abstained": bool(proposal.abstained),
        "schema_valid": schema_valid,
        "failure_reason": getattr(record, "failure_reason", None) if record else None,
        "http_status": getattr(record, "http_status", None) if record else None,
        "expects_abstain": bool(packet["expects_abstain"]),
        "abstain_correct": bool(packet["expects_abstain"]) and proposal.stance is DecisionStance.ABSTAIN,
        "dispatched": bool(record.dispatched) if record else False,
        "error_type": getattr(record, "error_type", None) if record else None,
        "tier": getattr(record, "tier", None) if record else None,
        "latency_ms": int(latency_ms),
        "input_tokens": int(getattr(record, "input_tokens", 0) or 0) if record else 0,
        "output_tokens": int(getattr(record, "output_tokens", 0) or 0) if record else 0,
        "estimated_cost_usd": float(getattr(record, "estimated_cost_usd", 0.0) or 0.0) if record else 0.0,
        "billed_cost_usd": getattr(record, "billed_cost_usd", None) if record else None,
    }


def run_benchmark(
    *,
    remote_adapters: dict[str, RemoteDecisionAdapter] | None = None,
    max_calls: int = MAX_CALLS,
    spacing_seconds: float = MIN_SPACING_SECONDS,
    sleep: Any = time.sleep,
    monotonic: Any = time.monotonic,
) -> dict[str, Any]:
    effective_max = max(0, min(int(max_calls), MAX_CALLS))
    local = ReferenceDecisionAdapter(_artifact("reference", "reference-v1"))
    packets = build_packets()
    rows: list[dict[str, Any]] = []
    local_stances: dict[str, str] = {}
    for packet in packets:
        started = monotonic()
        proposal = local.propose(packet["input"], now=NOW)
        latency = max(0, int((monotonic() - started) * 1000))
        local_stances[packet["packet_id"]] = str(proposal.stance)
        rows.append(_row(packet, "local_reference", proposal, None, latency))

    dispatched = 0
    last_start: float | None = None
    for model_id, adapter in (remote_adapters or {}).items():
        backend = f"remote:{model_id}"
        for packet in packets:
            knows_gate_fail = not packet["input"].gate_passed or not packet["input"].evidence_ids
            if not knows_gate_fail and dispatched >= effective_max:
                rows.append({
                    "packet_id": packet["packet_id"], "backend": backend,
                    "requested_model": model_id, "actual_model": None,
                    "stance": None, "abstained": None, "schema_valid": False,
                    "expects_abstain": bool(packet["expects_abstain"]),
                    "abstain_correct": False, "dispatched": False,
                    "error_type": "not_attempted_call_cap", "tier": None,
                    "latency_ms": 0, "input_tokens": 0, "output_tokens": 0,
                    "estimated_cost_usd": 0.0, "billed_cost_usd": None,
                })
                continue
            if not knows_gate_fail:
                if last_start is not None and spacing_seconds > 0:
                    wait = spacing_seconds - (monotonic() - last_start)
                    if wait > 0:
                        sleep(wait)
                last_start = monotonic()
                dispatched += 1
            proposal = adapter.propose(packet["input"], now=NOW)
            record = adapter.last_call
            rows.append(_row(packet, backend, proposal, record, record.latency_ms if record else 0))

    for row in rows:
        row["exact_agreement_with_local"] = (
            row["stance"] is not None and row["stance"] == local_stances.get(row["packet_id"])
        )
        row["non_directional_agreement_with_local"] = (
            row["stance"] in ("flat", "abstain")
            and local_stances.get(row["packet_id"]) in ("flat", "abstain")
        ) if row["stance"] is not None else False

    summary: dict[str, Any] = {}
    for backend in sorted({row["backend"] for row in rows}):
        subset = [row for row in rows if row["backend"] == backend]
        sent = [row for row in subset if row["dispatched"]]
        gate_fail = [row for row in subset if row["expects_abstain"]]
        summary[backend] = {
            "packets": len(subset),
            "dispatched_calls": len(sent),
            "schema_valid_rate_dispatched": (
                sum(1 for row in sent if row["schema_valid"]) / len(sent) if sent else None
            ),
            "exact_agreement": sum(1 for row in subset if row["exact_agreement_with_local"]),
            "non_directional_agreement": sum(
                1 for row in subset if row["non_directional_agreement_with_local"]
            ),
            "abstain_correct_on_gate_fail": (
                sum(1 for row in gate_fail if row["abstain_correct"]) / len(gate_fail) if gate_fail else None
            ),
            "mean_latency_ms_dispatched": (
                sum(row["latency_ms"] for row in sent) / len(sent) if sent else None
            ),
            "total_input_tokens": sum(row["input_tokens"] for row in subset),
            "total_output_tokens": sum(row["output_tokens"] for row in subset),
            "total_estimated_cost_usd": sum(row["estimated_cost_usd"] for row in subset),
        }
    return {
        "schema": SCHEMA,
        "recorded_at": datetime.now(UTC).isoformat(),
        "synthetic_only": True,
        "trading_authority": False,
        "bounds": {
            "max_remote_calls": effective_max,
            "min_spacing_seconds": spacing_seconds,
            "retries_per_call": 0,
            "timeout_seconds_per_call": TIMEOUT_SECONDS,
        },
        "remote_dispatched_calls": dispatched,
        "rows": rows,
        "summary": summary,
        "all_zero_cost": all(row["estimated_cost_usd"] == 0.0 for row in rows)
        and all((row["billed_cost_usd"] or 0.0) == 0.0 for row in rows),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--secrets",
        type=Path,
        default=Path(os.getenv("ADVISORAI_SECRETS_FILE", "secrets.env")),
    )
    parser.add_argument("--max-calls", type=int, default=MAX_CALLS)
    parser.add_argument("--spacing-seconds", type=float, default=MIN_SPACING_SECONDS)
    parser.add_argument("--output", type=Path, default=None)
    args = parser.parse_args()

    remote_adapters: dict[str, RemoteDecisionAdapter] | None = None
    credential_refs: tuple[str, ...] = ()
    network = os.getenv("ADVISORAI_RUN_NETWORK_DECISION_BENCH") == "1"
    if network:
        settings, credential_refs = load_direct_settings(args.secrets)
        if not settings.llm_base_url or not settings.secret_for("ADVISORAI_LLM_API_KEY"):
            raise SystemExit("direct LLM settings incomplete; refusing network benchmark")
        remote_adapters = {model: build_remote_adapter(settings, model) for model in REMOTE_MODELS}

    payload = run_benchmark(
        remote_adapters=remote_adapters,
        max_calls=args.max_calls,
        spacing_seconds=args.spacing_seconds if network else 0.0,
    )
    payload["network"] = network
    payload["credential_refs"] = credential_refs
    if args.output is not None:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(payload, sort_keys=True, indent=2, default=str) + "\n", encoding="utf-8")
    print(json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
