"""Bounded FULL real council run through the configured gateway (roadmap I2).

All four council specialists (``default_specs``: data_verifier,
technical_flow, skeptic_base_rate, risk_opportunity) are attempted
sequentially through the existing ``build_direct_gateway`` adapter in true
TEXT invocation mode (PR #279; proven by smoke attempt 5), on the synthetic
frozen PUBLIC packet only. No tool leg: a tool round-trip would double the
model calls per specialist. Bounds:

- at most 8 model calls total (hard guard; 4 specialists x 1 call each);
- >=20s spacing between call starts (free-tier admission; smoke attempt 4
  was a typed 429 without backoff, attempt 5 passed after backoff);
- retries=0 per call, 90s generation timeout per call;
- US$0.10 hard cap on cumulative billed cost: the runner stops attempting
  further specialists once the cap is reached;
- no trading authority, no orders, no OMS/RiskKernel state.

Each reply is parsed as JSON-as-text and validated as ``SpecialistOutput``
honestly (in the model function and again by the ``Agent``; no coercion).
Validated outputs are joined through the existing
``EvidenceCouncil``/``EvidenceGraph`` gate and ``ReferenceDecisionAdapter``
proposal path (a proposal is not an order). A specialist that fails
(API error, malformed reply, validation error) is recorded per-specialist
as an auditable abstention with no evidence; partial council completion
is an honest outcome, recorded as such.

Credentials enter only through ``CredentialResolver`` scope ``DIRECT_LLM``
(one name: ``ADVISORAI_LLM_API_KEY``) plus the three non-secret route names;
``secrets.env`` is never sourced and no secret value reaches the output.
Network access requires ``ADVISORAI_RUN_NETWORK_COUNCIL=1`` explicitly.

Free-first mode (``--free-first``, attempt 3 via PR #287): specialists run
through ``build_free_first_gateway`` instead of the direct adapter, with
``nvidia/nemotron-3.5-super-vl:free`` pinned FIRST (former primary
``meta/muse-ember-1.1:free`` retired upstream, #342) and the other explicit
zero-price ids as fallback candidates. The free gateway itself verifies every
candidate against the live model catalogue at exactly zero price, owns
spacing (10/min token bucket), Retry-After/backoff and per-model rotation
on 429/breaker, and rejects any priced response; this runner additionally
rejects and records any response with a non-zero cost and enforces a
council-wide 30-minute wall budget (deadline-aware: specialists not yet
attempted when it expires are recorded ``not_attempted_deadline`` and the
run is never restarted). Runner spacing therefore defaults to 0 in this
mode. US$0.10 direct-mode caps do not apply; the free-mode cost cap is 0.
"""

from __future__ import annotations

import argparse
import importlib.metadata
import json
import os
import re
import time
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import uuid4

from advisorai.agents.council import EvidenceCouncil, RoleResult
from advisorai.agents.fusion import EvidenceGraph
from advisorai.agents.pydantic_council import (
    DETERMINISTIC_DISSENT_FILL,
    PacketSource,
    SpecialistOutput,
    _decision_artifact,
    apply_deterministic_dissent_fill,
    default_specs,
    frozen_packet,
)
from advisorai.config import CredentialResolver, CredentialScope, SecretSettings, load_env_file
from advisorai.contracts import AgentRun, Evidence, Snapshot
from advisorai.decision import DecisionModelInput, DecisionStance, ReferenceDecisionAdapter
from advisorai.integrations.factories import build_direct_gateway, build_free_first_gateway
from advisorai.integrations.llm import GatewayTransportError
from advisorai.ports import (
    DecisionImpact,
    GatewayDataClass,
    GatewayInvocationMode,
    GatewayMessage,
    GatewayOutputKind,
    GatewayRequest,
    GatewayResponse,
    GatewayRoute,
    GenerationBudget,
)

SCHEMA = "advisorai.i2.real-council.v1"
PROMPT_VERSION = "i2-real-council-v1"
TIMEOUT_SECONDS = 90.0
MAX_MODEL_CALLS = 8
MIN_SPACING_SECONDS = 20.0
MAX_TOTAL_COST_USD = 0.10
PER_CALL_MAX_OUTPUT_TOKENS = 1024
FREE_FIRST_PINNED_MODEL = "nvidia/nemotron-3.5-super-vl:free"
# Council primary (pin flip, evidence council-requal-super-vl-2026-12-28.md
# / #348: 4/4 specialists typed-validated first-try, $0, no rotation).
# Former primary ``meta/muse-ember-1.1:free`` was retired upstream (#342)
# and is removed from the chain, never substituted with its paid slug.
# Fallback order preserves the prior explicit chain minus the dead slug:
# super-vl second-now-first, then ultra, then the router id (last, in
# candidate_models, NOT the gateway router_model slot). All roles —
# including skeptic_base_rate — are served by this same chain; there is
# no per-role special case. Skeptic dissent retention is unproven
# (#348: stance correct, but unresolved/dissent dropped in the n=1
# smoke) — needs more-data before relying on it, not a dead-muse pin.
FREE_FIRST_CHAIN: tuple[str, ...] = (
    "nvidia/nemotron-3.5-super-vl:free",
    "nvidia/nemotron-3-ultra-550b-a55b:free",
    "openrouter/free",
)
# Reasoning headroom for free-first mode: at 1024 reasoning tokens could
# consume the whole cap and return blank content (qual T2, council
# attempt 3). The merged gateway fix rotates on blank/length; 4096
# stops hitting that cap in the first place.
FREE_FIRST_MAX_OUTPUT_TOKENS = 4096
FREE_FIRST_WALL_BUDGET_SECONDS = 1800.0
# File-backed daily request budget (gateway default 200/day) pinned to the
# worktree artifacts dir (gitignored) so the counter is writable/persistent.
FREE_FIRST_DAILY_BUDGET_PATH = (
    Path(__file__).resolve().parents[1] / "artifacts" / "i2-council-free-budget.json"
)
_MODEL_TOKEN = re.compile(r"^[A-Za-z0-9_.:/-]{1,128}$")

_CREDENTIAL_REFS = ("ADVISORAI_LLM_API_KEY",)
_ROUTE_CONFIG_NAMES = (
    "ADVISORAI_LLM_PROVIDER",
    "ADVISORAI_LLM_MODEL",
    "ADVISORAI_LLM_BASE_URL",
)
_TOKEN = re.compile(r"^[a-z0-9_.:-]{1,64}$")


def load_direct_settings(path: Path) -> tuple[SecretSettings, tuple[str, ...]]:
    """Resolve the DIRECT_LLM secret scope plus non-secret route names only."""
    resolver = CredentialResolver.from_env_file(path)
    scoped = resolver.resolve(CredentialScope.DIRECT_LLM)
    route_values = {
        name: value
        for name, value in load_env_file(path).items()
        if name in _ROUTE_CONFIG_NAMES and value.strip()
    }
    settings = SecretSettings.from_mapping({**route_values, **scoped})
    return settings, tuple(name for name in _CREDENTIAL_REFS if name in scoped)


def build_route(settings: SecretSettings) -> GatewayRoute:
    """Pin the configured route; fail closed before any network attempt."""
    if not settings.llm_provider or not settings.llm_model:
        raise ValueError("ADVISORAI_LLM_PROVIDER and ADVISORAI_LLM_MODEL are required")
    if settings.llm_provider.lower() == "openrouter":
        return GatewayRoute(
            provider=settings.llm_model,
            model=settings.llm_model,
            gateway="openrouter",
            schema_mode="text",
        )
    return GatewayRoute(
        provider=settings.llm_provider,
        model=settings.llm_model,
        gateway="direct",
        schema_mode="text",
    )


class _PricedResponseRejectedError(RuntimeError):
    """A free-mode response carried a non-zero cost; rejected, never validated."""


def build_free_first_adapter(
    settings: SecretSettings, route: GatewayRoute, *, overall_deadline_seconds: float
) -> Any:
    """Bind the free-first gateway: super-vl pinned FIRST, explicit fallback chain."""
    return build_free_first_gateway(
        settings,
        route,
        pinned_model=FREE_FIRST_PINNED_MODEL,
        candidate_models=FREE_FIRST_CHAIN,
        daily_budget_path=FREE_FIRST_DAILY_BUDGET_PATH,
        overall_deadline_seconds=overall_deadline_seconds,
    )


def _sanitize_attempts(raw: Any) -> list[dict[str, object]]:
    """Whitelist per-attempt gateway metadata (models/tokens/statuses only)."""
    sanitized: list[dict[str, object]] = []
    keys = (
        "model",
        "resolved_model",
        "provider",
        "gateway",
        "error_type",
        "fallback_reason",
        "finish_reason",
        "http_status",
        "status_code",
        "attempt_index",
        "retry_after_seconds",
        "reasoning_tokens",
        "candidate_model",
        "cost_evidence",
    )
    if not isinstance(raw, (list, tuple)):
        return sanitized
    for item in raw:
        if not isinstance(item, dict):
            continue
        entry: dict[str, object] = {}
        for key in keys:
            value = item.get(key)
            if isinstance(value, bool):
                entry[key] = value
            elif isinstance(value, (int, float)):
                entry[key] = value
            elif isinstance(value, str) and (_TOKEN.match(value) or _MODEL_TOKEN.match(value)):
                entry[key] = value
        if entry:
            sanitized.append(entry)
    return sanitized


def _dispatch_count(raw_attempts: Any, *, succeeded: bool) -> int:
    """Count real gateway dispatches from the free gateway's attempt_index.

    The free adapter forwards delegate attempt entries (no attempt_index)
    alongside its own indexed entries, so raw entry count overcounts.
    """
    entries = [a for a in raw_attempts if isinstance(a, dict)] if raw_attempts else []
    indexed = sum(1 for a in entries if "attempt_index" in a)
    if succeeded:
        return indexed + 1 if entries else 1
    return indexed or len(entries) or 1


def _gateway_messages(messages: Any) -> tuple[GatewayMessage, ...]:
    from pydantic_ai.messages import (
        ModelRequest,
        ModelResponse,
        SystemPromptPart,
        TextPart,
        ToolReturnPart,
        UserPromptPart,
    )

    converted: list[GatewayMessage] = []
    for message in messages:
        if isinstance(message, ModelRequest):
            for part in message.parts:
                if isinstance(part, SystemPromptPart) and str(part.content).strip():
                    converted.append(GatewayMessage(role="system", content=str(part.content)))
                elif isinstance(part, UserPromptPart) and str(part.content).strip():
                    converted.append(GatewayMessage(role="user", content=str(part.content)))
                elif isinstance(part, ToolReturnPart) and str(part.content).strip():
                    converted.append(GatewayMessage(role="user", content=str(part.content)))
        elif isinstance(message, ModelResponse):
            for part in message.parts:
                if isinstance(part, TextPart) and part.content.strip():
                    converted.append(GatewayMessage(role="assistant", content=part.content))
    return tuple(converted)


def specialist_prompt(role: str, source_id: str, source_family: str, origin: str, text: str) -> str:
    return (
        f"Assess this SYNTHETIC frozen packet source for role {role}. "
        f"source_id='{source_id}', source_family='{source_family}', "
        f"origin='{origin}'. Text: {text} "
        "Return one JSON object with exactly these fields: "
        '"stance" (one of support/oppose/abstain), "claim" (one sentence about the '
        f'synthetic source), "source_family": "{source_family}", '
        f'"origin": "{origin}", "syndication_chain": [], '
        '"uncertainty": a number 0..1, "dissent": [], "unresolved": false.'
    )


class _OneCallGatewayModel:
    """FunctionModel callable delegating to the gateway exactly once."""

    __name__ = "direct_gateway_model"

    def __init__(
        self,
        adapter: Any,
        route: GatewayRoute,
        *,
        role: str,
        prompt: str,
        source_id: str,
        require_zero_cost: bool = False,
        max_cost_usd: float = MAX_TOTAL_COST_USD,
        max_output_tokens: int = PER_CALL_MAX_OUTPUT_TOKENS,
    ) -> None:
        self._adapter = adapter
        self._route = route
        self._role = role
        self._prompt = prompt
        self._source_id = source_id
        self._require_zero_cost = require_zero_cost
        self._max_cost_usd = max_cost_usd
        self._max_output_tokens = max_output_tokens
        self.calls = 0
        self.network_attempts = 0
        self.response: GatewayResponse | None = None
        self.latency_ms: int | None = None

    def __call__(self, messages: Any, info: Any) -> Any:
        from pydantic_ai.messages import ModelResponse, TextPart

        self.calls += 1
        if self.calls > 1:
            raise RuntimeError("i2 council bound: exactly one model call per specialist permitted")
        request = GatewayRequest(
            route=self._route,
            messages=_gateway_messages(messages)
            or (GatewayMessage(role="user", content=self._prompt),),
            prompt_version=f"{PROMPT_VERSION}:{self._role}",
            # True TEXT mode (PR #279): no response_format, no declared tool.
            # The JSON-as-text reply is parsed and SpecialistOutput-validated
            # honestly here; validation failure is recorded, never coerced.
            invocation_mode=GatewayInvocationMode.TEXT,
            tools=(),
            data_class=GatewayDataClass.PUBLIC,
            decision_impact=DecisionImpact.NON_CRITICAL,
            output_kind=GatewayOutputKind.GENERIC,
            task_kind="research",
            evidence_ids=(f"synthetic:{self._source_id}",),
            provider_options={"provider": {"allow_fallbacks": False, "require_parameters": True}},
            generation_budget=GenerationBudget(
                max_output_tokens=self._max_output_tokens,
                max_expected_cost_usd=self._max_cost_usd,
                max_billed_cost_usd=self._max_cost_usd,
                timeout_seconds=TIMEOUT_SECONDS,
                maximum_attempts=1,
                max_input_tokens=4096,
            ),
        )
        started = time.perf_counter()
        try:
            self.response = self._adapter.complete(request)
        except Exception as exc:
            attempts = getattr(exc, "attempt_metadata", ()) or ()
            self.network_attempts = _dispatch_count(attempts, succeeded=False)
            raise
        self.latency_ms = max(0, int((time.perf_counter() - started) * 1000))
        raw_attempts = getattr(self.response, "attempt_metadata", ()) or ()
        self.network_attempts = _dispatch_count(raw_attempts, succeeded=True)
        if self._require_zero_cost:
            billed = self.response.billed_cost_usd
            estimated = self.response.estimated_cost_usd
            if (billed is not None and billed > 0) or (estimated is not None and estimated > 0):
                raise _PricedResponseRejectedError("free-first council rejected a priced response")
        parsed = json.loads(self.response.content)
        validated = SpecialistOutput.model_validate(parsed)
        return ModelResponse(parts=[TextPart(validated.model_dump_json())])


def _typed_error(exc: Exception) -> dict[str, object]:
    """Sanitized error identity only; never raw exception text."""
    error: dict[str, object] = {"error_class": type(exc).__name__}
    reason = getattr(exc, "reason", None)
    if isinstance(reason, str) and _TOKEN.match(reason):
        error["reason"] = reason
        error["error_code"] = reason
    metadata_obj = getattr(exc, "failure_metadata", None)
    metadata = metadata_obj if isinstance(metadata_obj, dict) else {}
    if isinstance(exc, GatewayTransportError):
        error["status_code"] = exc.status_code
    status_code = getattr(exc, "status_code", None)
    if isinstance(status_code, int) and "status_code" not in error:
        error["status_code"] = status_code
    code = metadata.get("error_type")
    if isinstance(code, str) and _TOKEN.match(code):
        error["error_code"] = code
    finish_reason = metadata.get("finish_reason")
    if isinstance(finish_reason, str) and _TOKEN.match(finish_reason):
        error["finish_reason"] = finish_reason
    reasoning_tokens = metadata.get("reasoning_tokens")
    if (
        isinstance(reasoning_tokens, int)
        and not isinstance(reasoning_tokens, bool)
        and reasoning_tokens >= 0
    ):
        error["reasoning_tokens"] = reasoning_tokens
    attempts = _sanitize_attempts(getattr(exc, "attempt_metadata", ()) or ())
    if attempts:
        error["attempts"] = attempts
    return error


def _stance_summary(output: SpecialistOutput) -> dict[str, object]:
    return {
        "stance": output.stance,
        "claim": output.claim,
        "source_family": output.source_family,
        "origin": output.origin,
        "uncertainty": output.uncertainty,
        "dissent": list(output.dissent),
        "unresolved": output.unresolved,
    }


def _role_result(
    *,
    role: str,
    output: SpecialistOutput | None,
    error: dict[str, object] | None,
    snapshot: Snapshot,
    mission_id: Any,
    source_artifact_id: Any,
    model_route: str,
    prompt_version: str,
    tokens: int | None,
    latency_ms: int,
) -> RoleResult:
    """Mirror ``_run_specialist`` conversion: typed output -> evidence, else abstention."""
    input_ids = (snapshot.artifact_id,) + ((source_artifact_id,) if source_artifact_id else ())
    if output is None:
        run = AgentRun(
            mission_id=mission_id,
            role=role,
            mode="pydantic_ai_council",
            snapshot_id=snapshot.artifact_id,
            provider="pydantic_ai",
            model_route=model_route,
            prompt_version=prompt_version,
            tool_versions=(),
            input_artifact_ids=input_ids,
            output_artifact_ids=(),
            latency_ms=latency_ms,
        )
        return RoleResult(
            role=role,
            evidence=(),
            dissent=(f"{role}: live specialist call failed; abstained with no evidence",),
            unresolved=True,
            provider="pydantic_ai",
            model_route=model_route,
            prompt_version=prompt_version,
            tool_versions=(),
            agent_run=run,
        )
    dissent = list(output.dissent)
    unresolved = output.unresolved
    evidence: tuple[Evidence, ...] = ()
    if output.stance != "abstain":
        observed = snapshot.as_of
        evidence = (
            Evidence(
                claim=output.claim,
                supports=True if output.stance == "support" else False,
                source_artifact_ids=((source_artifact_id,) if source_artifact_id else ()),
                source_family=output.source_family,
                origin=output.origin,
                syndication_chain=output.syndication_chain,
                observed_at=observed,
                first_available_at=observed,
                transformation_lineage=(f"pydantic_ai_live:{role}",),
                model_version=model_route,
                provider_route="pydantic_ai",
                prompt_version=prompt_version,
                uncertainty=Decimal(str(output.uncertainty)),
                expires_at=observed + timedelta(hours=1),
            ),
        )
    else:
        unresolved = True
        dissent.append(f"{role}: specialist abstained")
    run = AgentRun(
        mission_id=mission_id,
        role=role,
        mode="pydantic_ai_council",
        snapshot_id=snapshot.artifact_id,
        provider="pydantic_ai",
        model_route=model_route,
        prompt_version=prompt_version,
        tool_versions=(),
        input_artifact_ids=input_ids,
        output_artifact_ids=tuple(item.artifact_id for item in evidence),
        latency_ms=latency_ms,
        token_count=tokens,
    )
    return RoleResult(
        role=role,
        evidence=evidence,
        dissent=tuple(dissent),
        unresolved=unresolved,
        provider="pydantic_ai",
        model_route=model_route,
        prompt_version=prompt_version,
        tool_versions=(),
        agent_run=run,
    )


def run_council(
    *,
    secrets_path: Path,
    adapter: Any = None,
    packet: dict[str, PacketSource] | None = None,
    mode: str = "direct",
    spacing_seconds: float | None = None,
    wall_budget_seconds: float | None = None,
    sleeper: Any = time.sleep,
    clock: Any = time.monotonic,
) -> dict[str, object]:
    from pydantic_ai import Agent
    from pydantic_ai.models.function import FunctionModel

    if mode not in ("direct", "free_first"):
        raise ValueError("council mode must be 'direct' or 'free_first'")
    free_first = mode == "free_first"
    effective_spacing = (
        (0.0 if free_first else MIN_SPACING_SECONDS)
        if spacing_seconds is None
        else float(spacing_seconds)
    )
    effective_wall = (
        wall_budget_seconds
        if wall_budget_seconds is not None
        else (FREE_FIRST_WALL_BUDGET_SECONDS if free_first else None)
    )
    effective_max_cost = 0.0 if free_first else MAX_TOTAL_COST_USD

    started_at = datetime.now(UTC)
    payload: dict[str, object] = {
        "schema": SCHEMA,
        "status": "failed",
        "scope": "FULL council (all default_specs roles) sequential live calls; "
        "no tool leg; synthetic PUBLIC packet only",
        "prompt_version": PROMPT_VERSION,
        "synthetic_only": True,
        "trading_authority": False,
        "credential_refs": (),
        "model_calls": 0,
        "network_attempts": 0,
        "total_billed_cost_usd": 0.0,
        "recorded_at": started_at.isoformat(),
        "specialists": [],
        "graph": None,
        "mode": mode,
        "wall_budget_seconds": effective_wall,
        "deadline_exceeded": False,
        "free_first_pinned_model": FREE_FIRST_PINNED_MODEL if free_first else None,
        "free_first_candidate_models": (list(FREE_FIRST_CHAIN) if free_first else None),
        "free_first_max_output_tokens": (FREE_FIRST_MAX_OUTPUT_TOKENS if free_first else None),
    }
    specialists: list[dict[str, object]] = payload["specialists"]  # type: ignore[assignment]
    outputs: dict[str, SpecialistOutput] = {}
    errors: dict[str, dict[str, object]] = {}
    responses: dict[str, GatewayResponse] = {}
    latencies: dict[str, int] = {}
    route: GatewayRoute | None = None
    total_cost = 0.0
    last_call_start: float | None = None
    calls_made = 0

    snapshot = Snapshot(
        as_of=started_at,
        purpose="i2-real-council",
        observation_ids=(uuid4(), uuid4(), uuid4(), uuid4()),
    )
    mission_id = uuid4()
    # Injected packets (offline tests / strengthened variants) replace the
    # frozen packet wholesale; default_specs indexes the four frozen ids.
    packet = dict(packet) if packet is not None else frozen_packet(snapshot)
    specs = default_specs(packet)

    try:
        settings, credential_refs = load_direct_settings(secrets_path)
        payload["credential_refs"] = credential_refs
        if not settings.llm_base_url:
            raise ValueError("ADVISORAI_LLM_BASE_URL is required for a direct gateway")
        if not settings.secret_for("ADVISORAI_LLM_API_KEY"):
            raise ValueError("ADVISORAI_LLM_API_KEY is required for a direct gateway")
        route = build_route(settings)
        payload["requested_gateway"] = route.gateway
        resolved_adapter = (
            adapter
            if adapter is not None
            else (
                build_free_first_adapter(
                    settings, route, overall_deadline_seconds=float(effective_wall or 0.0)
                )
                if free_first
                else build_direct_gateway(settings, route)
            )
        )
        network_total = 0
    except Exception as exc:  # fail closed before any dispatch
        payload["setup_error"] = _typed_error(exc)
        for spec in specs:
            specialists.append(
                {"specialist": spec.role, "status": "failed", "error": _typed_error(exc)}
            )
        return payload

    council_deadline = clock() + float(effective_wall) if effective_wall is not None else None
    budget_exhausted = False
    for spec in specs:
        source = packet[spec.source_id]
        prompt = specialist_prompt(
            spec.role, source.source_id, source.source_family, source.origin, source.text
        )
        record: dict[str, object] = {
            "specialist": spec.role,
            "source_id": source.source_id,
            "status": "not_attempted",
        }
        if budget_exhausted:
            record["status"] = "not_attempted_budget_cap"
            specialists.append(record)
            errors[spec.role] = {"error_class": "BudgetCapReached"}
            continue
        if calls_made >= MAX_MODEL_CALLS:
            record["status"] = "not_attempted_call_cap"
            specialists.append(record)
            errors[spec.role] = {"error_class": "CallCapReached"}
            continue
        remaining_wall: float | None = None
        if council_deadline is not None:
            remaining_wall = council_deadline - clock()
            if remaining_wall <= 0:
                payload["deadline_exceeded"] = True
                record["status"] = "not_attempted_deadline"
                specialists.append(record)
                errors[spec.role] = {"error_class": "DeadlineExceeded"}
                continue
        if last_call_start is not None and effective_spacing > 0:
            wait = effective_spacing - (clock() - last_call_start)
            if wait > 0:
                sleeper(wait)
        if council_deadline is not None:
            remaining_wall = council_deadline - clock()
            if remaining_wall <= 0:
                payload["deadline_exceeded"] = True
                record["status"] = "not_attempted_deadline"
                specialists.append(record)
                errors[spec.role] = {"error_class": "DeadlineExceeded"}
                continue
        if free_first and hasattr(resolved_adapter, "overall_deadline_seconds"):
            resolved_adapter.overall_deadline_seconds = max(
                float(remaining_wall) if remaining_wall is not None else 0.0, 0.0
            )
        last_call_start = clock()
        model_fn = _OneCallGatewayModel(
            resolved_adapter,
            route,
            role=spec.role,
            prompt=prompt,
            source_id=source.source_id,
            require_zero_cost=free_first,
            max_cost_usd=effective_max_cost,
            max_output_tokens=(
                FREE_FIRST_MAX_OUTPUT_TOKENS if free_first else PER_CALL_MAX_OUTPUT_TOKENS
            ),
        )
        agent: Agent[None, SpecialistOutput] = Agent(
            FunctionModel(model_fn, model_name=f"direct_gateway:{route.gateway}"),
            output_type=SpecialistOutput,
            instructions=(
                f"You are the {spec.role} evidence specialist. Assess only the SYNTHETIC "
                "frozen packet source in the user prompt and return typed evidence only. "
                "Never request orders, credentials, or trading actions."
            ),
            name=f"advisorai-i2-council-{spec.role}",
            retries=0,
        )
        call_started = time.perf_counter()
        try:
            result = agent.run_sync(prompt)
        except Exception as exc:  # per-specialist typed failure; council continues
            elapsed_ms = max(0, int((time.perf_counter() - call_started) * 1000))
            calls_made += model_fn.calls
            network_total += model_fn.network_attempts or model_fn.calls
            payload["model_calls"] = calls_made
            payload["network_attempts"] = network_total
            error = _typed_error(exc)
            errors[spec.role] = error
            latencies[spec.role] = elapsed_ms
            record.update(
                {
                    "status": "failed",
                    "error": error,
                    "latency_ms": elapsed_ms,
                    "network_attempts": model_fn.network_attempts,
                }
            )
            if model_fn.response is not None:
                record.update(
                    {
                        "actual_model": model_fn.response.actual_model
                        or model_fn.response.top_level_response_model,
                        "actual_provider": model_fn.response.actual_provider,
                        "estimated_cost_usd": model_fn.response.estimated_cost_usd,
                        "billed_cost_usd": model_fn.response.billed_cost_usd,
                        "finish_reason": model_fn.response.finish_reason,
                    }
                )
                rejected_cost = model_fn.response.billed_cost_usd
                if rejected_cost is None:
                    rejected_cost = model_fn.response.estimated_cost_usd
                if rejected_cost is not None:
                    total_cost += float(rejected_cost)
                    payload["total_billed_cost_usd"] = total_cost
                if free_first and total_cost > 0:
                    budget_exhausted = True
            specialists.append(record)
            continue
        elapsed_ms = max(0, int((time.perf_counter() - call_started) * 1000))
        calls_made += model_fn.calls
        network_total += model_fn.network_attempts or model_fn.calls
        gateway_response = model_fn.response
        assert gateway_response is not None  # noqa: S101 - internal invariant
        responses[spec.role] = gateway_response
        latencies[spec.role] = elapsed_ms
        output: SpecialistOutput = result.output  # type: ignore[attr-defined]
        # Deterministic dissent fill: models drop dissent/unresolved on
        # conflicted packets (#361/#362); when the model volunteered no
        # dissent and a packet conflict is relevant to this role's remit
        # (per-role relevance rule in the helper), fill cited refs +
        # unresolved here (post-processing) and record provenance on the
        # specialist record -- never silent. Model dissent untouched;
        # clean packets and non-relevant roles unchanged. Gate logic
        # unchanged (see helper).
        output, filled_refs = apply_deterministic_dissent_fill(output, packet, role=spec.role)
        outputs[spec.role] = output
        billed = gateway_response.billed_cost_usd
        estimated = gateway_response.estimated_cost_usd
        call_cost = billed if billed is not None else estimated
        if call_cost is not None:
            total_cost += float(call_cost)
        record.update(
            {
                "status": "passed",
                "actual_model": gateway_response.actual_model
                or gateway_response.top_level_response_model,
                "actual_provider": gateway_response.actual_provider,
                "actual_gateway": gateway_response.actual_gateway,
                "provider_request_id": gateway_response.provider_request_id,
                "input_tokens": gateway_response.input_tokens,
                "output_tokens": gateway_response.output_tokens,
                "reasoning_tokens": gateway_response.reasoning_tokens,
                "finish_reason": gateway_response.finish_reason,
                "invocation_mode": "text",
                "estimated_cost_usd": estimated,
                "billed_cost_usd": billed,
                "gateway_latency_ms": gateway_response.latency_ms,
                "latency_ms": elapsed_ms,
                "endpoint_selected": gateway_response.endpoint_selected,
                "network_attempts": model_fn.network_attempts,
                "gateway_attempts": _sanitize_attempts(
                    list(getattr(gateway_response, "attempt_metadata", ()) or ())
                ),
                "routing": _sanitize_attempts(
                    [dict(getattr(gateway_response, "routing_metadata", {}) or {})]
                ),
                "validated": _stance_summary(output),
            }
        )
        if filled_refs:
            record["deterministic_dissent_fill"] = list(filled_refs)
            record["dissent_provenance"] = DETERMINISTIC_DISSENT_FILL
        specialists.append(record)
        payload["model_calls"] = calls_made
        payload["network_attempts"] = network_total
        payload["total_billed_cost_usd"] = total_cost
        if free_first:
            if total_cost > 0:
                budget_exhausted = True
        elif total_cost >= MAX_TOTAL_COST_USD:
            budget_exhausted = True

    # Join validated outputs (and honest abstentions) through the existing
    # council wave -> EvidenceGraph gate -> typed proposal path.
    def make_fn(result: RoleResult) -> Any:
        def _run(snap: Snapshot) -> RoleResult:
            if snap.artifact_id != snapshot.artifact_id:
                raise ValueError("specialist snapshot must match the council snapshot")
            return result

        return _run

    role_results: dict[str, RoleResult] = {}
    for spec in specs:
        source = packet[spec.source_id]
        model_route = f"direct_gateway:{spec.role}"
        resp = responses.get(spec.role)
        if resp is not None:
            model_route = resp.actual_model or resp.top_level_response_model or model_route
        tokens = None
        if resp is not None and resp.input_tokens is not None and resp.output_tokens is not None:
            tokens = resp.input_tokens + resp.output_tokens
        role_results[spec.role] = _role_result(
            role=spec.role,
            output=outputs.get(spec.role),
            error=errors.get(spec.role),
            snapshot=snapshot,
            mission_id=mission_id,
            source_artifact_id=source.source_artifact_id,
            model_route=model_route,
            prompt_version=f"{PROMPT_VERSION}:{spec.role}",
            tokens=tokens,
            latency_ms=latencies.get(spec.role, 0),
        )

    council = EvidenceCouncil({spec.role: make_fn(role_results[spec.role]) for spec in specs})
    graph = EvidenceGraph()
    results = council.run_wave(
        snapshot=snapshot,
        roles=[spec.role for spec in specs],
        graph=graph,
        mission_id=mission_id,
    )
    gate = graph.gate(minimum_source_families=2, minimum_factor_families=3, cutoff=snapshot.as_of)
    disagreement = tuple(d for r in results for d in r.dissent)
    supporting = tuple(
        e.artifact_id for r in results for e in r.evidence if e.supports is not False
    )
    n_support = sum(1 for r in results for e in r.evidence if e.supports is True)
    artifact = _decision_artifact(snapshot, packet)
    proposal_adapter = ReferenceDecisionAdapter(
        artifact,
        directional_stance=DecisionStance.LONG if (gate.passed and n_support >= 2) else None,
    )
    proposal = proposal_adapter.propose(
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
    payload["graph"] = {
        "gate_passed": gate.passed,
        "gate_reasons": list(gate.reasons),
        "proposal_stance": str(proposal.stance),
        "proposal_abstained": proposal.abstained,
        "supporting_evidence": len(supporting),
        "disagreement": list(disagreement),
        "roles_with_evidence": [r.role for r in results if r.evidence],
        "roles_abstained": [r.role for r in results if r.unresolved and not r.evidence],
    }
    payload["pydantic_ai_version"] = importlib.metadata.version("pydantic-ai")
    payload["total_billed_cost_usd"] = total_cost
    payload["model_calls"] = calls_made
    payload["network_attempts"] = network_total

    succeeded = [s for s in specialists if s.get("status") == "passed"]
    gate_ok = bool(gate.passed and not proposal.abstained)
    full_validated = len(succeeded) == len(specs) and len(outputs) >= 3
    if full_validated and proposal is not None and (gate_ok or not free_first):
        payload["status"] = "passed"
        payload["verdict"] = (
            "FULL council completed: every specialist attempted and typed-validated, "
            "joined to EvidenceGraph gate + typed proposal. See evidence doc for the "
            "exact I2.1-I2.5 criterion mapping for this run."
        )
    elif succeeded:
        payload["status"] = "partial"
        payload["verdict"] = (
            f"PARTIAL council: {len(succeeded)}/{len(specs)} specialists validated; "
            f"gate_passed={gate.passed}, proposal_abstained={proposal.abstained}; "
            "failures recorded per-specialist above. Not an I2 PASS."
        )
    else:
        payload["status"] = "failed"
        payload["verdict"] = "No specialist validated; council did not complete. Not an I2 PASS."
    return payload


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--secrets",
        type=Path,
        default=Path(os.getenv("ADVISORAI_SECRETS_FILE", "secrets.env")),
    )
    parser.add_argument("--output", type=Path, default=None, help="write JSON evidence here")
    parser.add_argument(
        "--free-first",
        action="store_true",
        help="route through the merged free-first gateway (super-vl pinned first)",
    )
    parser.add_argument("--wall-budget-seconds", type=float, default=None)
    parser.add_argument("--spacing-seconds", type=float, default=None)
    args = parser.parse_args()
    if os.getenv("ADVISORAI_RUN_NETWORK_COUNCIL") != "1":
        raise SystemExit("refusing network access; set ADVISORAI_RUN_NETWORK_COUNCIL=1 explicitly")
    payload = run_council(
        secrets_path=args.secrets,
        mode="free_first" if args.free_first else "direct",
        spacing_seconds=args.spacing_seconds,
        wall_budget_seconds=args.wall_budget_seconds,
    )
    if args.output is not None:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(
            json.dumps(payload, sort_keys=True, indent=2, default=str) + "\n", encoding="utf-8"
        )
    print(json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str))
    return 0 if payload.get("status") == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
