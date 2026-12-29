"""Free-first routing/scheduling tests with fake transports (no network)."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from email.utils import format_datetime

import pytest

from advisorai.gateway import (
    DEFAULT_FREE_FALLBACK_MODELS,
    DailyRequestBudget,
    FreeFirstGatewayAdapter,
    FreeRouteError,
    GatewayPolicyConfig,
    GatewayRecorder,
    ModelCatalogueCache,
    PerModelCircuitBreaker,
    PolicyGateway,
    ProviderRoutePolicy,
    ProviderTerms,
    RouteProfile,
    TokenBucketRateLimiter,
    parse_retry_after,
)
from advisorai.gateway.adapters import TypedGatewayAdapter
from advisorai.integrations.http import HttpTransportError
from advisorai.integrations.llm import GatewayTransportError, OpenAICompatibleGatewayAdapter
from advisorai.ports import (
    GatewayDataClass,
    GatewayInvocationMode,
    GatewayMessage,
    GatewayRequest,
    GatewayRoute,
    GatewayTier,
    GenerationBudget,
    RouteTier,
)

PINNED = "meta/muse-ember-1.1:free"
ROUTER = "openrouter/free"
NEXT = "nvidia/nemotron-3.5-super-vl:free"
DATED_PINNED = "meta/muse-ember-1.1-20261208:free"
PAID = "vendor/paid-model"
NOW = datetime(2026, 12, 11, 12, 0, tzinfo=UTC)


class FakeClock:
    def __init__(self, start: float = 1_000.0) -> None:
        self.now = start
        self.sleeps: list[float] = []

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(float(seconds))
        self.now += float(seconds)

    def advance(self, seconds: float) -> None:
        self.now += seconds


class Fake429(RuntimeError):
    status_code = 429

    def __init__(self, *, retry_after: str | None = None) -> None:
        super().__init__("rate limited")
        headers = [("X-RateLimit-Limit", "20"), ("X-RateLimit-Remaining", "0")]
        if retry_after is not None:
            headers.append(("Retry-After", retry_after))
        self.response_headers = tuple(headers)
        self.failure_metadata = {
            "http_status": 429,
            "provider_code": "provider_capacity",
            "limit_source": "free_pool",
        }


class FakeTransport:
    """Per-model scripted transport; records every dispatched model."""

    def __init__(self, script: dict[str, list[object]]) -> None:
        self.script = {model: list(outcomes) for model, outcomes in script.items()}
        self.calls: list[str] = []
        self.budgets: list[float] = []
        self.output_budgets: list[int] = []

    def __call__(self, request: GatewayRequest) -> dict[str, object]:
        model = request.route.model
        self.calls.append(model)
        self.budgets.append(request.generation_budget.timeout_seconds)
        self.output_budgets.append(request.generation_budget.max_output_tokens)
        outcome = self.script[model].pop(0)
        if isinstance(outcome, BaseException):
            raise outcome
        payload = dict(outcome)  # type: ignore[arg-type]
        return {
            **payload,
            "content": payload.get("content", "ok"),
            "typed_payload": payload.get("typed_payload", {"claims": []}),
            "actual_provider": request.route.provider,
            "actual_model": payload.get("actual_model", model),
            "actual_gateway": request.route.gateway,
            "actual_endpoint_variant": request.route.endpoint_variant or "endpoint",
            "finish_reason": payload.get("finish_reason", "stop"),
            "input_price_per_million": payload.get("input_price_per_million", 0),
            "output_price_per_million": payload.get("output_price_per_million", 0),
            "request_price_usd": payload.get("request_price_usd", 0),
            "billed_cost_usd": payload.get("billed_cost_usd", 0),
            "estimated_cost_usd": payload.get("estimated_cost_usd", 0),
        }


def catalogue_payload(
    pricing: dict[str, tuple[str, str]],
    *,
    supported: dict[str, list[str]] | None = None,
    aux_pricing: dict[str, dict[str, str]] | None = None,
) -> dict[str, object]:
    supported = supported or {}
    aux_pricing = aux_pricing or {}
    return {
        "data": [
            {
                "id": model,
                "pricing": {
                    "prompt": prompt,
                    "completion": completion,
                    "request": "0",
                    **aux_pricing.get(model, {}),
                },
                "supported_parameters": supported.get(model, ["structured_outputs", "tools"]),
            }
            for model, (prompt, completion) in pricing.items()
        ]
    }


def template_route(model: str = PINNED) -> GatewayRoute:
    return GatewayRoute(
        provider="openrouter",
        model=model,
        gateway="openrouter",
        endpoint_variant=ROUTER,
        retention_policy="provider-terms",
        training_policy="public-only-contract",
        terms_verified=True,
        terms_reference="contract:public-v1",
    )


def make_request(route: GatewayRoute, **updates: object) -> GatewayRequest:
    values: dict[str, object] = {
        "route": route,
        "messages": (GatewayMessage(role="user", content="summarize this public article"),),
        "prompt_version": "free-route-test-v1",
        "data_class": GatewayDataClass.PUBLIC,
    }
    values.update(updates)
    return GatewayRequest(**values)  # type: ignore[arg-type]


def make_adapter(
    transport: FakeTransport,
    catalogue: object,
    *,
    clock: FakeClock | None = None,
    recorder: GatewayRecorder | None = None,
    route: GatewayRoute | None = None,
    **overrides: object,
) -> FreeFirstGatewayAdapter:
    clock = clock or FakeClock()
    options: dict[str, object] = {
        "candidate_models": (ROUTER, NEXT),
        "pinned_model": PINNED,
        "requests_per_minute": None,
        "backoff_steps_seconds": (0.5,),
        "jitter": lambda cap: 0.0,
        "overall_deadline_seconds": 3_600.0,
    }
    options.update(overrides)
    return FreeFirstGatewayAdapter(
        route=route or template_route(),
        transport=transport,
        catalogue=catalogue,
        clock=clock,
        wall_clock=lambda: NOW,
        sleeper=clock.sleep,
        recorder=recorder,
        **options,  # type: ignore[arg-type]
    )


FREE_CATALOGUE = catalogue_payload({PINNED: ("0", "0"), ROUTER: ("0", "0"), NEXT: ("0", "0")})


def test_429_retry_after_rotates_to_next_free_model_and_records_attempts():
    clock = FakeClock()
    recorder = GatewayRecorder()
    transport = FakeTransport({PINNED: [Fake429(retry_after="2")], ROUTER: [{}]})
    adapter = make_adapter(transport, FREE_CATALOGUE, clock=clock, recorder=recorder)

    response = adapter.complete(make_request(template_route()))

    assert transport.calls == [PINNED, ROUTER]
    assert clock.sleeps == [2.0]  # Retry-After honoured before rotating
    assert response.route.model == ROUTER
    assert response.routing_metadata["fallback_reason"] == "http_429"
    attempt = response.attempt_metadata[0]
    assert attempt["model"] == PINNED
    assert attempt["retry_after_seconds"] == 2.0
    assert attempt["x_ratelimit_limit"] == 20
    assert attempt["x_ratelimit_remaining"] == 0
    assert attempt["provider_code"] == "provider_capacity"
    assert attempt["limit_source"] == "free_pool"
    assert [call.model for call in recorder.calls] == [PINNED, ROUTER]
    assert recorder.calls[0].succeeded is False
    assert recorder.calls[0].fallback_reason == "http_429"
    assert recorder.calls[0].error_class == "Fake429"
    assert recorder.calls[1].succeeded is True
    assert recorder.calls[1].finish_reason == "stop"
    assert recorder.calls[1].fallback_reason == "http_429"
    assert recorder.calls[1].estimated_cost_usd == 0


def test_paid_model_in_chain_is_rejected_and_never_dispatched():
    transport = FakeTransport({NEXT: [{}]})
    catalogue = catalogue_payload(
        {PINNED: ("0.0001", "0.0002"), ROUTER: ("0.5", "0.5"), NEXT: ("0", "0"), PAID: ("1", "2")}
    )
    adapter = make_adapter(
        transport,
        catalogue,
        candidate_models=(PAID, NEXT, "absent/model:free"),
    )

    response = adapter.complete(make_request(template_route()))

    assert response.route.model == NEXT
    assert transport.calls == [NEXT]  # paid pinned + paid/absent chain entries skipped


def test_no_verified_free_candidate_fails_closed_without_any_dispatch():
    transport = FakeTransport({})
    catalogue = catalogue_payload({PINNED: ("0.5", "0.5"), ROUTER: ("0.5", "0.5")})
    adapter = make_adapter(transport, catalogue)

    with pytest.raises(FreeRouteError) as excinfo:
        adapter.complete(make_request(template_route()))

    assert excinfo.value.reason == "no_verified_free_candidate"
    assert excinfo.value.no_cross_provider_fallback is True
    assert transport.calls == []


def test_retired_slug_fails_closed_typed_never_paid_fallback():
    # meta/muse-ember-1.1:free was retired upstream (HTTP 404): absent
    # from the live catalogue and only its priced slug remains. A caller
    # still pinned to it must get the typed fail-closed error with zero
    # dispatch — never a silent substitution of the paid model.
    retired = "meta/muse-ember-1.1:free"
    transport = FakeTransport({})
    catalogue = catalogue_payload(
        {"meta/muse-ember-1.1": ("0.00000007", "0.00000035"), NEXT: ("0", "0")}
    )
    adapter = make_adapter(
        transport,
        catalogue,
        pinned_model=retired,
        candidate_models=(retired,),
        route=template_route(retired),
    )

    with pytest.raises(FreeRouteError) as excinfo:
        adapter.complete(make_request(template_route(retired)))

    assert excinfo.value.reason == "no_verified_free_candidate"
    assert excinfo.value.no_cross_provider_fallback is True
    assert transport.calls == []


def test_paid_response_is_rejected_not_returned():
    transport = FakeTransport({PINNED: [{"billed_cost_usd": 0.01}], ROUTER: [{}]})
    adapter = make_adapter(transport, FREE_CATALOGUE, recorder=GatewayRecorder())

    response = adapter.complete(make_request(template_route()))

    assert response.route.model == ROUTER
    assert transport.calls == [PINNED, ROUTER]
    assert response.attempt_metadata[0]["fallback_reason"] == "paid_response_rejected"


def test_circuit_breaker_opens_then_half_open_probe_closes():
    clock = FakeClock()
    transport = FakeTransport({PINNED: [Fake429(), Fake429(), {}, {}]})
    adapter = make_adapter(
        transport,
        catalogue_payload({PINNED: ("0", "0")}),
        clock=clock,
        candidate_models=(),
        router_model="absent/router",
        max_retries=0,
        breaker_threshold=2,
        breaker_cooldown_seconds=180.0,
        backoff_steps_seconds=(0.0,),
    )
    request = make_request(template_route())
    key = f"openrouter/{PINNED}"

    with pytest.raises(FreeRouteError):
        adapter.complete(request)
    with pytest.raises(FreeRouteError):
        adapter.complete(request)
    assert adapter.circuit_breaker.is_open(key)

    with pytest.raises(FreeRouteError) as excinfo:
        adapter.complete(request)
    assert excinfo.value.reason == "circuit_open"
    assert transport.calls == [PINNED, PINNED]  # open breaker: no dispatch

    clock.advance(181.0)  # cooldown elapsed -> half-open probe
    assert adapter.complete(request).route.model == PINNED
    assert not adapter.circuit_breaker.is_open(key)
    assert adapter.complete(request).route.model == PINNED
    assert transport.calls == [PINNED] * 4


def test_daily_budget_exhausts_fail_closed_file_backed(tmp_path):
    path = tmp_path / "free-budget.json"
    transport = FakeTransport({PINNED: [{}, {}]})
    budget = DailyRequestBudget(2, path=path, wall_clock=lambda: NOW)
    adapter = make_adapter(
        transport,
        catalogue_payload({PINNED: ("0", "0")}),
        candidate_models=(),
        router_model="absent/router",
        daily_budget=budget,
    )
    request = make_request(template_route())

    adapter.complete(request)
    adapter.complete(request)
    with pytest.raises(FreeRouteError) as excinfo:
        adapter.complete(request)

    assert excinfo.value.reason == "daily_budget_exhausted"
    assert transport.calls == [PINNED, PINNED]
    shared = DailyRequestBudget(2, path=path, wall_clock=lambda: NOW)
    assert shared.count() == 2
    assert shared.try_acquire() is False


def test_default_backoff_steps_and_deadline_skip():
    clock = FakeClock()
    transport = FakeTransport({PINNED: [Fake429()], ROUTER: [{}]})
    adapter = make_adapter(
        transport,
        FREE_CATALOGUE,
        clock=clock,
        backoff_steps_seconds=(60.0, 180.0, 490.0),
    )
    adapter.complete(make_request(template_route()))
    assert clock.sleeps == [60.0]

    clock2 = FakeClock()
    transport2 = FakeTransport({PINNED: [Fake429()], ROUTER: [{}]})
    tight = make_adapter(
        transport2,
        FREE_CATALOGUE,
        clock=clock2,
        backoff_steps_seconds=(60.0, 180.0, 490.0),
        overall_deadline_seconds=30.0,
    )
    with pytest.raises(FreeRouteError) as excinfo:
        tight.complete(make_request(template_route()))
    assert excinfo.value.reason == "deadline_exhausted"
    assert transport2.calls == [PINNED]
    assert clock2.sleeps == []


def test_retry_after_parsing_uncapped_seconds_and_http_date():
    assert parse_retry_after("490", now=NOW) == 490.0
    target = format_datetime(NOW + timedelta(seconds=120))
    assert parse_retry_after(target, now=NOW) == 120.0
    assert parse_retry_after("garbage", now=NOW) is None


def test_structured_capability_gate_skips_tools_only_model_but_text_uses_it():
    supported = {PINNED: ["tools"], ROUTER: ["structured_outputs", "tools"]}
    catalogue = catalogue_payload({PINNED: ("0", "0"), ROUTER: ("0", "0")}, supported=supported)
    transport = FakeTransport({ROUTER: [{}]})
    adapter = make_adapter(transport, catalogue, candidate_models=(ROUTER,))
    response = adapter.complete(make_request(template_route()))
    assert response.route.model == ROUTER
    assert transport.calls == [ROUTER]

    text_transport = FakeTransport({PINNED: [{}]})
    text_adapter = make_adapter(text_transport, catalogue, candidate_models=(ROUTER,))
    text_response = text_adapter.complete(
        make_request(template_route(), invocation_mode=GatewayInvocationMode.TEXT)
    )
    assert text_response.route.model == PINNED


def test_catalogue_cache_ttl_and_file_cache(tmp_path):
    clock = FakeClock(start=10_000.0)
    fetches = 0

    def fetch() -> object:
        nonlocal fetches
        fetches += 1
        return FREE_CATALOGUE

    path = tmp_path / "catalogue.json"
    cache = ModelCatalogueCache(fetch, ttl_seconds=300.0, file_cache_path=path, clock=clock)
    assert cache.is_free(PINNED)
    assert cache.is_free(PINNED)
    assert fetches == 1
    clock.advance(301.0)
    assert cache.is_free(ROUTER)
    assert fetches == 2

    fetches2 = 0

    def fetch2() -> object:
        nonlocal fetches2
        fetches2 += 1
        return {"data": []}

    fresh = ModelCatalogueCache(fetch2, ttl_seconds=300.0, file_cache_path=path, clock=clock)
    assert fresh.is_free(PINNED) is True
    assert fetches2 == 0


def test_token_bucket_paces_at_configured_rate():
    clock = FakeClock()
    limiter = TokenBucketRateLimiter(10.0, clock=clock)
    assert [limiter.try_acquire() for _ in range(10)] == [True] * 10
    assert limiter.try_acquire() is False
    assert 0 < limiter.wait_seconds() <= 6.0
    clock.advance(6.0)
    assert limiter.try_acquire() is True


def test_breaker_standalone_half_open():
    clock = FakeClock()
    breaker = PerModelCircuitBreaker(2, cooldown_seconds=180.0, clock=clock)
    breaker.record_failure("m", retryable=True)
    breaker.record_failure("m", retryable=True)
    assert breaker.is_open("m")
    clock.advance(181.0)
    assert breaker.allows("m") is True
    breaker.record_success("m")
    assert breaker.allows("m") is True


def test_llm_failure_metadata_captures_ratelimit_and_uncapped_retry_after():
    route = template_route()
    request = make_request(route)
    error = HttpTransportError(
        "limited",
        status_code=429,
        response_headers=(
            ("Retry-After", "490"),
            ("X-RateLimit-Limit", "20"),
            ("X-RateLimit-Remaining", "0"),
            ("X-Api-Key", "must-not-leak"),
        ),
        response_body=b'{"error": {"code": "rate_limited"}}',
    )
    metadata = OpenAICompatibleGatewayAdapter._failure_metadata(error, request, 1)
    assert metadata["retry_after_seconds"] == 490.0
    assert metadata["x_ratelimit_limit"] == 20
    assert metadata["x_ratelimit_remaining"] == 0
    assert not any("api" in str(key).lower() for key in metadata)


# ---------------------------------------------------------------------------
# PolicyGateway integration: free_first profile, no paid cascade
# ---------------------------------------------------------------------------


def _policy_gateway(transport: FakeTransport, *, paid_calls: list[str], recorder=None):
    free_route = template_route()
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
    clock = FakeClock()
    free_adapter = FreeFirstGatewayAdapter(
        route=free_route,
        transport=transport,
        catalogue=FREE_CATALOGUE,
        candidate_models=(ROUTER, NEXT),
        pinned_model=PINNED,
        requests_per_minute=None,
        backoff_steps_seconds=(0.5,),
        jitter=lambda cap: 0.0,
        overall_deadline_seconds=3_600.0,
        clock=clock,
        wall_clock=lambda: NOW,
        sleeper=clock.sleep,
    )

    def paid_transport(request: GatewayRequest) -> dict[str, object]:
        paid_calls.append(request.route.model)
        return {
            "content": "private",
            "typed_payload": {"thesis": "review"},
            "actual_provider": request.route.provider,
            "actual_model": request.route.model,
            "actual_gateway": request.route.gateway,
            "actual_endpoint_variant": request.route.endpoint_variant or "endpoint",
            "billed_cost_usd": 0,
        }

    private_adapter = TypedGatewayAdapter("private", private_route, paid_transport)
    contributor_terms = ProviderTerms.from_route(
        free_route, tier=GatewayTier.CONTRIBUTOR, allowed_data_classes=(GatewayDataClass.PUBLIC,)
    )
    private_terms = ProviderTerms.from_route(
        private_route,
        tier=GatewayTier.PRIVATE,
        allowed_data_classes=(GatewayDataClass.PUBLIC, GatewayDataClass.CONFIDENTIAL),
    )
    free_policy = ProviderRoutePolicy(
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
    private_policy = ProviderRoutePolicy(
        route_tier=RouteTier.PRIVATE_WORKER,
        provider_only=(private_route.provider,),
        model_only=(private_route.model,),
        data_collection="deny",
        zdr=True,
        allow_fallbacks=False,
        require_parameters=False,
        require_billed_cost=False,
    )
    config = GatewayPolicyConfig(
        contributor_terms=contributor_terms,
        private_terms=private_terms,
        route_order=("free", "private"),
    )
    profiles = (
        RouteProfile(
            "free",
            RouteTier.CONTRIBUTOR_PUBLIC,
            free_adapter,
            free_policy,
            contributor_terms,
            preference="free_first",
            free_fallback_models=(ROUTER, NEXT),
        ),
        RouteProfile(
            "private",
            RouteTier.PRIVATE_WORKER,
            private_adapter,
            private_policy,
            private_terms,
        ),
    )
    gateway = PolicyGateway(config=config, profiles=profiles, recorder=recorder)
    return gateway, free_route


def test_policy_gateway_free_first_rotates_records_and_never_calls_paid():
    recorder = GatewayRecorder()
    paid_calls: list[str] = []
    transport = FakeTransport({PINNED: [Fake429(retry_after="1")], ROUTER: [{}]})
    gateway, free_route = _policy_gateway(transport, paid_calls=paid_calls, recorder=recorder)

    response = gateway.complete(make_request(free_route))

    assert response.route_tier is RouteTier.CONTRIBUTOR_PUBLIC
    assert response.route.model == ROUTER
    assert paid_calls == []
    assert transport.calls == [PINNED, ROUTER]
    assert [call.model for call in recorder.calls] == [PINNED, ROUTER]
    assert recorder.calls[0].succeeded is False
    assert recorder.calls[0].fallback_reason == "http_429"
    assert recorder.calls[0].failure_metadata["x_ratelimit_limit"] == 20
    assert recorder.calls[1].succeeded is True
    assert recorder.calls[1].finish_reason == "stop"
    assert recorder.calls[1].fallback_reason == "http_429"


def test_policy_gateway_free_first_all_429_abstains_without_paid_fallback():
    recorder = GatewayRecorder()
    paid_calls: list[str] = []
    transport = FakeTransport({PINNED: [Fake429()], ROUTER: [Fake429()], NEXT: [Fake429()]})
    gateway, free_route = _policy_gateway(transport, paid_calls=paid_calls, recorder=recorder)

    response = gateway.complete(make_request(free_route))

    assert response.typed_payload is not None
    assert response.typed_payload["decision"] == "abstain"
    assert paid_calls == []
    assert transport.calls == [PINNED, ROUTER, NEXT]
    assert all(call.succeeded is False for call in recorder.calls)


def test_route_profile_free_first_rejects_paid_style_admission():
    route = template_route()
    terms = ProviderTerms.from_route(
        route, tier=GatewayTier.CONTRIBUTOR, allowed_data_classes=(GatewayDataClass.PUBLIC,)
    )
    exact_policy = ProviderRoutePolicy(
        route_tier=RouteTier.CONTRIBUTOR_PUBLIC,
        data_collection="deny",
        allow_fallbacks=True,
        actual_identity_mode="exact",
    )
    adapter = TypedGatewayAdapter("x", route, lambda request: {"content": "x"})
    with pytest.raises(ValueError, match="free_first"):
        RouteProfile(
            "bad",
            RouteTier.CONTRIBUTOR_PUBLIC,
            adapter,
            exact_policy,
            terms,
            preference="free_first",
        )


def test_default_chain_contains_explicit_ids_only_no_router_alias():
    assert DEFAULT_FREE_FALLBACK_MODELS == (
        "nvidia/nemotron-3.5-super-vl:free",
        "liquid/lfm-3-1.7b:free",
    )
    # Upstream retired this slug (HTTP 404); it must not be re-pinned and
    # its paid counterpart must never be substituted silently.
    assert "meta/muse-ember-1.1:free" not in DEFAULT_FREE_FALLBACK_MODELS
    assert ROUTER not in DEFAULT_FREE_FALLBACK_MODELS
    adapter = FreeFirstGatewayAdapter(
        route=template_route(DEFAULT_FREE_FALLBACK_MODELS[0]),
        transport=FakeTransport({}),
        catalogue=FREE_CATALOGUE,
    )
    assert adapter.candidate_model_list() == DEFAULT_FREE_FALLBACK_MODELS
    assert ROUTER not in adapter.candidate_model_list()


def test_aux_priced_model_rejected_despite_zero_prompt_completion():
    transport = FakeTransport({ROUTER: [{}]})
    catalogue = catalogue_payload(
        {PINNED: ("0", "0"), ROUTER: ("0", "0")},
        aux_pricing={PINNED: {"image": "0.0002", "cache_read": "0"}},
    )
    adapter = make_adapter(transport, catalogue, candidate_models=(ROUTER,))

    response = adapter.complete(make_request(template_route()))

    assert response.route.model == ROUTER
    assert transport.calls == [ROUTER]  # aux-priced pinned model never dispatched


def test_alias_resolved_paid_model_rejected_then_next_free_succeeds():
    recorder = GatewayRecorder()
    transport = FakeTransport({ROUTER: [{"actual_model": PAID}], NEXT: [{}]})
    catalogue = catalogue_payload({ROUTER: ("0", "0"), NEXT: ("0", "0"), PAID: ("1", "2")})
    adapter = make_adapter(
        transport,
        catalogue,
        recorder=recorder,
        route=template_route(ROUTER),
        pinned_model=ROUTER,
        candidate_models=(NEXT,),
    )

    response = adapter.complete(make_request(template_route(ROUTER)))

    assert response.route.model == NEXT
    assert transport.calls == [ROUTER, NEXT]
    assert response.attempt_metadata[0]["fallback_reason"] == "paid_response_rejected"
    assert response.attempt_metadata[0]["resolved_model"] == PAID
    assert response.attempt_metadata[0]["cost_evidence"] == "alias_unverified"
    assert recorder.calls[0].succeeded is False
    assert recorder.calls[0].fallback_reason == "paid_response_rejected"
    assert recorder.calls[1].succeeded is True


def test_absent_cost_fields_rejected_for_alias_resolution():
    absent = {
        "actual_model": PAID,
        "billed_cost_usd": None,
        "input_price_per_million": None,
        "output_price_per_million": None,
        "request_price_usd": None,
        "estimated_cost_usd": 0,
    }
    transport = FakeTransport({ROUTER: [absent], NEXT: [{}]})
    catalogue = catalogue_payload({ROUTER: ("0", "0"), NEXT: ("0", "0"), PAID: ("1", "2")})
    adapter = make_adapter(
        transport,
        catalogue,
        route=template_route(ROUTER),
        pinned_model=ROUTER,
        candidate_models=(NEXT,),
    )

    response = adapter.complete(make_request(template_route(ROUTER)))

    assert response.route.model == NEXT
    assert response.attempt_metadata[0]["cost_evidence"] == "absent_cost"


def test_absent_cost_accepted_only_via_catalogue_match_for_explicit_model():
    absent = {
        "billed_cost_usd": None,
        "input_price_per_million": None,
        "output_price_per_million": None,
        "request_price_usd": None,
        "estimated_cost_usd": 0,
    }
    transport = FakeTransport({PINNED: [absent]})
    adapter = make_adapter(transport, catalogue_payload({PINNED: ("0", "0")}))

    response = adapter.complete(make_request(template_route()))

    assert response.route.model == PINNED
    assert response.routing_metadata["cost_evidence"] == "catalogue_match"


def test_delegate_timeout_propagated_from_overall_deadline():
    transport = FakeTransport({PINNED: [{}]})
    adapter = make_adapter(
        transport,
        catalogue_payload({PINNED: ("0", "0")}),
        overall_deadline_seconds=5.0,
    )

    adapter.complete(make_request(template_route()))

    assert transport.budgets == [5.0]


def test_pre_dispatch_deadline_check_skips_remaining_candidates():
    clock = FakeClock()
    calls: list[str] = []

    def transport(request: GatewayRequest) -> dict[str, object]:
        calls.append(request.route.model)
        clock.advance(999.0)
        raise Fake429()

    adapter = make_adapter(
        transport,  # type: ignore[arg-type]
        FREE_CATALOGUE,
        clock=clock,
        overall_deadline_seconds=10.0,
        backoff_steps_seconds=(0.0,),
    )

    with pytest.raises(FreeRouteError) as excinfo:
        adapter.complete(make_request(template_route()))

    assert excinfo.value.reason == "deadline_exhausted"
    assert calls == [PINNED]


def test_breaker_half_open_nonretryable_failure_does_not_wedge():
    clock = FakeClock()
    breaker = PerModelCircuitBreaker(2, cooldown_seconds=180.0, clock=clock)
    breaker.record_failure("m", retryable=True)
    breaker.record_failure("m", retryable=True)
    assert breaker.is_open("m")
    clock.advance(181.0)
    assert breaker.allows("m") is True  # half-open probe claimed
    breaker.record_failure("m", retryable=False)
    assert breaker.allows("m") is True  # probe released, not wedged
    assert breaker.is_open("m") is False


def test_file_cache_future_timestamp_treated_as_stale(tmp_path):
    path = tmp_path / "catalogue.json"
    path.write_text(
        json.dumps({"fetched_at": 10_000.0 + 100_000.0, "data": FREE_CATALOGUE}),
        encoding="utf-8",
    )
    fetches = 0

    def fetch() -> object:
        nonlocal fetches
        fetches += 1
        return {"data": []}

    cache = ModelCatalogueCache(
        fetch, ttl_seconds=300.0, file_cache_path=path, clock=lambda: 10_000.0
    )
    assert cache.is_free(PINNED) is False
    assert fetches == 1


def test_plain_adapter_free_first_profile_rejected():
    route = template_route()
    terms = ProviderTerms.from_route(
        route, tier=GatewayTier.CONTRIBUTOR, allowed_data_classes=(GatewayDataClass.PUBLIC,)
    )
    dynamic_policy = ProviderRoutePolicy(
        route_tier=RouteTier.CONTRIBUTOR_PUBLIC,
        data_collection="deny",
        allow_fallbacks=True,
        actual_identity_mode="dynamic",
        reproducible=False,
    )
    plain = TypedGatewayAdapter("plain", route, lambda request: {"content": "x"})
    with pytest.raises(ValueError, match="FreeFirstGatewayAdapter"):
        RouteProfile(
            "plain-free",
            RouteTier.CONTRIBUTOR_PUBLIC,
            plain,
            dynamic_policy,
            terms,
            preference="free_first",
            free_fallback_models=(NEXT,),
        )


def test_empty_chain_free_first_profile_rejected():
    route = template_route()
    terms = ProviderTerms.from_route(
        route, tier=GatewayTier.CONTRIBUTOR, allowed_data_classes=(GatewayDataClass.PUBLIC,)
    )
    dynamic_policy = ProviderRoutePolicy(
        route_tier=RouteTier.CONTRIBUTOR_PUBLIC,
        data_collection="deny",
        allow_fallbacks=True,
        actual_identity_mode="dynamic",
        reproducible=False,
    )
    adapter = FreeFirstGatewayAdapter(
        route=route,
        transport=FakeTransport({}),
        catalogue=FREE_CATALOGUE,
        candidate_models=(),
    )
    with pytest.raises(ValueError, match="non-empty"):
        RouteProfile(
            "empty-free",
            RouteTier.CONTRIBUTOR_PUBLIC,
            adapter,
            dynamic_policy,
            terms,
            preference="free_first",
        )


def test_alias_candidate_absent_cost_rejected_even_when_resolved_matches_alias():
    absent = {
        "billed_cost_usd": None,
        "input_price_per_million": None,
        "output_price_per_million": None,
        "request_price_usd": None,
        "estimated_cost_usd": 0,
    }
    transport = FakeTransport({ROUTER: [absent], NEXT: [{}]})
    adapter = make_adapter(
        transport,
        catalogue_payload({ROUTER: ("0", "0"), NEXT: ("0", "0")}),
        route=template_route(ROUTER),
        pinned_model=ROUTER,
        candidate_models=(NEXT,),
    )

    response = adapter.complete(make_request(template_route(ROUTER)))

    assert response.route.model == NEXT
    assert transport.calls == [ROUTER, NEXT]
    assert response.attempt_metadata[0]["cost_evidence"] == "absent_cost"


def test_alias_candidate_resolved_zero_model_with_explicit_cost_accepted():
    transport = FakeTransport({ROUTER: [{"actual_model": NEXT}]})
    adapter = make_adapter(
        transport,
        catalogue_payload({ROUTER: ("0", "0"), NEXT: ("0", "0")}),
        route=template_route(ROUTER),
        pinned_model=ROUTER,
        candidate_models=(NEXT,),
    )

    response = adapter.complete(make_request(template_route(ROUTER)))

    assert response.routing_metadata["candidate_model"] == ROUTER
    assert response.routing_metadata["alias_model"] is True
    assert response.routing_metadata["cost_evidence"] == "alias_resolved_zero"


def test_probe_released_on_budget_raise_not_wedged():
    clock = FakeClock()
    transport = FakeTransport({PINNED: [Fake429(), {}]})
    key = f"openrouter/{PINNED}"
    adapter = make_adapter(
        transport,
        catalogue_payload({PINNED: ("0", "0")}),
        clock=clock,
        candidate_models=(),
        router_model="absent/router",
        max_retries=0,
        backoff_steps_seconds=(0.0,),
        breaker_threshold=1,
        breaker_cooldown_seconds=180.0,
        daily_budget=DailyRequestBudget(1, wall_clock=lambda: NOW),
    )
    request = make_request(template_route())

    with pytest.raises(FreeRouteError) as first:
        adapter.complete(request)
    assert first.value.reason == "http_429"
    assert adapter.circuit_breaker.is_open(key)

    clock.advance(181.0)  # half-open probe now claimable
    with pytest.raises(FreeRouteError) as second:
        adapter.complete(request)
    assert second.value.reason == "daily_budget_exhausted"
    assert adapter.circuit_breaker.probe_inflight(key) is False

    adapter.daily_budget = DailyRequestBudget(10, wall_clock=lambda: NOW)
    assert adapter.complete(request).route.model == PINNED
    assert transport.calls == [PINNED, PINNED]


def test_delegate_timeout_recomputed_after_backoff_wait():
    clock = FakeClock()
    transport = FakeTransport({PINNED: [Fake429()], ROUTER: [{}]})
    adapter = make_adapter(
        transport,
        FREE_CATALOGUE,
        clock=clock,
        backoff_steps_seconds=(40.0,),
        overall_deadline_seconds=50.0,
    )

    response = adapter.complete(make_request(template_route()))

    assert response.route.model == ROUTER
    assert transport.budgets == [30.0, 10.0]


def _blank_error(finish_reason: str | None) -> GatewayTransportError:
    metadata: dict[str, object] = {"error_type": "blank_content", "reasoning_tokens": 1022}
    if finish_reason is not None:
        metadata["finish_reason"] = finish_reason
    return GatewayTransportError(
        "direct model gateway response content is blank", failure_metadata=metadata
    )


def test_blank_content_length_rotates_to_next_free_model_and_records_fallback():
    clock = FakeClock()
    recorder = GatewayRecorder()
    transport = FakeTransport({PINNED: [_blank_error("length")], ROUTER: [{}]})
    adapter = make_adapter(transport, FREE_CATALOGUE, clock=clock, recorder=recorder)

    response = adapter.complete(make_request(template_route()))

    assert transport.calls == [PINNED, ROUTER]
    assert clock.sleeps == [0.5]  # shared backoff before rotating
    assert response.route.model == ROUTER
    assert response.routing_metadata["fallback_reason"] == "blank_content_length"
    attempt = response.attempt_metadata[0]
    assert attempt["error_type"] == "blank_content_length"
    assert attempt["fallback_reason"] == "blank_content_length"
    assert attempt["finish_reason"] == "length"
    assert attempt["reasoning_tokens"] == 1022
    assert recorder.calls[0].succeeded is False
    assert recorder.calls[0].fallback_reason == "blank_content_length"
    assert recorder.calls[0].finish_reason == "length"


@pytest.mark.parametrize("finish_reason", ["stop", None])
def test_blank_content_without_length_is_terminal_no_rotation(finish_reason):
    transport = FakeTransport({PINNED: [_blank_error(finish_reason)], ROUTER: [{}]})
    adapter = make_adapter(transport, FREE_CATALOGUE)

    with pytest.raises(FreeRouteError) as excinfo:
        adapter.complete(make_request(template_route()))

    assert excinfo.value.reason == "transport_error"
    assert transport.calls == [PINNED]  # terminal: fallback never dispatched
    if finish_reason is not None:
        assert excinfo.value.attempt_metadata[-1]["finish_reason"] == finish_reason


def test_blank_content_length_on_all_candidates_exhausts_as_retryable():
    transport = FakeTransport(
        {
            PINNED: [_blank_error("length")],
            ROUTER: [_blank_error("length")],
            NEXT: [_blank_error("length")],
        }
    )
    adapter = make_adapter(transport, FREE_CATALOGUE)

    with pytest.raises(FreeRouteError) as excinfo:
        adapter.complete(make_request(template_route()))

    assert transport.calls == [PINNED, ROUTER, NEXT]
    assert excinfo.value.reason == "blank_content_length"
    assert excinfo.value.retryable is True


def test_nonretryable_auth_error_still_terminal_no_rotation():
    auth = GatewayTransportError(
        "unauthorized", status_code=401, failure_metadata={"error_type": "http_401"}
    )
    transport = FakeTransport({PINNED: [auth], ROUTER: [{}]})
    adapter = make_adapter(transport, FREE_CATALOGUE)

    with pytest.raises(FreeRouteError) as excinfo:
        adapter.complete(make_request(template_route()))

    assert excinfo.value.reason == "http_401"
    assert transport.calls == [PINNED]


@pytest.mark.parametrize(
    "resolved",
    [DATED_PINNED],
)
def test_dated_alias_of_zero_catalogue_model_accepted_with_explicit_zero(resolved):
    transport = FakeTransport({PINNED: [{"actual_model": resolved}]})
    adapter = make_adapter(transport, catalogue_payload({PINNED: ("0", "0"), ROUTER: ("0", "0")}))

    response = adapter.complete(make_request(template_route()))

    assert transport.calls == [PINNED]
    assert response.routing_metadata["candidate_model"] == PINNED
    assert response.routing_metadata["resolved_model"] == resolved
    assert response.routing_metadata["normalized_model"] == PINNED
    assert response.routing_metadata["cost_evidence"] == "alias_dated_resolved_zero"
    assert adapter.circuit_breaker.is_open(f"openrouter/{PINNED}") is False


def test_dated_snapshot_with_priced_catalogue_entry_rejected_despite_zero_base():
    transport = FakeTransport({PINNED: [{"actual_model": DATED_PINNED}], ROUTER: [{}]})
    catalogue = catalogue_payload(
        {PINNED: ("0", "0"), DATED_PINNED: ("1", "2"), ROUTER: ("0", "0")}
    )
    adapter = make_adapter(transport, catalogue)

    response = adapter.complete(make_request(template_route()))

    assert response.route.model == ROUTER
    assert transport.calls == [PINNED, ROUTER]
    assert response.attempt_metadata[0]["fallback_reason"] == "paid_response_rejected"
    assert response.attempt_metadata[0]["cost_evidence"] == "dated_snapshot_priced"


def test_dated_alias_without_explicit_zero_cost_rejected():
    absent = {
        "actual_model": DATED_PINNED,
        "billed_cost_usd": None,
        "input_price_per_million": None,
        "output_price_per_million": None,
        "request_price_usd": None,
        "estimated_cost_usd": 0,
    }
    transport = FakeTransport({PINNED: [absent], ROUTER: [{}]})
    adapter = make_adapter(transport, catalogue_payload({PINNED: ("0", "0"), ROUTER: ("0", "0")}))

    response = adapter.complete(make_request(template_route()))

    assert response.route.model == ROUTER
    assert response.attempt_metadata[0]["cost_evidence"] == "absent_cost"


@pytest.mark.parametrize(
    "resolved",
    [
        "meta/muse-ember-1.1-20261301:free",  # month 13: malformed date
        "meta/muse-ember-1.1-20260230:free",  # Feb 30: malformed date
        "meta/muse-ember-1.1-2026128:free",  # 7 digits: malformed date
        "meta/other-model-20261208:free",  # normalized id not in catalogue
    ],
)
def test_dated_alias_malformed_or_unmatched_date_rejected(resolved):
    transport = FakeTransport({PINNED: [{"actual_model": resolved}], ROUTER: [{}]})
    adapter = make_adapter(transport, catalogue_payload({PINNED: ("0", "0"), ROUTER: ("0", "0")}))

    response = adapter.complete(make_request(template_route()))

    assert response.route.model == ROUTER
    assert transport.calls == [PINNED, ROUTER]
    assert response.attempt_metadata[0]["cost_evidence"] == "alias_unverified"


def test_breaker_accounting_uses_normalized_dated_id():
    transport = FakeTransport({ROUTER: [{}]})
    catalogue = catalogue_payload({DATED_PINNED: ("0", "0"), ROUTER: ("0", "0")})
    adapter = make_adapter(
        transport,
        catalogue,
        route=template_route(DATED_PINNED),
        pinned_model=DATED_PINNED,
        candidate_models=(ROUTER,),
        breaker_threshold=1,
    )
    # Open the breaker under the undated base id; a dated candidate must
    # fold onto the same normalized accounting key and be skipped.
    adapter.circuit_breaker.record_failure(f"openrouter/{PINNED}", retryable=True)
    assert adapter.circuit_breaker.is_open(f"openrouter/{PINNED}")

    response = adapter.complete(make_request(template_route(DATED_PINNED)))

    assert response.route.model == ROUTER
    assert transport.calls == [ROUTER]  # dated candidate never dispatched
    assert response.attempt_metadata[0]["fallback_reason"] == "circuit_open"


def test_text_route_output_budget_reaches_delegate_unchanged():
    transport = FakeTransport({PINNED: [{}]})
    adapter = make_adapter(transport, catalogue_payload({PINNED: ("0", "0")}))
    request = make_request(
        template_route(),
        invocation_mode=GatewayInvocationMode.TEXT,
        generation_budget=GenerationBudget(
            max_output_tokens=4096,
            max_expected_cost_usd=0,
            max_billed_cost_usd=0,
        ),
    )

    adapter.complete(request)

    assert transport.output_budgets == [4096]
