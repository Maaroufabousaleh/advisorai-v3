"""One bounded real PydanticAI specialist call through the configured gateway.

Scope is deliberately minimal (roadmap I2 smoke, not a council PASS):

- exactly ONE specialist (``data_verifier``), no tool leg -- a tool call
  would need a second model round-trip;
- exactly one network attempt: the gateway budget allows one attempt and
  the model function refuses any second invocation before dispatch;
- synthetic PUBLIC evidence only (the frozen ``venue-tape`` packet text),
  no trading authority, no orders, no OMS/RiskKernel state;
- hard budget: 90s generation timeout inside a 120s overall bound.

Credentials enter only through ``CredentialResolver`` scope ``DIRECT_LLM``
(one name: ``ADVISORAI_LLM_API_KEY``) plus the three non-secret route names
(``ADVISORAI_LLM_PROVIDER`` / ``ADVISORAI_LLM_MODEL`` /
``ADVISORAI_LLM_BASE_URL``); the file is never sourced and no complete
mapping is exposed. The provider client is built by the existing
``build_direct_gateway`` factory. Output is sanitized metadata only: no
secret values, no base URL, no raw exception text.
"""

from __future__ import annotations

import argparse
import importlib.metadata
import json
import os
import re
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from advisorai.agents.pydantic_council import SpecialistOutput
from advisorai.config import CredentialResolver, CredentialScope, SecretSettings, load_env_file
from advisorai.integrations.factories import build_direct_gateway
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

SCHEMA = "advisorai.i2.real-model-smoke.v1"
PROMPT_VERSION = "i2-real-model-smoke-v1"
ROLE = "data_verifier"
TIMEOUT_SECONDS = 90.0
OVERALL_BOUND_SECONDS = 120.0

_CREDENTIAL_REFS = ("ADVISORAI_LLM_API_KEY",)
_ROUTE_CONFIG_NAMES = (
    "ADVISORAI_LLM_PROVIDER",
    "ADVISORAI_LLM_MODEL",
    "ADVISORAI_LLM_BASE_URL",
)
_TOKEN = re.compile(r"^[a-z0-9_.:-]{1,64}$")

# Synthetic frozen packet text (mirrors pydantic_council.frozen_packet).
SYNTHETIC_SOURCE_TEXT = "BTCUSDT last=65000 bid-ask spread nominal; tape complete for the window."
INSTRUCTIONS = (
    f"You are the {ROLE} evidence specialist. Assess only the SYNTHETIC frozen "
    "packet source in the user prompt and return typed evidence only. "
    "Never request orders, credentials, or trading actions."
)
USER_PROMPT = (
    "Assess this SYNTHETIC frozen packet source for role data_verifier. "
    "source_id='venue-tape', source_family='venue_market_data', "
    "origin='approved-venue'. Text: " + SYNTHETIC_SOURCE_TEXT + " "
    "Return one JSON object with exactly these fields: "
    '"stance" (one of support/oppose/abstain), "claim" (one sentence about the '
    'synthetic tape), "source_family": "venue_market_data", '
    '"origin": "approved-venue", "syndication_chain": [], '
    '"uncertainty": a number 0..1, "dissent": [], "unresolved": false.'
)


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
        # No provider selector is configured locally; mirror the remote
        # bake-off precedent (provider selector falls back to the model).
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


class _OneCallGatewayModel:
    """FunctionModel callable delegating to the gateway exactly once."""

    # FunctionModel introspects ``__name__`` on its callable.
    __name__ = "direct_gateway_model"

    def __init__(self, adapter: Any, route: GatewayRoute) -> None:
        self._adapter = adapter
        self._route = route
        self.calls = 0
        self.response: GatewayResponse | None = None
        self.latency_ms: int | None = None

    def __call__(self, messages: Any, info: Any) -> Any:
        from pydantic_ai.messages import ModelResponse, TextPart

        self.calls += 1
        if self.calls > 1:
            raise RuntimeError("i2 smoke bound: exactly one model call permitted")
        request = GatewayRequest(
            route=self._route,
            messages=_gateway_messages(messages)
            or (GatewayMessage(role="user", content=USER_PROMPT),),
            prompt_version=PROMPT_VERSION,
            # Attempt 4 shape (true TEXT mode, PR #279): no synthetic tool
            # declaration and no response_format. The gateway returns raw
            # content; this script parses the JSON-as-text reply and
            # validates it as SpecialistOutput honestly (no coercion).
            invocation_mode=GatewayInvocationMode.TEXT,
            tools=(),
            data_class=GatewayDataClass.PUBLIC,
            decision_impact=DecisionImpact.NON_CRITICAL,
            output_kind=GatewayOutputKind.GENERIC,
            task_kind="research",
            evidence_ids=("synthetic:venue-tape",),
            provider_options={"provider": {"allow_fallbacks": False, "require_parameters": True}},
            generation_budget=GenerationBudget(
                max_output_tokens=1024,
                max_expected_cost_usd=0.10,
                max_billed_cost_usd=0.10,
                timeout_seconds=TIMEOUT_SECONDS,
                maximum_attempts=1,
                max_input_tokens=4096,
            ),
        )
        started = time.perf_counter()
        self.response = self._adapter.complete(request)
        self.latency_ms = max(0, int((time.perf_counter() - started) * 1000))
        # TEXT mode returns raw content (typed_payload stays None).
        parsed = json.loads(self.response.content)
        validated = SpecialistOutput.model_validate(parsed)
        return ModelResponse(parts=[TextPart(validated.model_dump_json())])


def _typed_error(exc: Exception) -> dict[str, object]:
    """Sanitized error identity only; never raw exception text."""
    error: dict[str, object] = {"error_class": type(exc).__name__}
    if isinstance(exc, GatewayTransportError):
        error["status_code"] = exc.status_code
        metadata = exc.failure_metadata or {}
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
    return error


def run_smoke(*, secrets_path: Path, adapter: Any = None) -> dict[str, object]:
    from pydantic_ai import Agent
    from pydantic_ai.models.function import FunctionModel

    started = time.perf_counter()
    payload: dict[str, object] = {
        "schema": SCHEMA,
        "status": "failed",
        "role": ROLE,
        "scope": "ONE specialist call through the configured direct gateway; "
        "no tool leg; not a full council run",
        "prompt_version": PROMPT_VERSION,
        "synthetic_only": True,
        "trading_authority": False,
        "credential_refs": (),
        "model_calls": 0,
        "network_attempts": 0,
        "recorded_at": datetime.now(UTC).isoformat(),
    }
    model_fn: _OneCallGatewayModel | None = None
    try:
        settings, credential_refs = load_direct_settings(secrets_path)
        payload["credential_refs"] = credential_refs
        if not settings.llm_base_url:
            raise ValueError("ADVISORAI_LLM_BASE_URL is required for a direct gateway")
        if not settings.secret_for("ADVISORAI_LLM_API_KEY"):
            raise ValueError("ADVISORAI_LLM_API_KEY is required for a direct gateway")
        route = build_route(settings)
        payload["requested_gateway"] = route.gateway
        resolved_adapter = adapter if adapter is not None else build_direct_gateway(settings, route)
        model_fn = _OneCallGatewayModel(resolved_adapter, route)
        agent: Agent[None, SpecialistOutput] = Agent(
            FunctionModel(model_fn, model_name=f"direct_gateway:{route.gateway}"),
            output_type=SpecialistOutput,
            instructions=INSTRUCTIONS,
            name=f"advisorai-i2-smoke-{ROLE}",
            retries=0,
        )
        result = agent.run_sync(USER_PROMPT)
        gateway_response = model_fn.response
        assert gateway_response is not None  # noqa: S101 - internal invariant
        payload.update(
            {
                "status": "passed",
                "specialist_output": result.output.model_dump(mode="json"),  # type: ignore[attr-defined]
                "actual_model": gateway_response.actual_model
                or gateway_response.top_level_response_model,
                "actual_provider": gateway_response.actual_provider,
                "actual_gateway": gateway_response.actual_gateway,
                "provider_request_id": gateway_response.provider_request_id,
                "input_tokens": gateway_response.input_tokens,
                "output_tokens": gateway_response.output_tokens,
                "estimated_cost_usd": gateway_response.estimated_cost_usd,
                "billed_cost_usd": gateway_response.billed_cost_usd,
                "gateway_latency_ms": gateway_response.latency_ms,
                "latency_ms": model_fn.latency_ms,
                "endpoint_selected": gateway_response.endpoint_selected,
                "finish_reason": gateway_response.finish_reason,
                "reasoning_tokens": gateway_response.reasoning_tokens,
                "invocation_mode": "text",
                "pydantic_ai_version": importlib.metadata.version("pydantic-ai"),
            }
        )
    except Exception as exc:  # typed failure is recorded, never raised raw
        payload.update(_typed_error(exc))
        if model_fn is not None:
            payload["model_calls"] = model_fn.calls
            payload["network_attempts"] = 1 if model_fn.calls else 0
    else:
        payload["model_calls"] = model_fn.calls if model_fn else 0  # type: ignore[union-attr]
        payload["network_attempts"] = 1 if model_fn and model_fn.calls else 0
    elapsed_ms = max(0, int((time.perf_counter() - started) * 1000))
    payload["elapsed_ms"] = elapsed_ms
    payload["overall_bound_exceeded"] = elapsed_ms > OVERALL_BOUND_SECONDS * 1000
    return payload


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--secrets",
        type=Path,
        default=Path(os.getenv("ADVISORAI_SECRETS_FILE", "secrets.env")),
    )
    parser.add_argument("--output", type=Path, default=None, help="write JSON evidence here")
    args = parser.parse_args()
    if os.getenv("ADVISORAI_RUN_NETWORK_SMOKE") != "1":
        raise SystemExit("refusing network access; set ADVISORAI_RUN_NETWORK_SMOKE=1 explicitly")
    payload = run_smoke(secrets_path=args.secrets)
    if args.output is not None:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(
            json.dumps(payload, sort_keys=True, indent=2, default=str) + "\n", encoding="utf-8"
        )
    print(json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str))
    return 0 if payload.get("status") == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
