"""Native PydanticAI evidence council (roadmap I2).

Runs real ``pydantic_ai.Agent`` executions (agent loop, registered tool
calls, typed ``output_type`` validation and retries) for at least three
specialist roles, then joins the results to the existing
``EvidenceCouncil`` / ``EvidenceGraph`` / ``DecisionProposal`` contracts.

Model-call honesty (I2 gate): the model used here is PydanticAI's upstream
``FunctionModel`` driven by a deterministic local function -- a real
upstream model interface executing through the real agent loop, but *not*
a live LLM provider call. No credentials are loaded. ``live_llm_call`` is
therefore ``False`` and the missing piece for an I2 PASS is recorded in
``PydanticCouncilResult.live_model_missing``: a credentialed live provider
model route. Do not relabel this as a model-backed live run.
"""

from __future__ import annotations

import importlib.metadata
import json
import math
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from advisorai.agents.council import EvidenceCouncil, RoleResult
from advisorai.agents.fusion import EvidenceGateResult, EvidenceGraph
from advisorai.contracts import AgentRun, Evidence, Snapshot
from advisorai.decision import (
    DecisionModelArtifact,
    DecisionModelInput,
    DecisionProposal,
    DecisionStance,
    ReferenceDecisionAdapter,
)

try:
    import pydantic_ai  # noqa: F401
    from pydantic_ai import Agent, RunContext
    from pydantic_ai.messages import ModelResponse, TextPart, ToolCallPart
    from pydantic_ai.models.function import FunctionModel

    PYDANTIC_AI_AVAILABLE = True
except Exception:  # pragma: no cover - exercised only without the extra
    PYDANTIC_AI_AVAILABLE = False

MODEL_KIND = "function_model_local_deterministic"
LIVE_MODEL_MISSING = (
    "no live LLM provider call: credentialed provider/model route "
    "(loaded via CredentialResolver, never secrets.env) is unavailable "
    "in this credential-free run; FunctionModel is the deterministic "
    "local stand-in, so I2 model-backed PASS criteria remain open"
)
TOOL_NAME = "lookup_source"
TOOL_VERSION = "lookup_source@v1"
PROVIDER = "pydantic_ai"
PROMPT_VERSION = "i2-pydantic-council-v1"
PIT_FEATURE_SOURCE_ID = "sec-pit-features"
PIT_FEATURE_SOURCE_FAMILY = "sec_edgar_pit"
PIT_FEATURE_REQUIRED: tuple[str, ...] = ("momentum_3", "return_1", "bar_count")


def pit_features_packet_source(
    *,
    features: Mapping[str, object],
    as_of: datetime,
    source_artifact_id: UUID | None,
    normalized_sha256: str,
    ticker: str = "SEC",
) -> PacketSource:
    """Join cutoff-safe Hamilton features into a council packet source.

    Production join (promoted from the I9 demo glue): ``features`` must be
    computed as-of ``as_of`` by the cutoff-safe Hamilton graph, so every
    value entering the packet was visible at that instant; the source
    text pins ``as_of`` and the SEC snapshot hash for traceability.
    Fail closed on a naive cutoff, a non-digest hash, missing required
    features, or non-finite values — never fabricate a source.
    """
    if as_of.tzinfo is None or as_of.utcoffset() is None:
        raise ValueError("pit_features_packet_source as_of must include a timezone")
    if len(normalized_sha256) != 64 or any(c not in "0123456789abcdef" for c in normalized_sha256):
        raise ValueError("normalized_sha256 must be a 64-char lowercase hex digest")
    missing = [name for name in PIT_FEATURE_REQUIRED if name not in features]
    if missing:
        raise ValueError(f"PIT features missing required values: {', '.join(missing)}")
    values: dict[str, float] = {}
    for name in PIT_FEATURE_REQUIRED:
        try:
            values[name] = float(features[name])  # type: ignore[arg-type]
        except (TypeError, ValueError) as exc:
            raise ValueError(f"PIT feature {name} is not numeric: {features[name]!r}") from exc
        if not math.isfinite(values[name]):
            raise ValueError(f"PIT feature {name} must be finite")
    text = (
        f"SEC PIT {ticker} Assets as_of={as_of.isoformat()} "
        f"momentum_3={values['momentum_3']:.6f} "
        f"return_1={values['return_1']:.6f} "
        f"bar_count={int(values['bar_count'])} "
        f"normalized_sha256={normalized_sha256}"
    )
    return PacketSource(
        source_id=PIT_FEATURE_SOURCE_ID,
        text=text,
        source_family=PIT_FEATURE_SOURCE_FAMILY,
        origin=f"sec_edgar_companyconcept:{normalized_sha256[:12]}",
        source_artifact_id=source_artifact_id,
    )


class SpecialistOutput(BaseModel):
    """Typed output every specialist agent must produce."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    stance: Literal["support", "oppose", "abstain"]
    claim: str = Field(min_length=1)
    source_family: str = Field(min_length=1)
    origin: str = Field(min_length=1)
    syndication_chain: tuple[str, ...] = ()
    uncertainty: float = Field(ge=0.0, le=1.0)
    dissent: tuple[str, ...] = ()
    unresolved: bool = False


@dataclass(frozen=True, slots=True)
class PacketSource:
    source_id: str
    text: str
    source_family: str
    origin: str
    syndication_chain: tuple[str, ...] = ()
    source_artifact_id: UUID | None = None


@dataclass(frozen=True, slots=True)
class SpecialistSpec:
    role: str
    source_id: str
    output: SpecialistOutput
    tool_enabled: bool = True
    malformed: bool = False
    model_raises: bool = False


@dataclass
class CouncilDeps:
    packet: dict[str, PacketSource]
    tool_calls: list[str] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class PydanticCouncilResult:
    results: tuple[RoleResult, ...]
    gate: EvidenceGateResult
    proposal: DecisionProposal | None
    model_kind: str
    live_llm_call: bool
    live_model_missing: str
    pydantic_ai_version: str | None
    trace: tuple[str, ...]

    @property
    def agent_runs(self) -> tuple[AgentRun, ...]:
        return tuple(r.agent_run for r in self.results if r.agent_run is not None)

    @property
    def disagreement(self) -> tuple[str, ...]:
        return tuple(d for r in self.results for d in r.dissent)


def _pydantic_ai_version() -> str | None:
    try:
        return importlib.metadata.version("pydantic-ai")
    except Exception:
        return None


def frozen_packet(snapshot: Snapshot) -> dict[str, PacketSource]:
    """Deterministic frozen evidence packet bound to a snapshot."""
    return {
        "venue-tape": PacketSource(
            source_id="venue-tape",
            text="BTCUSDT last=65000 bid-ask spread nominal; tape complete for the window.",
            source_family="venue_market_data",
            origin="approved-venue",
            source_artifact_id=snapshot.observation_ids[0] if snapshot.observation_ids else None,
        ),
        "momentum-quant": PacketSource(
            source_id="momentum-quant",
            text="20d momentum positive; realized volatility within its trailing band.",
            source_family="quant_signals",
            origin="quant-engine-v1",
            source_artifact_id=snapshot.observation_ids[1] if len(snapshot.observation_ids) > 1 else None,
        ),
        "base-rate": PacketSource(
            source_id="base-rate",
            text="Historical breakout base rate after similar momentum is only 45%.",
            source_family="base_rates",
            origin="research-archive",
            source_artifact_id=snapshot.observation_ids[2] if len(snapshot.observation_ids) > 2 else None,
        ),
        "risk-budget": PacketSource(
            source_id="risk-budget",
            text="Open risk budget allows a small starter size; stop distance defined at 1.5%.",
            source_family="risk_budget",
            origin="risk-engine-v1",
            source_artifact_id=snapshot.observation_ids[3] if len(snapshot.observation_ids) > 3 else None,
        ),
    }


def default_specs(packet: dict[str, PacketSource]) -> tuple[SpecialistSpec, ...]:
    return (
        SpecialistSpec(
            role="data_verifier",
            source_id="venue-tape",
            output=SpecialistOutput(
                stance="support",
                claim="Venue tape is complete and timestamps are monotone for the window.",
                source_family=packet["venue-tape"].source_family,
                origin=packet["venue-tape"].origin,
                uncertainty=0.1,
            ),
        ),
        SpecialistSpec(
            role="technical_flow",
            source_id="momentum-quant",
            output=SpecialistOutput(
                stance="support",
                claim="Momentum is positive while realized volatility stays in band.",
                source_family=packet["momentum-quant"].source_family,
                origin=packet["momentum-quant"].origin,
                uncertainty=0.3,
            ),
        ),
        SpecialistSpec(
            role="skeptic_base_rate",
            source_id="base-rate",
            output=SpecialistOutput(
                stance="oppose",
                claim="Base rate for similar breakouts is below 50%, so size must stay small.",
                source_family=packet["base-rate"].source_family,
                origin=packet["base-rate"].origin,
                uncertainty=0.4,
                dissent=("skeptic_base_rate: breakout base rate 45% caps calibrated confidence",),
                unresolved=True,
            ),
        ),
        SpecialistSpec(
            role="risk_opportunity",
            source_id="risk-budget",
            output=SpecialistOutput(
                stance="support",
                claim="A small starter size fits the open risk budget with a defined stop.",
                source_family=packet["risk-budget"].source_family,
                origin=packet["risk-budget"].origin,
                uncertainty=0.25,
            ),
        ),
    )


def lookup_source(ctx: RunContext[CouncilDeps], source_id: str) -> str:
    ctx.deps.tool_calls.append(source_id)
    source = ctx.deps.packet.get(source_id)
    if source is None:
        return f"unknown source {source_id}"
    return source.text


def _make_model_fn(spec: SpecialistSpec, trace: list[str]) -> Callable[..., ModelResponse]:
    def model_fn(messages, info):  # type: ignore[no-untyped-def]
        trace.append(f"{spec.role}:model_request")
        if spec.model_raises:
            raise TimeoutError(f"{spec.role}: simulated model timeout")
        if spec.malformed:
            return ModelResponse(parts=[TextPart("not-valid-json")])
        saw_tool_return = any(
            type(part).__name__ == "ToolReturnPart"
            for message in messages
            for part in message.parts
        )
        if not saw_tool_return:
            trace.append(f"{spec.role}:tool_call:{TOOL_NAME}({spec.source_id})")
            return ModelResponse(
                parts=[ToolCallPart(TOOL_NAME, {"source_id": spec.source_id})]
            )
        trace.append(f"{spec.role}:typed_output")
        return ModelResponse(parts=[TextPart(spec.output.model_dump_json())])

    return model_fn


def _usage_tokens(result: object) -> int | None:
    usage = getattr(result, "usage", None)
    if callable(usage):
        try:
            usage = usage()
        except Exception:
            return None
    if usage is None:
        return None
    total = getattr(usage, "total_tokens", None)
    if total is None:
        req = getattr(usage, "input_tokens", None) or 0
        out = getattr(usage, "output_tokens", None) or 0
        total = req + out or None
    return int(total) if total is not None else None


def _run_specialist(
    *,
    spec: SpecialistSpec,
    snapshot: Snapshot,
    mission_id: UUID,
    packet: dict[str, PacketSource],
    trace: list[str],
) -> RoleResult:
    if not PYDANTIC_AI_AVAILABLE:
        raise RuntimeError("pydantic-ai is not installed; install the 'runtimes' extra")
    deps = CouncilDeps(packet=dict(packet))
    prompt_version = f"{PROMPT_VERSION}:{spec.role}"
    model_route = f"{MODEL_KIND}:{spec.role}"
    tool_versions = (TOOL_VERSION,) if spec.tool_enabled else ()
    agent: Agent[CouncilDeps, SpecialistOutput] = Agent(
        FunctionModel(_make_model_fn(spec, trace)),
        output_type=SpecialistOutput,
        deps_type=CouncilDeps,
        instructions=(
            f"You are the {spec.role} evidence specialist. Use {TOOL_NAME} to read "
            "the frozen packet source, then return typed evidence only. "
            "Never request orders, credentials, or trading actions."
        ),
        name=f"advisorai-{spec.role}",
        retries=1,
        tools=[lookup_source] if spec.tool_enabled else [],
    )
    source = packet.get(spec.source_id)
    input_ids = (snapshot.artifact_id,) + (
        (source.source_artifact_id,) if source is not None and source.source_artifact_id else ()
    )
    started = time.monotonic()
    try:
        result = agent.run_sync(
            f"Assess frozen packet source {spec.source_id!r} for role {spec.role}.",
            deps=deps,
        )
    except Exception as exc:  # malformed/timeout/denied-tool -> auditable abstention
        latency_ms = max(0, int((time.monotonic() - started) * 1000))
        trace.append(f"{spec.role}:abstain:{type(exc).__name__}")
        run = AgentRun(
            mission_id=mission_id,
            role=spec.role,
            mode="pydantic_ai_council",
            snapshot_id=snapshot.artifact_id,
            provider=PROVIDER,
            model_route=model_route,
            prompt_version=prompt_version,
            tool_versions=tool_versions,
            input_artifact_ids=input_ids,
            output_artifact_ids=(),
            latency_ms=latency_ms,
        )
        return RoleResult(
            role=spec.role,
            evidence=(),
            dissent=(f"{spec.role}: agent run failed ({type(exc).__name__}); abstained with no evidence",),
            unresolved=True,
            provider=PROVIDER,
            model_route=model_route,
            prompt_version=prompt_version,
            tool_versions=tool_versions,
            agent_run=run,
        )
    latency_ms = max(0, int((time.monotonic() - started) * 1000))
    output: SpecialistOutput = result.output  # type: ignore[attr-defined]
    trace.append(f"{spec.role}:tool_calls_recorded={','.join(deps.tool_calls) or 'none'}")
    evidence: tuple[Evidence, ...] = ()
    dissent = list(output.dissent)
    unresolved = output.unresolved
    if output.stance != "abstain":
        observed = snapshot.as_of
        evidence = (
            Evidence(
                claim=output.claim,
                supports=True if output.stance == "support" else False,
                source_artifact_ids=(
                    (source.source_artifact_id,) if source is not None and source.source_artifact_id else ()
                ),
                source_family=output.source_family,
                origin=output.origin,
                syndication_chain=output.syndication_chain,
                observed_at=observed,
                first_available_at=observed,
                transformation_lineage=(f"pydantic_ai:{spec.role}",),
                model_version=model_route,
                provider_route=PROVIDER,
                prompt_version=prompt_version,
                uncertainty=Decimal(str(output.uncertainty)),
                expires_at=observed + timedelta(hours=1),
            ),
        )
    else:
        unresolved = True
        dissent.append(f"{spec.role}: specialist abstained")
    run = AgentRun(
        mission_id=mission_id,
        role=spec.role,
        mode="pydantic_ai_council",
        snapshot_id=snapshot.artifact_id,
        provider=PROVIDER,
        model_route=model_route,
        prompt_version=prompt_version,
        tool_versions=tool_versions,
        input_artifact_ids=input_ids,
        output_artifact_ids=tuple(item.artifact_id for item in evidence),
        latency_ms=latency_ms,
        token_count=_usage_tokens(result),
    )
    return RoleResult(
        role=spec.role,
        evidence=evidence,
        dissent=tuple(dissent),
        unresolved=unresolved,
        provider=PROVIDER,
        model_route=model_route,
        prompt_version=prompt_version,
        tool_versions=tool_versions,
        agent_run=run,
    )


def _decision_artifact(snapshot: Snapshot, packet: dict[str, PacketSource]) -> DecisionModelArtifact:
    import hashlib

    config = json.dumps(
        {
            "model_kind": MODEL_KIND,
            "provider": PROVIDER,
            "roles": sorted(packet),
            "prompt": PROMPT_VERSION,
        },
        sort_keys=True,
    )
    digest = hashlib.sha256(config.encode()).hexdigest()
    return DecisionModelArtifact(
        model_name=f"pydantic-ai:{MODEL_KIND}",
        adapter_name="pydantic_council",
        code_hash=digest,
        config_hash=digest,
        snapshot_id=snapshot.artifact_id,
    )


def run_pydantic_council(
    *,
    snapshot: Snapshot,
    mission_id: UUID,
    packet: dict[str, PacketSource] | None = None,
    specs: Sequence[SpecialistSpec] | None = None,
    minimum_source_families: int = 2,
    minimum_factor_families: int = 3,
    directional: bool = True,
) -> PydanticCouncilResult:
    """Run >=3 native PydanticAI specialists and join to graph + proposal.

    ``directional`` maps a passing gate with >=2 supporting roles to a
    LONG ``ReferenceDecisionAdapter`` proposal (deterministic test stance);
    gate failure always yields a typed ABSTAIN proposal. A proposal is
    never an order and this path writes no trading state.
    """
    packet = packet if packet is not None else frozen_packet(snapshot)
    specs = tuple(specs) if specs is not None else default_specs(packet)
    if len(specs) < 3:
        raise ValueError("I2 council requires at least three specialist roles")
    trace: list[str] = [f"pydantic_ai_version={_pydantic_ai_version()} model_kind={MODEL_KIND}"]

    def make_fn(spec: SpecialistSpec) -> Callable[[Snapshot], RoleResult]:
        def _run(snap: Snapshot) -> RoleResult:
            if snap.artifact_id != snapshot.artifact_id:
                raise ValueError("specialist snapshot must match the council snapshot")
            return _run_specialist(
                spec=spec, snapshot=snap, mission_id=mission_id, packet=packet, trace=trace
            )

        return _run

    council = EvidenceCouncil({spec.role: make_fn(spec) for spec in specs})
    graph = EvidenceGraph()
    results = council.run_wave(
        snapshot=snapshot,
        roles=[spec.role for spec in specs],
        graph=graph,
        mission_id=mission_id,
    )
    gate = graph.gate(
        minimum_source_families=minimum_source_families,
        minimum_factor_families=minimum_factor_families,
        cutoff=snapshot.as_of,
    )
    disagreement = tuple(d for r in results for d in r.dissent)
    supporting = tuple(
        e.artifact_id for r in results for e in r.evidence if e.supports is not False
    )
    n_support = sum(1 for r in results for e in r.evidence if e.supports is True)
    artifact = _decision_artifact(snapshot, packet)
    adapter = ReferenceDecisionAdapter(
        artifact,
        directional_stance=DecisionStance.LONG
        if (directional and gate.passed and n_support >= 2)
        else None,
    )
    proposal = adapter.propose(
        DecisionModelInput(
            mission_id=mission_id,
            snapshot_id=snapshot.artifact_id,
            evidence_ids=supporting,
            consensus="support" if n_support >= 2 else "insufficient",
            missing_evidence=gate.reasons,
            disagreement=disagreement,
            gate_passed=gate.passed,
        ),
        now=snapshot.as_of,
    )
    trace.append(f"gate_passed={gate.passed} stance={proposal.stance} live_llm_call=False")
    return PydanticCouncilResult(
        results=results,
        gate=gate,
        proposal=proposal,
        model_kind=MODEL_KIND,
        live_llm_call=False,
        live_model_missing=LIVE_MODEL_MISSING,
        pydantic_ai_version=_pydantic_ai_version(),
        trace=tuple(trace),
    )


__all__ = [
    "MODEL_KIND",
    "LIVE_MODEL_MISSING",
    "PYDANTIC_AI_AVAILABLE",
    "CouncilDeps",
    "PacketSource",
    "PydanticCouncilResult",
    "SpecialistOutput",
    "SpecialistSpec",
    "default_specs",
    "frozen_packet",
    "run_pydantic_council",
]
