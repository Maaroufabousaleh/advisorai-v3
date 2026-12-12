"""PromptCompiler / ExactResponseCache / provider cache telemetry tests.

All transports are fakes; no network is used.
"""

from advisorai.gateway import (
    ExactResponseCache,
    GatewayPolicyConfig,
    PolicyGateway,
    PromptBlock,
    PromptCompiler,
    ProviderRoutePolicy,
    ProviderTerms,
    RouteProfile,
    TypedGatewayAdapter,
    exact_cache_key,
    extract_cached_tokens,
    provider_cache_telemetry,
)
from advisorai.ports import (
    GatewayDataClass,
    GatewayInvocationMode,
    GatewayMessage,
    GatewayRequest,
    GatewayResponse,
    GatewayRoute,
    GatewayTier,
    RouteTier,
)

ROUTE = GatewayRoute(
    provider="public-provider",
    model="public-model",
    gateway="public-direct",
    endpoint_variant="public-endpoint",
    retention_policy="public",
    training_policy="public-only",
    terms_verified=True,
    terms_reference="terms:public",
)


def _request(**updates) -> GatewayRequest:
    values = {
        "route": ROUTE,
        "messages": (GatewayMessage(role="user", content="public request"),),
        "prompt_version": "prompt-test-v1",
        "data_class": GatewayDataClass.PUBLIC,
    }
    values.update(updates)
    return GatewayRequest(**values)


def _response(request: GatewayRequest, **updates) -> GatewayResponse:
    values = {
        "request_id": request.request_id,
        "route": ROUTE,
        "content": "answer",
        "typed_payload": {"ok": True},
        "latency_ms": 3,
        "input_tokens": 11,
        "output_tokens": 7,
        "estimated_cost_usd": 0.01,
        "finish_reason": "stop",
        "actual_provider": ROUTE.provider,
        "actual_model": ROUTE.model,
        "actual_gateway": ROUTE.gateway,
    }
    values.update(updates)
    return GatewayResponse(**values)


def _key_for(request: GatewayRequest) -> str:
    compiler = PromptCompiler()
    compiled = compiler.compile_request(request)
    return exact_cache_key(
        request=request,
        compiled_prompt_sha=compiler.cache_prompt_sha(request, compiled),
        provider=request.route.provider,
        model_id=request.route.model,
    )


# ---------------------------------------------------------------------------
# PromptCompiler
# ---------------------------------------------------------------------------


def test_compiler_deterministic_and_stable_order():
    blocks = [
        PromptBlock(kind="task", content="decide", source_index=3),
        PromptBlock(kind="evidence", content="ev-1", priority=5, source_index=1),
        PromptBlock(kind="instruction", content="be precise", source_index=0),
        PromptBlock(kind="schema", content='{"type":"object"}', source_index=2),
        PromptBlock(kind="history", content="earlier turn", source_index=4),
    ]
    compiler = PromptCompiler()
    first = compiler.compile_blocks(blocks)
    second = compiler.compile_blocks(list(reversed(blocks)))
    assert first.sha256 == second.sha256
    assert first.text == second.text
    positions = [
        first.text.index(marker)
        for marker in ("[instructions]", "[schema]", "[evidence]", "[task]")
    ]
    assert positions == sorted(positions)
    assert "be precise" in first.system_text
    assert "ev-1" not in first.system_text


def test_compiler_dedups_exact_blocks_only():
    blocks = [
        PromptBlock(kind="instruction", content="same rule", source_index=0),
        PromptBlock(kind="instruction", content="same rule", source_index=1),
        PromptBlock(kind="history", content="same rule", source_index=2),
        PromptBlock(kind="evidence", content="same rule!", source_index=3),
        PromptBlock(kind="evidence", content="evidence body", source_index=4),
    ]
    compiled = PromptCompiler().compile_blocks(blocks)
    assert compiled.text.splitlines().count("same rule") == 1
    assert "same rule!" in compiled.text  # near-duplicate is NOT rewritten/removed
    assert compiled.deduplicated_block_shas


def test_compiler_trim_drops_lowest_priority_evidence_never_protected():
    blocks = [
        PromptBlock(kind="instruction", content="I" * 40, source_index=0),
        PromptBlock(kind="schema", content="S" * 40, source_index=1),
        PromptBlock(kind="source_ref", content="src-1", source_index=2),
        PromptBlock(kind="cutoff", content="as_of 2026-12-11", source_index=3),
        PromptBlock(kind="negative_evidence", content="no evidence of X", source_index=4),
        PromptBlock(kind="evidence", content="drop me " + "d" * 200, priority=0, source_index=5),
        PromptBlock(kind="evidence", content="keep me " + "k" * 60, priority=10, source_index=6),
        PromptBlock(kind="task", content="answer the question", source_index=7),
    ]
    compiled = PromptCompiler(context_budget_tokens=80).compile_blocks(blocks)
    assert "drop me" not in compiled.text
    assert "keep me" in compiled.text
    for protected_text in (
        "I" * 40,
        "S" * 40,
        "src-1",
        "as_of 2026-12-11",
        "no evidence of X",
        "answer the question",
    ):
        assert protected_text in compiled.text
    assert compiled.dropped_block_shas


def test_compiler_over_budget_keeps_protected_and_reports():
    blocks = [
        PromptBlock(kind="instruction", content="x" * 400, source_index=0),
        PromptBlock(kind="evidence", content="y" * 400, priority=0, source_index=1),
        PromptBlock(kind="task", content="t" * 40, source_index=2),
    ]
    compiled = PromptCompiler(context_budget_tokens=10).compile_blocks(blocks)
    assert "y" * 10 not in compiled.text  # droppable evidence was dropped
    assert "x" * 400 in compiled.text  # protected instruction survives
    assert compiled.over_budget is True


def test_compiler_never_rewrites_block_text():
    contents = ["Rule: cite sources.", "Evidence: revenue grew.", "Task: summarize."]
    blocks = [
        PromptBlock(kind="instruction", content=contents[0], source_index=0),
        PromptBlock(kind="evidence", content=contents[1], source_index=1),
        PromptBlock(kind="task", content=contents[2], source_index=2),
    ]
    compiled = PromptCompiler().compile_blocks(blocks)
    for content in contents:
        assert compiled.text.count(content) == 1


def test_compiler_request_classification_and_tagged_priorities():
    request = _request(
        messages=(
            GatewayMessage(role="system", content="sys rule"),
            GatewayMessage(role="user", content="[evidence priority=9] important evidence"),
            GatewayMessage(role="user", content="[evidence priority=1] minor evidence"),
            GatewayMessage(role="assistant", content="prior assistant turn"),
            GatewayMessage(role="user", content="final question"),
        )
    )
    compiled = PromptCompiler().compile_request(request)
    assert compiled.text.index("[instructions]") < compiled.text.index("[evidence]")
    assert compiled.text.index("[evidence]") < compiled.text.index("[task]")
    assert "final question" in compiled.text
    assert "important evidence" in compiled.text
    assert "[evidence priority=9]" not in compiled.text  # tag consumed, text verbatim


def test_compiler_apply_text_replaces_messages_structured_passes_through():
    compiler = PromptCompiler()
    text_request = _request(
        invocation_mode=GatewayInvocationMode.TEXT,
        messages=(
            GatewayMessage(role="system", content="rule"),
            GatewayMessage(role="user", content="question"),
        ),
    )
    compiled = compiler.compile_request(text_request)
    applied = compiler.apply_to_request(text_request, compiled)
    assert len(applied.messages) == 1
    assert applied.messages[0].content == compiled.text

    structured = _request(
        messages=(
            GatewayMessage(role="system", content="rule"),
            GatewayMessage(role="system", content="rule"),
            GatewayMessage(role="user", content="evidence user text untouched"),
        )
    )
    compiled_s = compiler.compile_request(structured)
    applied_s = compiler.apply_to_request(structured, compiled_s)
    assert applied_s.messages[0].role == "system"
    assert applied_s.messages[0].content == compiled_s.system_text
    # Non-system (structured payload) messages pass through byte-identical.
    assert applied_s.messages[1:] == structured.messages[2:]


def test_compiler_token_estimate_is_labeled_estimate():
    compiled = PromptCompiler().compile_request(_request())
    meta = compiled.metadata()
    assert meta["prompt_token_estimate_basis"] == "char_div_4_estimate"
    assert meta["prompt_token_estimate"] == (len(compiled.text) + 3) // 4


def test_council_prompt_benchmark_reduction():
    """Representative council-shaped prompt: duplicated system + history."""
    system = "You are a council specialist. Cite evidence ids. Never invent orders. " * 6
    evidence = "Filing excerpt: revenue, margins, guidance, and risk factors. " * 10
    messages = [GatewayMessage(role="system", content=system)]
    for _ in range(4):  # history repeats system + evidence verbatim per turn
        messages.append(GatewayMessage(role="assistant", content=system))
        messages.append(GatewayMessage(role="user", content=evidence))
    messages.append(GatewayMessage(role="user", content="Give your specialist view."))
    request = _request(messages=tuple(messages))
    raw_chars = sum(len(m.content) for m in request.messages)
    compiled = PromptCompiler().compile_request(request)
    assert compiled.char_count < raw_chars
    assert compiled.text.count(system.strip()) == 1
    assert compiled.estimated_tokens < (raw_chars + 3) // 4


# ---------------------------------------------------------------------------
# ExactResponseCache
# ---------------------------------------------------------------------------


def test_cache_key_sensitivity(tmp_path):
    base = _request(provider_options={"as_of_cutoff": "2026-12-11", "data_snapshot_id": "snap-1"})
    key = _key_for(base)
    assert key == _key_for(base)  # deterministic
    variants = [
        _request(provider_options={"as_of_cutoff": "2026-12-12", "data_snapshot_id": "snap-1"}),
        _request(provider_options={"as_of_cutoff": "2026-12-11", "data_snapshot_id": "snap-2"}),
        _request(
            prompt_version="prompt-test-v2",
            provider_options={"as_of_cutoff": "2026-12-11", "data_snapshot_id": "snap-1"},
        ),
    ]
    for variant in variants:
        assert _key_for(variant) != key
    # Schema change misses.
    from advisorai.ports import GatewayOutputKind

    assert (
        _key_for(
            _request(
                output_kind=GatewayOutputKind.CLAIM_LIST,
                provider_options={"as_of_cutoff": "2026-12-11", "data_snapshot_id": "snap-1"},
            )
        )
        != key
    )
    # Model change misses (requested model identity is keyed).
    other_route = ROUTE.model_copy(update={"model": "other-model"})
    assert (
        _key_for(
            _request(
                route=other_route,
                provider_options={"as_of_cutoff": "2026-12-11", "data_snapshot_id": "snap-1"},
            )
        )
        != key
    )


def test_cache_never_stores_restricted(tmp_path):
    cache = ExactResponseCache(tmp_path / "cache.jsonl")
    for updates in (
        {"privacy_class": "restricted"},
        {"privacy_class": "secret"},
        {"data_class": GatewayDataClass.CONFIDENTIAL},
        {"data_class": GatewayDataClass.SECRET_EXECUTION},
    ):
        request = _request(**updates)
        assert cache.put(_key_for(request), request=request, response=_response(request)) is False
    assert len(cache) == 0


def test_cache_ttl_expiry(tmp_path):
    now = [1000.0]
    cache = ExactResponseCache(tmp_path / "cache.jsonl", ttl_seconds=10, _clock=lambda: now[0])
    request = _request()
    assert cache.put(_key_for(request), request=request, response=_response(request)) is True
    assert cache.get(_key_for(request)) is not None
    now[0] = 1011.0
    assert cache.get(_key_for(request)) is None


def test_cache_only_valid_responses(tmp_path):
    cache = ExactResponseCache(tmp_path / "cache.jsonl")
    structured = _request()
    # Validated structured payload: stored.
    assert (
        cache.put(_key_for(structured), request=structured, response=_response(structured)) is True
    )
    # Invalid typed payload for the requested schema: refused.
    from advisorai.ports import GatewayOutputKind

    claim_request = _request(output_kind=GatewayOutputKind.CLAIM_LIST)
    bad = _response(claim_request, typed_payload={"not_claims": 1})
    assert cache.put(_key_for(claim_request), request=claim_request, response=bad) is False
    # Text must finish=stop.
    text_request = _request(invocation_mode=GatewayInvocationMode.TEXT)
    assert (
        cache.put(
            _key_for(text_request),
            request=text_request,
            response=_response(text_request, finish_reason="length", typed_payload=None),
        )
        is False
    )
    assert (
        cache.put(
            _key_for(text_request),
            request=text_request,
            response=_response(text_request, finish_reason="stop", typed_payload=None),
        )
        is True
    )


def test_cache_hit_provenance_zero_cost(tmp_path):
    cache = ExactResponseCache(tmp_path / "cache.jsonl")
    request = _request()
    key = _key_for(request)
    assert cache.put(key, request=request, response=_response(request)) is True
    stored = cache.get(key)
    assert stored is not None
    hit = cache.synthetic_response(stored, request=request, route=ROUTE, cache_key=key)
    assert hit.input_tokens == 0 and hit.output_tokens == 0
    assert hit.estimated_cost_usd == 0
    assert hit.routing_metadata["cache_hit"] is True
    assert hit.routing_metadata["original_input_tokens"] == 11
    assert hit.routing_metadata["original_actual_model"] == ROUTE.model
    assert hit.content == "answer"


def test_cache_fifo_cap_and_sanitization(tmp_path):
    path = tmp_path / "cache.jsonl"
    cache = ExactResponseCache(path, max_bytes=1200)
    keys = []
    for index in range(6):
        request = _request(prompt_version=f"v{index}")
        # Secret-shaped key in a generic payload must never reach disk.
        response = _response(request, typed_payload={"ok": True, "api_key": "sk-live-secret-value"})
        key = _key_for(request)
        keys.append(key)
        assert cache.put(key, request=request, response=response) is True
    on_disk = path.read_text(encoding="utf-8")
    assert "sk-live-secret-value" not in on_disk
    assert len(cache) < 6  # FIFO rotation evicted the oldest records
    assert cache.get(keys[0]) is None
    assert cache.get(keys[-1]) is not None


def test_cache_rebuilds_index_from_file(tmp_path):
    path = tmp_path / "cache.jsonl"
    request = _request()
    ExactResponseCache(path).put(_key_for(request), request=request, response=_response(request))
    reopened = ExactResponseCache(path)
    assert reopened.get(_key_for(request)) is not None


# ---------------------------------------------------------------------------
# Provider cache telemetry
# ---------------------------------------------------------------------------


def test_extract_cached_tokens_shapes():
    assert extract_cached_tokens({"usage": {"prompt_tokens_details": {"cached_tokens": 42}}}) == 42
    assert extract_cached_tokens({"usage": {"cached_tokens": 7}}) == 7
    assert extract_cached_tokens({"usageMetadata": {"cachedContentTokenCount": 9}}) == 9
    assert extract_cached_tokens({"prompt_tokens_details": {"cached_tokens": 3}}) == 3
    assert extract_cached_tokens({"usage": {"prompt_tokens": 5}}) is None
    assert (
        extract_cached_tokens({"usage": {"prompt_tokens_details": {"cached_tokens": True}}}) is None
    )
    assert provider_cache_telemetry({"usage": {"cached_tokens": 0}})["cached_tokens"] == 0
    assert provider_cache_telemetry({}) == {}


# ---------------------------------------------------------------------------
# PolicyGateway integration (fake adapter, no network)
# ---------------------------------------------------------------------------


def _profile_gateway(
    tmp_path, transport, *, compile_enabled=False, budget=None, cache=None, adapter_kwargs=None
):
    def payload(request, body):
        return {
            **body,
            "actual_provider": body.get("actual_provider", request.route.provider),
            "actual_model": body.get("actual_model", request.route.model),
            "actual_gateway": body.get("actual_gateway", request.route.gateway),
            "actual_endpoint_variant": body.get(
                "actual_endpoint_variant", request.route.endpoint_variant
            ),
            "billed_cost_usd": body.get("billed_cost_usd", 0),
        }

    adapter = TypedGatewayAdapter(
        "public",
        ROUTE,
        lambda request: payload(request, transport(request)),
        **(adapter_kwargs or {}),
    )
    terms = ProviderTerms.from_route(
        ROUTE, tier=GatewayTier.CONTRIBUTOR, allowed_data_classes=(GatewayDataClass.PUBLIC,)
    )
    policy = ProviderRoutePolicy(
        route_tier=RouteTier.CONTRIBUTOR_PUBLIC,
        provider_only=(ROUTE.provider,),
        model_only=(ROUTE.model,),
        data_collection="deny",
        allow_fallbacks=False,
        actual_identity_mode="exact",
        require_parameters=False,
        require_billed_cost=False,
    )
    profile = RouteProfile(
        "public",
        RouteTier.CONTRIBUTOR_PUBLIC,
        adapter,
        policy,
        terms,
        prompt_compile_enabled=compile_enabled,
        prompt_context_budget_tokens=budget,
        exact_cache_enabled=cache is not None,
        exact_cache=cache,
    )
    config = GatewayPolicyConfig(
        contributor_terms=terms,
        private_terms=ProviderTerms.from_route(
            ROUTE.model_copy(
                update={
                    "provider": "private-provider",
                    "model": "private-model",
                    "training_policy": "no_training_zdr",
                    "retention_policy": "zero",
                }
            ),
            tier=GatewayTier.PRIVATE,
            allowed_data_classes=(GatewayDataClass.PUBLIC, GatewayDataClass.CONFIDENTIAL),
        ),
        route_order=("public",),
    )
    return PolicyGateway(config=config, profiles=(profile,))


def test_gateway_default_off_no_compile_no_cache(tmp_path):
    calls = []
    seen = []

    def transport(request):
        calls.append(1)
        seen.append([m.content for m in request.messages])
        return {
            "content": "x",
            "typed_payload": {"ok": True},
            "input_tokens": 5,
            "output_tokens": 2,
        }

    gateway = _profile_gateway(tmp_path, transport)
    request = _request(
        messages=(
            GatewayMessage(role="system", content="dup rule"),
            GatewayMessage(role="system", content="dup rule"),
            GatewayMessage(role="user", content="question"),
        )
    )
    gateway.complete(request)
    gateway.complete(_request(messages=request.messages, prompt_version=request.prompt_version))
    assert len(calls) == 2  # no caching by default
    assert seen[0].count("dup rule") == 2  # no compilation by default


def test_gateway_compile_and_cache_hit(tmp_path):
    calls = []
    seen = []

    def transport(request):
        calls.append(1)
        seen.append([m.content for m in request.messages])
        return {
            "content": "cached answer",
            "typed_payload": {"ok": True},
            "input_tokens": 20,
            "output_tokens": 4,
            "estimated_cost_usd": 0.002,
            "usage": {"prompt_tokens_details": {"cached_tokens": 13}},
            "cost_metadata": {"usage": {"prompt_tokens_details": {"cached_tokens": 13}}},
        }

    cache = ExactResponseCache(tmp_path / "exact.jsonl")
    gateway = _profile_gateway(tmp_path, transport, compile_enabled=True, cache=cache)
    request = _request(
        messages=(
            GatewayMessage(role="system", content="dup rule"),
            GatewayMessage(role="system", content="dup rule"),
            GatewayMessage(role="user", content="[evidence priority=1] ev"),
            GatewayMessage(role="user", content="question"),
        ),
        provider_options={"as_of_cutoff": "2026-12-11"},
    )
    first = gateway.complete(request)
    assert len(calls) == 1
    # Structured mode: system compiled/deduped, user messages pass through.
    assert seen[0][0].count("dup rule") == 1
    assert seen[0][1:] == ["[evidence priority=1] ev", "question"]
    assert first.routing_metadata["provider_input_tokens"] == 20
    assert first.routing_metadata["prompt_token_estimate_basis"] == "char_div_4_estimate"
    assert first.routing_metadata["cached_tokens"] == 13

    second = gateway.complete(
        _request(messages=request.messages, provider_options={"as_of_cutoff": "2026-12-11"})
    )
    assert len(calls) == 1  # exact hit: no fresh provider call
    assert second.routing_metadata["cache_hit"] is True
    assert second.input_tokens == 0 and second.estimated_cost_usd == 0
    assert second.routing_metadata["original_input_tokens"] == 20
    assert second.content == "cached answer"

    third = gateway.complete(
        _request(messages=request.messages, provider_options={"as_of_cutoff": "2026-12-12"})
    )
    assert len(calls) == 2  # cutoff change misses
    assert third.routing_metadata.get("cache_hit") is not True


def test_gateway_restricted_never_cached(tmp_path):
    calls = []

    def transport(request):
        calls.append(1)
        return {"content": "x", "typed_payload": {"ok": True}}

    cache = ExactResponseCache(tmp_path / "exact.jsonl")
    gateway = _profile_gateway(
        tmp_path, transport, cache=cache, adapter_kwargs={"privacy_class": "restricted"}
    )
    request = _request(privacy_class="restricted")
    gateway.complete(request)
    gateway.complete(_request(privacy_class="restricted"))
    assert len(calls) == 2
    assert len(cache) == 0


def test_gateway_text_compile_trims_evidence(tmp_path):
    seen = []

    def transport(request):
        seen.append([m.content for m in request.messages])
        return {
            "content": "text answer",
            "finish_reason": "stop",
            "input_tokens": 9,
            "output_tokens": 3,
        }

    gateway = _profile_gateway(tmp_path, transport, compile_enabled=True, budget=60)
    request = _request(
        invocation_mode=GatewayInvocationMode.TEXT,
        messages=(
            GatewayMessage(role="system", content="rule"),
            GatewayMessage(role="user", content="[evidence priority=0] " + "d" * 300),
            GatewayMessage(role="user", content="[cutoff] as_of 2026-12-11"),
            GatewayMessage(role="user", content="final task"),
        ),
    )
    response = gateway.complete(request)
    assert len(seen[0]) == 1
    compiled_text = seen[0][0]
    assert "d" * 50 not in compiled_text  # low-priority evidence trimmed
    assert "as_of 2026-12-11" in compiled_text  # protected cutoff retained
    assert "final task" in compiled_text
    assert response.routing_metadata["provider_input_tokens"] == 9
