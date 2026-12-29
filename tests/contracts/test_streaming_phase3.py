"""Phase-3 tool-delta streaming: adapter assembly + endpoint guard + harness.

All offline. Pins: fragmented tool calls assemble by index across chunks
(arguments concatenated, id/name captured, interleaved indices), terminal
response goes through the unchanged ``_parse_success`` validation,
malformed/truncated/gapped fragments fail closed, structured-output
streaming stays refused, the endpoint relays tool deltas incrementally
over loopback HTTP only for delegates attesting ``supports_tool_streaming``
(complete-only delegates keep the verbatim buffered rendering), and the
harness ``LoggingCacheDelegate`` passes streaming through with its bounds
intact (buffered default when the inner delegate cannot stream).
"""

from __future__ import annotations

import http.client
import importlib.util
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
from advisorai.gateway import ExactResponseCache, GatewayRecorder, TierLevel
from advisorai.integrations import (
    GatewayTransportError,
    HttpClientConfig,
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
    GatewayTool,
    GenerationBudget,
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

WRITE_FILE = GatewayTool(
    name="write_file",
    input_schema_version="local-endpoint-tools-v1",
    output_schema_version="local-endpoint-tools-v1",
    input_schema={
        "type": "object",
        "properties": {"path": {"type": "string"}, "content": {"type": "string"}},
        "required": ["path", "content"],
        "additionalProperties": False,
    },
)
READ_FILE = GatewayTool(
    name="read_file",
    input_schema_version="local-endpoint-tools-v1",
    output_schema_version="local-endpoint-tools-v1",
    input_schema={
        "type": "object",
        "properties": {"path": {"type": "string"}},
        "required": ["path"],
        "additionalProperties": False,
    },
)

WRITE_ARGS = '{"path": "/tmp/x", "content": "hi"}'
READ_ARGS = '{"path": "x"}'


def _tool_response(request: GatewayRequest) -> GatewayResponse:
    """Terminal whole response with both assembled calls (index order)."""
    return GatewayResponse(
        request_id=request.request_id,
        route=request.route,
        requested_route=request.route,
        content="",
        tool_calls=(
            {"id": "call_write", "name": "write_file", "arguments": WRITE_ARGS},
            {"id": "call_read", "name": "read_file", "arguments": READ_ARGS},
        ),
        finish_reason="tool_calls",
        invocation_mode=request.invocation_mode,
        output_kind=request.output_kind,
        latency_ms=1,
        input_tokens=3,
        output_tokens=2,
        estimated_cost_usd=0,
        billed_cost_usd=0,
        actual_provider=request.route.provider,
        actual_model=request.route.model,
        actual_gateway=request.route.gateway,
        actual_endpoint_variant=request.route.endpoint_variant or "endpoint",
    )


def _request(route: GatewayRoute = ROUTE, **updates: Any) -> GatewayRequest:
    values: dict[str, Any] = {
        "route": route,
        "messages": (GatewayMessage(role="user", content="do the thing"),),
        "prompt_version": "stream-p3-test-v1",
        "invocation_mode": GatewayInvocationMode.TOOL_OPTIONAL,
        "tools": (WRITE_FILE, READ_FILE),
        "generation_budget": GenerationBudget(
            max_output_tokens=100,
            max_expected_cost_usd=1,
            max_billed_cost_usd=1,
            timeout_seconds=30,
            maximum_attempts=3,
        ),
    }
    values.update(updates)
    return GatewayRequest(**values)


# ---------------------------------------------------------------------------
# Adapter: fragmented SSE assembly (fake chunked transport, phase-1 shape)
# ---------------------------------------------------------------------------


class _FakeStreamTransport:
    def __init__(self, script: list[tuple[int, list[bytes]]]) -> None:
        self.script = list(script)
        self.calls: list[dict[str, Any]] = []

    def __call__(self, method: str, url: str, headers: Any, body: bytes | None, timeout: float):
        self.calls.append({"method": method, "url": url, "body": json.loads(body) if body else None})
        status, lines = self.script.pop(0)

        def gen() -> Iterator[bytes]:
            yield from lines

        return status, (("Content-Type", "text/event-stream"),), gen()


def _adapter(transport: _FakeStreamTransport) -> OpenAICompatibleGatewayAdapter:
    client = SafeHttpClient(
        HttpClientConfig(allowed_hosts=("openrouter.ai",), requests_per_second=100),
        base_url="https://openrouter.ai/api/v1",
        stream_requester=transport,
        sleeper=lambda _: None,
    )
    return OpenAICompatibleGatewayAdapter(
        ADAPTER_ROUTE,
        client,
        api_key="test-key",
        retry_sleeper=lambda _: None,
        retry_jitter=lambda _: 0,
    )


ADAPTER_ROUTE = GatewayRoute(
    provider="novita",
    model="inclusionai/ling-2.6-flash",
    gateway="openrouter",
    endpoint_variant="novita",
    retention_policy="zero",
    training_policy="no_training_zdr",
    terms_verified=True,
    terms_reference="inventory:novita:2026-08-06",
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
                    {
                        "provider": "Novita",
                        "model": "inclusionai/ling-2.6-flash-20260421",
                        "selected": True,
                        "is_byok": False,
                    }
                ]
            },
        },
    )
    return f"data: {json.dumps(chunk)}\n".encode()


def _tool_lines(fragments: list[list[dict[str, Any]]], finish: str = "tool_calls") -> list[bytes]:
    lines = [
        _sse(choices=[{"delta": {"role": "assistant"}, "finish_reason": None}]),
        *(
            _sse(choices=[{"delta": {"tool_calls": frags}, "finish_reason": None}])
            for frags in fragments
        ),
        _sse(choices=[{"delta": {}, "finish_reason": finish}]),
        _sse(choices=[], usage={"prompt_tokens": 11, "completion_tokens": 2, "cost": 0.0}),
        b"data: [DONE]\n",
    ]
    return lines


def test_adapter_assembles_interleaved_tool_fragments_by_index() -> None:
    fragments = [
        [
            {
                "index": 1,
                "id": "call_read",
                "type": "function",
                "function": {"name": "read_file", "arguments": '{"pa'},
            }
        ],
        [
            {
                "index": 0,
                "id": "call_write",
                "type": "function",
                "function": {
                    "name": "write_file",
                    "arguments": '{"path": "/tmp/x", "cont',
                },
            }
        ],
        [{"index": 1, "function": {"arguments": 'th": "x"}'}}],
        [{"index": 0, "function": {"arguments": 'ent": "hi"}'}}],
    ]
    transport = _FakeStreamTransport([(200, _tool_lines(fragments))])
    adapter = _adapter(transport)
    request = _request(ADAPTER_ROUTE)
    chunks = list(adapter.stream_complete(request))

    fragment_chunks = [c for c in chunks if c.tool_call_index is not None]
    assert [c.tool_call_index for c in fragment_chunks] == [1, 0, 1, 0]
    assert fragment_chunks[0].tool_call_id == "call_read"
    assert fragment_chunks[0].tool_call_name_delta == "read_file"
    assert fragment_chunks[2].tool_call_name_delta == ""
    assert fragment_chunks[2].tool_call_arguments_delta == 'th": "x"}'

    terminal = chunks[-1]
    assert terminal.response is not None
    assert terminal.finish_reason == "tool_calls"
    calls = terminal.response.tool_calls
    assert [dict(c) for c in calls] == [
        {"id": "call_write", "name": "write_file", "arguments": '{"path": "/tmp/x", "content": "hi"}'},
        {"id": "call_read", "name": "read_file", "arguments": '{"path": "x"}'},
    ]
    assert terminal.response.tool_used is True
    assert terminal.response.tool_called is True

    sent = transport.calls[0]
    assert sent["body"]["stream"] is True
    assert {t["function"]["name"] for t in sent["body"]["tools"]} == {"write_file", "read_file"}


def test_adapter_tool_name_redefinition_fails_before_relay() -> None:
    # Identical repeat of the full name in a later fragment is a
    # redefinition (name is sent once, in the first fragment): ingestion
    # fails closed before that fragment is relayed and before any
    # terminal chunk — it must not concatenate and fail only downstream.
    fragments = [
        [
            {
                "index": 0,
                "id": "call_write",
                "type": "function",
                "function": {"name": "write_file", "arguments": '{"path":'},
            }
        ],
        [{"index": 0, "function": {"name": "write_file", "arguments": '"/tmp/x"'}}],
    ]
    transport = _FakeStreamTransport([(200, _tool_lines(fragments))])
    adapter = _adapter(transport)
    seen: list[GatewayChunk] = []
    with pytest.raises(GatewayTransportError) as excinfo:
        for chunk in adapter.stream_complete(_request(ADAPTER_ROUTE)):
            seen.append(chunk)
    assert excinfo.value.failure_metadata["error_type"] == "malformed_tool_fragment"
    relayed = [c for c in seen if c.tool_call_index is not None]
    assert len(relayed) == 1
    assert relayed[0].tool_call_name_delta == "write_file"
    assert all(c.response is None for c in seen)


@pytest.mark.parametrize("bogus", [0, "", {}])
def test_adapter_present_but_falsy_tool_calls_is_malformed(bogus: object) -> None:
    lines = [
        _sse(choices=[{"delta": {"tool_calls": bogus}, "finish_reason": None}]),
        _sse(choices=[{"delta": {}, "finish_reason": "tool_calls"}]),
        b"data: [DONE]\n",
    ]
    transport = _FakeStreamTransport([(200, lines)])
    adapter = _adapter(transport)
    with pytest.raises(GatewayTransportError) as excinfo:
        list(adapter.stream_complete(_request(ADAPTER_ROUTE)))
    assert excinfo.value.failure_metadata["error_type"] == "malformed_tool_fragment"


def test_adapter_truncated_tool_arguments_fail_closed() -> None:
    fragments = [
        [
            {
                "index": 0,
                "id": "call_write",
                "type": "function",
                "function": {"name": "write_file", "arguments": '{"path":'},
            }
        ]
    ]
    transport = _FakeStreamTransport([(200, _tool_lines(fragments))])
    adapter = _adapter(transport)
    with pytest.raises(GatewayTransportError) as excinfo:
        list(adapter.stream_complete(_request(ADAPTER_ROUTE)))
    assert excinfo.value.failure_metadata["error_type"] == "malformed_tool_arguments"


def test_adapter_tool_index_gap_fails_closed() -> None:
    fragments = [
        [{"index": 0, "id": "call_a", "function": {"name": "write_file", "arguments": "{}"}}],
        [{"index": 2, "id": "call_b", "function": {"name": "read_file", "arguments": "{}"}}],
    ]
    transport = _FakeStreamTransport([(200, _tool_lines(fragments))])
    adapter = _adapter(transport)
    with pytest.raises(GatewayTransportError) as excinfo:
        list(adapter.stream_complete(_request(ADAPTER_ROUTE)))
    assert excinfo.value.failure_metadata["error_type"] == "tool_call_index_gap"


def test_adapter_fragment_without_index_fails_closed() -> None:
    fragments = [[{"id": "call_a", "function": {"name": "write_file", "arguments": "{}"}}]]
    transport = _FakeStreamTransport([(200, _tool_lines(fragments))])
    adapter = _adapter(transport)
    with pytest.raises(GatewayTransportError) as excinfo:
        list(adapter.stream_complete(_request(ADAPTER_ROUTE)))
    assert excinfo.value.failure_metadata["error_type"] == "malformed_tool_fragment"


def test_adapter_structured_output_streaming_stays_refused() -> None:
    transport = _FakeStreamTransport([(200, _tool_lines([]))])
    adapter = _adapter(transport)
    request = _request(
        ADAPTER_ROUTE, invocation_mode=GatewayInvocationMode.STRUCTURED_OUTPUT, tools=()
    )
    with pytest.raises(GatewayTransportError) as excinfo:
        list(adapter.stream_complete(request))
    assert excinfo.value.failure_metadata["error_type"] == "unsupported_streaming_mode"
    assert transport.calls == []


# ---------------------------------------------------------------------------
# Endpoint fakes
# ---------------------------------------------------------------------------


class _ToolStreamingFake:
    name = "tool_streaming_fake"
    supports_tool_streaming = True

    def __init__(self, route: GatewayRoute = ROUTE, *, gate: threading.Event | None = None) -> None:
        self.route = route
        self.gate = gate
        self.complete_calls = 0
        self.stream_calls = 0
        self.entered = threading.Event()

    def complete(self, request: GatewayRequest) -> GatewayResponse:
        self.complete_calls += 1
        return _tool_response(request)

    def stream_complete(self, request: GatewayRequest) -> Iterator[GatewayChunk]:
        self.stream_calls += 1
        self.entered.set()
        yield GatewayChunk(
            request_id=request.request_id,
            tool_call_index=0,
            tool_call_id="call_write",
            tool_call_name_delta="write_file",
            tool_call_arguments_delta='{"path": "/tmp/x", "cont',
        )
        if self.gate is not None:
            assert self.gate.wait(timeout=10)
        yield GatewayChunk(
            request_id=request.request_id,
            tool_call_index=1,
            tool_call_id="call_read",
            tool_call_name_delta="read_file",
            tool_call_arguments_delta='{"path": "x"}',
        )
        yield GatewayChunk(
            request_id=request.request_id,
            tool_call_index=0,
            tool_call_arguments_delta='ent": "hi"}',
        )
        yield GatewayChunk(
            request_id=request.request_id,
            finish_reason="tool_calls",
            input_tokens=3,
            output_tokens=2,
            response=_tool_response(request),
        )


def _idless_response(request: GatewayRequest) -> GatewayResponse:
    """Terminal response whose calls carry no provider id."""
    return GatewayResponse(
        request_id=request.request_id,
        route=request.route,
        requested_route=request.route,
        content="",
        tool_calls=(
            {"name": "write_file", "arguments": WRITE_ARGS},
            {"name": "read_file", "arguments": READ_ARGS},
        ),
        finish_reason="tool_calls",
        invocation_mode=request.invocation_mode,
        output_kind=request.output_kind,
        latency_ms=1,
        input_tokens=3,
        output_tokens=2,
        estimated_cost_usd=0,
        billed_cost_usd=0,
        actual_provider=request.route.provider,
        actual_model=request.route.model,
        actual_gateway=request.route.gateway,
        actual_endpoint_variant=request.route.endpoint_variant or "endpoint",
    )


class _IdlessToolStreamingFake:
    """Tool-streaming delegate whose fragments and terminal calls lack ids."""

    name = "idless_tool_streaming_fake"
    supports_tool_streaming = True

    def __init__(self, route: GatewayRoute = ROUTE) -> None:
        self.route = route
        self.complete_calls = 0
        self.stream_calls = 0

    def complete(self, request: GatewayRequest) -> GatewayResponse:
        self.complete_calls += 1
        return _idless_response(request)

    def stream_complete(self, request: GatewayRequest) -> Iterator[GatewayChunk]:
        self.stream_calls += 1
        yield GatewayChunk(
            request_id=request.request_id,
            tool_call_index=0,
            tool_call_name_delta="write_file",
            tool_call_arguments_delta='{"path": "/tmp/x", "cont',
        )
        yield GatewayChunk(
            request_id=request.request_id,
            tool_call_index=0,
            tool_call_arguments_delta='ent": "hi"}',
        )
        yield GatewayChunk(
            request_id=request.request_id,
            tool_call_index=1,
            tool_call_name_delta="read_file",
            tool_call_arguments_delta=READ_ARGS,
        )
        yield GatewayChunk(
            request_id=request.request_id,
            finish_reason="tool_calls",
            input_tokens=3,
            output_tokens=2,
            response=_idless_response(request),
        )


class _CompleteOnlyToolFake:
    name = "complete_only_tool_fake"

    def __init__(self, route: GatewayRoute = ROUTE) -> None:
        self.route = route
        self.complete_calls = 0

    def complete(self, request: GatewayRequest) -> GatewayResponse:
        self.complete_calls += 1
        return _tool_response(request)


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
        allows_tools=True,
        delegate=delegate,  # type: ignore[arg-type]
    )
    return create_local_endpoint_app(
        tokens=(_token(),), profiles={ADVISOR_FAST: profile}, recorder=recorder
    )


_AUTH = {"Authorization": "Bearer owner-secret"}
_TOOLS_PAYLOAD = [
    {
        "type": "function",
        "function": {
            "name": "write_file",
            "parameters": {
                "type": "object",
                "properties": {"path": {"type": "string"}, "content": {"type": "string"}},
                "required": ["path", "content"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_file",
            "parameters": {
                "type": "object",
                "properties": {"path": {"type": "string"}},
                "required": ["path"],
            },
        },
    },
]


def _chat_payload(**extra: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "model": ADVISOR_FAST,
        "messages": [{"role": "user", "content": "do the thing"}],
        "stream": True,
        "tools": _TOOLS_PAYLOAD,
    }
    payload.update(extra)
    return payload


def _assemble_sse_tool_calls(text: str) -> list[dict[str, Any]]:
    """Apply OpenAI-style tool_call deltas the way a streaming client does."""
    assembled: dict[int, dict[str, Any]] = {}
    for block in text.split("\n\n"):
        if not block.strip().startswith("data: "):
            continue
        data = block[len("data: ") :]
        if data == "[DONE]":
            continue
        event = json.loads(data)
        for choice in event.get("choices") or []:
            for delta_call in (choice.get("delta") or {}).get("tool_calls") or []:
                slot = assembled.setdefault(
                    delta_call["index"],
                    {"id": None, "type": None, "function": {"name": "", "arguments": ""}},
                )
                if delta_call.get("id"):
                    slot["id"] = delta_call["id"]
                if delta_call.get("type"):
                    slot["type"] = delta_call["type"]
                function = delta_call.get("function") or {}
                slot["function"]["name"] += function.get("name") or ""
                slot["function"]["arguments"] += function.get("arguments") or ""
    return [assembled[i] for i in sorted(assembled)]


def test_endpoint_tools_stream_arrives_incrementally_over_loopback() -> None:
    import uvicorn

    gate = threading.Event()
    fake = _ToolStreamingFake(gate=gate)
    recorder = GatewayRecorder()
    app = _endpoint_app(fake, recorder)
    probe = socket.socket()
    probe.bind(("127.0.0.1", 0))
    port = probe.getsockname()[1]
    probe.close()
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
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
        except Exception as exc:
            received.put(exc)

    worker = threading.Thread(target=consume, daemon=True)
    worker.start()
    first_bytes = b""
    try:
        assert fake.entered.wait(timeout=10)
        # First tool fragment reaches the client while the delegate is
        # still gated before producing the remaining fragments.
        while b"call_write" not in first_bytes:
            item = received.get(timeout=10)
            assert isinstance(item, bytes)
            first_bytes += item
        assert not gate.is_set()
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
    assert text.rstrip().endswith("[DONE]")
    assert _assemble_sse_tool_calls(text) == [
        {
            "id": "call_write",
            "type": "function",
            "function": {
                "name": "write_file",
                "arguments": '{"path": "/tmp/x", "content": "hi"}',
            },
        },
        {
            "id": "call_read",
            "type": "function",
            "function": {"name": "read_file", "arguments": '{"path": "x"}'},
        },
    ]
    assert fake.stream_calls == 1
    assert fake.complete_calls == 0
    assert len(recorder.calls) == 1
    assert recorder.calls[0].succeeded is True
    assert recorder.calls[0].first_token_latency_ms is not None


def test_endpoint_complete_only_delegate_stays_buffered_verbatim() -> None:
    fake = _CompleteOnlyToolFake()
    recorder = GatewayRecorder()
    app = _endpoint_app(fake, recorder)
    response = TestClient(app).post(
        "/v1/chat/completions", json=_chat_payload(), headers=_AUTH
    )
    assert response.status_code == 200
    assert response.text.rstrip().endswith("[DONE]")
    # Buffered rendering: one verbatim tool_calls event, complete() only.
    assert _assemble_sse_tool_calls(response.text) == [
        {
            "id": "call_write",
            "type": "function",
            "function": {"name": "write_file", "arguments": WRITE_ARGS},
        },
        {
            "id": "call_read",
            "type": "function",
            "function": {"name": "read_file", "arguments": READ_ARGS},
        },
    ]
    assert fake.complete_calls == 1
    assert len(recorder.calls) == 1
    assert recorder.calls[0].succeeded is True
    assert recorder.calls[0].first_token_latency_ms is None


def test_endpoint_tool_stream_record_matches_complete_record() -> None:
    fake = _ToolStreamingFake()
    recorder = GatewayRecorder()
    app = _endpoint_app(fake, recorder)
    client = TestClient(app)
    streamed = client.post("/v1/chat/completions", json=_chat_payload(), headers=_AUTH)
    assert streamed.status_code == 200
    completed = client.post(
        "/v1/chat/completions", json=_chat_payload(stream=False), headers=_AUTH
    )
    assert completed.status_code == 200
    json_calls = completed.json()["choices"][0]["message"]["tool_calls"]
    sse_calls = _assemble_sse_tool_calls(streamed.text)
    assert sse_calls == json_calls

    assert len(recorder.calls) == 2
    stream_record = recorder.calls[0].model_dump()
    complete_record = recorder.calls[1].model_dump()
    for record in (stream_record, complete_record):
        for key in ("latency_ms", "first_token_latency_ms", "recorded_at", "request_id"):
            record.pop(key, None)
    # request_id differs (separate HTTP requests); everything else —
    # route, tool calls, usage, costs, finish — must match exactly.
    assert stream_record == complete_record
    assert recorder.calls[0].first_token_latency_ms is not None
    assert recorder.calls[1].first_token_latency_ms is None


def test_endpoint_idless_fragments_get_consistent_synthesized_id() -> None:
    fake = _IdlessToolStreamingFake()
    recorder = GatewayRecorder()
    app = _endpoint_app(fake, recorder)
    client = TestClient(app)
    streamed = client.post("/v1/chat/completions", json=_chat_payload(), headers=_AUTH)
    assert streamed.status_code == 200

    # Raw per-fragment ids: every fragment for an index carries the same
    # synthesized id, assigned at that index's first relayed delta using
    # the buffered rendering's formula.
    request_hex = ""
    ids_by_index: dict[int, set[object]] = {}
    for block in streamed.text.split("\n\n"):
        if not block.strip().startswith("data: "):
            continue
        data = block[len("data: ") :]
        if data == "[DONE]":
            continue
        event = json.loads(data)
        request_hex = str(event["id"]).removeprefix("chatcmpl-local-")
        for choice in event.get("choices") or []:
            for delta_call in (choice.get("delta") or {}).get("tool_calls") or []:
                ids_by_index.setdefault(delta_call["index"], set()).add(delta_call.get("id"))
    expected = {
        0: {f"call_{request_hex[:16]}_0"},
        1: {f"call_{request_hex[:16]}_1"},
    }
    assert ids_by_index == expected

    assembled = _assemble_sse_tool_calls(streamed.text)
    assert [c["id"] for c in assembled] == [next(iter(expected[0])), next(iter(expected[1]))]
    assert [(c["function"]["name"], c["function"]["arguments"]) for c in assembled] == [
        ("write_file", WRITE_ARGS),
        ("read_file", READ_ARGS),
    ]

    # Client-visible shape matches the buffered complete() rendering
    # (synthesized ids are request-scoped, so compare shape + pattern).
    completed = client.post(
        "/v1/chat/completions", json=_chat_payload(stream=False), headers=_AUTH
    )
    assert completed.status_code == 200
    json_calls = completed.json()["choices"][0]["message"]["tool_calls"]
    assert [(c["type"], c["function"]["name"], c["function"]["arguments"]) for c in json_calls] == [
        ("function", "write_file", WRITE_ARGS),
        ("function", "read_file", READ_ARGS),
    ]
    assert all(c["id"] for c in json_calls)

    # Record-shape equality holds (both records carry the id-less calls).
    assert len(recorder.calls) == 2
    stream_record = recorder.calls[0].model_dump()
    complete_record = recorder.calls[1].model_dump()
    for record in (stream_record, complete_record):
        for key in ("latency_ms", "first_token_latency_ms", "recorded_at", "request_id"):
            record.pop(key, None)
    assert stream_record == complete_record


# ---------------------------------------------------------------------------
# Harness wrapper passthrough (scripts/run_local_endpoint_e2e.py)
# ---------------------------------------------------------------------------


def _load_harness_module():
    spec = importlib.util.spec_from_file_location(
        "run_local_endpoint_e2e_phase3",
        Path(__file__).resolve().parents[2] / "scripts" / "run_local_endpoint_e2e.py",
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class _InnerStreaming:
    name = "inner_streaming"
    supports_tool_streaming = True

    def __init__(self) -> None:
        self.route = ROUTE
        self.complete_calls = 0
        self.stream_calls = 0

    def complete(self, request: GatewayRequest) -> GatewayResponse:
        self.complete_calls += 1
        raise AssertionError("streamed harness calls must bypass complete()")

    def stream_complete(self, request: GatewayRequest) -> Iterator[GatewayChunk]:
        self.stream_calls += 1
        yield GatewayChunk(
            request_id=request.request_id,
            tool_call_index=0,
            tool_call_id="call_write",
            tool_call_name_delta="write_file",
            tool_call_arguments_delta=WRITE_ARGS,
        )
        yield GatewayChunk(
            request_id=request.request_id,
            finish_reason="tool_calls",
            response=_tool_response(request),
        )


class _InnerCompleteOnly:
    name = "inner_complete_only"

    def __init__(self) -> None:
        self.route = ROUTE
        self.complete_calls = 0

    def complete(self, request: GatewayRequest) -> GatewayResponse:
        self.complete_calls += 1
        return _tool_response(request)


def _wrapper(inner: object, tmp_path: Path):
    module = _load_harness_module()
    pacing = module._PacingState(cap=10)
    log: list[dict[str, Any]] = []
    delegate = module.LoggingCacheDelegate(
        inner,
        cache=ExactResponseCache(tmp_path / "exact.jsonl"),
        recorder=GatewayRecorder(),
        pacing=pacing,
        log=log,
    )
    return delegate, pacing, log


def test_harness_wrapper_passes_tool_stream_through(tmp_path: Path) -> None:
    inner = _InnerStreaming()
    delegate, pacing, log = _wrapper(inner, tmp_path)
    assert delegate.supports_tool_streaming is True
    chunks = list(delegate.stream_complete(_request()))
    fragments = [c for c in chunks if c.tool_call_index is not None]
    assert [c.tool_call_id for c in fragments] == ["call_write"]
    assert chunks[-1].response is not None
    assert inner.stream_calls == 1
    assert inner.complete_calls == 0
    assert pacing.upstream_attempts == 1
    assert log[0]["streamed"] is True
    assert log[0]["tool_calls"] == ["write_file", "read_file"]
    assert log[0]["finish_reason"] == "tool_calls"


def test_harness_wrapper_buffered_default_when_inner_cannot_stream(
    tmp_path: Path,
) -> None:
    inner = _InnerCompleteOnly()
    delegate, pacing, log = _wrapper(inner, tmp_path)
    assert delegate.supports_tool_streaming is False
    chunks = list(delegate.stream_complete(_request()))
    assert len(chunks) == 1
    assert chunks[0].response is not None
    assert [c.get("name") for c in chunks[0].response.tool_calls] == ["write_file", "read_file"]
    assert inner.complete_calls == 1
    assert pacing.upstream_attempts == 1
