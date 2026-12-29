"""Phase-1 true-streaming tests: port chunk, line-yield transport, adapter SSE.

All offline with a fake chunked transport. The pinned invariant is that
content chunks reach the consumer before the transport completes, while
``complete()`` keeps its whole-body ``stream: False`` behavior (pinned in
``tests/contracts/test_gateway_followup2.py``).
"""

from __future__ import annotations

import json
from collections.abc import Iterator, Mapping
from typing import Any
from uuid import uuid4

import pytest
from pydantic import ValidationError

from advisorai.gateway.adapters import TypedGatewayAdapter
from advisorai.integrations import (
    GatewayTransportError,
    HttpClientConfig,
    HttpTransportError,
    OpenAICompatibleGatewayAdapter,
    SafeHttpClient,
)
from advisorai.ports import (
    GatewayChunk,
    GatewayInvocationMode,
    GatewayMessage,
    GatewayRequest,
    GatewayResponse,
    GatewayRoute,
    GenerationBudget,
)

RESOLVED = "inclusionai/ling-2.6-flash-20260421"


def _route() -> GatewayRoute:
    return GatewayRoute(
        provider="novita",
        model="inclusionai/ling-2.6-flash",
        gateway="openrouter",
        endpoint_variant="novita",
        retention_policy="zero",
        training_policy="no_training_zdr",
        terms_verified=True,
        terms_reference="inventory:novita:2026-08-06",
    )


def _request(route: GatewayRoute, **updates: object) -> GatewayRequest:
    values: dict[str, object] = {
        "route": route,
        "messages": (GatewayMessage(role="user", content="say hello"),),
        "prompt_version": "stream-p1-v1",
        "invocation_mode": GatewayInvocationMode.TEXT,
        "generation_budget": GenerationBudget(
            max_output_tokens=100,
            max_expected_cost_usd=1,
            max_billed_cost_usd=1,
            timeout_seconds=30,
            maximum_attempts=3,
        ),
    }
    values.update(updates)
    return GatewayRequest(**values)  # type: ignore[arg-type]


class FakeStreamTransport:
    """Scripted ``stream_requester``: one (status, lines) entry per call."""

    def __init__(self, script: list[tuple[int, list[bytes]]]) -> None:
        self.script = list(script)
        self.calls: list[dict[str, Any]] = []
        self.produced = 0
        self.completed = False
        self.closed = False

    def __call__(
        self, method: str, url: str, headers: Any, body: bytes | None, timeout: float
    ) -> tuple[int, tuple[tuple[str, str], ...], Iterator[bytes]]:
        self.calls.append(
            {
                "method": method,
                "url": url,
                "headers": dict(headers),
                "body": json.loads(body) if body else None,
                "timeout": timeout,
            }
        )
        status, lines = self.script.pop(0)

        def gen() -> Iterator[bytes]:
            try:
                for line in lines:
                    self.produced += 1
                    yield line
                self.completed = True
            finally:
                self.closed = True

        return status, (("Content-Type", "text/event-stream"),), gen()


def _client(transport: FakeStreamTransport, **config: Any) -> SafeHttpClient:
    return SafeHttpClient(
        HttpClientConfig(
            allowed_hosts=("openrouter.ai",),
            requests_per_second=100,
            **config,
        ),
        base_url="https://openrouter.ai/api/v1",
        stream_requester=transport,
        sleeper=lambda _: None,
    )


def _adapter(transport: FakeStreamTransport) -> OpenAICompatibleGatewayAdapter:
    return OpenAICompatibleGatewayAdapter(
        _route(),
        _client(transport),
        api_key="test-key",
        retry_sleeper=lambda _: None,
        retry_jitter=lambda _: 0,
    )


def _sse(**chunk: Any) -> bytes:
    chunk.setdefault("id", "gen-stream-1")
    chunk.setdefault("model", "inclusionai/ling-2.6-flash")
    chunk.setdefault(
        "openrouter_metadata",
        {
            "strategy": "direct",
            "attempt": 1,
            "endpoints": {
                "available": [
                    {"provider": "Novita", "model": RESOLVED, "selected": True, "is_byok": False}
                ]
            },
        },
    )
    return f"data: {json.dumps(chunk)}\n".encode()


def _happy_lines() -> list[bytes]:
    return [
        _sse(choices=[{"delta": {"role": "assistant"}, "finish_reason": None}]),
        _sse(choices=[{"delta": {"content": "Hello"}, "finish_reason": None}]),
        _sse(choices=[{"delta": {"content": " world"}, "finish_reason": None}]),
        _sse(choices=[{"delta": {}, "finish_reason": "stop"}]),
        _sse(
            choices=[],
            usage={"prompt_tokens": 11, "completion_tokens": 2, "cost": 0.0000001},
        ),
        b"data: [DONE]\n",
    ]


def test_adapter_stream_yields_incrementally_before_completion() -> None:
    transport = FakeStreamTransport([(200, _happy_lines())])
    adapter = _adapter(transport)
    request = _request(_route())

    iterator = adapter.stream_complete(request)
    first = next(iterator)
    # First content chunk arrived after only the role+first-content lines:
    # the transport has neither completed nor been fully produced.
    assert first.content_delta == "Hello"
    assert transport.produced == 2
    assert transport.completed is False

    chunks = [first, *iterator]
    # [DONE] ends consumption; the adapter closes the transport iterator
    # instead of draining whatever the provider might still send.
    assert transport.closed is True
    assert [chunk.content_delta for chunk in chunks[:-1]] == ["Hello", " world"]

    terminal = chunks[-1]
    assert terminal.response is not None
    assert terminal.finish_reason == "stop"
    assert terminal.input_tokens == 11
    assert terminal.output_tokens == 2
    response = terminal.response
    assert response.content == "Hello world"
    assert response.request_id == request.request_id
    assert response.actual_provider == "Novita"
    assert response.resolved_endpoint_model == RESOLVED
    assert response.billed_cost_usd == pytest.approx(0.0000001)
    assert transport.closed is True

    sent = transport.calls[0]
    assert sent["body"]["stream"] is True
    assert sent["body"]["stream_options"] == {"include_usage": True}
    assert "response_format" not in sent["body"]
    assert sent["headers"]["Accept"] == "text/event-stream"


def test_adapter_stream_abandon_closes_transport() -> None:
    transport = FakeStreamTransport([(200, _happy_lines())])
    adapter = _adapter(transport)

    iterator = adapter.stream_complete(_request(_route()))
    assert next(iterator).content_delta == "Hello"
    iterator.close()

    assert transport.closed is True
    assert transport.completed is False


def test_adapter_stream_malformed_sse_line_fails_closed() -> None:
    lines = [_sse(choices=[{"delta": {"content": "Hello"}, "finish_reason": None}]), b"data: {nope\n"]
    transport = FakeStreamTransport([(200, lines)])
    adapter = _adapter(transport)

    iterator = adapter.stream_complete(_request(_route()))
    assert next(iterator).content_delta == "Hello"
    with pytest.raises(GatewayTransportError) as excinfo:
        next(iterator)
    assert excinfo.value.failure_metadata["error_type"] == "malformed_sse_line"


def test_adapter_stream_tool_delta_fails_closed() -> None:
    lines = [
        _sse(
            choices=[
                {
                    "delta": {"tool_calls": [{"index": 0, "function": {"name": "x"}}]},
                    "finish_reason": None,
                }
            ]
        ),
        b"data: [DONE]\n",
    ]
    transport = FakeStreamTransport([(200, lines)])
    adapter = _adapter(transport)

    with pytest.raises(GatewayTransportError) as excinfo:
        list(adapter.stream_complete(_request(_route())))
    assert excinfo.value.failure_metadata["error_type"] == "unexpected_tool_calls"


def test_adapter_stream_without_done_fails_closed() -> None:
    lines = [_sse(choices=[{"delta": {"content": "Hello"}, "finish_reason": "stop"}])]
    transport = FakeStreamTransport([(200, lines)])
    adapter = _adapter(transport)

    with pytest.raises(GatewayTransportError) as excinfo:
        list(adapter.stream_complete(_request(_route())))
    assert excinfo.value.failure_metadata["error_type"] == "truncated_stream"


def test_adapter_stream_non_text_mode_is_rejected_before_dispatch() -> None:
    transport = FakeStreamTransport([(200, _happy_lines())])
    adapter = _adapter(transport)
    request = _request(
        _route(), invocation_mode=GatewayInvocationMode.STRUCTURED_OUTPUT
    )

    with pytest.raises(GatewayTransportError) as excinfo:
        next(adapter.stream_complete(request))
    assert excinfo.value.failure_metadata["error_type"] == "unsupported_streaming_mode"
    assert transport.calls == []


def test_adapter_stream_retries_429_before_first_chunk_only() -> None:
    transport = FakeStreamTransport(
        [
            (429, [b'{"error":{"message":"slow down"}}\n']),
            (200, _happy_lines()),
        ]
    )
    adapter = _adapter(transport)

    chunks = list(adapter.stream_complete(_request(_route())))

    assert len(transport.calls) == 2
    assert chunks[-1].response is not None
    assert chunks[-1].response.content == "Hello world"


def test_transport_stream_lines_size_cap_aborts_midstream_and_closes() -> None:
    transport = FakeStreamTransport([(200, [b"data: a\n", b"data: bbbbbbbbbbbbbbbbbbbbbbb\n"])])
    client = _client(transport, max_response_bytes=16)

    iterator = client.stream_lines(
        "POST", "https://openrouter.ai/api/v1/chat/completions", body=b"{}"
    )
    assert next(iterator) == "data: a"
    with pytest.raises(HttpTransportError) as excinfo:
        next(iterator)
    assert excinfo.value.error_type == "response_too_large"
    assert transport.closed is True


def test_transport_stream_lines_cleanup_on_abandon() -> None:
    transport = FakeStreamTransport([(200, [b"one\n", b"two\n", b"three\n"])])
    client = _client(transport)

    iterator = client.stream_lines("GET", "https://openrouter.ai/api/v1/models")
    assert next(iterator) == "one"
    iterator.close()

    assert transport.closed is True
    assert transport.completed is False
    assert client.request_metrics.attempt_count == 1


def test_transport_stream_lines_rejects_unreviewed_host_before_dispatch() -> None:
    transport = FakeStreamTransport([(200, [b"x\n"])])
    client = _client(transport)

    iterator = client.stream_lines("GET", "https://evil.example.test/x")
    with pytest.raises(HttpTransportError):
        next(iterator)
    assert transport.calls == []


def test_typed_adapter_buffered_default_yields_single_terminal_chunk() -> None:
    """The buffered default lives on the real base class, so a real
    TypedGatewayAdapter instance inherits it (a Protocol body would be
    unreachable for structural delegates)."""
    route = _route()
    request = _request(route)
    calls: list[GatewayRequest] = []

    def transport(req: GatewayRequest) -> Mapping[str, Any]:
        calls.append(req)
        return {
            "content": "buffered hello",
            "input_tokens": 4,
            "output_tokens": 2,
            "estimated_cost_usd": 0.0,
            "finish_reason": "stop",
            "actual_provider": "FakeProvider",
            "actual_model": "fake-model-1",
            "actual_gateway": route.gateway,
            "actual_endpoint_variant": route.endpoint_variant,
            "provider_request_id": "gen-buffered-1",
        }

    adapter = TypedGatewayAdapter(name="fake", route=route, transport=transport)
    chunks = list(adapter.stream_complete(request))

    assert len(calls) == 1  # exactly one complete() dispatch behind the stream
    assert len(chunks) == 1
    chunk = chunks[0]
    assert chunk.content_delta == "buffered hello"
    assert chunk.finish_reason == "stop"
    assert chunk.input_tokens == 4
    assert chunk.output_tokens == 2
    assert chunk.provider_request_id == "gen-buffered-1"
    assert chunk.response is not None

    whole = adapter.complete(request)
    streamed = chunk.response
    assert streamed.content == whole.content
    assert streamed.input_tokens == whole.input_tokens
    assert streamed.output_tokens == whole.output_tokens
    assert streamed.finish_reason == whole.finish_reason
    assert streamed.actual_provider == whole.actual_provider == "FakeProvider"
    assert streamed.actual_model == whole.actual_model == "fake-model-1"
    assert streamed.provider_request_id == whole.provider_request_id
    assert streamed.request_id == whole.request_id == request.request_id


def test_gateway_chunk_response_requires_terminal_finish_reason() -> None:
    route = _route()
    request = _request(route)
    whole = GatewayResponse(
        request_id=request.request_id,
        route=route,
        content="buffered hello",
        latency_ms=3,
        input_tokens=4,
        output_tokens=2,
        estimated_cost_usd=0.0,
    )

    with pytest.raises(ValidationError):
        GatewayChunk(request_id=request.request_id, response=whole)

    terminal = GatewayChunk(
        request_id=request.request_id, response=whole, finish_reason="stop"
    )
    assert terminal.finish_reason == "stop"
    assert terminal.response is whole


def test_gateway_chunk_preserves_delta_whitespace_and_tool_index_rule() -> None:
    chunk = GatewayChunk(request_id=uuid4(), content_delta="  spaced  ")
    assert chunk.content_delta == "  spaced  "

    with pytest.raises(ValidationError):
        GatewayChunk(
            request_id=uuid4(),
            tool_call_arguments_delta='{"a":',
        )
