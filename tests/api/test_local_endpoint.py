"""Local endpoint facade: auth, alias routing, elevation, and bind lock."""

from __future__ import annotations

import hashlib
import json
import queue
import subprocess
import sys
import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from advisorai.api.local_endpoint import (
    ADVISOR_AUTO,
    ADVISOR_DECISION,
    ADVISOR_EMBEDDINGS,
    ADVISOR_FAST,
    ADVISOR_PRIVATE,
    ADVISOR_REASONING,
    ADVISOR_REVIEWER,
    ADVISOR_STANDARD,
    AgentToken,
    AliasProfile,
    NonLoopbackBindError,
    append_agent_token,
    create_local_endpoint_app,
    default_alias_profiles,
    generate_agent_token,
    hash_agent_token,
    load_agent_tokens,
    run_local_endpoint,
    validate_loopback_host,
)
from advisorai.gateway.core import GatewayRecorder
from advisorai.gateway.tier_router import TierLevel
from advisorai.ports import (
    GatewayInvocationMode,
    GatewayRequest,
    GatewayResponse,
    GatewayRoute,
    GenerationBudget,
)

ROOT = Path(__file__).resolve().parents[2]
ALL_ALIASES = (
    ADVISOR_AUTO,
    ADVISOR_FAST,
    ADVISOR_STANDARD,
    ADVISOR_REASONING,
    ADVISOR_REVIEWER,
    ADVISOR_PRIVATE,
    ADVISOR_DECISION,
    ADVISOR_EMBEDDINGS,
)


def _token(
    name: str,
    plaintext: str,
    *,
    aliases: tuple[str, ...] = ALL_ALIASES,
    max_tier: str = "L4",
    privacy: str = "public",
    daily_budget: int | None = None,
    expires_at: datetime | None = None,
    disabled: bool = False,
) -> AgentToken:
    return AgentToken(
        name=name,
        token_sha256=hash_agent_token(plaintext),
        allowed_aliases=aliases,
        allowed_tiers_max=TierLevel.coerce(max_tier),  # type: ignore[arg-type]
        privacy_max=privacy,  # type: ignore[arg-type]
        daily_budget=daily_budget,
        expires_at=expires_at,
        disabled=disabled,
    )


class FakeGateway:
    """Records requests; returns text or a tool call. Never touches a network."""

    name = "fake_gateway"

    def __init__(self, model: str = "fake-model", *, fail: bool = False) -> None:
        self.route = GatewayRoute(
            provider="fake-provider", model=model, gateway="fake-gateway"
        )
        self.requests: list[GatewayRequest] = []
        self.fail = fail

    def complete(self, request: GatewayRequest) -> GatewayResponse:
        self.requests.append(request)
        if self.fail:
            raise RuntimeError("upstream credential must never leak")
        if request.tools:
            return GatewayResponse(
                request_id=request.request_id,
                route=request.route,
                requested_route=request.route,
                tool_calls=({"name": request.tools[0].name, "arguments": {"q": "x"}},),
                latency_ms=1,
                input_tokens=3,
                output_tokens=5,
                estimated_cost_usd=0,
                actual_provider=self.route.provider,
                actual_model=self.route.model,
                actual_gateway=self.route.gateway,
            )
        return GatewayResponse(
            request_id=request.request_id,
            route=request.route,
            requested_route=request.route,
            content=f"echo:{request.messages[-1].content}",
            latency_ms=1,
            input_tokens=3,
            output_tokens=5,
            estimated_cost_usd=0,
            actual_provider=self.route.provider,
            actual_model=self.route.model,
            actual_gateway=self.route.gateway,
        )


class FakeEmbedder:
    dimension = 3
    version = "fake-embed-v1"

    def embed(self, text: str) -> tuple[float, ...]:
        return (1.0, 0.5, 0.25) if len(text) % 2 == 0 else (0.0, 1.0, 0.0)

    def similarity(self, left: tuple[float, ...], right: tuple[float, ...]) -> float:
        return sum(a * b for a, b in zip(left, right, strict=True))


class FailingEmbedder:
    dimension = 3
    version = "broken-embed-v1"

    def embed(self, text: str) -> tuple[float, ...]:
        raise RuntimeError("weights missing")

    def similarity(self, left: tuple[float, ...], right: tuple[float, ...]) -> float:
        return 0.0


class FakeDecisionModel:
    def __init__(self) -> None:
        self.calls = 0

    def propose(self, request, *, now):  # type: ignore[no-untyped-def]
        self.calls += 1
        return _FakeProposal()


class _FakeProposal:
    adapter_name = "fake-decision-adapter"
    abstained = True

    def model_dump(self, mode: str = "python") -> dict[str, object]:
        return {"adapter_name": self.adapter_name, "abstained": True, "stance": "abstain"}


def _profiles(
    fast: FakeGateway,
    standard: FakeGateway,
    *,
    private: FakeGateway | None = None,
    tools_alias_model: str = "advisor-fast",
) -> dict[str, AliasProfile]:
    profiles = default_alias_profiles(gateway=standard)
    profiles[ADVISOR_FAST] = AliasProfile(
        alias=ADVISOR_FAST,
        tier_min=TierLevel.L1,
        tier_max=TierLevel.L2,
        output_mode="text",
        allows_tools=True,
        delegate=fast,
    )
    profiles[ADVISOR_STANDARD] = AliasProfile(
        alias=ADVISOR_STANDARD,
        tier_min=TierLevel.L2,
        tier_max=TierLevel.L3,
        delegate=standard,
    )
    if private is not None:
        profiles[ADVISOR_PRIVATE] = AliasProfile(
            alias=ADVISOR_PRIVATE,
            tier_min=TierLevel.L0,
            tier_max=TierLevel.L0,
            privacy="restricted",
            delegate=private,
        )
    assert tools_alias_model in profiles
    return profiles


def _client_and_fakes(
    *,
    tokens: tuple[AgentToken, ...] | None = None,
    recorder: GatewayRecorder | None = None,
    budget_approved: bool = False,
    embedding_provider: object = None,
    embedding_fallback: bool = True,
    decision_model: object = None,
    extra_profiles: dict[str, AliasProfile] | None = None,
    generation_budget: GenerationBudget | None = None,
    clock=None,  # type: ignore[no-untyped-def]
):
    fast = FakeGateway("fast-model")
    standard = FakeGateway("standard-model")
    private = FakeGateway("private-model")
    profiles = _profiles(fast, standard, private=private)
    if extra_profiles:
        profiles.update(extra_profiles)
    app = create_local_endpoint_app(
        tokens=tokens
        or (_token("owner", "owner-secret", privacy="restricted"),),
        profiles=profiles,
        recorder=recorder,
        budget_approved=budget_approved,
        embedding_provider=embedding_provider,  # type: ignore[arg-type]
        embedding_fallback_to_hashing=embedding_fallback,
        decision_model=decision_model,  # type: ignore[arg-type]
        generation_budget=generation_budget,
        clock=clock,
    )
    return TestClient(app), fast, standard, private


def _auth(plaintext: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {plaintext}"}


def _chat(model: str = ADVISOR_FAST, **extra: object) -> dict[str, object]:
    payload: dict[str, object] = {
        "model": model,
        "messages": [{"role": "user", "content": "hello"}],
    }
    payload.update(extra)
    return payload


def _parse_sse(text: str) -> tuple[list[dict[str, Any]], bool]:
    """Parse SSE ``data:`` lines; returns (events, saw_[DONE])."""

    events: list[dict[str, Any]] = []
    done = False
    for block in text.split("\n\n"):
        if not block.strip():
            continue
        assert block.startswith("data: "), block
        data = block[len("data: ") :]
        if data == "[DONE]":
            done = True
            continue
        events.append(json.loads(data))
    return events, done


def _sse_content(events: list[dict[str, Any]]) -> str:
    return "".join(
        str(event["choices"][0].get("delta", {}).get("content") or "")
        for event in events
        if event.get("choices")
    )


# ---------------------------------------------------------------------------
# Loopback bind lock
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("host", ["127.0.0.1", "::1", "localhost", "127.0.0.2"])
def test_loopback_hosts_accepted(host: str) -> None:
    assert validate_loopback_host(host) in {"127.0.0.1", "::1", host}


@pytest.mark.parametrize(
    "host", ["0.0.0.0", "::", "", "192.168.1.10", "example.com", "10.0.0.5"]
)
def test_non_loopback_hosts_refused(host: str) -> None:
    with pytest.raises(NonLoopbackBindError):
        validate_loopback_host(host)


def test_app_creation_refuses_non_loopback_bind() -> None:
    with pytest.raises(NonLoopbackBindError):
        create_local_endpoint_app(tokens=(), host="0.0.0.0")


def test_run_refuses_non_loopback_before_serving() -> None:
    with pytest.raises(NonLoopbackBindError):
        run_local_endpoint(object(), host="0.0.0.0", port=4000)


# ---------------------------------------------------------------------------
# Authentication
# ---------------------------------------------------------------------------


def test_missing_and_unknown_bearer_tokens_are_401() -> None:
    client, *_ = _client_and_fakes()
    assert client.get("/v1/models").status_code == 401
    response = client.get("/v1/models", headers=_auth("not-a-token"))
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "unauthorized"
    assert client.post("/v1/chat/completions", json=_chat()).status_code == 401


def test_expired_and_disabled_tokens_are_401() -> None:
    now = datetime.now(UTC)
    expired = _token("old", "expired-secret", expires_at=now - timedelta(hours=1))
    disabled = _token("off", "disabled-secret", disabled=True)
    client, *_ = _client_and_fakes(tokens=(expired, disabled))
    assert client.get("/v1/models", headers=_auth("expired-secret")).status_code == 401
    assert client.get("/v1/models", headers=_auth("disabled-secret")).status_code == 401


def test_models_lists_only_token_visible_aliases_without_secrets() -> None:
    limited = _token("limited", "limited-secret", aliases=(ADVISOR_FAST,), max_tier="L2")
    client, *_ = _client_and_fakes(tokens=(limited,))
    response = client.get("/v1/models", headers=_auth("limited-secret"))
    assert response.status_code == 200
    ids = {item["id"] for item in response.json()["data"]}
    assert ids == {ADVISOR_FAST}
    body = response.text
    assert "limited-secret" not in body
    assert hash_agent_token("limited-secret") not in body
    assert "token_sha256" not in body


def test_models_lists_default_logical_aliases() -> None:
    client, *_ = _client_and_fakes()
    response = client.get("/v1/models", headers=_auth("owner-secret"))
    assert response.status_code == 200
    ids = {item["id"] for item in response.json()["data"]}
    assert ids == set(ALL_ALIASES)
    by_id = {item["id"]: item for item in response.json()["data"]}
    assert by_id[ADVISOR_REVIEWER]["pinned_model"] == "super-vl"
    assert by_id[ADVISOR_PRIVATE]["privacy"] == "restricted"
    assert by_id[ADVISOR_AUTO]["tier_max"] == "L4"


# ---------------------------------------------------------------------------
# Chat routing, recording, streaming, tools
# ---------------------------------------------------------------------------


def test_chat_routes_by_alias_and_records_provenance() -> None:
    recorder = GatewayRecorder()
    client, fast, standard, _ = _client_and_fakes(recorder=recorder)
    response = client.post(
        "/v1/chat/completions", json=_chat(ADVISOR_FAST), headers=_auth("owner-secret")
    )
    assert response.status_code == 200
    assert response.json()["choices"][0]["message"]["content"] == "echo:hello"
    assert response.json()["advisorai_route"]["actual_model"] == "fast-model"
    assert fast.requests[0].invocation_mode is GatewayInvocationMode.TEXT
    assert standard.requests == []

    response = client.post(
        "/v1/chat/completions", json=_chat(ADVISOR_STANDARD), headers=_auth("owner-secret")
    )
    assert response.status_code == 200
    assert standard.requests[0].invocation_mode is GatewayInvocationMode.STRUCTURED_OUTPUT

    assert len(recorder.calls) == 2
    assert {call.actual_model for call in recorder.calls} == {"fast-model", "standard-model"}
    assert all(call.succeeded for call in recorder.calls)
    assert all(record.estimated_cost_usd == 0 for record in recorder.calls)


def test_stream_true_emits_buffered_sse_reassembly_and_single_dispatch() -> None:
    recorder = GatewayRecorder()
    client, fast, *_ = _client_and_fakes(recorder=recorder)
    response = client.post(
        "/v1/chat/completions",
        json=_chat(
            ADVISOR_FAST,
            stream=True,
            messages=[{"role": "user", "content": "hello brave\nnew  world"}],
        ),
        headers=_auth("owner-secret"),
    )
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    assert response.text.rstrip().endswith("data: [DONE]")
    events, done = _parse_sse(response.text)
    assert done
    assert events[0]["object"] == "chat.completion.chunk"
    assert events[0]["choices"][0]["delta"] == {"role": "assistant", "content": ""}
    assert all(event["id"] == events[0]["id"] for event in events)
    assert all(event["model"] == ADVISOR_FAST for event in events)
    assert _sse_content(events) == "echo:hello brave\nnew  world"
    content_chunks = [
        event
        for event in events
        if event["choices"] and event["choices"][0].get("delta", {}).get("content")
    ]
    assert len(content_chunks) > 1  # word/line split, not one blob
    assert events[-1]["choices"][0]["delta"] == {}
    assert events[-1]["choices"][0]["finish_reason"] == "stop"
    assert len(fast.requests) == 1  # identical single complete() dispatch
    assert len(recorder.calls) == 1
    assert recorder.calls[0].succeeded is True


def test_stream_tool_calls_chunk_shape() -> None:
    tools = [
        {
            "type": "function",
            "function": {
                "name": "search_evidence",
                "description": "search",
                "parameters": {
                    "type": "object",
                    "properties": {"q": {"type": "string"}},
                    "required": ["q"],
                },
            },
        }
    ]
    client, fast, *_ = _client_and_fakes()
    response = client.post(
        "/v1/chat/completions",
        json=_chat(ADVISOR_FAST, stream=True, tools=tools),
        headers=_auth("owner-secret"),
    )
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    events, done = _parse_sse(response.text)
    assert done
    assert _sse_content(events) == ""
    tool_deltas = [
        event["choices"][0]["delta"]["tool_calls"]
        for event in events
        if event["choices"] and "tool_calls" in event["choices"][0].get("delta", {})
    ]
    assert len(tool_deltas) == 1
    call = tool_deltas[0][0]
    assert call["index"] == 0
    assert call["id"]
    assert call["type"] == "function"
    assert call["function"]["name"] == "search_evidence"
    assert json.loads(call["function"]["arguments"]) == {"q": "x"}
    assert events[-1]["choices"][0]["finish_reason"] == "tool_calls"
    assert len(fast.requests) == 1


def test_stream_disallowed_tools_stays_typed_json_and_never_dispatched() -> None:
    tools = [
        {
            "type": "function",
            "function": {
                "name": "search_evidence",
                "parameters": {"type": "object", "properties": {}},
            },
        }
    ]
    client, fast, standard, _ = _client_and_fakes()
    response = client.post(
        "/v1/chat/completions",
        json=_chat(ADVISOR_STANDARD, stream=True, tools=tools),
        headers=_auth("owner-secret"),
    )
    assert response.status_code == 400
    assert response.headers["content-type"].startswith("application/json")
    assert response.json()["error"]["code"] == "tools_not_allowed_on_profile"
    assert "[DONE]" not in response.text
    assert standard.requests == []
    assert fast.requests == []


def test_stream_rejected_typed_when_profile_disallows_streaming() -> None:
    fake = FakeGateway("no-stream-model")
    profile = AliasProfile(
        alias=ADVISOR_FAST,
        tier_min=TierLevel.L1,
        tier_max=TierLevel.L2,
        output_mode="text",
        allows_tools=True,
        allows_streaming=False,
        delegate=fake,
    )
    client, *_ = _client_and_fakes(extra_profiles={ADVISOR_FAST: profile})
    response = client.post(
        "/v1/chat/completions",
        json=_chat(ADVISOR_FAST, stream=True),
        headers=_auth("owner-secret"),
    )
    assert response.status_code == 400
    assert response.headers["content-type"].startswith("application/json")
    assert response.json()["error"]["code"] == "stream_not_supported"
    assert fake.requests == []

    ok = client.post(
        "/v1/chat/completions", json=_chat(ADVISOR_FAST), headers=_auth("owner-secret")
    )
    assert ok.status_code == 200
    assert ok.json()["object"] == "chat.completion"
    assert len(fake.requests) == 1


def test_stream_errors_before_first_chunk_are_typed_json() -> None:
    client, fast, *_ = _client_and_fakes()
    unauthenticated = client.post(
        "/v1/chat/completions", json=_chat(ADVISOR_FAST, stream=True)
    )
    assert unauthenticated.status_code == 401
    assert unauthenticated.headers["content-type"].startswith("application/json")
    assert unauthenticated.json()["error"]["code"] == "unauthorized"

    unknown = client.post(
        "/v1/chat/completions",
        json=_chat("advisor-nope", stream=True),
        headers=_auth("owner-secret"),
    )
    assert unknown.status_code == 404
    assert unknown.json()["error"]["code"] == "model_not_found"

    embeddings = client.post(
        "/v1/chat/completions",
        json=_chat(ADVISOR_EMBEDDINGS, stream=True),
        headers=_auth("owner-secret"),
    )
    assert embeddings.status_code == 400
    assert embeddings.json()["error"]["code"] == "use_embeddings_endpoint"
    assert fast.requests == []

    failing = FakeGateway("boom-model", fail=True)
    failing_app = create_local_endpoint_app(
        tokens=(_token("owner", "owner-secret"),), profiles=_profiles(failing, FakeGateway())
    )
    failed = TestClient(failing_app).post(
        "/v1/chat/completions",
        json=_chat(ADVISOR_FAST, stream=True),
        headers=_auth("owner-secret"),
    )
    assert failed.status_code == 502
    assert failed.headers["content-type"].startswith("application/json")
    assert failed.json()["error"]["code"] == "gateway_failure"
    assert "data: " not in failed.text
    assert "[DONE]" not in failed.text

    exhausted = _token("exhausted", "exhausted-secret", daily_budget=0)
    budget_client, budget_fast, *_ = _client_and_fakes(tokens=(exhausted,))
    blocked = budget_client.post(
        "/v1/chat/completions",
        json=_chat(ADVISOR_FAST, stream=True),
        headers=_auth("exhausted-secret"),
    )
    assert blocked.status_code == 429
    assert blocked.json()["error"]["code"] == "daily_budget_exceeded"
    assert budget_fast.requests == []


def test_stream_budget_spent_once() -> None:
    budgeted = _token("budgeted", "budget-secret", daily_budget=1)
    client, fast, *_ = _client_and_fakes(tokens=(budgeted,))
    first = client.post(
        "/v1/chat/completions",
        json=_chat(ADVISOR_FAST, stream=True),
        headers=_auth("budget-secret"),
    )
    assert first.status_code == 200
    assert first.headers["content-type"].startswith("text/event-stream")
    second = client.post(
        "/v1/chat/completions",
        json=_chat(ADVISOR_FAST, stream=True),
        headers=_auth("budget-secret"),
    )
    assert second.status_code == 429
    assert second.headers["content-type"].startswith("application/json")
    assert len(fast.requests) == 1


def test_stream_include_usage_emits_usage_chunk() -> None:
    client, fast, *_ = _client_and_fakes()
    response = client.post(
        "/v1/chat/completions",
        json=_chat(
            ADVISOR_FAST, stream=True, stream_options={"include_usage": True}
        ),
        headers=_auth("owner-secret"),
    )
    assert response.status_code == 200
    events, done = _parse_sse(response.text)
    assert done
    usage_chunks = [event for event in events if event.get("choices") == []]
    assert len(usage_chunks) == 1
    assert usage_chunks[0]["usage"] == {
        "prompt_tokens": 3,
        "completion_tokens": 5,
        "total_tokens": 8,
    }
    assert events[-1] is usage_chunks[0]
    assert events[-2]["choices"][0]["finish_reason"] == "stop"
    assert len(fast.requests) == 1


def test_stream_decision_alias_emits_sse() -> None:
    decision = FakeDecisionModel()
    client, *_ = _client_and_fakes(decision_model=decision)
    response = client.post(
        "/v1/chat/completions",
        json=_chat(ADVISOR_DECISION, stream=True),
        headers=_auth("owner-secret"),
    )
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    events, done = _parse_sse(response.text)
    assert done
    assert "fake-decision-adapter" in _sse_content(events)
    assert decision.calls == 1


def test_stream_false_unchanged_json() -> None:
    client, fast, *_ = _client_and_fakes()
    response = client.post(
        "/v1/chat/completions",
        json=_chat(ADVISOR_FAST, stream=False),
        headers=_auth("owner-secret"),
    )
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/json")
    assert response.json()["object"] == "chat.completion"
    assert response.json()["choices"][0]["message"]["content"] == "echo:hello"
    assert len(fast.requests) == 1


def test_stream_chunk_ordering_terminator_and_usage_position() -> None:
    """Buffered SSE invariants Hermes/OpenAI parsers depend on: role chunk
    first, content chunks in order, exactly one finish chunk, the optional
    usage chunk last, and exactly one [DONE] terminator as the final bytes.
    """

    for include_usage in (False, True):
        client, fast, *_ = _client_and_fakes()
        extra: dict[str, object] = {"stream": True}
        if include_usage:
            extra["stream_options"] = {"include_usage": True}
        response = client.post(
            "/v1/chat/completions",
            json=_chat(ADVISOR_FAST, **extra),
            headers=_auth("owner-secret"),
        )
        assert response.status_code == 200
        body = response.text
        assert body.count("data: [DONE]") == 1
        assert body.rstrip().endswith("data: [DONE]")
        events, done = _parse_sse(body)
        assert done
        assert events[0]["choices"][0]["delta"] == {"role": "assistant", "content": ""}
        assert all(
            event["id"] == events[0]["id"]
            and event["object"] == "chat.completion.chunk"
            and event["model"] == events[0]["model"]
            and event["created"] == events[0]["created"]
            for event in events
        )
        finish_positions = [
            index
            for index, event in enumerate(events)
            if event.get("choices") and event["choices"][0].get("finish_reason")
        ]
        expected_finish = len(events) - 2 if include_usage else len(events) - 1
        assert finish_positions == [expected_finish]
        finish_event = events[expected_finish]
        assert finish_event["choices"][0]["delta"] == {}
        assert finish_event["choices"][0]["finish_reason"] == "stop"
        assert all(
            event["choices"][0].get("finish_reason") is None
            for index, event in enumerate(events)
            if index != expected_finish and event.get("choices")
        )
        if include_usage:
            assert events[-1].get("choices") == []
            assert events[-1]["usage"]["total_tokens"] == 8
        else:
            assert all("usage" not in event for event in events)
        assert len(fast.requests) == 1


class _ExactContentGateway:
    """Returns one fixed content verbatim; never touches a network."""

    name = "exact_gateway"

    def __init__(self, content: str) -> None:
        self.route = GatewayRoute(
            provider="fake-provider", model="exact-model", gateway="fake-gateway"
        )
        self.content = content
        self.requests: list[GatewayRequest] = []

    def complete(self, request: GatewayRequest) -> GatewayResponse:
        self.requests.append(request)
        return GatewayResponse(
            request_id=request.request_id,
            route=request.route,
            requested_route=request.route,
            content=self.content,
            latency_ms=1,
            input_tokens=3,
            output_tokens=5,
            estimated_cost_usd=0,
            actual_provider=self.route.provider,
            actual_model=self.route.model,
            actual_gateway=self.route.gateway,
        )


# Leading/trailing whitespace is stripped at the typed GatewayResponse
# boundary (str_strip_whitespace in ports.py) before either renderer runs;
# these cases pin losslessness of everything inside that contract.
@pytest.mark.parametrize(
    "content",
    [
        "padded  double  spaces",
        "tabs\tnewlines\nand\r\nCRLF end",
        "héllo 🌍 ünïcode ✓",
        "oneword",
    ],
)
def test_stream_reassembly_is_lossless_and_matches_nonstream(content: str) -> None:
    exact = _ExactContentGateway(content)
    app = create_local_endpoint_app(
        tokens=(_token("owner", "owner-secret", privacy="restricted"),),
        profiles=_profiles(exact, FakeGateway()),  # type: ignore[arg-type]
    )
    client = TestClient(app)
    streamed = client.post(
        "/v1/chat/completions",
        json=_chat(ADVISOR_FAST, stream=True),
        headers=_auth("owner-secret"),
    )
    assert streamed.status_code == 200
    events, done = _parse_sse(streamed.text)
    assert done
    assert _sse_content(events) == content

    plain = client.post(
        "/v1/chat/completions",
        json=_chat(ADVISOR_FAST, stream=False),
        headers=_auth("owner-secret"),
    )
    assert plain.status_code == 200
    assert plain.json()["choices"][0]["message"]["content"] == content
    assert len(exact.requests) == 2


def test_stream_true_is_buffered_no_chunk_before_complete_returns() -> None:
    """Gap pin (2026-12-29): stream=true emits nothing until complete() returns.

    Delegates on ModelGatewayPort expose complete() only (no token-streaming
    surface anywhere in the policy/tier/free-first/adapter chain), so
    time-to-first-token equals full generation time by construction. When a
    true streaming surface lands, flip this test to assert incremental
    emission before completion. See
    docs/runbooks/local-endpoint-streaming-gap-2026-12-29.md.
    """

    release = threading.Event()
    entered = threading.Event()
    recorder = GatewayRecorder()

    class GatedGateway:
        name = "gated_gateway"

        def __init__(self) -> None:
            self.route = GatewayRoute(
                provider="fake-provider", model="gated-model", gateway="fake-gateway"
            )
            self.requests: list[GatewayRequest] = []

        def complete(self, request: GatewayRequest) -> GatewayResponse:
            self.requests.append(request)
            entered.set()
            assert release.wait(timeout=10)
            return GatewayResponse(
                request_id=request.request_id,
                route=request.route,
                requested_route=request.route,
                content="echo:gated",
                latency_ms=1,
                input_tokens=3,
                output_tokens=5,
                estimated_cost_usd=0,
                actual_provider=self.route.provider,
                actual_model=self.route.model,
                actual_gateway=self.route.gateway,
            )

    gated = GatedGateway()
    app = create_local_endpoint_app(
        tokens=(_token("owner", "owner-secret", privacy="restricted"),),
        profiles=_profiles(gated, FakeGateway()),  # type: ignore[arg-type]
        recorder=recorder,
    )
    received: queue.Queue[object] = queue.Queue()

    def consume() -> None:
        try:
            with TestClient(app).stream(
                "POST",
                "/v1/chat/completions",
                json=_chat(ADVISOR_FAST, stream=True),
                headers=_auth("owner-secret"),
            ) as response:
                assert response.status_code == 200
                for chunk in response.iter_bytes():
                    received.put(chunk)
        except Exception as exc:  # surfaced in the main thread below
            received.put(exc)

    worker = threading.Thread(target=consume, daemon=True)
    worker.start()
    try:
        assert entered.wait(timeout=10)
        with pytest.raises(queue.Empty):
            received.get(timeout=0.75)
    finally:
        release.set()
    worker.join(timeout=10)
    assert not worker.is_alive()
    parts: list[bytes] = []
    while not received.empty():
        item = received.get_nowait()
        if isinstance(item, Exception):
            raise item
        assert isinstance(item, bytes)
        parts.append(item)
    events, done = _parse_sse(b"".join(parts).decode())
    assert done
    assert _sse_content(events) == "echo:gated"
    assert len(gated.requests) == 1
    assert len(recorder.calls) == 1
    assert recorder.calls[0].succeeded is True


def test_stream_failure_never_emits_sse_bytes_and_records_one_failed_call() -> None:
    """Mid-stream errors cannot occur in the buffered path: a dispatch
    failure is a typed JSON error rendered before any chunk, with no
    ``data:`` framing and no [DONE] terminator in the body."""

    recorder = GatewayRecorder()
    failing = FakeGateway("boom-model", fail=True)
    app = create_local_endpoint_app(
        tokens=(_token("owner", "owner-secret", privacy="restricted"),),
        profiles=_profiles(failing, FakeGateway()),
        recorder=recorder,
    )
    response = TestClient(app).post(
        "/v1/chat/completions",
        json=_chat(ADVISOR_FAST, stream=True),
        headers=_auth("owner-secret"),
    )
    assert response.status_code == 502
    assert response.headers["content-type"].startswith("application/json")
    assert response.json()["error"]["code"] == "gateway_failure"
    assert "data: " not in response.text
    assert "[DONE]" not in response.text
    assert "upstream credential" not in response.text
    assert len(failing.requests) == 1
    assert len(recorder.calls) == 1
    assert recorder.calls[0].succeeded is False


def test_tools_only_pass_when_profile_allows() -> None:
    tools = [
        {
            "type": "function",
            "function": {
                "name": "search_evidence",
                "description": "search",
                "parameters": {
                    "type": "object",
                    "properties": {"q": {"type": "string"}},
                    "required": ["q"],
                },
            },
        }
    ]
    client, fast, standard, _ = _client_and_fakes()
    allowed = client.post(
        "/v1/chat/completions",
        json=_chat(ADVISOR_FAST, tools=tools),
        headers=_auth("owner-secret"),
    )
    assert allowed.status_code == 200
    tool_calls = allowed.json()["choices"][0]["message"]["tool_calls"]
    assert tool_calls[0]["function"]["name"] == "search_evidence"
    assert fast.requests[0].tools[0].name == "search_evidence"

    denied = client.post(
        "/v1/chat/completions",
        json=_chat(ADVISOR_STANDARD, tools=tools),
        headers=_auth("owner-secret"),
    )
    assert denied.status_code == 400
    assert denied.json()["error"]["code"] == "tools_not_allowed_on_profile"
    assert standard.requests == []


_SEARCH_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "search_evidence",
            "description": "search",
            "parameters": {
                "type": "object",
                "properties": {"q": {"type": "string"}},
                "required": ["q"],
            },
        },
    }
]


def test_two_turn_tool_history_preserved_through_endpoint(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """#327 regression: turn-2 assistant tool_calls + tool result must reach
    the delegate (and upstream) with ids/order intact, not stripped."""
    client, fast, *_ = _client_and_fakes()
    turn1 = client.post(
        "/v1/chat/completions",
        json=_chat(ADVISOR_FAST, tools=_SEARCH_TOOLS),
        headers=_auth("owner-secret"),
    )
    assert turn1.status_code == 200
    call = turn1.json()["choices"][0]["message"]["tool_calls"][0]
    call_id = call["id"]
    assert call_id

    messages = [
        {"role": "system", "content": "be helpful"},
        {"role": "user", "content": "search for x"},
        # Canonical tool-call assistant turn: empty content + tool_calls,
        # plus a reasoning field that must be dropped (logged), never echoed.
        {
            "role": "assistant",
            "content": "",
            "reasoning_content": "private chain of thought",
            "tool_calls": [call],
        },
        {
            "role": "tool",
            "tool_call_id": call_id,
            "name": "search_evidence",
            "content": "found result x",
        },
    ]
    with caplog.at_level("WARNING"):
        turn2 = client.post(
            "/v1/chat/completions",
            json=_chat(ADVISOR_FAST, tools=_SEARCH_TOOLS, messages=messages),
            headers=_auth("owner-secret"),
        )
    assert turn2.status_code == 200, turn2.text
    assert "dropping unsupported reasoning" in caplog.text

    history = fast.requests[-1].messages
    assert [m.role for m in history] == ["system", "user", "assistant", "tool"]
    assistant, tool = history[2], history[3]
    assert len(assistant.tool_calls) == 1
    assert assistant.tool_calls[0].id == call_id
    assert assistant.tool_calls[0].name == "search_evidence"
    assert json.loads(assistant.tool_calls[0].arguments) == {"q": "x"}
    assert tool.tool_call_id == call_id
    assert tool.name == "search_evidence"
    assert tool.content == "found result x"
    provider = [m.to_provider_dict() for m in history]
    assert provider[2]["tool_calls"][0]["id"] == call_id
    assert provider[3]["tool_call_id"] == call_id
    assert "private chain of thought" not in json.dumps(provider)
    assert "reasoning_content" not in json.dumps(provider)
    assert provider[0] == {"role": "system", "content": "be helpful"}


def test_malformed_tool_history_rejected_typed_before_dispatch() -> None:
    client, fast, *_ = _client_and_fakes()
    cases = [
        (
            [
                {"role": "user", "content": "hi"},
                {"role": "tool", "tool_call_id": "call_ghost", "content": "orphan"},
            ],
            "orphan_tool_result",
        ),
        (
            [
                {"role": "user", "content": "hi"},
                {
                    "role": "assistant",
                    "content": "",
                    "tool_calls": [
                        {
                            "id": "call_1",
                            "type": "function",
                            "function": {"name": "search_evidence", "arguments": "{}"},
                        }
                    ],
                },
                {"role": "user", "content": "continue?"},
            ],
            "unanswered_tool_call",
        ),
        (
            [
                {"role": "user", "content": "hi"},
                {"role": "tool", "content": "no id at all"},
            ],
            "invalid_message",
        ),
    ]
    for messages, code in cases:
        response = client.post(
            "/v1/chat/completions",
            json=_chat(ADVISOR_FAST, tools=_SEARCH_TOOLS, messages=messages),
            headers=_auth("owner-secret"),
        )
        assert response.status_code == 400, (code, response.text)
        assert response.json()["error"]["code"] == code
    assert fast.requests == []

def test_unknown_alias_and_unconfigured_delegate_fail_closed() -> None:
    client, *_ = _client_and_fakes()
    missing = client.post(
        "/v1/chat/completions", json=_chat("advisor-nope"), headers=_auth("owner-secret")
    )
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "model_not_found"

    reasoning = client.post(
        "/v1/chat/completions", json=_chat(ADVISOR_REASONING), headers=_auth("owner-secret")
    )
    # reasoning shares the standard delegate in this fixture's default table,
    # so it dispatches; advisor-decision without a backend is the typed 503.
    decision = client.post(
        "/v1/chat/completions", json=_chat(ADVISOR_DECISION), headers=_auth("owner-secret")
    )
    assert reasoning.status_code in {200, 503}
    assert decision.status_code == 503
    assert decision.json()["error"]["code"] == "decision_model_not_configured"


def test_gateway_failure_is_sanitized_and_recorded() -> None:
    recorder = GatewayRecorder()
    failing = FakeGateway("boom-model", fail=True)
    profiles = _profiles(failing, FakeGateway())
    app = create_local_endpoint_app(
        tokens=(_token("owner", "owner-secret"),), profiles=profiles, recorder=recorder
    )
    client = TestClient(app)
    response = client.post(
        "/v1/chat/completions", json=_chat(ADVISOR_FAST), headers=_auth("owner-secret")
    )
    assert response.status_code == 502
    assert "upstream credential" not in response.text
    assert len(recorder.calls) == 1
    assert recorder.calls[0].succeeded is False


def test_decision_alias_uses_configured_backend() -> None:
    recorder = GatewayRecorder()
    client, *_ = _client_and_fakes(recorder=recorder, decision_model=FakeDecisionModel())
    response = client.post(
        "/v1/chat/completions", json=_chat(ADVISOR_DECISION), headers=_auth("owner-secret")
    )
    assert response.status_code == 200
    assert "fake-decision-adapter" in response.json()["choices"][0]["message"]["content"]
    assert recorder.calls[-1].actual_model == "fake-decision-adapter"


def test_decision_daily_budget_zero_blocks_dispatch() -> None:
    decision = FakeDecisionModel()
    exhausted = _token("exhausted", "exhausted-secret", daily_budget=0)
    client, *_ = _client_and_fakes(tokens=(exhausted,), decision_model=decision)
    response = client.post(
        "/v1/chat/completions", json=_chat(ADVISOR_DECISION), headers=_auth("exhausted-secret")
    )
    assert response.status_code == 429
    assert response.json()["error"]["code"] == "daily_budget_exceeded"
    assert decision.calls == 0


def test_decision_daily_budget_one_allows_single_dispatch() -> None:
    decision = FakeDecisionModel()
    budgeted = _token("budgeted-decision", "budgeted-secret", daily_budget=1)
    client, *_ = _client_and_fakes(tokens=(budgeted,), decision_model=decision)
    first = client.post(
        "/v1/chat/completions", json=_chat(ADVISOR_DECISION), headers=_auth("budgeted-secret")
    )
    second = client.post(
        "/v1/chat/completions", json=_chat(ADVISOR_DECISION), headers=_auth("budgeted-secret")
    )
    assert first.status_code == 200
    assert second.status_code == 429
    assert second.json()["error"]["code"] == "daily_budget_exceeded"
    assert decision.calls == 1


# ---------------------------------------------------------------------------
# Elevation attempts
# ---------------------------------------------------------------------------


def test_token_tier_allowance_blocks_higher_alias() -> None:
    limited = _token(
        "limited", "limited-secret", aliases=(ADVISOR_FAST, ADVISOR_STANDARD), max_tier="L2"
    )
    client, fast, standard, _ = _client_and_fakes(tokens=(limited,))
    response = client.post(
        "/v1/chat/completions", json=_chat(ADVISOR_STANDARD), headers=_auth("limited-secret")
    )
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "tier_exceeds_token_allowance"
    assert standard.requests == []
    assert fast.requests == []


def test_alias_not_in_token_allowlist_is_403() -> None:
    limited = _token("limited", "limited-secret", aliases=(ADVISOR_FAST,), max_tier="L4")
    client, _, standard, _ = _client_and_fakes(tokens=(limited,))
    response = client.post(
        "/v1/chat/completions", json=_chat(ADVISOR_STANDARD), headers=_auth("limited-secret")
    )
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "alias_not_allowed_for_token"
    assert standard.requests == []


def test_caller_tier_field_cannot_elevate_but_in_range_is_ignored() -> None:
    client, fast, *_ = _client_and_fakes()
    elevated = client.post(
        "/v1/chat/completions",
        json=_chat(ADVISOR_FAST, tier="L6"),
        headers=_auth("owner-secret"),
    )
    assert elevated.status_code == 403
    assert elevated.json()["error"]["code"] == "tier_exceeds_token_allowance"
    assert fast.requests == []

    in_range = client.post(
        "/v1/chat/completions",
        json=_chat(ADVISOR_FAST, tier="L1", min_tier="L1"),
        headers=_auth("owner-secret"),
    )
    assert in_range.status_code == 200
    # Routing still follows the alias profile, not the caller's field.
    assert fast.requests[0].route.model == "fast-model"


def test_privacy_elevation_rules() -> None:
    public_token = _token("pub", "pub-secret")
    client, fast, _, private = _client_and_fakes(tokens=(public_token,))

    restricted = client.post(
        "/v1/chat/completions",
        json=_chat(ADVISOR_FAST, privacy="restricted"),
        headers=_auth("pub-secret"),
    )
    assert restricted.status_code == 403
    assert restricted.json()["error"]["code"] == "privacy_restricted_requires_advisor_private"

    private_alias = client.post(
        "/v1/chat/completions", json=_chat(ADVISOR_PRIVATE), headers=_auth("pub-secret")
    )
    assert private_alias.status_code == 403
    assert private_alias.json()["error"]["code"] == "privacy_exceeds_token_allowance"
    assert fast.requests == []
    assert private.requests == []


def test_restricted_token_can_use_advisor_private_only() -> None:
    restricted_token = _token(
        "priv", "priv-secret", aliases=(ADVISOR_PRIVATE,), privacy="restricted", max_tier="L0"
    )
    client, _, _, private = _client_and_fakes(tokens=(restricted_token,))
    response = client.post(
        "/v1/chat/completions",
        json=_chat(ADVISOR_PRIVATE, privacy="restricted"),
        headers=_auth("priv-secret"),
    )
    assert response.status_code == 200
    assert private.requests[0].privacy_class == "restricted"


def test_paid_alias_absent_until_budget_approved() -> None:
    paid_gateway = FakeGateway("paid-model")
    paid_profile = AliasProfile(
        alias="advisor-paid",
        tier_min=TierLevel.L5,
        tier_max=TierLevel.L6,
        delegate=paid_gateway,
        paid=True,
    )
    owner = _token("owner", "owner-secret", aliases=ALL_ALIASES + ("advisor-paid",), max_tier="L6")

    client, *_ = _client_and_fakes(tokens=(owner,), extra_profiles={"advisor-paid": paid_profile})
    models = client.get("/v1/models", headers=_auth("owner-secret"))
    assert "advisor-paid" not in {item["id"] for item in models.json()["data"]}
    denied = client.post(
        "/v1/chat/completions", json=_chat("advisor-paid"), headers=_auth("owner-secret")
    )
    assert denied.status_code == 403
    assert denied.json()["error"]["code"] == "paid_alias_not_approved"
    assert paid_gateway.requests == []

    approved, *_ = _client_and_fakes(
        tokens=(owner,), budget_approved=True, extra_profiles={"advisor-paid": paid_profile}
    )
    models = approved.get("/v1/models", headers=_auth("owner-secret"))
    assert "advisor-paid" in {item["id"] for item in models.json()["data"]}
    allowed = approved.post(
        "/v1/chat/completions", json=_chat("advisor-paid"), headers=_auth("owner-secret")
    )
    assert allowed.status_code == 200


def test_daily_budget_is_enforced() -> None:
    budgeted = _token("budgeted", "budget-secret", daily_budget=1)
    client, fast, *_ = _client_and_fakes(tokens=(budgeted,))
    first = client.post(
        "/v1/chat/completions", json=_chat(ADVISOR_FAST), headers=_auth("budget-secret")
    )
    second = client.post(
        "/v1/chat/completions", json=_chat(ADVISOR_FAST), headers=_auth("budget-secret")
    )
    assert first.status_code == 200
    assert second.status_code == 429
    assert second.json()["error"]["code"] == "daily_budget_exceeded"
    assert len(fast.requests) == 1


def test_caller_max_tokens_clamped_to_generation_budget_cap() -> None:
    client, fast, *_ = _client_and_fakes(
        generation_budget=GenerationBudget(max_output_tokens=64)
    )
    over = client.post(
        "/v1/chat/completions",
        json=_chat(ADVISOR_FAST, max_tokens=100000),
        headers=_auth("owner-secret"),
    )
    assert over.status_code == 200
    assert fast.requests[-1].generation_budget.max_output_tokens == 64

    within = client.post(
        "/v1/chat/completions",
        json=_chat(ADVISOR_FAST, max_completion_tokens=10),
        headers=_auth("owner-secret"),
    )
    assert within.status_code == 200
    assert fast.requests[-1].generation_budget.max_output_tokens == 10


# ---------------------------------------------------------------------------
# Embeddings
# ---------------------------------------------------------------------------


def test_embeddings_with_configured_provider() -> None:
    recorder = GatewayRecorder()
    client, *_ = _client_and_fakes(
        recorder=recorder, embedding_provider=FakeEmbedder(), embedding_fallback=False
    )
    response = client.post(
        "/v1/embeddings",
        json={"model": ADVISOR_EMBEDDINGS, "input": ["alpha", "beta gamma"]},
        headers=_auth("owner-secret"),
    )
    assert response.status_code == 200
    data = response.json()["data"]
    assert [item["index"] for item in data] == [0, 1]
    assert all(len(item["embedding"]) == 3 for item in data)
    assert recorder.calls[-1].actual_model == "fake-embed-v1"


def test_embeddings_wrong_alias_rejected() -> None:
    client, *_ = _client_and_fakes(embedding_provider=FakeEmbedder())
    response = client.post(
        "/v1/embeddings",
        json={"model": ADVISOR_FAST, "input": "alpha"},
        headers=_auth("owner-secret"),
    )
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "embeddings_require_advisor_embeddings"


def test_embeddings_hashing_fallback_only_when_configured() -> None:
    client, *_ = _client_and_fakes(embedding_provider=FailingEmbedder(), embedding_fallback=True)
    response = client.post(
        "/v1/embeddings",
        json={"model": ADVISOR_EMBEDDINGS, "input": "alpha"},
        headers=_auth("owner-secret"),
    )
    assert response.status_code == 200
    assert len(response.json()["data"][0]["embedding"]) == 128

    strict, *_ = _client_and_fakes(
        embedding_provider=FailingEmbedder(), embedding_fallback=False
    )
    denied = strict.post(
        "/v1/embeddings",
        json={"model": ADVISOR_EMBEDDINGS, "input": "alpha"},
        headers=_auth("owner-secret"),
    )
    assert denied.status_code == 503
    assert denied.json()["error"]["code"] == "embedding_provider_unavailable"


def test_embeddings_on_chat_endpoint_is_typed_rejection() -> None:
    client, *_ = _client_and_fakes(embedding_provider=FakeEmbedder())
    response = client.post(
        "/v1/chat/completions", json=_chat(ADVISOR_EMBEDDINGS), headers=_auth("owner-secret")
    )
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "use_embeddings_endpoint"


# ---------------------------------------------------------------------------
# Token helper script / storage
# ---------------------------------------------------------------------------


def test_token_hash_storage_roundtrip(tmp_path: Path) -> None:
    plaintext = generate_agent_token()
    assert plaintext.startswith("adv_local_")
    assert hash_agent_token(plaintext) == hashlib.sha256(plaintext.encode()).hexdigest()
    path = tmp_path / "tokens.json"
    append_agent_token(path, _token("agent-a", plaintext))
    stored = path.read_text()
    assert plaintext not in stored
    loaded = load_agent_tokens(path)
    assert loaded[0].name == "agent-a"
    assert loaded[0].token_sha256 == hash_agent_token(plaintext)


def test_make_local_token_script_prints_once_and_stores_hash(tmp_path: Path) -> None:
    config = tmp_path / "tokens.json"
    result = subprocess.run(
        [
            sys.executable,
            "scripts/make_local_token.py",
            "--config",
            str(config),
            "--name",
            "script-agent",
            "--aliases",
            "advisor-fast",
            "--max-tier",
            "L2",
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    assert result.returncode == 0, result.stderr
    lines = [line for line in result.stdout.splitlines() if line.strip()]
    assert len(lines) == 1
    plaintext = lines[0].strip()
    stored = config.read_text()
    assert plaintext not in stored
    payload = json.loads(stored)
    assert payload["agents"][0]["name"] == "script-agent"
    assert payload["agents"][0]["token_sha256"] == hash_agent_token(plaintext)

    # The minted token authenticates against the stored hash only.
    client, *_ = _client_and_fakes(tokens=load_agent_tokens(config))
    assert client.get("/v1/models", headers=_auth(plaintext)).status_code == 200
    assert client.get("/v1/models", headers=_auth(plaintext + "x")).status_code == 401
