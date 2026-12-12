"""Tier routing (L0-L6), privacy/quota gates, and Gemini adapter tests.

All transports are fakes: no network, no real credentials (synthetic keys
only through fake resolvers/clients).
"""

from __future__ import annotations

import json
from datetime import UTC, datetime

import pytest

from advisorai.config.secrets import CredentialResolver, CredentialScopeError
from advisorai.gateway import (
    GEMINI_FLASH_QUOTA,
    GEMMA31_QUOTA,
    DailyRequestBudget,
    FreeFirstGatewayAdapter,
    GatewayPolicyConfig,
    GeminiGatewayAdapter,
    GeminiTransportError,
    PerModelCircuitBreaker,
    PolicyGateway,
    ProviderRoutePolicy,
    ProviderTerms,
    RequestClassification,
    RouteProfile,
    RouteQuotaConfig,
    TierLevel,
    TierRoute,
    TierRouter,
    TierRouterError,
    classify_request,
)
from advisorai.gateway.adapters import TypedGatewayAdapter
from advisorai.integrations.http import HttpClientConfig, SafeHttpClient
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
    GatewayTool,
    GenerationBudget,
    RouteTier,
)

NOW = datetime(2026, 12, 11, 12, 0, tzinfo=UTC)
TEMPLATE = GatewayRoute(
    provider="template",
    model="template/model",
    gateway="template",
    endpoint_variant="template-endpoint",
)


def make_route(model: str, *, provider: str = "fake", gateway: str = "fake") -> GatewayRoute:
    return GatewayRoute(
        provider=provider,
        model=model,
        gateway=gateway,
        endpoint_variant="endpoint",
        retention_policy="provider-terms",
        training_policy="public-only-contract",
        terms_verified=True,
        terms_reference="contract:public-v1",
    )


def make_request(route: GatewayRoute | None = None, **updates: object) -> GatewayRequest:
    values: dict[str, object] = {
        "route": route or TEMPLATE,
        "messages": (GatewayMessage(role="user", content="summarize this public article"),),
        "prompt_version": "tier-router-test-v1",
        "task_kind": "summarize",
        "privacy_class": "non_secret",
        "data_class": GatewayDataClass.PUBLIC,
    }
    values.update(updates)
    return GatewayRequest(**values)  # type: ignore[arg-type]


class FakeClock:
    def __init__(self, start: float = 1000.0) -> None:
        self.now = start
        self.sleeps: list[float] = []

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(float(seconds))
        self.now += float(seconds)


class Fake500(RuntimeError):
    status_code = 500


class FakeDelegate:
    def __init__(
        self,
        route: GatewayRoute,
        *,
        name: str = "fake",
        failures: int = 0,
        zero_price_verified: bool = True,
        paid_capability: bool = False,
    ) -> None:
        self.route = route
        self.name = name
        self.calls: list[str] = []
        self._failures = failures
        # Test-double attestation (simulates a catalogue-verified delegate);
        # override per-test to probe the unverified/paid gates.
        self.zero_price_verified = zero_price_verified
        self.paid_capability = paid_capability

    def complete(self, request: GatewayRequest) -> GatewayResponse:
        self.calls.append(request.route.model)
        if self._failures > 0:
            self._failures -= 1
            raise Fake500("provider down")
        typed = {"ok": True} if request.invocation_mode is GatewayInvocationMode.STRUCTURED_OUTPUT else None
        return GatewayResponse(
            request_id=request.request_id,
            route=request.route,
            requested_route=request.route,
            content="delegate ok",
            typed_payload=typed,
            invocation_mode=request.invocation_mode,
            latency_ms=1,
            input_tokens=3,
            output_tokens=2,
            estimated_cost_usd=0,
            billed_cost_usd=0,
            input_price_per_million=0,
            output_price_per_million=0,
            request_price_usd=0,
            actual_provider=request.route.provider,
            actual_model=request.route.model,
            actual_gateway=request.route.gateway,
            actual_endpoint_variant=request.route.endpoint_variant or "endpoint",
            output_kind=request.output_kind,
        )


def gemma_route() -> GatewayRoute:
    return make_route("gemma-4-31b-it", provider="google", gateway="gemini")


# ---------------------------------------------------------------------------
# Classification rules
# ---------------------------------------------------------------------------


def test_classification_defaults_to_l1_for_short_public_task():
    c = classify_request(make_request())
    assert c.min_tier is TierLevel.L1
    assert c.privacy_class == "public"
    assert c.needs_tools is False
    assert c.structured is True
    assert c.est_input_tokens >= 1
    assert c.deadline_seconds == 30.0


def test_classification_l0_for_deterministic_task():
    c = classify_request(make_request(task_kind="deterministic"))
    assert c.min_tier is TierLevel.L0


def test_classification_long_context_raises_to_l2_and_l4():
    long_text = "word " * 4000  # ~20000 chars -> ~5000 tokens? use counter below
    request = make_request(
        messages=(GatewayMessage(role="user", content=long_text),),
    )
    assert classify_request(request, token_counter=lambda _t: 9000).min_tier is TierLevel.L2
    assert classify_request(request, token_counter=lambda _t: 40000).min_tier is TierLevel.L4


def test_classification_research_and_tools_raise_to_l3():
    assert classify_request(make_request(task_kind="research")).min_tier is TierLevel.L3
    tool = GatewayTool(name="read_evidence", input_schema_version="v1", output_schema_version="v1")
    request = make_request(
        tools=(tool,),
        invocation_mode=GatewayInvocationMode.TOOL_OPTIONAL,
    )
    c = classify_request(request)
    assert c.min_tier is TierLevel.L3
    assert c.needs_tools is True


def test_classification_risk_rules_raise_to_l4_l5_l6():
    low = classify_request(make_request(confidence=0.3))
    assert low.min_tier is TierLevel.L4
    conflict = classify_request(make_request(conflicting_evidence=True))
    assert conflict.min_tier is TierLevel.L4
    portfolio = classify_request(make_request(decision_impact=DecisionImpact.PORTFOLIO_INFLUENCING))
    assert portfolio.min_tier is TierLevel.L4
    execution = classify_request(make_request(decision_impact=DecisionImpact.EXECUTION))
    assert execution.min_tier is TierLevel.L5
    worst = classify_request(
        make_request(decision_impact=DecisionImpact.EXECUTION, conflicting_evidence=True)
    )
    assert worst.min_tier is TierLevel.L6


def test_classification_explicit_floor_raises_never_lowers():
    c = classify_request(make_request(task_kind="deterministic", min_tier="L4"))
    assert c.min_tier is TierLevel.L4
    c2 = classify_request(make_request(min_tier="L2"), min_tier=TierLevel.L5)
    assert c2.min_tier is TierLevel.L5


def test_gateway_request_rejects_unknown_min_tier():
    with pytest.raises(ValueError, match="L0-L6"):
        make_request(min_tier="L9")


def test_classification_privacy_defaults_restricted_when_unset():
    # No explicit privacy_class, unclassified data -> restricted (tiered path).
    request = GatewayRequest(
        route=TEMPLATE,
        messages=(GatewayMessage(role="user", content="hello"),),
        prompt_version="v1",
        task_kind="summarize",
    )
    assert classify_request(request).privacy_class == "restricted"
    explicit = make_request(privacy_class="restricted")
    assert classify_request(explicit).privacy_class == "restricted"
    confidential = make_request(data_class=GatewayDataClass.CONFIDENTIAL)
    assert classify_request(confidential).privacy_class == "restricted"
    unknown = make_request(privacy_class="something_else")
    assert classify_request(unknown).privacy_class == "restricted"


# ---------------------------------------------------------------------------
# Tier selection L0-L6
# ---------------------------------------------------------------------------


def test_l0_uses_local_handler_only_and_never_llm_delegate():
    llm = FakeDelegate(make_route("gemma-4-31b-it"))
    seen: list[str] = []

    def handler(request: GatewayRequest) -> dict[str, object]:
        seen.append(request.task_kind)
        return {"content": "local", "typed_payload": {"route": "local"}}

    router = TierRouter(
        delegates={TierLevel.L1: llm},
        route=TEMPLATE,
        local_handlers={"deterministic": handler},
    )
    response = router.complete(make_request(task_kind="deterministic"))
    assert response.content == "local"
    assert response.routing_metadata["tier"] == "L0"
    assert seen == ["deterministic"]
    assert llm.calls == []


def test_l0_without_handler_fails_closed():
    llm = FakeDelegate(make_route("gemma-4-31b-it"))
    router = TierRouter(delegates={TierLevel.L1: llm}, route=TEMPLATE)
    with pytest.raises(TierRouterError) as excinfo:
        router.complete(make_request(task_kind="deterministic"))
    assert excinfo.value.reason == "no_local_handler"
    assert llm.calls == []


@pytest.mark.parametrize(
    ("tier", "model"),
    [
        ("L1", "gemma-4-31b-it"),
        ("L2", "gemma-4-31b-it"),
        ("L3", "gemini-2.5-flash"),
        ("L4", "vendor/capable"),
        ("L5", "vendor/paid"),
        ("L6", "vendor/paid-max"),
    ],
)
def test_tier_selection_dispatches_matching_delegate(tier: str, model: str):
    is_paid_tier = tier in {"L5", "L6"}
    delegate = FakeDelegate(
        make_route(model),
        zero_price_verified=not is_paid_tier,
        paid_capability=is_paid_tier,
    )
    router = TierRouter(
        delegates={TierLevel(tier): delegate},
        route=TEMPLATE,
        budget_approved=True,
    )
    response = router.complete(make_request(min_tier=tier))
    assert delegate.calls == [model]
    assert response.routing_metadata["tier"] == tier


def test_l1_long_context_classifies_up_and_skips_gemma_short_route():
    gemma = FakeDelegate(gemma_route())
    bigger = FakeDelegate(make_route("gemini-2.5-flash"))
    router = TierRouter(
        delegates={TierLevel.L1: gemma, TierLevel.L2: bigger},
        route=TEMPLATE,
    )
    request = make_request(
        messages=(GatewayMessage(role="user", content="x " * 20000),),
        min_tier="L1",
    )
    response = router.complete(request)
    assert gemma.calls == []
    assert bigger.calls == ["gemini-2.5-flash"]
    assert response.routing_metadata["tier"] == "L2"


def test_paid_tiers_fail_closed_without_budget_approval():
    paid = FakeDelegate(
        make_route("vendor/paid"), zero_price_verified=False, paid_capability=True
    )
    router = TierRouter(
        delegates={TierLevel.L5: TierRoute(paid, paid=True)},
        route=TEMPLATE,
        budget_approved=False,
    )
    with pytest.raises(TierRouterError) as excinfo:
        router.complete(make_request(min_tier="L5"))
    assert excinfo.value.reason == "paid_not_budget_approved"
    assert paid.calls == []


def test_paid_capable_delegate_below_l5_blocked_without_zero_attestation():
    paid = FakeDelegate(
        make_route("vendor/paid"), zero_price_verified=False, paid_capability=True
    )
    router = TierRouter(
        delegates={TierLevel.L3: TierRoute(paid, paid=True)},
        route=TEMPLATE,
        budget_approved=True,
    )
    with pytest.raises(TierRouterError) as excinfo:
        router.complete(make_request(min_tier="L3"))
    assert excinfo.value.reason == "zero_price_unverified"
    assert paid.calls == []


# ---------------------------------------------------------------------------
# Privacy gate
# ---------------------------------------------------------------------------


def test_restricted_never_dispatched_to_public_delegates():
    delegate = FakeDelegate(gemma_route())
    router = TierRouter(delegates={TierLevel.L1: delegate}, route=TEMPLATE)
    with pytest.raises(TierRouterError) as excinfo:
        router.complete(make_request(privacy_class="restricted"))
    assert excinfo.value.reason == "privacy_restricted"
    assert delegate.calls == []


def test_restricted_unset_privacy_fails_closed_on_tiered_router():
    delegate = FakeDelegate(gemma_route())
    router = TierRouter(delegates={TierLevel.L1: delegate}, route=TEMPLATE)
    request = GatewayRequest(
        route=TEMPLATE,
        messages=(GatewayMessage(role="user", content="hello"),),
        prompt_version="v1",
        task_kind="summarize",
    )
    with pytest.raises(TierRouterError) as excinfo:
        router.complete(request)
    assert excinfo.value.reason == "privacy_restricted"
    assert delegate.calls == []


def test_restricted_served_only_by_explicit_private_delegate():
    public = FakeDelegate(gemma_route(), name="public")
    private = FakeDelegate(make_route("vendor/private", provider="private"), name="private")
    router = TierRouter(
        delegates={TierLevel.L1: [public], TierLevel.L3: [TierRoute(private, privacy="private")]},
        route=TEMPLATE,
    )
    response = router.complete(make_request(privacy_class="restricted"))
    assert public.calls == []
    assert private.calls == ["vendor/private"]
    assert response.routing_metadata["privacy_class"] == "restricted"


def test_restricted_local_l0_still_allowed():
    router = TierRouter(
        route=TEMPLATE,
        local_handlers={"deterministic": lambda req: {"content": "local", "typed_payload": {}}},
    )
    response = router.complete(
        make_request(task_kind="deterministic", privacy_class="restricted")
    )
    assert response.content == "local"


# ---------------------------------------------------------------------------
# Quota scheduling
# ---------------------------------------------------------------------------


def test_quota_config_defaults_are_config_values():
    assert GEMMA31_QUOTA.requests_per_day == 14400
    assert GEMMA31_QUOTA.tokens_per_minute == 16000
    assert GEMMA31_QUOTA.requests_per_minute == 10.0
    assert GEMINI_FLASH_QUOTA.requests_per_day == 500


def test_rpm_exhaustion_skips_by_deadline_without_sleeping():
    clock = FakeClock()
    delegate = FakeDelegate(gemma_route())
    quiet = RouteQuotaConfig(requests_per_minute=1.0)
    router = TierRouter(
        delegates={TierLevel.L1: TierRoute(delegate, quota=quiet)},
        route=TEMPLATE,
        clock=clock,
        sleeper=clock.sleep,
    )
    router.complete(make_request())
    with pytest.raises(TierRouterError) as excinfo:
        router.complete(make_request())
    assert delegate.calls == ["gemma-4-31b-it"]  # second call never dispatched
    assert clock.sleeps == []  # wait (60s) exceeds 30s deadline: skip, no queue
    attempts = excinfo.value.attempt_metadata
    assert attempts and attempts[0]["reason"] == "quota_exhausted"


def test_tpm_exceeding_single_request_skips_to_next_delegate():
    small = FakeDelegate(gemma_route(), name="small")
    other = FakeDelegate(make_route("other/model"), name="other")
    router = TierRouter(
        delegates={
            TierLevel.L2: [
                TierRoute(small, quota=RouteQuotaConfig(tokens_per_minute=5)),
                other,
            ]
        },
        route=TEMPLATE,
    )
    response = router.complete(make_request(min_tier="L2"))
    assert small.calls == []
    assert other.calls == ["other/model"]
    assert response.attempt_metadata[0]["reason"] == "token_exceeds_tpm_limit"


def test_l2_choice_by_quota_moves_to_second_delegate():
    first = FakeDelegate(gemma_route(), name="first")
    second = FakeDelegate(make_route("meta/muse-ember-1.1:free"), name="second")
    router = TierRouter(
        delegates={
            TierLevel.L2: [
                TierRoute(first, quota=RouteQuotaConfig(requests_per_day=1)),
                second,
            ]
        },
        route=TEMPLATE,
    )
    router.complete(make_request(min_tier="L2"))
    response = router.complete(make_request(min_tier="L2"))
    assert first.calls == ["gemma-4-31b-it"]
    assert second.calls == ["meta/muse-ember-1.1:free"]
    assert response.routing_metadata["tier"] == "L2"


def test_daily_budget_file_backed_shared_counter(tmp_path):
    path = tmp_path / "quota-day.json"
    shared = DailyRequestBudget(1, path=path, wall_clock=lambda: NOW)
    delegate = FakeDelegate(gemma_route())
    router = TierRouter(
        delegates={
            TierLevel.L1: TierRoute(
                delegate, quota=RouteQuotaConfig(requests_per_day=1, daily_budget=shared)
            )
        },
        route=TEMPLATE,
    )
    router.complete(make_request())
    assert shared.count() == 1
    # A fresh budget object over the same file sees the consumed slot.
    assert DailyRequestBudget(1, path=path, wall_clock=lambda: NOW).count() == 1
    with pytest.raises(TierRouterError) as excinfo:
        router.complete(make_request())
    assert excinfo.value.attempt_metadata[0]["reason"] == "daily_quota_exhausted"
    assert delegate.calls == ["gemma-4-31b-it"]


def test_gemma_default_tpm_applies_to_gemma_route():
    delegate = FakeDelegate(gemma_route())
    router = TierRouter(delegates={TierLevel.L1: delegate}, route=TEMPLATE)
    # 70000 chars -> ~17500 est tokens > default Gemma TPM 16000 (CONFIG).
    request = make_request(messages=(GatewayMessage(role="user", content="x " * 35000),))
    with pytest.raises(TierRouterError):
        router.complete(request)
    assert delegate.calls == []


def test_circuit_breaker_opens_and_skips_failing_delegate():
    clock = FakeClock()
    breaker = PerModelCircuitBreaker(1, cooldown_seconds=1000.0, clock=clock)
    bad = FakeDelegate(make_route("bad/model"), name="bad", failures=10)
    good = FakeDelegate(make_route("good/model"), name="good")
    router = TierRouter(
        delegates={TierLevel.L1: [bad, good]},
        route=TEMPLATE,
        circuit_breaker=breaker,
    )
    router.complete(make_request())
    response = router.complete(make_request())
    assert bad.calls == ["bad/model"]  # only the first (probe) attempt
    assert good.calls == ["good/model", "good/model"]
    assert response.attempt_metadata[0]["reason"] == "circuit_open"


def test_provider_failure_does_not_escalate_to_paid_tier():
    bad = FakeDelegate(make_route("bad/model"), name="bad", failures=3)
    paid = FakeDelegate(make_route("vendor/paid"), name="paid")
    router = TierRouter(
        delegates={
            TierLevel.L3: [bad],
            TierLevel.L5: [TierRoute(paid, paid=True)],
        },
        route=TEMPLATE,
        budget_approved=True,
    )
    with pytest.raises(TierRouterError) as excinfo:
        router.complete(make_request(task_kind="research"))
    assert excinfo.value.reason == "delegate_failed"
    assert paid.calls == []


# ---------------------------------------------------------------------------
# Gemini adapter (fake transport, no network)
# ---------------------------------------------------------------------------


class FakeGeminiTransport:
    def __init__(self, status: int = 200, body: dict | None = None, headers: tuple = ()) -> None:
        self.status = status
        self.body = body or {}
        self.headers = headers
        self.calls: list[dict] = []

    def __call__(self, url, payload, headers, timeout):
        self.calls.append(
            {"url": url, "payload": payload, "headers": dict(headers), "timeout": timeout}
        )
        return self.status, self.body, self.headers


def gemini_body(text: str = "hello", finish: str = "STOP") -> dict:
    return {
        "candidates": [
            {"content": {"parts": [{"text": text}]}, "finishReason": finish}
        ],
        "usageMetadata": {"promptTokenCount": 11, "candidatesTokenCount": 4},
        "modelResponseId": "resp-1",
    }


def gemini_adapter(transport: FakeGeminiTransport, **kw) -> GeminiGatewayAdapter:
    return GeminiGatewayAdapter(
        gemma_route(), transport=transport, api_key="synthetic-test-key", **kw
    )


def test_gemini_text_request_shape_and_response_mapping():
    transport = FakeGeminiTransport(
        body=gemini_body("sunny skies"),
        headers=(("X-RateLimit-Limit", "100"), ("X-RateLimit-Remaining", "99")),
    )
    adapter = gemini_adapter(transport)
    request = make_request(
        route=gemma_route(),
        messages=(
            GatewayMessage(role="system", content="be terse"),
            GatewayMessage(role="user", content="weather?"),
        ),
        invocation_mode=GatewayInvocationMode.TEXT,
        output_kind=GatewayOutputKind.GENERIC,
    )
    response = adapter.complete(request)
    assert response.content == "sunny skies"
    assert response.finish_reason == "stop"
    assert response.input_tokens == 11 and response.output_tokens == 4
    assert response.provider_request_id == "resp-1"
    call = transport.calls[0]
    assert call["url"].endswith("/models/gemma-4-31b-it:generateContent")
    assert "synthetic-test-key" not in call["url"]
    assert call["headers"]["x-goog-api-key"] == "synthetic-test-key"
    assert call["payload"]["systemInstruction"] == {"parts": [{"text": "be terse"}]}
    assert call["payload"]["contents"] == [
        {"role": "user", "parts": [{"text": "weather?"}]}
    ]
    assert "responseSchema" not in call["payload"]["generationConfig"]
    assert response.routing_metadata["x_ratelimit_limit"] == 100
    assert adapter.last_quota_metadata["x_ratelimit_remaining"] == 99


def test_gemini_structured_uses_response_schema_and_validates():
    transport = FakeGeminiTransport(body=gemini_body(json.dumps({"claims": [{"text": "sky blue"}]})))
    adapter = gemini_adapter(transport)
    request = make_request(
        route=gemma_route(),
        output_kind=GatewayOutputKind.CLAIM_LIST,
    )
    response = adapter.complete(request)
    config = transport.calls[0]["payload"]["generationConfig"]
    assert config["responseMimeType"] == "application/json"
    assert "responseSchema" in config
    assert response.typed_payload == {"claims": [{"text": "sky blue", "confidence": None, "evidence_ids": []}]}


def test_gemini_finish_reason_mapping_max_tokens():
    transport = FakeGeminiTransport(body=gemini_body("partial", finish="MAX_TOKENS"))
    adapter = gemini_adapter(transport)
    request = make_request(
        route=gemma_route(),
        invocation_mode=GatewayInvocationMode.TEXT,
    )
    assert adapter.complete(request).finish_reason == "length"


def test_gemini_429_is_sanitized_and_quota_captured():
    transport = FakeGeminiTransport(
        status=429,
        body={"error": {"message": "synthetic-test-key leaked detail"}},
        headers=(("X-RateLimit-Remaining", "0"), ("Retry-After", "12")),
    )
    adapter = gemini_adapter(transport)
    with pytest.raises(GeminiTransportError) as excinfo:
        adapter.complete(make_request(route=gemma_route()))
    exc = excinfo.value
    assert exc.status_code == 429
    assert exc.retryable is True
    assert exc.failure_metadata["error_type"] == "quota_exhausted"
    assert exc.failure_metadata["x_ratelimit_remaining"] == 0
    assert exc.failure_metadata["retry_after_seconds"] == 12.0
    assert "synthetic-test-key" not in str(exc)
    assert transport.calls[0]["url"].find("synthetic-test-key") == -1


def test_gemini_tool_mode_fails_closed_without_dispatch():
    transport = FakeGeminiTransport(body=gemini_body())
    adapter = gemini_adapter(transport)
    tool = GatewayTool(name="read_evidence", input_schema_version="v1", output_schema_version="v1")
    request = make_request(
        route=gemma_route(),
        tools=(tool,),
        invocation_mode=GatewayInvocationMode.TOOL_OPTIONAL,
    )
    with pytest.raises(GeminiTransportError) as excinfo:
        adapter.complete(request)
    assert excinfo.value.failure_metadata["error_type"] == "unsupported_invocation_mode"
    assert transport.calls == []


def test_gemini_requires_key_and_exactly_one_transport():
    with pytest.raises(ValueError, match="API key"):
        GeminiGatewayAdapter(gemma_route(), transport=FakeGeminiTransport(), api_key=" ")
    with pytest.raises(ValueError, match="exactly one"):
        GeminiGatewayAdapter(gemma_route(), api_key="k")


def test_gemini_from_resolver_by_name_and_scope():
    resolver = CredentialResolver.from_mapping({"GEMINI_API_KEY": "synthetic-test-key"})

    class FakeClient:
        def __init__(self) -> None:
            self.calls: list[dict] = []

        def post_json(self, url, payload, *, headers=None, max_retries=None, timeout_seconds=None):
            self.calls.append({"url": url, "headers": headers})

            class Resp:
                status_code = 200
                body = json.dumps(gemini_body("via client")).encode()
                headers = (("X-RateLimit-Limit", "10"),)

            return Resp()

    client = FakeClient()
    adapter = GeminiGatewayAdapter.from_resolver(gemma_route(), resolver, client=client)
    response = adapter.complete(
        make_request(route=gemma_route(), invocation_mode=GatewayInvocationMode.TEXT)
    )
    assert response.content == "via client"
    assert client.calls[0]["headers"]["x-goog-api-key"] == "synthetic-test-key"

    missing = CredentialResolver.from_mapping({})
    with pytest.raises(ValueError, match="not populated"):
        GeminiGatewayAdapter.from_resolver(gemma_route(), missing, client=client)
    with pytest.raises(CredentialScopeError):
        GeminiGatewayAdapter.from_resolver(
            gemma_route(), resolver, client=client, credential_name="EIA_API_KEY"
        )


def test_gemini_over_safe_http_client_fake_requester():
    captured: dict = {}

    def requester(method, url, headers, body, timeout):
        captured.update(method=method, url=url, headers=headers)
        return 200, json.dumps(gemini_body("over http")).encode(), (("X-RateLimit-Limit", "5"),)

    client = SafeHttpClient(
        HttpClientConfig(allowed_hosts=("generativelanguage.googleapis.com",)),
        requester=requester,
    )
    adapter = GeminiGatewayAdapter(
        gemma_route(), client=client, api_key="synthetic-test-key"
    )
    response = adapter.complete(
        make_request(route=gemma_route(), invocation_mode=GatewayInvocationMode.TEXT)
    )
    assert response.content == "over http"
    assert captured["headers"]["x-goog-api-key"] == "synthetic-test-key"
    assert "synthetic-test-key" not in captured["url"]


# ---------------------------------------------------------------------------
# RouteProfile tiered + PolicyGateway integration
# ---------------------------------------------------------------------------


def _tiered_policy_gateway():
    route = make_route("gemma-4-31b-it", provider="google", gateway="gemini")

    def transport(request: GatewayRequest) -> dict[str, object]:
        return {
            "content": "tiered ok",
            "typed_payload": {"ok": True},
            "actual_provider": request.route.provider,
            "actual_model": request.route.model,
            "actual_gateway": request.route.gateway,
            "actual_endpoint_variant": request.route.endpoint_variant or "endpoint",
            "finish_reason": "stop",
            "input_tokens": 3,
            "output_tokens": 2,
            "estimated_cost_usd": 0,
            "billed_cost_usd": 0,
            "input_price_per_million": 0,
            "output_price_per_million": 0,
            "request_price_usd": 0,
        }

    delegate = TypedGatewayAdapter("gemini", route, transport, is_remote=True)
    router = TierRouter(
        delegates={TierLevel.L1: TierRoute(delegate, zero_price_verified=True)},
        route=route,
    )
    contributor_terms = ProviderTerms.from_route(
        route, tier=GatewayTier.CONTRIBUTOR, allowed_data_classes=(GatewayDataClass.PUBLIC,)
    )
    private_route = GatewayRoute(
        provider="private-provider",
        model="private-v1",
        gateway="private-direct",
        endpoint_variant="private-endpoint",
        retention_policy="zero",
        training_policy="no_training_zdr",
        terms_verified=True,
        terms_reference="contract:private-v1",
    )
    private_terms = ProviderTerms.from_route(
        private_route,
        tier=GatewayTier.PRIVATE,
        allowed_data_classes=(GatewayDataClass.PUBLIC, GatewayDataClass.CONFIDENTIAL),
    )
    policy = ProviderRoutePolicy(
        route_tier=RouteTier.CONTRIBUTOR_PUBLIC,
        data_collection="deny",
        allow_fallbacks=True,
        require_parameters=True,
        max_prompt_price=0,
        max_completion_price=0,
        max_request_price=0,
        actual_identity_mode="dynamic",
        reproducible=False,
    )
    config = GatewayPolicyConfig(
        contributor_terms=contributor_terms,
        private_terms=private_terms,
        route_order=("tiered",),
    )
    profile = RouteProfile(
        "tiered",
        RouteTier.CONTRIBUTOR_PUBLIC,
        router,
        policy,
        contributor_terms,
        preference="tiered",
    )
    return PolicyGateway(config=config, profiles=(profile,)), route


def test_policy_gateway_tiered_profile_dispatches():
    gateway, route = _tiered_policy_gateway()
    response = gateway.complete(make_request(route=route))
    assert response.content == "tiered ok"
    assert response.route_tier is RouteTier.CONTRIBUTOR_PUBLIC
    assert response.routing_metadata["tier"] == "L1"


def test_route_profile_tiered_rejects_non_tier_router():
    route = make_route("gemma-4-31b-it")
    terms = ProviderTerms.from_route(
        route, tier=GatewayTier.CONTRIBUTOR, allowed_data_classes=(GatewayDataClass.PUBLIC,)
    )
    policy = ProviderRoutePolicy(
        route_tier=RouteTier.CONTRIBUTOR_PUBLIC,
        data_collection="deny",
        allow_fallbacks=True,
        actual_identity_mode="dynamic",
        reproducible=False,
    )
    adapter = TypedGatewayAdapter("x", route, lambda request: {"content": "x"})
    with pytest.raises(ValueError, match="tiered"):
        RouteProfile(
            "bad",
            RouteTier.CONTRIBUTOR_PUBLIC,
            adapter,
            policy,
            terms,
            preference="tiered",
        )


def test_default_profile_preference_unchanged():
    route = make_route("m")
    terms = ProviderTerms.from_route(
        route, tier=GatewayTier.CONTRIBUTOR, allowed_data_classes=(GatewayDataClass.PUBLIC,)
    )
    policy = ProviderRoutePolicy(
        route_tier=RouteTier.CONTRIBUTOR_PUBLIC,
        data_collection="deny",
        allow_fallbacks=True,
        actual_identity_mode="dynamic",
        reproducible=False,
    )
    adapter = TypedGatewayAdapter("x", route, lambda request: {"content": "x"})
    profile = RouteProfile("plain", RouteTier.CONTRIBUTOR_PUBLIC, adapter, policy, terms)
    assert profile.preference == "default"


def test_classification_type_shape():
    c = classify_request(make_request())
    assert isinstance(c, RequestClassification)
    assert (c.task_category, c.needs_tools, c.structured) == ("summarize", False, True)



# ---------------------------------------------------------------------------
# Reviewer probes: price attestation, exception chains, quota-wait deadline
# ---------------------------------------------------------------------------


def _assert_no_chain(exc: BaseException, *secrets: str) -> None:
    seen: list[BaseException] = []
    current: BaseException | None = exc
    while current is not None and current not in seen:
        seen.append(current)
        current = current.__cause__ or current.__context__
    assert len(seen) == 1, f"exception chain leaked: {seen!r}"
    assert exc.__cause__ is None
    assert exc.__context__ is None
    for secret in secrets:
        assert secret not in str(exc)


class ScriptedGeminiTransport:
    """Returns queued (status, body, headers) per call; records URLs."""

    def __init__(self, script: list[tuple[int, dict, tuple]] = ()) -> None:
        self.script = list(script)
        self.calls: list[dict] = []

    def __call__(self, url, payload, headers, timeout):
        self.calls.append({"url": url, "payload": payload, "headers": dict(headers)})
        status, body, hdrs = self.script.pop(0)
        return status, body, hdrs


def test_bare_priced_gemini_at_l3_blocked_without_zero_attestation():
    transport = FakeGeminiTransport(body=gemini_body("priced"))
    adapter = GeminiGatewayAdapter(
        make_route("gemini-2.5-flash", provider="google", gateway="gemini"),
        transport=transport,
        api_key="synthetic-test-key",
        input_price_per_million=0.30,
        output_price_per_million=2.50,
    )
    assert adapter.zero_price_verified is False
    assert adapter.paid_capability is False
    assert adapter.priced_declared is True
    router = TierRouter(
        delegates={TierLevel.L3: adapter},
        route=TEMPLATE,
        budget_approved=True,
    )
    with pytest.raises(TierRouterError) as excinfo:
        router.complete(make_request(route=adapter.route, task_kind="research"))
    assert excinfo.value.reason == "zero_price_unverified"
    assert transport.calls == []


@pytest.mark.parametrize("label_paid", [True, False])
def test_paid_label_alone_at_l5_blocked_without_paid_capability(label_paid: bool):
    delegate = FakeDelegate(
        make_route("vendor/paid"), zero_price_verified=False, paid_capability=False
    )
    router = TierRouter(
        delegates={TierLevel.L5: TierRoute(delegate, paid=label_paid)},
        route=TEMPLATE,
        budget_approved=True,
    )
    with pytest.raises(TierRouterError) as excinfo:
        router.complete(make_request(min_tier="L5"))
    assert excinfo.value.reason == "paid_capability_unverified"
    assert delegate.calls == []


def test_paid_capability_plus_budget_dispatches_at_l5_even_without_label():
    delegate = FakeDelegate(
        make_route("vendor/paid"), zero_price_verified=False, paid_capability=True
    )
    router = TierRouter(
        delegates={TierLevel.L5: TierRoute(delegate, paid=False)},
        route=TEMPLATE,
        budget_approved=True,
    )
    response = router.complete(make_request(min_tier="L5"))
    assert delegate.calls == ["vendor/paid"]
    assert response.routing_metadata["tier"] == "L5"


def test_tier_route_rejects_contradictory_attestation():
    delegate = FakeDelegate(make_route("m"))
    with pytest.raises(ValueError, match="both zero-price and paid"):
        TierRoute(delegate, zero_price_verified=True, paid_capability=True)


def test_free_first_attests_zero_price_and_not_paid_capable():
    assert FreeFirstGatewayAdapter.zero_price_verified is True
    assert FreeFirstGatewayAdapter.paid_capability is False
    assert TypedGatewayAdapter.zero_price_verified is False
    assert TypedGatewayAdapter.paid_capability is False


def test_gemini_verify_zero_price_all_zero_enables_l1_dispatch():
    transport = ScriptedGeminiTransport(
        [
            (
                200,
                {
                    "name": "models/gemma-4-31b-it",
                    "pricingInfo": [
                        {"inputPricePerMillionTokens": 0, "outputPricePerMillionTokens": "0.0"}
                    ],
                },
                (),
            ),
            (200, gemini_body("verified free"), ()),
        ]
    )
    adapter = GeminiGatewayAdapter(
        gemma_route(), transport=transport, api_key="synthetic-test-key"
    )
    assert adapter.verify_zero_price() is True
    assert adapter.zero_price_verified is True
    assert transport.calls[0]["url"].endswith("/models/gemma-4-31b-it")
    router = TierRouter(delegates={TierLevel.L1: adapter}, route=TEMPLATE)
    response = router.complete(
        make_request(route=gemma_route(), invocation_mode=GatewayInvocationMode.TEXT)
    )
    assert response.content == "verified free"
    assert len(transport.calls) == 2


def test_gemini_verify_zero_price_nonzero_or_missing_stays_unverified():
    transport = ScriptedGeminiTransport(
        [(200, {"name": "models/gemma-4-31b-it", "pricing": {"prompt": "0.001"}}, ())]
    )
    adapter = GeminiGatewayAdapter(
        gemma_route(), transport=transport, api_key="synthetic-test-key"
    )
    assert adapter.verify_zero_price() is False
    assert adapter.zero_price_verified is False
    assert adapter.priced_declared is True

    bare = ScriptedGeminiTransport([(200, {"name": "models/gemma-4-31b-it"}, ())])
    adapter2 = GeminiGatewayAdapter(
        gemma_route(), transport=bare, api_key="synthetic-test-key"
    )
    assert adapter2.verify_zero_price() is False
    assert adapter2.zero_price_verified is False


def test_gemini_transport_exception_chain_contains_no_key_or_prompt():
    def exploding(url, payload, headers, timeout):
        raise RuntimeError("dial failed key=synthetic-test-key prompt=SECRET_PROMPT")

    adapter = GeminiGatewayAdapter(
        gemma_route(), transport=exploding, api_key="synthetic-test-key"
    )
    with pytest.raises(GeminiTransportError) as excinfo:
        adapter.complete(make_request(route=gemma_route()))
    _assert_no_chain(excinfo.value, "synthetic-test-key", "SECRET_PROMPT")


def test_gemini_malformed_json_chain_contains_no_model_text():
    transport = FakeGeminiTransport(body=gemini_body("not json SECRET_MODEL_TEXT"))
    adapter = gemini_adapter(transport)
    with pytest.raises(GeminiTransportError) as excinfo:
        adapter.complete(make_request(route=gemma_route()))
    _assert_no_chain(excinfo.value, "SECRET_MODEL_TEXT")


def test_tier_router_no_fallback_chain_contains_no_secret():
    class SecretFailure(RuntimeError):
        no_cross_provider_fallback = True

    class Delegate:
        name = "secret-delegate"
        route = make_route("bad/model")
        zero_price_verified = True
        paid_capability = False

        def complete(self, request):
            raise SecretFailure("key=synthetic-test-key prompt=SECRET_PROMPT")

    router = TierRouter(delegates={TierLevel.L1: Delegate()}, route=TEMPLATE)
    with pytest.raises(TierRouterError) as excinfo:
        router.complete(make_request())
    _assert_no_chain(excinfo.value, "synthetic-test-key", "SECRET_PROMPT")
    assert excinfo.value.reason == "delegate_failed_no_fallback"


def test_local_handler_exception_chain_contains_no_secret():
    def handler(request):
        raise RuntimeError("key=synthetic-test-key prompt=SECRET_PROMPT")

    router = TierRouter(
        route=TEMPLATE,
        local_handlers={"deterministic": handler},
    )
    with pytest.raises(TierRouterError) as excinfo:
        router.complete(make_request(task_kind="deterministic"))
    _assert_no_chain(excinfo.value, "synthetic-test-key", "SECRET_PROMPT")
    assert excinfo.value.reason == "local_handler_failed"


def test_quota_wait_overshoot_rechecks_deadline_and_skips_dispatch():
    clock = FakeClock()

    def overshoot_sleeper(seconds: float) -> None:
        clock.sleeps.append(float(seconds))
        clock.now += float(seconds) + 10.0  # overshoot the requested wait

    delegate = FakeDelegate(gemma_route())
    router = TierRouter(
        delegates={
            TierLevel.L1: TierRoute(
                delegate, quota=RouteQuotaConfig(requests_per_minute=2.0)
            )
        },
        route=TEMPLATE,
        clock=clock,
        sleeper=overshoot_sleeper,
        wait_for_quota=True,
    )
    router.complete(make_request())
    router.complete(make_request())
    with pytest.raises(TierRouterError) as excinfo:
        router.complete(make_request())
    assert delegate.calls == ["gemma-4-31b-it"] * 2  # third call never dispatched
    assert clock.sleeps == [30.0]
    assert excinfo.value.attempt_metadata[0]["reason"] == "quota_deadline_exceeded_after_wait"


def test_quota_wait_within_deadline_dispatches_after_wait():
    clock = FakeClock()
    delegate = FakeDelegate(gemma_route())
    router = TierRouter(
        delegates={
            TierLevel.L1: TierRoute(
                delegate, quota=RouteQuotaConfig(requests_per_minute=2.0)
            )
        },
        route=TEMPLATE,
        clock=clock,
        sleeper=clock.sleep,
        wait_for_quota=True,
    )
    request = make_request(generation_budget=GenerationBudget(timeout_seconds=60.0))
    router.complete(request)
    router.complete(request)
    response = router.complete(request)
    assert response.content == "delegate ok"
    assert delegate.calls == ["gemma-4-31b-it"] * 3
    assert clock.sleeps == [30.0]


def test_classification_floor_warns_and_wins_over_local_category():
    c = classify_request(make_request(task_kind="deterministic", min_tier="L4"))
    assert c.min_tier is TierLevel.L4
    assert "explicit_min_tier_L4_above_task_tier_L0" in c.warnings
    assert "local_task_category_overridden_by_explicit_min_tier" in c.warnings
    assert c.explicit_min_tier is TierLevel.L4

    local_calls: list[str] = []
    delegate = FakeDelegate(make_route("vendor/capable"))
    router = TierRouter(
        delegates={TierLevel.L4: delegate},
        route=TEMPLATE,
        local_handlers={
            "deterministic": lambda req: local_calls.append("local") or {"content": "local"}
        },
    )
    response = router.complete(make_request(task_kind="deterministic", min_tier="L4"))
    assert local_calls == []
    assert delegate.calls == ["vendor/capable"]
    assert response.routing_metadata["explicit_min_tier"] == "L4"
    assert "explicit_min_tier_L4_above_task_tier_L0" in response.routing_metadata[
        "classification_warnings"
    ]


def test_gemini_model_id_is_path_quoted():
    transport = FakeGeminiTransport(body=gemini_body("quoted"))
    route = make_route("evil/../x?k=SECRET", provider="google", gateway="gemini")
    adapter = GeminiGatewayAdapter(route, transport=transport, api_key="synthetic-test-key")
    response = adapter.complete(
        make_request(route=route, invocation_mode=GatewayInvocationMode.TEXT)
    )
    assert response.content == "quoted"
    url = transport.calls[0]["url"]
    assert "%2F" in url and "%3F" in url and "%3D" in url
    assert "k=SECRET" not in url
    assert url.endswith(":generateContent")



# ---------------------------------------------------------------------------
# Narrow re-review: contradictory attestation rejected at construction
# ---------------------------------------------------------------------------


def test_gemini_init_rejects_paid_capability_and_zero_price_together():
    with pytest.raises(ValueError, match="both paid capability and zero price"):
        GeminiGatewayAdapter(
            gemma_route(),
            transport=FakeGeminiTransport(body=gemini_body()),
            api_key="synthetic-test-key",
            paid_capability=True,
            zero_price_verified=True,
        )


def test_gemini_init_rejects_zero_price_with_nonzero_configured_prices():
    with pytest.raises(ValueError, match="nonzero configured prices"):
        GeminiGatewayAdapter(
            gemma_route(),
            transport=FakeGeminiTransport(body=gemini_body()),
            api_key="synthetic-test-key",
            zero_price_verified=True,
            input_price_per_million=0.30,
        )


def test_gemini_init_single_attestations_accepted():
    paid = GeminiGatewayAdapter(
        gemma_route(),
        transport=FakeGeminiTransport(body=gemini_body()),
        api_key="synthetic-test-key",
        paid_capability=True,
    )
    assert paid.paid_capability is True and paid.zero_price_verified is False
    free = GeminiGatewayAdapter(
        gemma_route(),
        transport=FakeGeminiTransport(body=gemini_body()),
        api_key="synthetic-test-key",
        zero_price_verified=True,
    )
    assert free.zero_price_verified is True and free.paid_capability is False


def test_tier_route_zero_override_on_priced_declared_gemini_rejected():
    priced = GeminiGatewayAdapter(
        make_route("gemini-2.5-flash", provider="google", gateway="gemini"),
        transport=FakeGeminiTransport(body=gemini_body()),
        api_key="synthetic-test-key",
        input_price_per_million=0.30,
    )
    assert priced.priced_declared is True
    with pytest.raises(ValueError, match="priced_declared"):
        TierRoute(priced, zero_price_verified=True)


def test_tier_route_zero_override_on_paid_capable_adapter_rejected():
    delegate = FakeDelegate(
        make_route("vendor/paid"), zero_price_verified=False, paid_capability=True
    )
    with pytest.raises(ValueError, match="paid_capability=True"):
        TierRoute(delegate, zero_price_verified=True)


@pytest.mark.parametrize(
    ("adapter_paid", "override_paid"),
    [(True, False), (False, True)],
)
def test_tier_route_paid_capability_override_mismatch_rejected(
    adapter_paid: bool, override_paid: bool
):
    delegate = FakeDelegate(
        make_route("vendor/model"),
        zero_price_verified=False,
        paid_capability=adapter_paid,
    )
    with pytest.raises(ValueError, match="contradicts adapter"):
        TierRoute(delegate, paid_capability=override_paid)


def test_tier_route_matching_paid_capability_override_accepted():
    paid_delegate = FakeDelegate(
        make_route("vendor/paid"), zero_price_verified=False, paid_capability=True
    )
    assert TierRoute(paid_delegate, paid_capability=True).paid_capability is True
    free_delegate = FakeDelegate(
        make_route("vendor/free"), zero_price_verified=True, paid_capability=False
    )
    assert TierRoute(free_delegate, paid_capability=False).paid_capability is False


def test_tier_route_zero_override_on_unpriced_unverified_adapter_accepted():
    delegate = TypedGatewayAdapter(
        "x", make_route("m"), lambda request: {"content": "x"}
    )
    entry = TierRoute(delegate, zero_price_verified=True)
    assert entry.zero_price_verified is True
