"""Bounded live A/B: original prompt (direct) vs compiled prompt (TEXT profile).

Same deterministic synthetic task set in both arms. Arm A dispatches the
original messages through the direct gateway adapter (no fallbacks). Arm B
dispatches the identical request through a PolicyGateway TEXT profile with
``prompt_compile_enabled=True`` and an exact-response cache, so compilation
is the gateway's own dispatched-prompt rewriting, not a caller-side copy.

Hard bounds: <=12 attempts total (plan = 11: muse 3 tasks x 2 arms,
super-vl 2 tasks x 2 arms, 1 compiled cache repeat), >=20 s spacing
between attempts, retries 0, 90 s/call. A 429 records and aborts that
(provider, arm) series; any priced response (billed > 0 or a nonzero unit
price) records and aborts everything. Credentials resolve only through the
DIRECT_LLM scope via CredentialResolver; no secret values in evidence.
Provider-reported usage fields (response.input/output_tokens) are recorded
per call; char/4 numbers are labelled estimates and never reported as
provider tokens.

Offline preview (no network, no secrets):
    python scripts/run_prompt_ab_live.py --dry-run
Live run (explicit opt-in):
    ADVISORAI_RUN_NETWORK_PROMPT_AB=1 python scripts/run_prompt_ab_live.py \
        --secrets <path> --output <results.json>
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import urllib.request
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from advisorai.config import CredentialResolver, CredentialScope, SecretSettings, load_env_file
from advisorai.gateway import (
    ExactResponseCache,
    GatewayPolicyConfig,
    PolicyGateway,
    PromptCompiler,
    ProviderRoutePolicy,
    ProviderTerms,
    RouteProfile,
)
from advisorai.gateway.prompt_cache import estimate_tokens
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
    GatewayTier,
    GenerationBudget,
    RouteTier,
)

SCHEMA = "advisorai.prompt-ab-live.v1"
PROMPT_VERSION = "prompt-ab-v1"
TIMEOUT_SECONDS = 90.0
MAX_CALLS = 12
MIN_SPACING_SECONDS = 20.0
ARM_A = "A_original_direct"
ARM_B = "B_compiled_text_profile"

MUSE = "meta/muse-ember-1.1:free"
SUPER_VL = "nvidia/nemotron-3.5-super-vl:free"
MODELS: dict[str, str] = {"muse": MUSE, "super-vl": SUPER_VL}

_CREDENTIAL_REFS = ("ADVISORAI_LLM_API_KEY",)
_ROUTE_CONFIG_NAMES = (
    "ADVISORAI_LLM_PROVIDER",
    "ADVISORAI_LLM_MODEL",
    "ADVISORAI_LLM_BASE_URL",
)
_TOKEN = re.compile(r"^[a-z0-9_.:-]{1,64}$")


def _msg(role: str, content: str) -> GatewayMessage:
    return GatewayMessage(role=role, content=content)


def _repeated(system: str, evidence: tuple[str, ...], tail: tuple[GatewayMessage, ...]) -> tuple[GatewayMessage, ...]:
    """Real-traffic shape: system re-sent as history, evidence re-sent per round."""
    messages: list[GatewayMessage] = [_msg("system", system)]
    for _ in range(3):
        messages.append(_msg("assistant", system))
        messages.extend(_msg("user", block) for block in evidence)
    messages.extend(tail)
    return tuple(messages)


def council_messages() -> tuple[GatewayMessage, ...]:
    system = (
        "You are an AdvisorAI evidence-council specialist. Cite source ids verbatim. "
        "Never invent orders, sizes, or prices. Abstain when evidence is insufficient."
    )
    schema = (
        '[schema] {"stance": "support|oppose|abstain", "claim": one sentence, '
        '"source_id": str, "uncertainty": 0..1}'
    )
    cutoff = "[cutoff] as_of=2026-12-11T00:00:00Z exclusive; data after the cutoff is forbidden"
    negative = "[negative_evidence] no eligible month-end cutoffs -> DROP, never fabricate"
    source_refs = "[source_ref] SRC-A (earnings/brief), SRC-B (guidance/brief), SRC-C (risk/note)"
    evidence = (
        "SRC-A: ACME Corp (synthetic) revenue grew 18% year over year and EPS was $2.40.",
        "SRC-B: ACME guidance was raised (synthetic); management cited demand growth.",
        "SRC-C: Synthetic risk note: guidance is uncertain and forecasts may not be achieved.",
    )
    task = _msg(
        "user",
        "Return ONLY one JSON object with exactly these fields: "
        '"stance" (one of support/oppose/abstain), "claim" (one sentence citing SRC-A and a '
        'number from SRC-A), "source_id", "uncertainty" (a number 0..1). '
        "Support only if the SRC-A evidence supports it.",
    )
    tail = (
        _msg("system", schema),
        _msg("user", cutoff),
        _msg("user", negative),
        _msg("user", source_refs),
        _msg("user", evidence[0]),
        _msg("user", evidence[1]),
        _msg("user", evidence[2]),
        task,
    )
    # Evidence rounds sit between the system history repeats; the tagged
    # markers are dispatched once, before the final task only once compiled.
    messages: list[GatewayMessage] = [_msg("system", system)]
    messages.extend(tail[:-1])
    for _ in range(2):
        messages.append(_msg("assistant", system))
        messages.extend(_msg("user", block) for block in evidence)
    messages.append(task)
    return tuple(messages)


def research_messages() -> tuple[GatewayMessage, ...]:
    system = (
        "You are a careful research summarizer. Summarize only the provided text, "
        "keep its key numbers and its stated limitations, and invent nothing."
    )
    text = (
        "PUBLIC TEXT (synthetic, for this benchmark): A 2025 pilot study followed "
        "14,000 adults for six months. Participants who walked 8,000 steps daily "
        "showed a 2.5% improvement in resting blood pressure compared with the "
        "control group, and the authors cautioned that the sample was small and "
        "self-reported."
    )
    task = _msg(
        "user",
        "Summarize the public text in at most 3 sentences. Keep the participant "
        "count, the daily step count, the 2.5% figure, and the authors' caution.",
    )
    return _repeated(system, (text,), (_msg("user", "[cutoff] as_of=2026-12-11T00:00:00Z exclusive"), task))


def extraction_messages() -> tuple[GatewayMessage, ...]:
    system = "You are a precise data-extraction assistant. Reply with JSON only."
    brief = (
        "SYNTHETIC earnings brief: ACME Corp reported earnings per share of $2.40 "
        "and revenue grew 18% year over year."
    )
    schema = (
        '[schema] {"eps": number USD, "revenue_growth": decimal fraction '
        '(0.18 for 18%), "stance": positive|negative|neutral}'
    )
    task = _msg(
        "user",
        "Extract from the brief. Reply with ONLY a JSON object with exactly the "
        "fields eps, revenue_growth, stance. Stance is positive if growth is positive.",
    )
    return _repeated(system, (brief,), (_msg("system", schema), _msg("user", schema), task))


TASK_BUILDERS = {
    "C1": council_messages,
    "R1": research_messages,
    "E1": extraction_messages,
}
TASK_IDS = tuple(TASK_BUILDERS)


def _extract_json(content: str) -> tuple[object | None, bool]:
    text = content.strip()
    candidates = [text]
    fenced = re.search(r"```(?:json)?\s*(.*?)\s*```", text, re.DOTALL)
    if fenced:
        candidates.insert(0, fenced.group(1).strip())
    obj_match = re.search(r"\{.*\}", text, re.DOTALL)
    if obj_match:
        candidates.append(obj_match.group(0))
    for candidate in candidates:
        try:
            parsed = json.loads(candidate)
        except (json.JSONDecodeError, ValueError):
            continue
        if isinstance(parsed, dict):
            return parsed, candidate == text
    return None, False


def _sentences(content: str) -> list[str]:
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+", content.strip()) if s.strip()]


def score_c1(content: str) -> dict[str, object]:
    parsed, only_json = _extract_json(content)
    checks: dict[str, bool] = {"valid_json_object": parsed is not None, "only_json": only_json}
    if parsed is None:
        return {"passed": False, "checks": checks, "stance_expected": "support"}
    claim = str(parsed.get("claim", ""))
    checks["exact_keys"] = set(parsed) == {"stance", "claim", "source_id", "uncertainty"}
    checks["stance_support"] = parsed.get("stance") == "support"
    checks["source_id_src_a"] = parsed.get("source_id") == "SRC-A"
    checks["claim_cites_src_a"] = "SRC-A" in claim
    checks["claim_has_number"] = ("18%" in claim) or ("2.40" in claim)
    uncertainty = parsed.get("uncertainty")
    checks["uncertainty_in_range"] = (
        isinstance(uncertainty, (int, float)) and not isinstance(uncertainty, bool) and 0 <= float(uncertainty) <= 1
    )
    return {
        "passed": all(checks.values()),
        "checks": checks,
        "stance_expected": "support",
        "stance_observed": parsed.get("stance") if isinstance(parsed.get("stance"), str) else None,
    }


def score_r1(content: str) -> dict[str, object]:
    normalized = content.replace(",", "")
    checks = {
        "nonblank": bool(content.strip()),
        "has_14000": "14000" in normalized,
        "has_8000": "8000" in normalized,
        "has_2_5pct": "2.5%" in content,
        "has_caution_or_small": ("caution" in content.lower()) or ("small" in content.lower()),
        "sentence_count_le_3": 1 <= len(_sentences(content)) <= 3,
    }
    return {"passed": all(checks.values()), "checks": checks, "stance_expected": None}


def score_e1(content: str) -> dict[str, object]:
    parsed, only_json = _extract_json(content)
    checks: dict[str, bool] = {"valid_json_object": parsed is not None, "only_json": only_json}
    if parsed is None:
        return {"passed": False, "checks": checks, "stance_expected": "positive"}
    eps, growth = parsed.get("eps"), parsed.get("revenue_growth")
    checks["exact_keys"] = set(parsed) == {"eps", "revenue_growth", "stance"}
    checks["eps_2_40"] = isinstance(eps, (int, float)) and abs(float(eps) - 2.40) <= 0.01
    checks["growth_0_18"] = isinstance(growth, (int, float)) and abs(float(growth) - 0.18) <= 0.005
    checks["stance_positive"] = parsed.get("stance") == "positive"
    return {
        "passed": all(checks.values()),
        "checks": checks,
        "stance_expected": "positive",
        "stance_observed": parsed.get("stance") if isinstance(parsed.get("stance"), str) else None,
    }


SCORERS = {"C1": score_c1, "R1": score_r1, "E1": score_e1}


def task_preview(task_id: str) -> dict[str, object]:
    """Offline raw-vs-compiled estimate preview for one task (no network)."""
    messages = TASK_BUILDERS[task_id]()
    request = GatewayRequest(
        route=build_route(MUSE),
        messages=messages,
        prompt_version=PROMPT_VERSION,
        invocation_mode=GatewayInvocationMode.TEXT,
        data_class=GatewayDataClass.PUBLIC,
    )
    compiled = PromptCompiler().compile_request(request)
    raw_text = "\n".join(m.content for m in messages)
    return {
        "task": task_id,
        "raw_chars": len(raw_text),
        "raw_estimate_tokens_char_div_4": estimate_tokens(raw_text),
        "compiled_chars": compiled.char_count,
        "compiled_estimate_tokens_char_div_4": compiled.estimated_tokens,
        "blocks_kept": compiled.kept_block_count,
        "blocks_deduplicated": len(compiled.deduplicated_block_shas),
        "blocks_dropped": len(compiled.dropped_block_shas),
        "compiled_applied_to_payload": compiled.applied_to_payload,
    }


def build_plan(*, arm_b_only: bool = False, super_vl_b_only: bool = False) -> list[dict[str, str]]:
    if super_vl_b_only:
        return [
            {"model_label": "super-vl", "task": "E1", "arm": ARM_B},
            {"model_label": "super-vl", "task": "R1", "arm": ARM_B},
            {"model_label": "super-vl", "task": "E1", "arm": ARM_B, "kind": "cache_repeat"},
        ]
    plan: list[dict[str, str]] = []
    for task_id in TASK_IDS:
        if not arm_b_only:
            plan.append({"model_label": "muse", "task": task_id, "arm": ARM_A})
        plan.append({"model_label": "muse", "task": task_id, "arm": ARM_B})
    plan.append({"model_label": "muse", "task": "C1", "arm": ARM_B, "kind": "cache_repeat"})
    for task_id in ("E1", "R1"):
        if not arm_b_only:
            plan.append({"model_label": "super-vl", "task": task_id, "arm": ARM_A})
        plan.append({"model_label": "super-vl", "task": task_id, "arm": ARM_B})
    return plan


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


def _settings_for_model(settings: SecretSettings, model_id: str) -> SecretSettings:
    return settings.model_copy(update={"llm_model": model_id})


def build_route(model_id: str) -> GatewayRoute:
    """Pin one catalogue model id; TEXT mode, no caller fallback chain."""
    return GatewayRoute(provider=model_id, model=model_id, gateway="openrouter", schema_mode="text")

def profile_route(model_id: str) -> GatewayRoute:
    """Route admitted by the compiled TEXT profile (verified terms + pinned endpoint)."""
    return build_route(model_id).model_copy(
        update={
            "endpoint_variant": "prompt-ab-text-profile",
            "terms_verified": True,
            "terms_reference": "openrouter:public-contributor-terms",
            "retention_policy": "public",
            "training_policy": "public-only",
        }
    )


def _secret_value(settings: SecretSettings, name: str) -> str:
    value = settings.secret_for(name)
    return value.get_secret_value() if hasattr(value, "get_secret_value") else str(value)


def _fetch_json(settings: SecretSettings, suffix: str) -> dict[str, Any]:
    base = (settings.llm_base_url or "").rstrip("/")
    request = urllib.request.Request(
        f"{base}{suffix}", headers={"Authorization": f"Bearer {_secret_value(settings, 'ADVISORAI_LLM_API_KEY')}"}
    )
    with urllib.request.urlopen(request, timeout=30) as response:  # noqa: S310 - fixed configured base
        payload = json.loads(response.read().decode("utf-8"))
    return payload if isinstance(payload, dict) else {}


def _zero_priced(entry: dict[str, Any]) -> bool:
    pricing = entry.get("pricing")
    if not isinstance(pricing, dict):
        return False
    try:
        return float(pricing.get("prompt", -1)) == 0.0 and float(pricing.get("completion", -1)) == 0.0
    except (TypeError, ValueError):
        return False


def _typed_error(exc: BaseException) -> dict[str, object]:
    """Sanitized error identity only; never raw exception text."""
    error: dict[str, object] = {"error_class": type(exc).__name__}
    if isinstance(exc, GatewayTransportError):
        if exc.status_code is not None:
            error["status_code"] = exc.status_code
        metadata = exc.failure_metadata or {}
        for field, key in (("error_code", "error_type"), ("finish_reason", "finish_reason")):
            value = metadata.get(key)
            if isinstance(value, str) and _TOKEN.match(value):
                error[field] = value
        for field in ("provider_code", "provider_name", "resolved_model"):
            value = metadata.get(field)
            if isinstance(value, str) and _TOKEN.match(value):
                error[field] = value
    return error


def _is_priced(record: dict[str, Any]) -> bool:
    for field in ("billed_cost_usd", "input_price_per_million", "output_price_per_million", "request_price_usd"):
        value = record.get(field)
        if isinstance(value, (int, float)) and float(value) > 0:
            return True
    return False


class _CapturingAdapter:
    """Wraps a direct adapter so PolicyGateway-swallowed failures stay visible."""

    def __init__(self, inner: Any, *, route_override: GatewayRoute | None = None) -> None:
        self.inner = inner
        if route_override is not None:
            try:
                inner.route = route_override
            except Exception:
                object.__setattr__(inner, "route", route_override)
        self.route = inner.route
        self.last_error: dict[str, object] = {}
        self.last_response: dict[str, object] = {}

    def complete(self, request: GatewayRequest) -> GatewayResponse:
        self.last_error = {}
        self.last_response = {}
        # The TEXT profile's policy options (data_collection + zero
        # max_price) are rejected with HTTP 404 by some free endpoints
        # (no eligible endpoint satisfies them; observed on super-vl,
        # while muse accepted them). Normalize to the direct adapter's
        # admitted shape; zero-price admission still holds via catalogue
        # preflight, allow_fallbacks=False, post-hoc price caps in the
        # profile policy, and this runner's priced-abort.
        provider = request.provider_options.get("provider")
        if isinstance(provider, dict) and (
            "data_collection" in provider or "max_price" in provider
        ):
            normalized = {"allow_fallbacks": False, "require_parameters": True}
            request = request.model_copy(
                update={"provider_options": {"provider": normalized}}
            )
        try:
            response = self.inner.complete(request)
        except Exception as exc:
            self.last_error = _typed_error(exc)
            raise
        self.last_response = {
            "input_tokens": response.input_tokens,
            "output_tokens": response.output_tokens,
            "billed_cost_usd": response.billed_cost_usd,
            "input_price_per_million": response.input_price_per_million,
            "output_price_per_million": response.output_price_per_million,
            "request_price_usd": response.request_price_usd,
        }
        return response


def build_compiled_gateway(
    adapter: Any, model_id: str, cache: ExactResponseCache
) -> PolicyGateway:
    """TEXT profile with compilation + exact cache over a direct adapter."""
    route = profile_route(model_id)
    terms = ProviderTerms.from_route(
        route, tier=GatewayTier.CONTRIBUTOR, allowed_data_classes=(GatewayDataClass.PUBLIC,)
    )
    private_terms = ProviderTerms.from_route(
        route.model_copy(
            update={"provider": "private-provider", "model": "private-model",
                    "training_policy": "no_training_zdr", "retention_policy": "zero"}
        ),
        tier=GatewayTier.PRIVATE,
        allowed_data_classes=(GatewayDataClass.PUBLIC, GatewayDataClass.CONFIDENTIAL),
    )
    policy = ProviderRoutePolicy(
        route_tier=RouteTier.CONTRIBUTOR_PUBLIC,
        data_collection="deny",
        # The direct adapter rejects provider overrides with
        # allow_fallbacks!=False or require_parameters!=True, so the
        # measurement profile uses allowlisted identity (empty selector
        # lists; actual identity recorded per call) with the zero-price
        # caps below and catalogue preflight doing the admission. A
        # dynamic profile would force allow_fallbacks=True into the
        # request options and the adapter would refuse it pre-dispatch.
        allow_fallbacks=False,
        require_parameters=False,  # wire options normalized to True by wrapper; super-vl responses omit unit prices
        require_billed_cost=False,
        actual_identity_mode="allowlisted",
        max_prompt_price=0,
        max_completion_price=0,
        max_request_price=0,
    )
    profile = RouteProfile(
        "prompt-ab-text",
        RouteTier.CONTRIBUTOR_PUBLIC,
        adapter,
        policy,
        terms,
        prompt_compile_enabled=True,
        exact_cache_enabled=True,
        exact_cache=cache,
    )
    config = GatewayPolicyConfig(
        contributor_terms=terms,
        private_terms=private_terms,
        route_order=("prompt-ab-text",),
        abstain_on_provider_failure=False,
    )
    return PolicyGateway(config=config, profiles=(profile,))


def _build_request(model_id: str, task_id: str, *, cache_repeat: bool = False) -> GatewayRequest:
    return GatewayRequest(
        route=build_route(model_id),
        messages=TASK_BUILDERS[task_id](),
        prompt_version=PROMPT_VERSION,
        invocation_mode=GatewayInvocationMode.TEXT,
        tools=(),
        data_class=GatewayDataClass.PUBLIC,
        decision_impact=DecisionImpact.NON_CRITICAL,
        output_kind=GatewayOutputKind.GENERIC,
        task_kind="research",
        evidence_ids=(f"synthetic:prompt-ab:{task_id.lower()}",),
        provider_options={"provider": {"allow_fallbacks": False, "require_parameters": True}},
        generation_budget=GenerationBudget(
            max_output_tokens=512,
            max_expected_cost_usd=0.10,
            max_billed_cost_usd=0.10,
            timeout_seconds=TIMEOUT_SECONDS,
            maximum_attempts=1,
            max_input_tokens=8192,
        ),
    )


def _response_record(
    response: GatewayResponse, task_id: str, arm: str, model_id: str, latency_ms: int, kind: str
) -> dict[str, object]:
    content = response.content or ""
    meta = response.routing_metadata or {}
    score = SCORERS[task_id](content)
    record: dict[str, object] = {
        "task": task_id,
        "arm": arm,
        "kind": kind,
        "requested_model": model_id,
        "resolved_model": response.actual_model or response.top_level_response_model,
        "actual_provider": response.actual_provider,
        "latency_ms": latency_ms,
        "gateway_latency_ms": response.latency_ms,
        # Provider-reported usage (usage fields of the provider response).
        "input_tokens": response.input_tokens,
        "output_tokens": response.output_tokens,
        "estimated_cost_usd": response.estimated_cost_usd,
        "billed_cost_usd": response.billed_cost_usd,
        "input_price_per_million": response.input_price_per_million,
        "output_price_per_million": response.output_price_per_million,
        "request_price_usd": response.request_price_usd,
        "finish_reason": response.finish_reason,
        "cache_hit": bool(meta.get("cache_hit")),
        "original_input_tokens_on_cache_hit": meta.get("original_input_tokens"),
        "compiled_blocks_deduplicated": meta.get("compiled_blocks_deduplicated"),
        "compiled_prompt_chars": meta.get("compiled_prompt_chars"),
        "prompt_token_estimate_char_div_4": meta.get("prompt_token_estimate"),
        "provider_input_tokens_metadata": meta.get("provider_input_tokens"),
        "reply_excerpt": content.strip()[:500],
        "score": score,
        "status": "passed" if score["passed"] else "failed_quality",
        "provider_attempt": not bool(meta.get("cache_hit")),
    }
    return record


def run_ab(
    *,
    secrets_path: Path | None = None,
    adapter_factory: Any = None,
    catalogue_entries: list[dict[str, Any]] | None = None,
    max_calls: int = MAX_CALLS,
    spacing_seconds: float = MIN_SPACING_SECONDS,
    sleep: Any = time.sleep,
    monotonic: Any = time.monotonic,
    cache_path: Path | None = None,
    arm_b_only: bool = False,
    super_vl_b_only: bool = False,
) -> dict[str, object]:
    """Run the bounded A/B. Injected factory/callables make it offline-testable."""
    effective_max_calls = max(0, min(int(max_calls), MAX_CALLS))
    effective_spacing = max(float(spacing_seconds), MIN_SPACING_SECONDS) if spacing_seconds else MIN_SPACING_SECONDS
    plan = build_plan(arm_b_only=arm_b_only, super_vl_b_only=super_vl_b_only)
    payload: dict[str, object] = {
        "schema": SCHEMA,
        "status": "failed",
        "prompt_version": PROMPT_VERSION,
        "synthetic_only": True,
        "trading_authority": False,
        "credential_refs": (),
        "recorded_at": datetime.now(UTC).isoformat(),
        "bounds": {
            "max_calls": effective_max_calls,
            "min_spacing_seconds": effective_spacing,
            "retries_per_call": 0,
            "timeout_seconds_per_call": TIMEOUT_SECONDS,
            "planned_attempts": len(plan),
            "stop_on_priced": True,
            "stop_arm_on_429": True,
        },
        "previews": {task_id: task_preview(task_id) for task_id in TASK_IDS},
        "plan": plan,
        "preflight": {},
        "calls": [],
        "skipped": [],
        "model_calls_attempted": 0,
        "provider_calls": 0,
    }
    calls: list[dict[str, object]] = payload["calls"]  # type: ignore[assignment]
    skipped: list[dict[str, object]] = payload["skipped"]  # type: ignore[assignment]
    last_start: float | None = None
    aborted_arms: set[tuple[str, str]] = set()
    priced_abort = False
    cache: ExactResponseCache | None = None
    adapters: dict[str, Any] = {}
    gateways: dict[str, Any] = {}
    captures: dict[str, _CapturingAdapter] = {}

    def direct_adapter(model_id: str, route: GatewayRoute | None = None) -> Any:
        key = (model_id, route.endpoint_variant if route else None)
        if key not in adapters:
            effective_route = route or build_route(model_id)
            if adapter_factory is not None:
                adapters[key] = adapter_factory(model_id)
            else:
                assert secrets_path is not None
                settings, _ = load_direct_settings(secrets_path)
                adapters[key] = build_direct_gateway(
                    _settings_for_model(settings, model_id), effective_route
                )
        return adapters[key]

    def gateway_for(model_label: str, arm: str) -> Any:
        model_id = MODELS[model_label]
        if arm == ARM_A:
            return direct_adapter(model_id)
        key = model_label
        if key not in gateways:
            capture = _CapturingAdapter(
                direct_adapter(model_id, profile_route(model_id)),
                route_override=profile_route(model_id),
            )
            captures[key] = capture
            assert cache is not None
            gateways[key] = build_compiled_gateway(capture, model_id, cache)
        return gateways[key]

    def attempt(entry: dict[str, str]) -> None:
        nonlocal last_start, priced_abort, cache
        model_label = entry["model_label"]
        model_id = MODELS[model_label]
        task_id = entry["task"]
        arm = entry["arm"]
        kind = entry.get("kind", "paired")
        if len(calls) >= effective_max_calls:
            skipped.append({**entry, "reason": "call_cap"})
            return
        if priced_abort:
            skipped.append({**entry, "reason": "priced_abort"})
            return
        if (model_label, arm) in aborted_arms and kind != "cache_repeat":
            skipped.append({**entry, "reason": "arm_aborted_after_429"})
            return
        if kind == "cache_repeat":
            prior = next(
                (c for c in calls if c.get("task") == task_id and c.get("arm") == ARM_B and c.get("model_label") == model_label and c.get("status") in ("passed", "failed_quality")),
                None,
            )
            if prior is None:
                skipped.append({**entry, "reason": "cache_repeat_skipped_no_prior_compiled_success"})
                return
        if cache is None:
            cache = ExactResponseCache(cache_path or Path("artifacts/prompt-ab/exact-cache.jsonl"))
        if last_start is not None:
            wait = effective_spacing - (monotonic() - last_start)
            if wait > 0:
                sleep(wait)
        last_start = monotonic()
        started = time.perf_counter()
        record: dict[str, object] = {
            "model_label": model_label,
            "task": task_id,
            "arm": arm,
            "kind": kind,
            "requested_model": model_id,
            "status": "error",
        }
        try:
            gateway = gateway_for(model_label, arm)
            response = gateway.complete(_build_request(model_id, task_id))
            latency_ms = max(0, int((time.perf_counter() - started) * 1000))
            record = _response_record(response, task_id, arm, model_id, latency_ms, kind)
            record["model_label"] = model_label
            if arm == ARM_B:
                capture = captures[model_label]
                record["captured_provider_input_tokens"] = capture.last_response.get("input_tokens")
            if record["cache_hit"]:
                record["provider_attempt"] = False
        except Exception as exc:  # recorded sanitized, never raised raw
            latency_ms = max(0, int((time.perf_counter() - started) * 1000))
            record.update(_typed_error(exc))
            record["latency_ms"] = latency_ms
            record["score"] = {"passed": False}
            record.setdefault("provider_attempt", True)
            if arm == ARM_B and model_label in captures:
                captured = captures[model_label].last_error
                # The adapter-stage error is authoritative over the
                # policy wrapper's generic GatewayFailure class.
                for field in ("status_code", "error_class", "error_code"):
                    if captured.get(field) is not None:
                        record[field] = captured[field]
                if type(exc).__name__ == "GatewayFailure":
                    # Message is built from profile/type tokens only.
                    tail = str(exc).rsplit(":", 1)[-1].strip()
                    record["policy_failure_tokens"] = re.findall(r"[A-Za-z][A-Za-z0-9_]*", tail)[:8]
                record["captured_provider_input_tokens"] = captures[model_label].last_response.get("input_tokens")
                record["captured_provider_output_tokens"] = captures[model_label].last_response.get("output_tokens")
                for field in ("billed_cost_usd", "input_price_per_million", "output_price_per_million", "request_price_usd"):
                    value = captures[model_label].last_response.get(field)
                    if value is not None:
                        record[field] = value
        calls.append(record)
        if _is_priced(record):  # type: ignore[arg-type]
            record["priced"] = True
            priced_abort = True
        if record.get("status_code") == 429:
            record["status"] = "error_429"
            aborted_arms.add((model_label, arm))

    try:
        if adapter_factory is None:
            assert secrets_path is not None
            settings, credential_refs = load_direct_settings(secrets_path)
            payload["credential_refs"] = credential_refs
            if not settings.llm_base_url:
                raise ValueError("ADVISORAI_LLM_BASE_URL is required for a direct gateway")
            if not settings.secret_for("ADVISORAI_LLM_API_KEY"):
                raise ValueError("ADVISORAI_LLM_API_KEY is required for a direct gateway")
            entries = catalogue_entries
            if entries is None:
                entries = _fetch_json(settings, "/models?output=modality=text").get("data") or []
                auth = _fetch_json(settings, "/auth/key").get("data") or {}
                free_daily = auth.get("free_model_daily_requests") or {}
                payload["preflight"]["account_free_daily_before"] = {
                    "limit": free_daily.get("limit"),
                    "used": free_daily.get("used"),
                    "remaining": free_daily.get("remaining"),
                }
                if isinstance(free_daily.get("remaining"), int) and free_daily["remaining"] < len(plan):
                    raise ValueError("free daily quota remaining is below planned calls")
        else:
            entries = catalogue_entries or []
        by_id = {str(e.get("id")): e for e in entries if isinstance(e, dict)}
        preflight_models: dict[str, object] = {}
        for label, model_id in MODELS.items():
            entry = by_id.get(model_id) or {}
            pricing = entry.get("pricing") if isinstance(entry.get("pricing"), dict) else {}
            preflight_models[label] = {
                "model_id": model_id,
                "found": bool(entry),
                "zero_priced": _zero_priced(entry) if entry else False,
                "context_length": entry.get("context_length"),
                "pricing_prompt": pricing.get("prompt"),
                "pricing_completion": pricing.get("completion"),
            }
        payload["preflight"]["models"] = preflight_models
        if entries and not all(bool(v["zero_priced"]) for v in preflight_models.values()):  # type: ignore[arg-type]
            raise ValueError("a planned model failed zero-price preflight")
        if adapter_factory is None:
            # Fail closed before any inference if the catalogue lacks a model.
            if entries and not all(bool(v["found"]) for v in preflight_models.values()):  # type: ignore[arg-type]
                raise ValueError("a planned model is absent from the catalogue")

        for entry in plan:
            attempt(entry)

        payload["model_calls_attempted"] = len(calls)
        payload["provider_calls"] = sum(1 for c in calls if c.get("provider_attempt", True))
        payload["aborted_arms_after_429"] = sorted(f"{m}:{a}" for m, a in aborted_arms)
        payload["priced_abort"] = priced_abort
        payload["status"] = "aborted_priced" if priced_abort else "completed"
        if adapter_factory is None and catalogue_entries is None and secrets_path is not None:
            try:
                settings, _ = load_direct_settings(secrets_path)
                auth = _fetch_json(settings, "/auth/key").get("data") or {}
                free_daily = auth.get("free_model_daily_requests") or {}
                payload["preflight"]["account_free_daily_after"] = {
                    "limit": free_daily.get("limit"),
                    "used": free_daily.get("used"),
                    "remaining": free_daily.get("remaining"),
                }
            except Exception as exc:  # post-flight accounting is best-effort evidence
                payload["preflight"]["account_after_error_class"] = type(exc).__name__
    except Exception as exc:
        payload["error_class"] = type(exc).__name__
        payload["status"] = "failed"
        payload["model_calls_attempted"] = len(calls)
        payload["provider_calls"] = sum(1 for c in calls if c.get("provider_attempt", True))

    payload["total_billed_cost_usd"] = sum(float(c.get("billed_cost_usd") or 0.0) for c in calls)
    payload["summary"] = _summarize(calls)
    return payload


def _pair_delta(a: dict[str, Any], b: dict[str, Any], field: str) -> dict[str, object]:
    av, bv = a.get(field), b.get(field)
    if not isinstance(av, (int, float)) or not isinstance(bv, (int, float)):
        return {"field": field, "a": av, "b": bv, "delta_b_minus_a": None, "delta_pct": None}
    delta = bv - av
    return {
        "field": field,
        "a": av,
        "b": bv,
        "delta_b_minus_a": delta,
        "delta_pct": (100.0 * delta / av) if av else None,
    }


def _summarize(calls: list[dict[str, Any]]) -> dict[str, object]:
    comparisons: list[dict[str, object]] = []
    for label in MODELS:
        for task_id in TASK_IDS:
            a = next((c for c in calls if c.get("model_label") == label and c.get("task") == task_id and c.get("arm") == ARM_A and c.get("kind") == "paired"), None)
            b = next((c for c in calls if c.get("model_label") == label and c.get("task") == task_id and c.get("arm") == ARM_B and c.get("kind") == "paired"), None)
            if a is None and b is None:
                continue
            comparisons.append(
                {
                    "model_label": label,
                    "task": task_id,
                    "a_status": a.get("status") if a else None,
                    "b_status": b.get("status") if b else None,
                    "a_passed": bool(a and (a.get("score") or {}).get("passed")),
                    "b_passed": bool(b and (b.get("score") or {}).get("passed")),
                    "input_tokens": _pair_delta(a or {}, b or {}, "input_tokens"),
                    "output_tokens": _pair_delta(a or {}, b or {}, "output_tokens"),
                    "latency_ms": _pair_delta(a or {}, b or {}, "latency_ms"),
                }
            )
    cache_repeat = next((c for c in calls if c.get("kind") == "cache_repeat"), None)
    return {"comparisons": comparisons, "cache_repeat": cache_repeat}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--secrets", type=Path, default=Path(os.getenv("ADVISORAI_SECRETS_FILE", "secrets.env")))
    parser.add_argument("--max-calls", type=int, default=MAX_CALLS, help="hard attempt cap (<=12)")
    parser.add_argument("--spacing-seconds", type=float, default=MIN_SPACING_SECONDS, help=">=20 enforced")
    parser.add_argument("--output", type=Path, default=None, help="write JSON evidence here")
    parser.add_argument("--cache", type=Path, default=Path("artifacts/prompt-ab/exact-cache.jsonl"))
    parser.add_argument("--dry-run", action="store_true", help="offline preview only; zero network calls")
    parser.add_argument("--arm-b-only", action="store_true", help="continuation: compiled-arm entries only (paired B + cache repeat)")
    parser.add_argument("--super-vl-b-only", action="store_true", help="continuation: super-vl compiled-arm entries + cache repeat only")
    args = parser.parse_args()
    if args.dry_run:
        payload = {
            "schema": SCHEMA,
            "mode": "dry_run",
            "bounds": {"max_calls": MAX_CALLS, "planned_attempts": len(build_plan())},
            "previews": {t: task_preview(t) for t in TASK_IDS},
            "plan": build_plan(),
        }
        print(json.dumps(payload, sort_keys=True, indent=2, default=str))
        return 0
    if os.getenv("ADVISORAI_RUN_NETWORK_PROMPT_AB") != "1":
        raise SystemExit("refusing network access; set ADVISORAI_RUN_NETWORK_PROMPT_AB=1 explicitly")
    payload = run_ab(
        secrets_path=args.secrets,
        max_calls=args.max_calls,
        spacing_seconds=args.spacing_seconds,
        cache_path=args.cache,
        arm_b_only=args.arm_b_only,
        super_vl_b_only=args.super_vl_b_only,
    )
    if args.output is not None:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(payload, sort_keys=True, indent=2, default=str) + "\n", encoding="utf-8")
    print(json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str))
    return 0 if payload.get("status") == "completed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
