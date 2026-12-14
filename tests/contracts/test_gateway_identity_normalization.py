"""Provider-identity normalization: requested slug vs observed actual.

Regression for the #334 live defect: the runner pins ``route.provider`` to a
model-id slug (e.g. ``nvidia/nemotron-3.5-super-vl:free``) while OpenRouter
reports the observed provider as a display name (``Nvidia`` / ``Google``)
and a dated resolved model.  ``response.route`` must carry the observed
actual identity, the requested slug stays in the distinct requested_*
fields, validation gates the selector, and tampered actual identities
still reject fail-closed.
"""

from __future__ import annotations

import pytest

from advisorai.gateway.adapters import TypedGatewayAdapter
from advisorai.gateway.policy import (
    GatewayPolicyConfig,
    GatewayPolicyError,
    PolicyGateway,
    ProviderRoutePolicy,
    ProviderTerms,
    RouteProfile,
)
from advisorai.ports import (
    GatewayDataClass,
    GatewayInvocationMode,
    GatewayMessage,
    GatewayRequest,
    GatewayRoute,
    GatewayTier,
    RouteTier,
)

SHAPES = [
    # (model_id slug, observed provider display name, resolved model)
    (
        "nvidia/nemotron-3.5-super-vl:free",
        "Nvidia",
        "nvidia/nemotron-3.5-super-vl-20261015:free",
    ),
    (
        "meta/muse-ember-1.1:free",
        "Google",
        "meta/muse-ember-1.1-20261208:free",
    ),
]

ENDPOINT_VARIANT = "free-text-profile"
PROOF = "sha256:proof"


def _profile_route(model_id: str) -> GatewayRoute:
    return GatewayRoute(
        provider=model_id,
        model=model_id,
        gateway="openrouter",
        schema_mode="text",
        endpoint_variant=ENDPOINT_VARIANT,
        terms_verified=True,
        terms_reference="openrouter:public-contributor-terms",
        retention_policy="public",
        training_policy="public-only",
    )


def _payload(model_id: str, observed: str, resolved: str) -> dict[str, object]:
    """Transport payload in the pre-fix slug shape (route_* = requested slug)."""
    return {
        "content": "done",
        "route_provider": model_id,
        "route_model": model_id,
        "route_gateway": "openrouter",
        "route_endpoint_variant": ENDPOINT_VARIANT,
        "actual_provider": observed,
        "actual_model": resolved,
        "actual_gateway": "openrouter",
        "actual_endpoint_variant": PROOF,
        "observed_provider_name": observed,
        "top_level_response_model": model_id,
        "resolved_endpoint_model": resolved,
        "requested_provider_selector": model_id,
        "requested_model": model_id,
        "requested_gateway": "openrouter",
        "requested_endpoint_selector": ENDPOINT_VARIANT,
        "endpoint_selector_proof": PROOF,
        "endpoint_selected": True,
        "billed_cost_usd": 0.0,
        "input_price_per_million": 0.0,
        "output_price_per_million": 0.0,
        "request_price_usd": 0.0,
    }


def _request(route: GatewayRoute) -> GatewayRequest:
    return GatewayRequest(
        route=route,
        messages=(GatewayMessage(role="user", content="summarize public evidence"),),
        prompt_version="identity-normalization-v1",
        invocation_mode=GatewayInvocationMode.TEXT,
        data_class=GatewayDataClass.PUBLIC,
    )


def _policy(model_id: str, *, mode: str = "allowlisted", **updates: object) -> ProviderRoutePolicy:
    values: dict[str, object] = {
        "route_tier": RouteTier.CONTRIBUTOR_PUBLIC,
        "provider_only": (model_id,),
        "model_only": (model_id,),
        "allow_fallbacks": False,
        "require_parameters": False,
        "require_billed_cost": False,
        "actual_identity_mode": mode,
    }
    values.update(updates)
    return ProviderRoutePolicy(**values)  # type: ignore[arg-type]


def _slug_response(model_id: str, observed: str, resolved: str):
    route = _profile_route(model_id)
    adapter = TypedGatewayAdapter(
        "slug-test", route, lambda _: _payload(model_id, observed, resolved)
    )
    return route, adapter.complete(_request(route))


@pytest.mark.parametrize(("model_id", "observed", "resolved"), SHAPES)
def test_slug_shape_normalizes_route_to_actual_and_validates(model_id, observed, resolved):
    route, response = _slug_response(model_id, observed, resolved)

    # response.route carries the OBSERVED actual identity...
    assert response.route.provider == observed
    assert response.route.model == resolved
    assert response.route.gateway == "openrouter"
    assert response.route.endpoint_variant == PROOF
    assert response.actual_provider == observed
    assert response.actual_model == resolved
    assert response.actual_endpoint_variant == PROOF
    # ...while the requested slug is preserved distinctly.
    assert response.requested_route == route
    assert response.requested_provider_selector == model_id
    assert response.requested_model == model_id
    assert response.requested_endpoint_selector == ENDPOINT_VARIANT
    assert response.endpoint_selector_proof == PROOF
    assert response.observed_provider_name == observed

    # Selector-gated validation passes in both allowlisted (runner) and
    # exact modes, against the pinned (requested-slug) route.
    _policy(model_id).validate_response(response, pinned_route=route, request=_request(route))
    _policy(model_id, mode="exact").validate_response(
        response, pinned_route=route, request=_request(route)
    )


@pytest.mark.parametrize(("model_id", "observed", "resolved"), SHAPES)
def test_policy_gateway_profile_accepts_slug_shape(model_id, observed, resolved):
    route = _profile_route(model_id)
    adapter = TypedGatewayAdapter(
        "slug-test", route, lambda _: _payload(model_id, observed, resolved)
    )
    terms = ProviderTerms.from_route(
        route, tier=GatewayTier.CONTRIBUTOR, allowed_data_classes=(GatewayDataClass.PUBLIC,)
    )
    private_terms = ProviderTerms.from_route(
        route.model_copy(
            update={
                "provider": "private-provider",
                "model": "private-model",
                "training_policy": "no_training_zdr",
                "retention_policy": "zero",
            }
        ),
        tier=GatewayTier.PRIVATE,
        allowed_data_classes=(GatewayDataClass.PUBLIC, GatewayDataClass.CONFIDENTIAL),
    )
    gateway = PolicyGateway(
        config=GatewayPolicyConfig(
            contributor_terms=terms,
            private_terms=private_terms,
            route_order=("identity-profile",),
            abstain_on_provider_failure=False,
        ),
        profiles=(
            RouteProfile(
                "identity-profile",
                RouteTier.CONTRIBUTOR_PUBLIC,
                adapter,
                _policy(model_id),
                terms,
            ),
        ),
    )

    # The caller request carries the runner slug route (no endpoint variant);
    # the profile aligns it to the pinned profile route.
    request = _request(
        GatewayRoute(provider=model_id, model=model_id, gateway="openrouter", schema_mode="text")
    )
    response = gateway.complete(request)

    assert response.actual_provider == observed
    assert response.route.provider == observed
    assert response.route.model == resolved
    assert response.requested_provider_selector == model_id
    assert response.requested_route is not None
    assert response.requested_route.provider == model_id


@pytest.mark.parametrize(("model_id", "observed", "resolved"), SHAPES)
def test_tamper_actual_provider_outside_observed_rejects(model_id, observed, resolved):
    route, response = _slug_response(model_id, observed, resolved)
    tampered = response.model_copy(
        update={
            "actual_provider": "Evil",
            "route": response.route.model_copy(update={"provider": "Evil"}),
        }
    )
    with pytest.raises(GatewayPolicyError, match="observed provider"):
        _policy(model_id).validate_response(tampered, pinned_route=route, request=_request(route))


def test_tamper_selector_outside_pinned_route_rejects():
    model_id, observed, resolved = SHAPES[0]
    route, response = _slug_response(model_id, observed, resolved)
    tampered = response.model_copy(
        update={
            "requested_provider_selector": "evil-slug",
            "observed_provider_name": "Evil",
            "actual_provider": "Evil",
            "route": response.route.model_copy(update={"provider": "Evil"}),
        }
    )
    with pytest.raises(GatewayPolicyError, match="selector differs"):
        _policy(model_id).validate_response(tampered, pinned_route=route, request=_request(route))


def test_tamper_actual_outside_allowlist_rejects():
    model_id, observed, resolved = SHAPES[1]
    route, response = _slug_response(model_id, observed, resolved)
    policy = _policy(model_id, provider_only=("other-slug",), model_only=("other-model",))
    with pytest.raises(GatewayPolicyError, match="outside"):
        policy.validate_response(response, pinned_route=route, request=_request(route))


def test_tamper_endpoint_variant_rejects():
    model_id, observed, resolved = SHAPES[0]
    route, response = _slug_response(model_id, observed, resolved)
    tampered = response.model_copy(
        update={
            "actual_endpoint_variant": "sha256:evil",
            "endpoint_variant": "sha256:evil",
            "route": response.route.model_copy(update={"endpoint_variant": "sha256:evil"}),
        }
    )
    with pytest.raises(GatewayPolicyError, match="endpoint variant"):
        _policy(model_id).validate_response(tampered, pinned_route=route, request=_request(route))


def test_legacy_equal_identity_shape_unchanged():
    route = GatewayRoute(
        provider="provider",
        model="model",
        gateway="litellm",
        endpoint_variant="provider/model",
    )
    adapter = TypedGatewayAdapter(
        "legacy",
        route,
        lambda _: {
            "content": "ok",
            "actual_provider": "provider",
            "actual_model": "model",
            "actual_gateway": "litellm",
            "actual_endpoint_variant": "provider/model",
        },
    )
    response = adapter.complete(_request(route))

    assert response.route == route
    assert response.actual_provider == "provider"
    policy = ProviderRoutePolicy(
        route_tier=RouteTier.CONTRIBUTOR_PUBLIC,
        provider_only=("provider",),
        model_only=("model",),
        allow_fallbacks=False,
        actual_identity_mode="exact",
        require_parameters=False,
        require_billed_cost=False,
    )
    policy.validate_response(response, pinned_route=route, request=_request(route))
