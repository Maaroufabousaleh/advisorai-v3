"""Phase-2 streaming: policy pass-through + endpoint incremental emission.

All delegates are offline fakes.  Pins: chunks arrive before completion,
streamed calls bypass the exact-response cache, fallback/retry only before
the first chunk, priced/unverified delegates abort pre-chunk with zero
chunks emitted, mid-stream failure terminates without ``[DONE]``, and the
terminal-chunk record shape matches ``complete()`` (plus additive
``first_token_latency_ms`` at the endpoint).
"""

from __future__ import annotations

import http.client
import json
import queue
import socket
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from advisorai.api.local_endpoint import (
    ADVISOR_FAST,
    AgentToken,
    AliasProfile,
    create_local_endpoint_app,
    hash_agent_token,
)
from advisorai.gateway import (
    ExactResponseCache,
    FreeFirstGatewayAdapter,
    GatewayPolicyConfig,
    GatewayRecorder,
    PolicyGateway,
    ProviderRoutePolicy,
    ProviderTerms,
    RouteProfile,
    TierLevel,
    TierRouter,
    TierRouterError,
)
from advisorai.gateway.core import GatewayFailure
from advisorai.ports import (
    GatewayChunk,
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
    provider="fake-provider",
    model="fake-model",
    gateway="fake-gateway",
    endpoint_variant="endpoint",
    retention_policy="30d",
    training_policy="opt_out_no_training",
    terms_verified=True,
    terms_reference="contract:fake-v1",
)


class Fake429(RuntimeError):
    status_code = 429


def _response(request: GatewayRequest, content: str) -> GatewayResponse:
    return GatewayResponse(
        request_id=request.request_id,
        route=request.route,
        requested_route=request.route,
        content=content,
        finish_reason="stop",
        invocation_mode=request.invocation_mode,
        output_kind=request.output_kind,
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
    )


class StreamingFake:
    """Fake delegate exposing both complete() and stream_complete()."""

    name = "streaming_fake"
    zero_price_verified = True
    paid_capability = False

    def __init__(
        self,
        route: GatewayRoute = ROUTE,
        *,
        chunks: tuple[str, ...] = ("Hel", "lo"),
        fail_before: BaseException | None = None,
        fail_after_chunks: int | None = None,
        gate: threading.Event | None = None,
    ) -> None:
        self.route = route
        self.chunks = chunks
        self.fail_before = fail_before
        self.fail_after_chunks = fail_after_chunks
        self.gate = gate
        self.requests: list[GatewayRequest] = []
        self.entered = threading.Event()

    def complete(self, request: GatewayRequest) -> GatewayResponse:
        self.requests.append(request)
        return _response(request, "".join(self.chunks))

    def stream_complete(self, request: GatewayRequest) -> Iterator[GatewayChunk]:
        self.requests.append(request)
        self.entered.set()
        if self.fail_before is not None:
            raise self.fail_before
        for index, piece in enumerate(self.chunks):
            if self.fail_after_chunks is not None and index == self.fail_after_chunks:
                raise RuntimeError("mid-stream provider failure")
            if index == 1 and self.gate is not None:
                assert self.gate.wait(timeout=10)
            yield GatewayChunk(request_id=request.request_id, content_delta=piece)
        yield GatewayChunk(
            request_id=request.request_id,
            finish_reason="stop",
            input_tokens=3,
            output_tokens=2,
            response=_response(request, "".join(self.chunks)),
        )


class CompleteOnlyFake:
    name = "complete_only_fake"

    def __init__(self, route: GatewayRoute = ROUTE) -> None:
        self.route = route
        self.requests: list[GatewayRequest] = []

    def complete(self, request: GatewayRequest) -> GatewayResponse:
        self.requests.append(request)
        return _response(request, "buffered")


def _request(route: GatewayRoute = ROUTE, **updates: Any) -> GatewayRequest:
    values: dict[str, Any] = {
        "route": route,
        "messages": (GatewayMessage(role="user", content="hello"),),
        "prompt_version": "stream-p2-test-v1",
        "task_kind": "summarize",
        "data_class": GatewayDataClass.PUBLIC,
        "invocation_mode": GatewayInvocationMode.TEXT,
    }
    values.update(updates)
    return GatewayRequest(**values)


def _terms(route: GatewayRoute, tier: GatewayTier) -> ProviderTerms:
    return ProviderTerms.from_route(
        route,
        tier=tier,
        allowed_data_classes=(GatewayDataClass.PUBLIC, GatewayDataClass.INTERNAL_SANITIZED),
    )


def _legacy_policy(adapter: object, recorder: GatewayRecorder) -> PolicyGateway:
    private_route = ROUTE.model_copy(update={"model": "private-model"})
    return PolicyGateway(
        contributor=adapter,  # type: ignore[arg-type]
        private=None,
        config=GatewayPolicyConfig(
            contributor_terms=_terms(ROUTE, GatewayTier.CONTRIBUTOR),
            private_terms=_terms(private_route, GatewayTier.PRIVATE),
        ),
        recorder=recorder,
    )


def _profile_policy(
    adapter: object, recorder: GatewayRecorder, cache: ExactResponseCache | None = None
) -> PolicyGateway:
    terms = _terms(ROUTE, GatewayTier.CONTRIBUTOR)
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
    profile = RouteProfile(
        "public",
        RouteTier.CONTRIBUTOR_PUBLIC,
        adapter,  # type: ignore[arg-type]
        policy,
        terms,
        exact_cache_enabled=cache is not None,
        exact_cache=cache,
    )
    private_route = ROUTE.model_copy(update={"model": "private-model"})
    return PolicyGateway(
        config=GatewayPolicyConfig(
            contributor_terms=terms,
            private_terms=_terms(private_route, GatewayTier.PRIVATE),
        ),
        profiles=(profile,),
        recorder=recorder,
    )


def _token() -> AgentToken:
    return AgentToken(
        name="owner",
        token_sha256=hash_agent_token("owner-secret"),
        allowed_aliases=(ADVISOR_FAST,),
        allowed_tiers_max=TierLevel.coerce("L4"),  # type: ignore[arg-type]
        privacy_max="public",
    )


def _endpoint_app(delegate: object, recorder: GatewayRecorder) -> Any:
    profile = AliasProfile(
        alias=ADVISOR_FAST,
        tier_min=TierLevel.L1,
        tier_max=TierLevel.L2,
        output_mode="text",
        delegate=delegate,  # type: ignore[arg-type]
    )
    return create_local_endpoint_app(
        tokens=(_token(),),
        profiles={ADVISOR_FAST: profile},
        recorder=recorder,
    )


def _chat_payload(**extra: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "model": ADVISOR_FAST,
        "messages": [{"role": "user", "content": "hello"}],
        "stream": True,
    }
    payload.update(extra)
    return payload


_AUTH = {"Authorization": "Bearer owner-secret"}


def _sse_content(text: str) -> str:
    parts: list[str] = []
    for block in text.split("\n\n"):
        if not block.strip():
            continue
        data = block[len("data: ") :]
        if data == "[DONE]":
            continue
        event = json.loads(data)
        for choice in event.get("choices") or []:
            parts.append(str(choice.get("delta", {}).get("content") or ""))
    return "".join(parts)


# ---------------------------------------------------------------------------
# TierRouter pass-through
# ---------------------------------------------------------------------------


def test_tier_router_stream_passes_chunks_and_enriches_terminal() -> None:
    fake = StreamingFake()
    router = TierRouter(delegates={TierLevel.L1: fake}, route=ROUTE)
    chunks = list(router.stream_complete(_request()))
    assert [c.content_delta for c in chunks] == ["Hel", "lo", ""]
    terminal = chunks[-1]
    assert terminal.response is not None
    assert terminal.response.content == "Hello"
    assert terminal.response.routing_metadata["tier"] == "L1"


def test_tier_router_unverified_price_aborts_pre_chunk_with_zero_dispatch() -> None:
    fake = StreamingFake()
    fake.zero_price_verified = False  # type: ignore[attr-defined]
    router = TierRouter(delegates={TierLevel.L1: fake}, route=ROUTE)
    with pytest.raises(TierRouterError):
        list(router.stream_complete(_request()))
    assert fake.requests == []


def test_tier_router_fallback_only_before_first_chunk() -> None:
    first = StreamingFake(fail_before=RuntimeError("down"))
    second = StreamingFake()
    router = TierRouter(delegates={TierLevel.L1: (first, second)}, route=ROUTE)
    chunks = list(router.stream_complete(_request()))
    assert "".join(c.content_delta for c in chunks) == "Hello"
    assert len(first.requests) == 1
    assert len(second.requests) == 1


def test_tier_router_mid_stream_failure_never_switches_delegate() -> None:
    first = StreamingFake(fail_after_chunks=1)
    second = StreamingFake()
    router = TierRouter(delegates={TierLevel.L1: (first, second)}, route=ROUTE)
    seen: list[str] = []
    with pytest.raises(TierRouterError):
        for chunk in router.stream_complete(_request()):
            seen.append(chunk.content_delta)
    assert seen == ["Hel"]
    assert second.requests == []


def test_tier_router_complete_only_delegate_streams_buffered_terminal() -> None:
    fake = CompleteOnlyFake()
    fake.zero_price_verified = True  # type: ignore[attr-defined]
    router = TierRouter(delegates={TierLevel.L1: fake}, route=ROUTE)
    chunks = list(router.stream_complete(_request()))
    assert len(chunks) == 1
    assert chunks[0].response is not None
    assert chunks[0].response.content == "buffered"


# ---------------------------------------------------------------------------
# FreeFirst pass-through
# ---------------------------------------------------------------------------


def _free_first(fakes: dict[str, StreamingFake], recorder: GatewayRecorder) -> FreeFirstGatewayAdapter:
    catalogue = {
        "data": [
            {
                "id": model,
                "pricing": {"prompt": "0", "completion": "0", "request": "0"},
                "supported_parameters": ["structured_outputs", "tools"],
            }
            for model in fakes
        ]
    }
    template = ROUTE.model_copy(update={"model": next(iter(fakes))})
    return FreeFirstGatewayAdapter(
        route=template,
        adapter_factory=lambda route: fakes[route.model],
        catalogue=catalogue,
        candidate_models=tuple(fakes),
        pinned_model=next(iter(fakes)),
        requests_per_minute=None,
        backoff_steps_seconds=(0.0,),
        jitter=lambda cap: 0.0,
        sleeper=lambda seconds: None,
        recorder=recorder,
    )


def _free_route(model: str) -> GatewayRoute:
    return ROUTE.model_copy(update={"model": model})


def test_free_first_rotates_before_first_chunk_then_streams() -> None:
    recorder = GatewayRecorder()
    fakes = {
        "free-one": StreamingFake(_free_route("free-one"), fail_before=Fake429("busy")),
        "free-two": StreamingFake(_free_route("free-two")),
    }
    adapter = _free_first(fakes, recorder)
    chunks = list(adapter.stream_complete(_request(_free_route("free-one"))))
    assert "".join(c.content_delta for c in chunks) == "Hello"
    terminal = chunks[-1]
    assert terminal.response is not None
    assert terminal.response.routing_metadata["candidate_model"] == "free-two"
    assert len(fakes["free-one"].requests) == 1
    assert recorder.calls[-1].succeeded is True


def test_free_first_mid_stream_failure_records_and_raises() -> None:
    recorder = GatewayRecorder()
    fakes = {
        "free-one": StreamingFake(_free_route("free-one"), fail_after_chunks=1),
        "free-two": StreamingFake(_free_route("free-two")),
    }
    adapter = _free_first(fakes, recorder)
    seen: list[str] = []
    with pytest.raises(GatewayFailure):
        for chunk in adapter.stream_complete(_request(_free_route("free-one"))):
            seen.append(chunk.content_delta)
    assert seen == ["Hel"]
    assert fakes["free-two"].requests == []
    assert recorder.calls[-1].succeeded is False


# ---------------------------------------------------------------------------
# PolicyGateway pass-through + record shape + cache bypass
# ---------------------------------------------------------------------------


def test_policy_legacy_stream_terminal_record_matches_complete_shape() -> None:
    recorder = GatewayRecorder()
    fake = StreamingFake()
    gateway = _legacy_policy(fake, recorder)
    request = _request()
    completed = gateway.complete(request)
    chunks = list(gateway.stream_complete(request))
    terminal = chunks[-1]
    assert terminal.response is not None
    assert terminal.response.content == completed.content
    assert terminal.response.tier == completed.tier
    complete_record = recorder.calls[0].model_dump()
    stream_record = recorder.calls[1].model_dump()
    for key in ("latency_ms", "first_token_latency_ms", "recorded_at"):
        complete_record.pop(key)
        stream_record.pop(key)
    assert stream_record == complete_record
    assert recorder.calls[0].first_token_latency_ms is None
    assert recorder.calls[1].first_token_latency_ms is None


def test_policy_profile_stream_bypasses_exact_cache(tmp_path: Path) -> None:
    recorder = GatewayRecorder()
    cache_path = tmp_path / "exact.jsonl"
    cache = ExactResponseCache(cache_path)
    fake = StreamingFake()
    gateway = _profile_policy(fake, recorder, cache=cache)
    request = _request()
    chunks = list(gateway.stream_complete(request))
    assert "".join(c.content_delta for c in chunks) == "Hello"
    assert len(fake.requests) == 1
    assert not cache_path.exists() or cache_path.stat().st_size == 0
    # complete() still populates and then replays from the cache.
    gateway.complete(request)
    assert len(fake.requests) == 2
    gateway.complete(request)
    assert len(fake.requests) == 2


def test_policy_stream_mid_stream_failure_records_one_failed_attempt() -> None:
    recorder = GatewayRecorder()
    fake = StreamingFake(fail_after_chunks=1)
    gateway = _legacy_policy(fake, recorder)
    seen: list[str] = []
    with pytest.raises(RuntimeError, match="mid-stream"):
        for chunk in gateway.stream_complete(_request()):
            seen.append(chunk.content_delta)
    assert seen == ["Hel"]
    assert len(recorder.calls) == 1
    assert recorder.calls[0].succeeded is False


# ---------------------------------------------------------------------------
# Endpoint incremental emission
# ---------------------------------------------------------------------------


def test_endpoint_stream_chunk_arrives_before_completion() -> None:
    # Real loopback HTTP (TestClient buffers the whole body): the first
    # content chunk must reach the client while the delegate is still gated
    # before producing the second chunk.
    import uvicorn

    gate = threading.Event()
    fake = StreamingFake(gate=gate)
    recorder = GatewayRecorder()
    app = _endpoint_app(fake, recorder)
    probe = socket.socket()
    probe.bind(("127.0.0.1", 0))
    port = probe.getsockname()[1]
    probe.close()
    server = uvicorn.Server(
        uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning")
    )
    server_thread = threading.Thread(target=server.run, daemon=True)
    server_thread.start()
    for _ in range(100):
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.2):
                break
        except OSError:
            time.sleep(0.1)
    received: queue.Queue[object] = queue.Queue()

    def consume() -> None:
        try:
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=15)
            conn.request(
                "POST",
                "/v1/chat/completions",
                body=json.dumps(_chat_payload()),
                headers={**_AUTH, "Content-Type": "application/json"},
            )
            response = conn.getresponse()
            assert response.status == 200
            for line in response:
                received.put(line)
            conn.close()
        except Exception as exc:  # surfaced in the main thread below
            received.put(exc)

    worker = threading.Thread(target=consume, daemon=True)
    worker.start()
    first_bytes: bytes = b""
    try:
        assert fake.entered.wait(timeout=10)
        # First chunk (and the role preamble) arrive before the gate opens.
        while b"Hel" not in first_bytes:
            item = received.get(timeout=10)
            assert isinstance(item, bytes)
            first_bytes += item
    finally:
        gate.set()
    worker.join(timeout=15)
    assert not worker.is_alive()
    parts = [first_bytes]
    while not received.empty():
        item = received.get_nowait()
        if isinstance(item, Exception):
            raise item
        assert isinstance(item, bytes)
        parts.append(item)
    server.should_exit = True
    server_thread.join(timeout=10)
    text = b"".join(parts).decode()
    assert _sse_content(text) == "Hello"
    assert text.rstrip().endswith("[DONE]")
    assert len(recorder.calls) == 1
    call = recorder.calls[0]
    assert call.succeeded is True
    assert call.first_token_latency_ms is not None
    assert fake.requests and len(fake.requests) == 1


def test_endpoint_stream_through_policy_gateway_records_first_token() -> None:
    recorder = GatewayRecorder()
    gateway = _legacy_policy(StreamingFake(), recorder)
    app = _endpoint_app(gateway, recorder)
    response = TestClient(app).post(
        "/v1/chat/completions", json=_chat_payload(), headers=_AUTH
    )
    assert response.status_code == 200
    assert _sse_content(response.text) == "Hello"
    assert response.text.rstrip().endswith("[DONE]")
    # PolicyGateway records internally; the endpoint records the terminal
    # response with additive first-token latency.
    endpoint_calls = [c for c in recorder.calls if c.first_token_latency_ms is not None]
    assert len(endpoint_calls) == 1
    assert endpoint_calls[0].succeeded is True


def test_endpoint_stream_mid_stream_error_terminates_without_done() -> None:
    recorder = GatewayRecorder()
    fake = StreamingFake(fail_after_chunks=1)
    app = _endpoint_app(fake, recorder)
    with TestClient(app) as client:
        response = client.post(
            "/v1/chat/completions", json=_chat_payload(), headers=_AUTH
        )
    assert response.status_code == 200
    assert _sse_content(response.text) == "Hel"
    assert "[DONE]" not in response.text
    assert len(recorder.calls) == 1
    assert recorder.calls[0].succeeded is False
    assert recorder.calls[0].first_token_latency_ms is not None


def test_endpoint_stream_pre_chunk_failure_stays_typed_json() -> None:
    recorder = GatewayRecorder()
    fake = StreamingFake(fail_before=RuntimeError("provider down"))
    app = _endpoint_app(fake, recorder)
    response = TestClient(app).post(
        "/v1/chat/completions", json=_chat_payload(), headers=_AUTH
    )
    assert response.status_code == 502
    assert response.json()["error"]["code"] == "gateway_failure"
    assert "data:" not in response.text
    assert len(recorder.calls) == 1
    assert recorder.calls[0].succeeded is False


def test_endpoint_priced_tier_stream_aborts_with_zero_chunks() -> None:
    recorder = GatewayRecorder()
    fake = StreamingFake()
    fake.zero_price_verified = False  # type: ignore[attr-defined]
    router = TierRouter(delegates={TierLevel.L1: fake}, route=ROUTE)
    app = _endpoint_app(router, recorder)
    response = TestClient(app).post(
        "/v1/chat/completions", json=_chat_payload(), headers=_AUTH
    )
    assert response.status_code == 502
    assert "data:" not in response.text
    assert fake.requests == []
    assert len(recorder.calls) == 1
    assert recorder.calls[0].succeeded is False
