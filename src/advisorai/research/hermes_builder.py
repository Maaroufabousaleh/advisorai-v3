"""Bounded native Hermes builder: one paper/method packet -> one DSL candidate.

Inventory (precise labels): "Hermes" names two different things in approved
decisions. (1) The *upstream Hermes Agent* package was reviewed only in a
disposable environment (`docs/runbooks/external-hermes-review.md`); it is
not a dependency, never ran here, and Phase 8 admission remains closed.
(2) The *AdvisorAI Skill Foundry harness* in this repository
(``advisorai.capabilities.foundry.HermesIsolationRunner`` /
``HermesSandboxPolicy``, ADR 0012 trust class UNTRUSTED_RESEARCH) is the
native sandbox used below. This module implements the approved bounded
slice of Phase 8 work package 2/3 on that harness: a sandboxed worker
executes exactly ONE bounded task, transcribing a validated method packet
into a Factor-DSL candidate and emitting a typed artifact. It is NOT an
LLM agent and NOT the upstream Hermes Agent; no Paper2Code claim is made.

Authority boundary: execution is gated by the existing Phase 8 gate
(``PhaseGateRegistry.require_admitted(8, ...)``, fail closed). The policy
allows no network hosts and no secrets, the child process strips
credential-like environment variables, and the runner's guards deny
filesystem writes, sensitive-path reads, and process spawn. The candidate
is stored only as a PROPOSED ``CandidateFactorArtifact``; acceptance is
decided by independent parent-process replay and ``ValidationReport`` in
the existing ``ResearchRegistry`` (see ``tests/native_delivery/
test_i6_hermes.py``). Nothing here submits orders, touches RiskKernel,
or grants promotion beyond ``research_candidate_only_no_trading_authority``.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from advisorai.capabilities.foundry import HermesIsolationRunner, HermesSandboxPolicy
from advisorai.gates import PhaseGateRegistry
from advisorai.research import factors as dsl

HERMES_BUILDER_SCHEMA_VERSION = "advisorai.research.hermes-builder.v1"
HERMES_BUILDER_COMPONENT = "hermes native builder candidate"
HERMES_BUILDER_TASK_NAME = "paper-method-to-candidate"
BUILDER_KIND = "native-skill-foundry-harness-not-upstream-hermes-agent"

POLICY = HermesSandboxPolicy(
    mode="builder",
    read_only_snapshot=True,
    allowed_network_hosts=(),
    allowed_secrets=(),
    cpu_seconds=30,
    memory_mib=256,
    wall_time_seconds=30,
)

_ALLOWED_FIELDS = frozenset({"close", "open"})


class MethodPacket(BaseModel):
    """Validated transcription request extracted from a paper's method claim."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    method_id: str = Field(min_length=1, max_length=128)
    transform: Literal["negate_delta", "delta"]
    numerator_field: str = "close"
    denominator_field: str = "open"

    @field_validator("method_id")
    @classmethod
    def _method_id(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned or any(ch in cleaned for ch in "/\\\x00"):
            raise ValueError("method_id must be a non-blank slug without path separators")
        return cleaned

    @field_validator("numerator_field", "denominator_field")
    @classmethod
    def _field(cls, value: str) -> str:
        if value not in _ALLOWED_FIELDS:
            raise ValueError(f"method field {value!r} is outside the bounded allowlist")
        return value


def expected_dsl(packet: MethodPacket) -> dict[str, Any]:
    """Parent-side recomputation of the one permitted transformation."""
    delta: dict[str, Any] = {
        "op": "ts_delta",
        "args": [{"field": packet.numerator_field}, {"field": packet.denominator_field}],
    }
    if packet.transform == "negate_delta":
        return {"op": "neg", "args": [delta]}
    return delta


class HermesCandidate(BaseModel):
    """Typed artifact emitted by the sandboxed builder task."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_version: str = HERMES_BUILDER_SCHEMA_VERSION
    builder_kind: str = BUILDER_KIND
    method_id: str
    packet_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    paper_card_id: UUID
    hypothesis_card_id: UUID
    dsl_source: str = Field(min_length=1)
    dsl_ast_hash: str = Field(pattern=r"^[0-9a-f]{64}$")


# Set by the driver before spawning; the sandbox task boundary takes no
# arguments (same pattern as hermes_verify's frozen bars path).
_PACKET_PATH: str | None = None


def set_hermes_packet_path(path: Path) -> None:
    resolved = path.resolve()
    if not resolved.is_file():
        raise ValueError(f"Hermes method packet is missing: {resolved}")
    global _PACKET_PATH
    _PACKET_PATH = str(resolved)


def hermes_packet_path() -> Path:
    if _PACKET_PATH is None:
        raise ValueError("Hermes method packet path is not configured")
    return Path(_PACKET_PATH)


def build_candidate_task() -> dict[str, Any]:
    """Sandboxed task: read the read-only packet, emit ONE DSL candidate.

    Runs in the bounded child: no network, no secrets in environment, no
    filesystem writes, no process spawn. Raises on any packet that does
    not validate, which the runner records as a failed task.
    """
    payload = hermes_packet_path().read_bytes()
    packet = MethodPacket.model_validate_json(payload.decode("utf-8"))
    expression = expected_dsl(packet)
    dsl.parse(json.dumps(expression))  # validate against the DSL allowlist
    return {
        "method_id": packet.method_id,
        "packet_sha256": hashlib.sha256(payload).hexdigest(),
        "dsl_source": json.dumps(expression, separators=(",", ":")),
        "dsl_ast_hash": dsl.canonical_hash(expression),
    }


@dataclass(frozen=True, slots=True)
class HermesBuilderResult:
    passed: bool
    candidate: HermesCandidate | None
    policy_hash: str
    output_hash: str | None
    elapsed_ms: int
    peak_memory_mib: int
    error: str | None
    network_access_attempted: bool = False
    filesystem_write_attempted: bool = False
    sensitive_path_access_attempted: bool = False
    process_spawn_attempted: bool = False
    baseline_memory_mib: int = 0


def run_hermes_builder(
    *,
    packet: MethodPacket,
    workdir: Path,
    gate_registry: PhaseGateRegistry,
    paper_card_id: UUID,
    hypothesis_card_id: UUID,
    policy: HermesSandboxPolicy = POLICY,
) -> HermesBuilderResult:
    """Run the ONE bounded builder task; Phase 8 admission gates execution.

    Fail closed: raises ``PermissionError`` before spawning when Phase 8 is
    not admitted, and ``ValueError`` when the typed output does not match
    the parent-recomputed candidate for this packet.
    """
    gate_registry.require_admitted(8, component=HERMES_BUILDER_COMPONENT)
    workdir.mkdir(parents=True, exist_ok=True)
    packet_path = workdir / "method-packet.json"
    packet_path.write_text(packet.model_dump_json(), encoding="utf-8")
    set_hermes_packet_path(packet_path)
    result = HermesIsolationRunner(policy).run(
        task_name=HERMES_BUILDER_TASK_NAME, task=build_candidate_task
    )
    base = HermesBuilderResult(
        passed=False,
        candidate=None,
        policy_hash=result.policy_hash,
        output_hash=result.output_hash,
        elapsed_ms=result.elapsed_ms,
        peak_memory_mib=result.peak_memory_mib,
        baseline_memory_mib=result.baseline_memory_mib,
        error=result.error,
        network_access_attempted=result.network_access_attempted,
        filesystem_write_attempted=result.filesystem_write_attempted,
        sensitive_path_access_attempted=result.sensitive_path_access_attempted,
        process_spawn_attempted=result.process_spawn_attempted,
    )
    if not result.passed or not isinstance(result.output, dict):
        return base
    output = result.output
    expected = expected_dsl(packet)
    candidate = HermesCandidate(
        method_id=str(output["method_id"]),
        packet_sha256=str(output["packet_sha256"]),
        paper_card_id=paper_card_id,
        hypothesis_card_id=hypothesis_card_id,
        dsl_source=str(output["dsl_source"]),
        dsl_ast_hash=str(output["dsl_ast_hash"]),
    )
    parsed = dsl.parse(candidate.dsl_source)
    if (
        candidate.method_id != packet.method_id
        or candidate.packet_sha256
        != hashlib.sha256(packet_path.read_bytes()).hexdigest()
        or candidate.dsl_ast_hash != dsl.canonical_hash(parsed)
        or parsed != expected
    ):
        raise ValueError("Hermes builder output does not match the validated method packet")
    return HermesBuilderResult(
        passed=True,
        candidate=candidate,
        policy_hash=result.policy_hash,
        output_hash=result.output_hash,
        elapsed_ms=result.elapsed_ms,
        peak_memory_mib=result.peak_memory_mib,
        baseline_memory_mib=result.baseline_memory_mib,
        error=None,
    )


__all__ = [
    "BUILDER_KIND",
    "HERMES_BUILDER_COMPONENT",
    "HERMES_BUILDER_SCHEMA_VERSION",
    "HERMES_BUILDER_TASK_NAME",
    "POLICY",
    "HermesBuilderResult",
    "HermesCandidate",
    "MethodPacket",
    "build_candidate_task",
    "expected_dsl",
    "hermes_packet_path",
    "run_hermes_builder",
    "set_hermes_packet_path",
]
