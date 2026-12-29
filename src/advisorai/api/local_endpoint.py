"""Canonical LOCAL gateway endpoint: an authenticated loopback facade.

This module is a thin FastAPI facade (the ``dashboard`` extra) over the
existing policy gateways.  It binds ``127.0.0.1`` only, requires a scoped
Bearer agent token on every endpoint, and translates a small OpenAI-compatible
subset (``GET /v1/models``, ``POST /v1/chat/completions``,
``POST /v1/embeddings``) into typed :class:`GatewayRequest` calls on
owner-configured delegates -- typically ``PolicyGateway`` instances, a
``TierRouter`` for ``advisor-auto``, a ``DecisionModelPort`` for
``advisor-decision``, and an ``Embedder`` for ``advisor-embeddings``.

The facade never calls a provider itself and never accepts a caller-selected
provider, tier, or privacy class: logical aliases are resolved server-side,
request fields that try to elevate tier/privacy are rejected with ``403``
when they exceed the token allowance or the alias profile cap (and are
otherwise ignored), and paid aliases are absent unless the owner sets
``budget_approved=True``.  ``stream=true`` is served as buffered SSE when the
alias profile admits it (``allows_streaming``) and the delegate is
complete-only: the request runs the identical non-streaming dispatch --
every auth, elevation, tool, budget and recording gate unchanged -- and the
finished completion is then rendered as OpenAI-compatible chunks, so
time-to-first-token equals full generation time.  When the delegate exposes
``stream_complete`` (getattr-discovered) and the request is TEXT mode with
no tools, chunks are relayed incrementally as they arrive through the same
policy/tier/free-first wrappers and recording path; a tools-bearing
request is relayed incrementally only when the delegate attests
``supports_tool_streaming`` (a capability distinct from TEXT streaming),
the mode is TOOL_OPTIONAL/TOOL_REQUIRED, and no structured
``response_format`` is present — complete-only delegates stay on the
buffered rendering. Tool-call fragments are forwarded as OpenAI
``tool_calls`` deltas and the terminal chunk still passes through the
unchanged whole-response validation/recording path; failures before the
first chunk stay typed JSON, failures after it terminate the stream without
``[DONE]``, and ``first_token_latency_ms`` is recorded additively (buffered
delegates record ``None``).  See
``docs/runbooks/local-endpoint-streaming-gap-2026-12-29.md``.
Every completed or failed call is recorded through
the existing :class:`GatewayRecorder` path when one is configured, so actual
model/cost provenance lands in the same ``GatewayCallRecord`` ledger.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import ipaddress
import json
import logging
import re
import secrets
import threading
import time
import uuid
from collections.abc import AsyncIterator, Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from advisorai.decision import DecisionModelInput, DecisionModelPort
from advisorai.gateway.core import GatewayAttempt, GatewayRecorder
from advisorai.gateway.tier_router import TierLevel
from advisorai.memory.embeddings import Embedder, HashingEmbedder
from advisorai.ports import (
    GatewayDataClass,
    GatewayInvocationMode,
    GatewayMessage,
    GatewayRequest,
    GatewayResponse,
    GatewayRoute,
    GatewayTool,
    GatewayToolCall,
    GenerationBudget,
    ModelGatewayPort,
)

__all__ = [
    "ADVISOR_AUTO",
    "ADVISOR_DECISION",
    "ADVISOR_EMBEDDINGS",
    "ADVISOR_FAST",
    "ADVISOR_PRIVATE",
    "ADVISOR_REASONING",
    "ADVISOR_REVIEWER",
    "ADVISOR_STANDARD",
    "DEFAULT_LOCAL_PORT",
    "AgentToken",
    "AliasProfile",
    "LocalEndpointError",
    "NonLoopbackBindError",
    "append_agent_token",
    "create_local_endpoint_app",
    "default_alias_profiles",
    "generate_agent_token",
    "hash_agent_token",
    "load_agent_tokens",
    "run_local_endpoint",
    "validate_loopback_host",
    "validate_port",
    "verify_agent_token",
]

ADVISOR_FAST = "advisor-fast"
ADVISOR_STANDARD = "advisor-standard"
ADVISOR_REASONING = "advisor-reasoning"
ADVISOR_REVIEWER = "advisor-reviewer"
ADVISOR_PRIVATE = "advisor-private"
ADVISOR_DECISION = "advisor-decision"
ADVISOR_EMBEDDINGS = "advisor-embeddings"
ADVISOR_AUTO = "advisor-auto"

DEFAULT_LOCAL_PORT = 4000
_PROMPT_VERSION = "local-endpoint-v1"
_TOOL_SCHEMA_VERSION = "local-endpoint-tools-v1"
_MAX_EMBEDDING_INPUTS = 2048
_MAX_EMBEDDING_CHARS = 32_000
_logger = logging.getLogger(__name__)
_REASONING_MESSAGE_KEYS = frozenset(
    {"reasoning", "reasoning_content", "reasoning_details", "thinking"}
)

_PRIVACY_RANK: dict[str, int] = {"public": 0, "restricted": 1}
_RESTRICTED_PRIVACY_VALUES = {"restricted", "confidential", "private", "internal_sanitized"}
_SECRET_PRIVACY_VALUES = {"secret", "secret_execution", "credential", "credentials"}
_PUBLIC_PRIVACY_VALUES = {"public", "non_secret", "none", "unclassified"}

_TIER_KEYS = ("tier", "min_tier", "minimum_tier", "route_tier", "allowed_tier")
_PRIVACY_KEYS = ("privacy", "privacy_class", "data_class", "privacy_level")
_PROVIDER_KEYS = ("provider", "gateway", "requested_model", "requested_provider", "route")


class NonLoopbackBindError(ValueError):
    """Raised when a non-loopback bind is requested for the local endpoint."""


class LocalEndpointError(Exception):
    """Typed endpoint error rendered in the OpenAI error envelope."""

    def __init__(
        self,
        status_code: int,
        *,
        code: str,
        message: str,
        error_type: str = "invalid_request_error",
        headers: Mapping[str, str] | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.error_type = error_type
        self.headers = dict(headers or {})


def validate_loopback_host(host: str) -> str:
    """Return the normalized loopback host or refuse the bind.

    Only ``localhost`` and IP loopback addresses (``127.0.0.0/8``, ``::1``)
    are accepted.  ``0.0.0.0``, ``::`` and every other hostname/address are
    refused so the endpoint can never be exposed off-host by configuration.
    """

    normalized = host.strip().lower()
    if normalized == "localhost":
        return "127.0.0.1"
    try:
        address = ipaddress.ip_address(normalized)
    except ValueError:
        address = None
    if address is not None and address.is_loopback:
        return normalized
    raise NonLoopbackBindError(
        f"local endpoint refuses non-loopback bind host {host!r}; use 127.0.0.1, ::1, or localhost"
    )


def validate_port(port: int) -> int:
    if isinstance(port, bool) or not isinstance(port, int) or not (1 <= port <= 65535):
        raise ValueError(f"local endpoint port must be in 1..65535, got {port!r}")
    return port


def _classify_privacy(value: object) -> Literal["public", "restricted", "secret"]:
    normalized = str(value).strip().lower()
    if normalized in _SECRET_PRIVACY_VALUES or "secret" in normalized or "credential" in normalized:
        return "secret"
    if normalized in _RESTRICTED_PRIVACY_VALUES or "confidential" in normalized:
        return "restricted"
    if normalized in _PUBLIC_PRIVACY_VALUES:
        return "public"
    # Unknown privacy labels fail closed to restricted.
    return "restricted"


# ---------------------------------------------------------------------------
# Agent tokens (hashed at rest)
# ---------------------------------------------------------------------------


class AgentToken(BaseModel):
    """One scoped local agent identity.  Only the SHA-256 hash is stored."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    name: str = Field(min_length=1)
    token_sha256: str = Field(min_length=64, max_length=64)
    allowed_aliases: tuple[str, ...] = ()
    allowed_tiers_max: TierLevel = TierLevel.L2
    privacy_max: Literal["public", "restricted"] = "public"
    daily_budget: int | None = Field(default=None, ge=0)
    expires_at: datetime | None = None
    disabled: bool = False

    @field_validator("name")
    @classmethod
    def _require_name(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("agent token name cannot be blank")
        return value.strip()

    @field_validator("token_sha256")
    @classmethod
    def _require_hash(cls, value: str) -> str:
        normalized = value.strip().lower()
        if len(normalized) != 64 or any(c not in "0123456789abcdef" for c in normalized):
            raise ValueError("token_sha256 must be a lowercase SHA-256 hex digest")
        return normalized

    @field_validator("allowed_aliases")
    @classmethod
    def _normalize_aliases(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        normalized = tuple(item.strip() for item in value)
        if any(not item for item in normalized):
            raise ValueError("allowed_aliases cannot contain blank entries")
        if len(normalized) != len(set(normalized)):
            raise ValueError("allowed_aliases must be unique")
        return normalized

    @field_validator("expires_at")
    @classmethod
    def _require_aware_expiry(cls, value: datetime | None) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("token expires_at must include a timezone")
        return value.astimezone(UTC)

    def is_expired(self, now: datetime) -> bool:
        return self.expires_at is not None and self.expires_at <= now

    def permits_alias(self, alias: str) -> bool:
        """An empty allowlist permits no alias (fail closed)."""

        return alias in self.allowed_aliases


def generate_agent_token() -> str:
    """Mint a new opaque local agent token.  Show it once; store only its hash."""

    return "adv_local_" + secrets.token_urlsafe(32)


def hash_agent_token(plaintext: str) -> str:
    return hashlib.sha256(plaintext.encode("utf-8")).hexdigest()


def verify_agent_token(
    plaintext: str, tokens: Sequence[AgentToken], *, now: datetime
) -> AgentToken | None:
    """Constant-time lookup by token hash; expired/disabled tokens fail closed."""

    if not plaintext:
        return None
    digest = hash_agent_token(plaintext)
    matched: AgentToken | None = None
    for token in tokens:
        candidate = hmac.compare_digest(digest, token.token_sha256)
        if candidate and matched is None and not token.disabled and not token.is_expired(now):
            matched = token
    return matched


def load_agent_tokens(path: str | Path) -> tuple[AgentToken, ...]:
    """Load agent tokens from a JSON file (a list, or ``{"agents": [...]}``)."""

    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    if isinstance(payload, Mapping):
        entries = payload.get("agents")
        if not isinstance(entries, list):
            raise ValueError("local endpoint token file must contain an 'agents' list")
    elif isinstance(payload, list):
        entries = payload
    else:
        raise ValueError("local endpoint token file must be a JSON list or object")
    tokens = tuple(AgentToken.model_validate(entry) for entry in entries)
    names = [token.name for token in tokens]
    if len(names) != len(set(names)):
        raise ValueError("local endpoint token file contains duplicate agent names")
    hashes = [token.token_sha256 for token in tokens]
    if len(hashes) != len(set(hashes)):
        raise ValueError("local endpoint token file contains duplicate token hashes")
    return tokens


def append_agent_token(path: str | Path, token: AgentToken) -> None:
    """Append one hashed token record to the JSON token file (owner-only file)."""

    target = Path(path)
    entries: list[dict[str, object]] = []
    if target.exists():
        existing = load_agent_tokens(target)
        if any(item.name == token.name for item in existing):
            raise ValueError(f"agent token {token.name!r} already exists in {target}")
        entries = [item.model_dump(mode="json") for item in existing]
    entries.append(token.model_dump(mode="json"))
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(target.suffix + ".tmp")
    tmp.write_text(json.dumps({"agents": entries}, indent=2) + "\n", encoding="utf-8")
    try:
        tmp.chmod(0o600)
    except OSError:
        pass
    tmp.replace(target)


# ---------------------------------------------------------------------------
# Alias profiles
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class AliasProfile:
    """Server-side resolution for one logical alias.  Callers pick only this."""

    alias: str
    tier_min: TierLevel
    tier_max: TierLevel
    privacy: Literal["public", "restricted"] = "public"
    allows_tools: bool = False
    # Buffered-SSE streaming (see module docstring); False keeps the typed
    # stream_not_supported rejection for this alias and never dispatches.
    allows_streaming: bool = True
    output_mode: Literal["text", "structured"] = "structured"
    delegate: ModelGatewayPort | None = None
    route: GatewayRoute | None = None
    paid: bool = False
    pinned_model: str | None = None
    description: str = ""

    def __post_init__(self) -> None:
        if not self.alias.strip():
            raise ValueError("alias cannot be blank")
        if self.tier_min.rank > self.tier_max.rank:
            raise ValueError(f"alias {self.alias!r} tier range is inverted")

    @property
    def effective_paid(self) -> bool:
        return bool(self.paid or self.tier_max.rank >= TierLevel.L5.rank)

    def resolved_route(self) -> GatewayRoute:
        delegate_route = getattr(self.delegate, "route", None)
        if self.route is not None:
            return self.route
        if isinstance(delegate_route, GatewayRoute):
            return delegate_route
        return GatewayRoute(
            provider="advisorai-local",
            model=self.pinned_model or self.alias,
            gateway="policy-gateway",
        )

    def summary(self) -> dict[str, object]:
        route = self.resolved_route()
        return {
            "id": self.alias,
            "tier_min": self.tier_min.value,
            "tier_max": self.tier_max.value,
            "privacy": self.privacy,
            "allows_tools": self.allows_tools,
            "allows_streaming": self.allows_streaming,
            "output_mode": self.output_mode,
            "paid": self.effective_paid,
            "pinned_model": self.pinned_model,
            "description": self.description,
            "route": {
                "provider": route.provider,
                "model": route.model,
                "gateway": route.gateway,
            },
        }


def default_alias_profiles(
    *,
    gateway: ModelGatewayPort | None = None,
    tier_router: ModelGatewayPort | None = None,
    fast_model: str | None = None,
) -> dict[str, AliasProfile]:
    """The versioned logical-alias table (owner delegates stay server-side)."""

    profiles = [
        AliasProfile(
            alias=ADVISOR_FAST,
            tier_min=TierLevel.L1,
            tier_max=TierLevel.L2,
            output_mode="text",
            allows_tools=True,
            delegate=gateway,
            route=(
                GatewayRoute(
                    provider="advisorai-local",
                    model=fast_model,
                    gateway="policy-gateway",
                )
                if fast_model
                else None
            ),
            description="L1/L2 fast lane (gemma-class when configured, else the muse-class delegate)",
        ),
        AliasProfile(
            alias=ADVISOR_STANDARD,
            tier_min=TierLevel.L2,
            tier_max=TierLevel.L3,
            delegate=gateway,
            description="L2/L3 standard lane",
        ),
        AliasProfile(
            alias=ADVISOR_REASONING,
            tier_min=TierLevel.L4,
            tier_max=TierLevel.L4,
            delegate=gateway,
            description="L4 reasoning over the verified free chain",
        ),
        AliasProfile(
            alias=ADVISOR_REVIEWER,
            tier_min=TierLevel.L3,
            tier_max=TierLevel.L4,
            delegate=gateway,
            pinned_model="super-vl",
            description="Pinned independent reviewer lane",
        ),
        AliasProfile(
            alias=ADVISOR_PRIVATE,
            tier_min=TierLevel.L0,
            tier_max=TierLevel.L0,
            privacy="restricted",
            delegate=gateway,
            description="L0/local-only lane for restricted requests",
        ),
        AliasProfile(
            alias=ADVISOR_DECISION,
            tier_min=TierLevel.L3,
            tier_max=TierLevel.L3,
            description="Typed DecisionModelPort backend (never order authority)",
        ),
        AliasProfile(
            alias=ADVISOR_EMBEDDINGS,
            tier_min=TierLevel.L0,
            tier_max=TierLevel.L0,
            description="Local embeddings (BGE-class provider or hashing fallback)",
        ),
        AliasProfile(
            alias=ADVISOR_AUTO,
            tier_min=TierLevel.L0,
            tier_max=TierLevel.L4,
            delegate=tier_router or gateway,
            description="TierRouter adaptive routing within the token allowance",
        ),
    ]
    return {profile.alias: profile for profile in profiles}


# ---------------------------------------------------------------------------
# OpenAI-compatible request shapes (subset; extra fields inspected, not obeyed)
# ---------------------------------------------------------------------------


class _ChatMessageIn(BaseModel):
    model_config = ConfigDict(extra="allow")

    role: str = Field(min_length=1)
    # Optional: assistant tool-call messages legitimately carry null/absent
    # content; the converter requires text unless tool_calls are present.
    content: str | list[Mapping[str, object]] | None = None
    tool_calls: list[Mapping[str, object]] | None = None
    tool_call_id: str | None = None
    name: str | None = None


class _ChatCompletionIn(BaseModel):
    model_config = ConfigDict(extra="allow")

    model: str = Field(min_length=1)
    messages: list[_ChatMessageIn] = Field(min_length=1)
    stream: bool = False
    tools: list[Mapping[str, object]] | None = None
    tool_choice: object = None
    response_format: Mapping[str, object] | None = None
    max_tokens: int | None = Field(default=None, ge=1)
    max_completion_tokens: int | None = Field(default=None, ge=1)
    temperature: float | None = Field(default=None, ge=0, le=2)
    top_p: float | None = Field(default=None, ge=0, le=1)
    n: int | None = Field(default=1, ge=1)
    user: str | None = None


class _EmbeddingIn(BaseModel):
    model_config = ConfigDict(extra="allow")

    model: str = Field(min_length=1)
    input: str | list[str]
    dimensions: int | None = Field(default=None, ge=1)
    encoding_format: str | None = None


@dataclass(slots=True)
class _FacadeState:
    tokens: tuple[AgentToken, ...]
    profiles: dict[str, AliasProfile]
    recorder: GatewayRecorder | None
    budget_approved: bool
    decision_model: DecisionModelPort | None
    embedding_provider: Embedder | None
    embedding_fallback_to_hashing: bool
    generation_budget: GenerationBudget
    clock: Callable[[], datetime]
    usage: dict[tuple[str, str], int] = field(default_factory=dict)
    lock: threading.Lock = field(default_factory=threading.Lock)
    hashing_fallback: HashingEmbedder | None = None

    def now(self) -> datetime:
        return self.clock()

    # -- authorization ------------------------------------------------------

    def authenticate(self, authorization: str | None) -> AgentToken:
        def unauthorized(message: str) -> LocalEndpointError:
            return LocalEndpointError(
                401,
                code="unauthorized",
                message=message,
                error_type="authentication_error",
                headers={"WWW-Authenticate": 'Bearer realm="advisorai-local"'},
            )

        if not authorization or not authorization.strip():
            raise unauthorized("Bearer agent token required")
        parts = authorization.strip().split(None, 1)
        if len(parts) != 2 or parts[0].lower() != "bearer" or not parts[1].strip():
            raise unauthorized("Bearer agent token required")
        token = verify_agent_token(parts[1].strip(), self.tokens, now=self.now())
        if token is None:
            raise unauthorized("unknown, expired, or disabled agent token")
        return token

    def spend_budget(self, token: AgentToken) -> None:
        if token.daily_budget is None:
            return
        key = (token.name, self.now().date().isoformat())
        with self.lock:
            used = self.usage.get(key, 0)
            if used >= token.daily_budget:
                raise LocalEndpointError(
                    429,
                    code="daily_budget_exceeded",
                    message="agent token daily budget exceeded",
                    error_type="rate_limit_error",
                )
            self.usage[key] = used + 1

    # -- alias / elevation policy -------------------------------------------

    def visible_profile(self, token: AgentToken, alias: str) -> AliasProfile:
        profile = self.profiles.get(alias)
        if profile is None:
            raise LocalEndpointError(
                404, code="model_not_found", message=f"unknown logical alias {alias!r}"
            )
        if profile.effective_paid and not self.budget_approved:
            raise LocalEndpointError(
                403,
                code="paid_alias_not_approved",
                message="paid alias is absent until budget is approved by the owner",
            )
        return profile

    def check_token_allowance(self, token: AgentToken, profile: AliasProfile) -> None:
        if not token.permits_alias(profile.alias):
            raise LocalEndpointError(
                403,
                code="alias_not_allowed_for_token",
                message=f"agent token {token.name!r} may not use alias {profile.alias!r}",
            )
        if profile.tier_max.rank > token.allowed_tiers_max.rank:
            raise LocalEndpointError(
                403,
                code="tier_exceeds_token_allowance",
                message=(
                    f"alias {profile.alias!r} reaches tier {profile.tier_max.value} "
                    f"beyond token allowance {token.allowed_tiers_max.value}"
                ),
            )
        if profile.privacy == "restricted" and token.privacy_max != "restricted":
            raise LocalEndpointError(
                403,
                code="privacy_exceeds_token_allowance",
                message="restricted alias requires a token with privacy_max='restricted'",
            )

    def check_caller_elevation(
        self,
        token: AgentToken,
        profile: AliasProfile,
        extra: Mapping[str, object],
    ) -> None:
        """Caller tier/privacy/provider fields never elevate routing.

        A requested tier above the token allowance or the alias cap is a
        ``403``; a restricted/secret privacy request anywhere but
        ``advisor-private`` is a ``403``; anything within the caps is ignored.
        """

        lowered = {str(key).lower(): value for key, value in extra.items()}
        for key in _PROVIDER_KEYS:
            if key in lowered and lowered[key] is not None and str(lowered[key]).strip():
                raise LocalEndpointError(
                    403,
                    code="provider_selection_not_permitted",
                    message="provider/gateway selection is owned by the alias profile",
                )
        for key in _TIER_KEYS:
            if key not in lowered or lowered[key] is None:
                continue
            try:
                requested = TierLevel.coerce(str(lowered[key]))
            except ValueError:
                raise LocalEndpointError(
                    400, code="invalid_tier_field", message=f"invalid tier field {key!r}"
                ) from None
            assert requested is not None
            if requested.rank > token.allowed_tiers_max.rank:
                raise LocalEndpointError(
                    403,
                    code="tier_exceeds_token_allowance",
                    message=f"requested tier {key}={requested.value} exceeds token allowance",
                )
            if requested.rank > profile.tier_max.rank:
                raise LocalEndpointError(
                    403,
                    code="tier_exceeds_profile_cap",
                    message=f"requested tier {key}={requested.value} exceeds profile cap",
                )
        for key in _PRIVACY_KEYS:
            if key not in lowered or lowered[key] is None:
                continue
            privacy = _classify_privacy(lowered[key])
            if privacy == "secret":
                raise LocalEndpointError(
                    403,
                    code="privacy_not_permitted",
                    message="secret-class requests are never admitted to a model gateway",
                )
            if privacy == "restricted":
                if profile.alias != ADVISOR_PRIVATE:
                    raise LocalEndpointError(
                        403,
                        code="privacy_restricted_requires_advisor_private",
                        message="restricted requests may only use advisor-private",
                    )
                if token.privacy_max != "restricted":
                    raise LocalEndpointError(
                        403,
                        code="privacy_exceeds_token_allowance",
                        message="restricted request exceeds token privacy allowance",
                    )

    def token_visible_profiles(self, token: AgentToken) -> list[AliasProfile]:
        visible: list[AliasProfile] = []
        for profile in self.profiles.values():
            if profile.effective_paid and not self.budget_approved:
                continue
            if not token.permits_alias(profile.alias):
                continue
            if profile.tier_max.rank > token.allowed_tiers_max.rank:
                continue
            if profile.privacy == "restricted" and token.privacy_max != "restricted":
                continue
            visible.append(profile)
        return visible

    # -- recording ------------------------------------------------------------

    def record(
        self,
        request: GatewayRequest,
        *,
        adapter: str,
        response: GatewayResponse | None,
        succeeded: bool,
        started_ns: int,
        error: str | None = None,
        first_token_latency_ms: int | None = None,
    ) -> None:
        if self.recorder is None:
            return
        attempt = GatewayAttempt(
            adapter=adapter,
            route=response.route if response is not None else request.route,
            succeeded=succeeded,
            latency_ms=max(0, (time.perf_counter_ns() - started_ns) // 1_000_000),
            error=error,
            first_token_latency_ms=first_token_latency_ms,
        )
        self.recorder.record(attempt)
        self.recorder.record_call(request, attempt, response)


def _error_body(error: LocalEndpointError) -> dict[str, object]:
    return {
        "error": {
            "message": error.message,
            "type": error.error_type,
            "code": error.code,
        }
    }


def _message_text(message: _ChatMessageIn, *, allow_blank: bool = False) -> str:
    if message.content is None:
        if allow_blank:
            return ""
        raise LocalEndpointError(
            400, code="empty_message_content", message="message content cannot be blank"
        )
    if isinstance(message.content, str):
        text = message.content.strip()
        if not text and not allow_blank:
            raise LocalEndpointError(
                400, code="empty_message_content", message="message content cannot be blank"
            )
        return message.content
    parts: list[str] = []
    for part in message.content:
        part_type = str(part.get("type", "text"))
        if part_type in {"text", "input_text"}:
            value = part.get("text")
            if not isinstance(value, str) or not value.strip():
                raise LocalEndpointError(
                    400, code="empty_message_content", message="text part cannot be blank"
                )
            parts.append(value)
        else:
            raise LocalEndpointError(
                400,
                code="unsupported_content_part",
                message=f"unsupported message content part type {part_type!r}",
            )
    if not parts:
        if allow_blank:
            return ""
        raise LocalEndpointError(
            400, code="empty_message_content", message="message content cannot be blank"
        )
    return "\n".join(parts)


def _convert_tool_calls(
    raw_calls: Sequence[Mapping[str, object]] | None,
) -> tuple[GatewayToolCall, ...]:
    if not raw_calls:
        return ()
    calls: list[GatewayToolCall] = []
    for raw in raw_calls:
        function = raw.get("function")
        spec: Mapping[str, object] = function if isinstance(function, Mapping) else raw
        call_id = raw.get("id")
        name = spec.get("name")
        if not isinstance(call_id, str) or not call_id.strip():
            raise LocalEndpointError(
                400,
                code="invalid_tool_call",
                message="assistant tool_calls require a non-blank id",
            )
        if not isinstance(name, str) or not name.strip():
            raise LocalEndpointError(
                400,
                code="invalid_tool_call",
                message="assistant tool_calls require a function name",
            )
        arguments = spec.get("arguments", "{}")
        if not isinstance(arguments, (str, Mapping)):
            raise LocalEndpointError(
                400,
                code="invalid_tool_call",
                message="assistant tool_call arguments must be a JSON string or object",
            )
        try:
            calls.append(GatewayToolCall(id=call_id, name=name, arguments=arguments))  # type: ignore[arg-type]
        except ValidationError:
            raise LocalEndpointError(
                400,
                code="invalid_tool_call",
                message="assistant tool_call arguments must be a JSON object",
            ) from None
    return tuple(calls)


def _convert_messages(
    raw_messages: Sequence[_ChatMessageIn],
) -> tuple[GatewayMessage, ...]:
    """Preserve multi-turn tool history verbatim (ids, order, names).

    Reasoning fields are unsupported on this surface: they are dropped
    explicitly and logged, never forwarded or fabricated. Pairing is
    validated here so a malformed history fails as a typed 400 before
    any dispatch instead of surfacing as an opaque provider 400/502.
    """
    messages: list[GatewayMessage] = []
    for message in raw_messages:
        extra = dict(message.model_extra or {})
        dropped = sorted(_REASONING_MESSAGE_KEYS & extra.keys())
        if dropped:
            _logger.warning(
                "dropping unsupported reasoning field(s) %s from role=%s message",
                ",".join(dropped),
                message.role.strip().lower(),
            )
        tool_calls = _convert_tool_calls(message.tool_calls)
        role = message.role.strip()
        allow_blank = bool(tool_calls) or role.lower() == "tool"
        if role.strip().lower() == "tool" and not (
            message.tool_call_id and message.tool_call_id.strip()
        ):
            raise LocalEndpointError(
                400,
                code="invalid_message",
                message="tool messages require tool_call_id",
            )
        content = _message_text(message, allow_blank=allow_blank)
        try:
            messages.append(
                GatewayMessage(
                    role=role,
                    content=content,
                    tool_calls=tool_calls,
                    tool_call_id=message.tool_call_id,
                    name=message.name,
                )
            )
        except ValidationError as exc:
            raise LocalEndpointError(
                400, code="invalid_message", message=f"invalid message: {exc.errors()[0]['msg']}"
            ) from None
    pending: set[str] = set()
    for message in messages:
        if message.role.strip().lower() == "tool":
            if message.tool_call_id not in pending:
                raise LocalEndpointError(
                    400,
                    code="orphan_tool_result",
                    message="tool result does not answer any preceding assistant tool_call",
                )
            pending.discard(message.tool_call_id or "")
            continue
        if pending:
            raise LocalEndpointError(
                400,
                code="unanswered_tool_call",
                message="assistant tool_calls require tool results before continuing",
            )
        if message.tool_calls:
            pending = {call.id for call in message.tool_calls}
    return tuple(messages)


def _convert_tools(raw_tools: Sequence[Mapping[str, object]] | None) -> tuple[GatewayTool, ...]:
    if not raw_tools:
        return ()
    tools: list[GatewayTool] = []
    for raw in raw_tools:
        function = raw.get("function")
        spec: Mapping[str, object] = function if isinstance(function, Mapping) else raw
        name = spec.get("name")
        parameters = spec.get("parameters") or spec.get("input_schema")
        if not isinstance(name, str) or not name.strip():
            raise LocalEndpointError(
                400, code="invalid_tool_definition", message="tool definition requires a name"
            )
        schema: Mapping[str, object] = (
            parameters
            if isinstance(parameters, Mapping)
            else {
                "type": "object",
                "properties": {},
                "additionalProperties": False,
            }
        )
        try:
            tools.append(
                GatewayTool(
                    name=name,
                    input_schema_version=_TOOL_SCHEMA_VERSION,
                    output_schema_version=_TOOL_SCHEMA_VERSION,
                    input_schema=dict(schema),
                )
            )
        except Exception:
            raise LocalEndpointError(
                400,
                code="invalid_tool_definition",
                message=f"tool {name!r} does not conform to the gateway tool contract",
            ) from None
    return tuple(tools)


def _invocation_mode(
    profile: AliasProfile,
    *,
    has_tools: bool,
    tool_choice: object,
    response_format: Mapping[str, object] | None,
) -> GatewayInvocationMode:
    if tool_choice == "required" or (
        isinstance(tool_choice, Mapping) and tool_choice.get("type") == "function"
    ):
        return GatewayInvocationMode.TOOL_REQUIRED
    if has_tools:
        return GatewayInvocationMode.TOOL_OPTIONAL
    # Text profiles map to the port's TEXT mode; structured profiles (and any
    # explicit JSON response_format) keep the typed structured contract.
    if response_format is not None:
        return GatewayInvocationMode.STRUCTURED_OUTPUT
    return (
        GatewayInvocationMode.TEXT
        if profile.output_mode == "text"
        else GatewayInvocationMode.STRUCTURED_OUTPUT
    )


def _estimate_tokens(text: str) -> int:
    return max(1, -(-len(text.encode("utf-8")) // 4))


def create_local_endpoint_app(
    *,
    tokens: Sequence[AgentToken],
    profiles: Mapping[str, AliasProfile] | None = None,
    gateway: ModelGatewayPort | None = None,
    tier_router: ModelGatewayPort | None = None,
    decision_model: DecisionModelPort | None = None,
    embedding_provider: Embedder | None = None,
    embedding_fallback_to_hashing: bool = True,
    recorder: GatewayRecorder | None = None,
    budget_approved: bool = False,
    host: str = "127.0.0.1",
    port: int = DEFAULT_LOCAL_PORT,
    generation_budget: GenerationBudget | None = None,
    clock: Callable[[], datetime] | None = None,
) -> Any:
    """Create the loopback OpenAI-compatible facade app (FastAPI is optional)."""

    validate_loopback_host(host)
    validate_port(port)
    try:
        from fastapi import FastAPI, Request, status
        from fastapi.exceptions import RequestValidationError
        from fastapi.responses import JSONResponse, StreamingResponse
    except ImportError as exc:  # pragma: no cover - depends on installation extra
        raise RuntimeError(
            "fastapi is required for the local endpoint; install the dashboard extra"
        ) from exc

    globals()["Request"] = Request

    resolved_profiles = dict(
        profiles
        if profiles is not None
        else default_alias_profiles(gateway=gateway, tier_router=tier_router)
    )
    state = _FacadeState(
        tokens=tuple(tokens),
        profiles=resolved_profiles,
        recorder=recorder,
        budget_approved=budget_approved,
        decision_model=decision_model,
        embedding_provider=embedding_provider,
        embedding_fallback_to_hashing=embedding_fallback_to_hashing,
        generation_budget=generation_budget or GenerationBudget(),
        clock=clock or (lambda: datetime.now(UTC)),
    )

    app = FastAPI(title="AdvisorAI V3 Local Gateway Endpoint", version="1.0.0", docs_url=None)
    app.state.local_endpoint = state
    app.state.local_endpoint_host = validate_loopback_host(host)
    app.state.local_endpoint_port = port

    @app.middleware("http")
    async def security_headers(request: Request, call_next):  # type: ignore[no-untyped-def]
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.exception_handler(LocalEndpointError)
    async def local_error_handler(request: Request, exc: LocalEndpointError) -> Any:
        return JSONResponse(
            status_code=exc.status_code,
            content=_error_body(exc),
            headers=exc.headers or None,
        )

    @app.exception_handler(RequestValidationError)
    async def validation_handler(request: Request, exc: RequestValidationError) -> Any:
        first = exc.errors()[0] if exc.errors() else {}
        field_name = ".".join(str(part) for part in first.get("loc", ())[-1:])
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            content={
                "error": {
                    "message": f"invalid request field {field_name or 'body'}",
                    "type": "invalid_request_error",
                    "code": "invalid_request",
                }
            },
        )

    def authenticate(request: Request) -> AgentToken:
        return state.authenticate(request.headers.get("authorization"))

    def _respond(payload: _ChatCompletionIn, completion: Mapping[str, object]) -> Any:
        """Return JSON, or pre-rendered buffered SSE for ``stream=true``.

        ``completion`` is already finished (dispatch, budget spend and
        recording all happened exactly once on the non-streaming path), so
        rendering the events here cannot fail mid-stream.
        """

        if not payload.stream:
            return completion
        stream_options = (payload.model_extra or {}).get("stream_options")
        include_usage = isinstance(stream_options, Mapping) and bool(
            stream_options.get("include_usage")
        )
        events = _chat_completion_sse_events(completion, include_usage=include_usage)
        return StreamingResponse(
            iter(events),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
        )

    def _streaming_respond(
        state: _FacadeState,
        profile: AliasProfile,
        gateway_request: GatewayRequest,
        *,
        adapter_name: str,
        started_ns: int,
        stream_complete: Callable[[GatewayRequest], Iterator[Any]],
        include_usage: bool,
    ) -> Any:
        """Incrementally relay delegate chunks as SSE events.

        The first chunk is pulled before any response is returned so a
        pre-first-chunk failure stays a typed JSON error (buffered-path
        behavior); later chunks are pulled from the sync iterator in a
        worker thread as the async generator runs.  Exactly one record is
        written: the terminal chunk's validated response on success
        (with additive ``first_token_latency_ms``), or one failed attempt
        on mid-stream error / truncation / disconnect — never ``[DONE]``
        after a failure.
        """
        try:
            iterator = iter(stream_complete(gateway_request))
            first_chunk = next(iterator)
        except StopIteration:
            state.record(
                gateway_request,
                adapter=adapter_name,
                response=None,
                succeeded=False,
                started_ns=started_ns,
                error="GatewayFailure: provider failure",
            )
            raise LocalEndpointError(
                502,
                code="gateway_failure",
                message="configured gateway delegate failed to complete the request",
                error_type="server_error",
            ) from None
        except Exception as exc:
            state.record(
                gateway_request,
                adapter=adapter_name,
                response=None,
                succeeded=False,
                started_ns=started_ns,
                error=f"{type(exc).__name__}: provider failure",
            )
            raise LocalEndpointError(
                502,
                code="gateway_failure",
                message="configured gateway delegate failed to complete the request",
                error_type="server_error",
            ) from None

        base: dict[str, object] = {
            "id": f"chatcmpl-local-{gateway_request.request_id.hex}",
            "object": "chat.completion.chunk",
            "created": int(gateway_request.created_at.timestamp()),
            "model": profile.alias,
        }
        stream_end = object()

        def _event(event: Mapping[str, object]) -> str:
            return f"data: {json.dumps(event, ensure_ascii=False)}\n\n"

        def _delta_event(delta: Mapping[str, object], finish_reason: str | None = None) -> str:
            return _event(
                {
                    **base,
                    "choices": [
                        {"index": 0, "delta": dict(delta), "finish_reason": finish_reason}
                    ],
                }
            )

        async def _events() -> AsyncIterator[str]:
            recorded = False
            first_token_ms: int | None = None
            role_sent = False
            pending: Any = first_chunk

            def record_failed(error_name: str) -> None:
                nonlocal recorded
                if recorded:
                    return
                recorded = True
                state.record(
                    gateway_request,
                    adapter=adapter_name,
                    response=None,
                    succeeded=False,
                    started_ns=started_ns,
                    error=f"{error_name}: provider failure",
                    first_token_latency_ms=first_token_ms,
                )

            def pull_next() -> Any:
                try:
                    return next(iterator)
                except StopIteration:
                    return stream_end

            tool_indices_sent: set[int] = set()
            tool_ids_sent: dict[int, str] = {}
            try:
                while True:
                    chunk = pending
                    pending = None
                    content_delta = chunk.content_delta or ""
                    tool_index = chunk.tool_call_index
                    has_tool_fragment = tool_index is not None and (
                        chunk.tool_call_id is not None
                        or chunk.tool_call_name_delta
                        or chunk.tool_call_arguments_delta
                    )
                    if (content_delta or has_tool_fragment) and first_token_ms is None:
                        first_token_ms = max(
                            0, (time.perf_counter_ns() - started_ns) // 1_000_000
                        )
                    if not role_sent:
                        role_sent = True
                        yield _delta_event({"role": "assistant", "content": ""})
                    if content_delta:
                        yield _delta_event({"content": content_delta})
                    if has_tool_fragment:
                        assert tool_index is not None
                        tool_indices_sent.add(tool_index)
                        # First relayed id wins per index: provider id when
                        # present, else the same synthesized id the buffered
                        # rendering assigns (``_chat_response`` formula), so
                        # id-less fragments still yield a non-null,
                        # consistent client-visible id matching the
                        # complete() shape. Later fragments repeat it.
                        effective_id = tool_ids_sent.get(tool_index)
                        if effective_id is None:
                            effective_id = chunk.tool_call_id or (
                                f"call_{gateway_request.request_id.hex[:16]}_{tool_index}"
                            )
                            tool_ids_sent[tool_index] = effective_id
                        tool_delta: dict[str, object] = {
                            "index": tool_index,
                            "id": effective_id,
                            "type": "function",
                        }
                        function_delta: dict[str, object] = {}
                        if chunk.tool_call_name_delta:
                            function_delta["name"] = chunk.tool_call_name_delta
                        if chunk.tool_call_arguments_delta:
                            function_delta["arguments"] = chunk.tool_call_arguments_delta
                        if function_delta:
                            tool_delta["function"] = function_delta
                        yield _delta_event({"tool_calls": [tool_delta]})
                    if chunk.response is not None:
                        validated = GatewayResponse.model_validate(chunk.response)
                        state.record(
                            gateway_request,
                            adapter=adapter_name,
                            response=validated,
                            succeeded=True,
                            started_ns=started_ns,
                            first_token_latency_ms=first_token_ms,
                        )
                        recorded = True
                        missing_calls = [
                            (call_index, call)
                            for call_index, call in enumerate(validated.tool_calls)
                            if call_index not in tool_indices_sent
                        ]
                        if missing_calls:
                            yield _delta_event(
                                {
                                    "tool_calls": [
                                        {
                                            "index": call_index,
                                            "id": str(
                                                call.get("id")
                                                or f"call_{gateway_request.request_id.hex[:16]}_{call_index}"
                                            ),
                                            "type": "function",
                                            "function": {
                                                "name": str(call.get("name", "")),
                                                "arguments": (
                                                    call.get("arguments")
                                                    if isinstance(call.get("arguments"), str)
                                                    else json.dumps(
                                                        call.get("arguments", {}), sort_keys=True
                                                    )
                                                ),
                                            },
                                        }
                                        for call_index, call in missing_calls
                                    ]
                                }
                            )
                        yield _delta_event(
                            {},
                            finish_reason=chunk.finish_reason
                            or validated.finish_reason
                            or "stop",
                        )
                        if include_usage:
                            yield _event(
                                {
                                    **base,
                                    "choices": [],
                                    "usage": {
                                        "prompt_tokens": validated.input_tokens,
                                        "completion_tokens": validated.output_tokens,
                                        "total_tokens": validated.input_tokens
                                        + validated.output_tokens,
                                    },
                                }
                            )
                        yield "data: [DONE]\n\n"
                        return
                    pending = await asyncio.to_thread(pull_next)
                    if pending is stream_end:
                        record_failed("GatewayFailure")
                        return
            except Exception as exc:
                record_failed(type(exc).__name__)
                return
            finally:
                close = getattr(iterator, "close", None)
                if callable(close):
                    close()
                if not recorded:
                    record_failed("GatewayFailure")

        return StreamingResponse(
            _events(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
        )

    authenticate.__annotations__["request"] = Request

    @app.get("/v1/models")
    async def list_models(request: Request) -> dict[str, object]:
        token = authenticate(request)
        data = [
            {
                "id": profile.alias,
                "object": "model",
                "created": 0,
                "owned_by": "advisorai-local",
                **{k: v for k, v in profile.summary().items() if k != "id"},
            }
            for profile in state.token_visible_profiles(token)
        ]
        return {"object": "list", "data": data}

    list_models.__annotations__["request"] = Request

    @app.post("/v1/chat/completions")
    async def chat_completions(payload: _ChatCompletionIn, request: Request) -> Any:
        token = authenticate(request)
        if payload.n is not None and payload.n != 1:
            raise LocalEndpointError(
                400, code="n_not_supported", message="n>1 is not supported by local endpoint v1"
            )
        extra = dict(payload.model_extra or {})
        profile = state.visible_profile(token, payload.model)
        state.check_token_allowance(token, profile)
        state.check_caller_elevation(token, profile, extra)
        if payload.stream and not profile.allows_streaming:
            raise LocalEndpointError(
                400,
                code="stream_not_supported",
                message=(
                    f"alias {profile.alias!r} does not admit streaming; retry with stream=false"
                ),
            )

        if profile.alias == ADVISOR_EMBEDDINGS:
            raise LocalEndpointError(
                400,
                code="use_embeddings_endpoint",
                message="advisor-embeddings is served by POST /v1/embeddings",
            )

        tools = _convert_tools(payload.tools)
        if tools and not profile.allows_tools:
            raise LocalEndpointError(
                400,
                code="tools_not_allowed_on_profile",
                message=f"alias {profile.alias!r} does not admit tool calls",
            )
        if payload.tool_choice not in (None, "none", "auto") and not tools:
            raise LocalEndpointError(
                400,
                code="tool_choice_without_tools",
                message="tool_choice requires at least one tool definition",
            )

        messages = _convert_messages(payload.messages)
        provider_options: dict[str, object] = {}
        if payload.response_format is not None:
            provider_options["response_format"] = dict(payload.response_format)
        max_output = payload.max_completion_tokens or payload.max_tokens
        # Caller token caps are clamped to the configured GenerationBudget
        # ceiling; a within-cap caller value still applies unchanged.
        budget = (
            state.generation_budget.model_copy(
                update={
                    "max_output_tokens": min(max_output, state.generation_budget.max_output_tokens)
                }
            )
            if max_output is not None
            else state.generation_budget
        )

        if profile.alias == ADVISOR_DECISION:
            completion = _complete_decision(state, token, profile, messages, extra, payload)
            return _respond(payload, completion)

        delegate = profile.delegate
        if delegate is None:
            raise LocalEndpointError(
                503,
                code="delegate_not_configured",
                message=f"alias {profile.alias!r} has no configured gateway delegate",
                error_type="server_error",
            )
        state.spend_budget(token)
        gateway_request = GatewayRequest(
            route=profile.resolved_route(),
            messages=messages,
            tools=tools,
            invocation_mode=_invocation_mode(
                profile,
                has_tools=bool(tools),
                tool_choice=payload.tool_choice,
                response_format=payload.response_format,
            ),
            prompt_version=_PROMPT_VERSION,
            privacy_class="restricted" if profile.privacy == "restricted" else "non_secret",
            data_class=(
                GatewayDataClass.CONFIDENTIAL
                if profile.privacy == "restricted"
                else GatewayDataClass.PUBLIC
            ),
            task_kind="local_endpoint_chat",
            provider_options=provider_options,
            generation_budget=budget,
        )
        started = time.perf_counter_ns()
        adapter_name = str(getattr(delegate, "name", type(delegate).__name__))
        stream_complete = getattr(delegate, "stream_complete", None) if payload.stream else None
        tool_stream_eligible = (
            bool(tools)
            and gateway_request.invocation_mode
            in {GatewayInvocationMode.TOOL_OPTIONAL, GatewayInvocationMode.TOOL_REQUIRED}
            and payload.response_format is None
            and getattr(delegate, "supports_tool_streaming", False) is True
        )
        if payload.stream and callable(stream_complete) and (
            (
                not tools
                and gateway_request.invocation_mode is GatewayInvocationMode.TEXT
            )
            or tool_stream_eligible
        ):
            stream_options = (payload.model_extra or {}).get("stream_options")
            include_usage = isinstance(stream_options, Mapping) and bool(
                stream_options.get("include_usage")
            )
            return _streaming_respond(
                state,
                profile,
                gateway_request,
                adapter_name=adapter_name,
                started_ns=started,
                stream_complete=stream_complete,
                include_usage=include_usage,
            )
        try:
            response = delegate.complete(gateway_request)
        except Exception as exc:
            state.record(
                gateway_request,
                adapter=adapter_name,
                response=None,
                succeeded=False,
                started_ns=started,
                error=f"{type(exc).__name__}: provider failure",
            )
            raise LocalEndpointError(
                502,
                code="gateway_failure",
                message="configured gateway delegate failed to complete the request",
                error_type="server_error",
            ) from None
        validated = GatewayResponse.model_validate(response)
        state.record(
            gateway_request,
            adapter=adapter_name,
            response=validated,
            succeeded=True,
            started_ns=started,
        )
        return _respond(payload, _chat_response(profile, gateway_request, validated))

    chat_completions.__annotations__["payload"] = _ChatCompletionIn
    chat_completions.__annotations__["request"] = Request

    @app.post("/v1/embeddings")
    async def embeddings(payload: _EmbeddingIn, request: Request) -> dict[str, object]:
        token = authenticate(request)
        extra = dict(payload.model_extra or {})
        profile = state.visible_profile(token, payload.model)
        state.check_token_allowance(token, profile)
        state.check_caller_elevation(token, profile, extra)
        if profile.alias != ADVISOR_EMBEDDINGS:
            raise LocalEndpointError(
                400,
                code="embeddings_require_advisor_embeddings",
                message="POST /v1/embeddings requires model=advisor-embeddings",
            )
        inputs = [payload.input] if isinstance(payload.input, str) else list(payload.input)
        if not inputs:
            raise LocalEndpointError(
                400, code="empty_embedding_input", message="embedding input cannot be empty"
            )
        if len(inputs) > _MAX_EMBEDDING_INPUTS:
            raise LocalEndpointError(
                400,
                code="embedding_input_too_large",
                message=f"at most {_MAX_EMBEDDING_INPUTS} embedding inputs are admitted",
            )
        for text in inputs:
            if not isinstance(text, str) or not text.strip():
                raise LocalEndpointError(
                    400, code="empty_embedding_input", message="embedding input cannot be blank"
                )
            if len(text) > _MAX_EMBEDDING_CHARS:
                raise LocalEndpointError(
                    400,
                    code="embedding_input_too_large",
                    message="single embedding input exceeds the local endpoint limit",
                )
        state.spend_budget(token)
        vectors, provider_name = _embed_all(state, inputs)
        if payload.dimensions is not None and vectors and len(vectors[0]) != payload.dimensions:
            raise LocalEndpointError(
                400,
                code="embedding_dimensions_mismatch",
                message="requested dimensions do not match the configured embedding provider",
            )
        synthetic_request = GatewayRequest(
            route=GatewayRoute(
                provider="advisorai-local",
                model=provider_name,
                gateway="local-embeddings",
            ),
            messages=(
                GatewayMessage(role="user", content="\n".join(inputs)[:_MAX_EMBEDDING_CHARS]),
            ),
            prompt_version=_PROMPT_VERSION,
            privacy_class="non_secret",
            data_class=GatewayDataClass.PUBLIC,
            task_kind="local_endpoint_embedding",
        )
        prompt_tokens = sum(_estimate_tokens(text) for text in inputs)
        synthetic_response = GatewayResponse(
            request_id=synthetic_request.request_id,
            route=synthetic_request.route,
            content=f"embeddings:{len(vectors)}",
            latency_ms=0,
            input_tokens=prompt_tokens,
            output_tokens=0,
            estimated_cost_usd=0,
            actual_provider="advisorai-local",
            actual_model=provider_name,
            actual_gateway="local-embeddings",
        )
        state.record(
            synthetic_request,
            adapter=provider_name,
            response=synthetic_response,
            succeeded=True,
            started_ns=time.perf_counter_ns(),
        )
        return {
            "object": "list",
            "data": [
                {"object": "embedding", "embedding": list(vector), "index": index}
                for index, vector in enumerate(vectors)
            ],
            "model": ADVISOR_EMBEDDINGS,
            "usage": {"prompt_tokens": prompt_tokens, "total_tokens": prompt_tokens},
        }

    embeddings.__annotations__["payload"] = _EmbeddingIn
    embeddings.__annotations__["request"] = Request

    return app


def _chat_response(
    profile: AliasProfile, request: GatewayRequest, response: GatewayResponse
) -> dict[str, object]:
    content: str | None = response.content or None
    if content is None and response.typed_payload is not None:
        content = json.dumps(dict(response.typed_payload), sort_keys=True)
    message: dict[str, object] = {"role": "assistant", "content": content}
    if response.tool_calls:
        message["tool_calls"] = [
            {
                # Preserve the provider id verbatim; synthesize only when
                # absent, uniquely per call so parallel calls pair distinctly.
                "id": str(call.get("id") or f"call_{request.request_id.hex[:16]}_{index}"),
                "type": "function",
                "function": {
                    "name": str(call.get("name", "")),
                    "arguments": (
                        call.get("arguments")
                        if isinstance(call.get("arguments"), str)
                        else json.dumps(call.get("arguments", {}), sort_keys=True)
                    ),
                },
            }
            for index, call in enumerate(response.tool_calls)
        ]
    return {
        "id": f"chatcmpl-local-{request.request_id.hex}",
        "object": "chat.completion",
        "created": int(request.created_at.timestamp()),
        "model": profile.alias,
        "choices": [
            {
                "index": 0,
                "message": message,
                "finish_reason": "tool_calls" if response.tool_calls else "stop",
            }
        ],
        "usage": {
            "prompt_tokens": response.input_tokens,
            "completion_tokens": response.output_tokens,
            "total_tokens": response.input_tokens + response.output_tokens,
        },
        "advisorai_route": {
            "alias": profile.alias,
            "tier_min": profile.tier_min.value,
            "tier_max": profile.tier_max.value,
            "actual_provider": response.actual_provider,
            "actual_model": response.actual_model,
            "actual_gateway": response.actual_gateway,
            "estimated_cost_usd": response.estimated_cost_usd,
        },
    }


def _content_pieces(content: str) -> list[str]:
    """Split finished content into word-sized pieces, losing no character."""

    return re.findall(r"\S+\s*|\s+", content)


def _chat_completion_sse_events(
    completion: Mapping[str, object], *, include_usage: bool = False
) -> list[str]:
    """Render a *finished* completion as OpenAI-compatible SSE events.

    Buffered streaming only: delegates on ``ModelGatewayPort`` expose
    ``complete()`` and no token-streaming surface (``PolicyGateway``,
    ``TierRouter`` and the free-first chain are all complete-only), so the
    caller first runs the normal dispatch and only then is this called.
    Time-to-first-token therefore equals full generation time.  The events
    are pre-rendered before any response is returned, so no error can occur
    mid-stream: every failure raised during dispatch stays a typed JSON
    error rendered before the first chunk.
    """

    choices = completion.get("choices")
    first: Mapping[str, object] = choices[0] if isinstance(choices, Sequence) and choices else {}
    message = first.get("message")
    message_map: Mapping[str, object] = message if isinstance(message, Mapping) else {}
    base: dict[str, object] = {
        "id": completion.get("id"),
        "object": "chat.completion.chunk",
        "created": completion.get("created"),
        "model": completion.get("model"),
    }

    def chunk(delta: Mapping[str, object], finish_reason: str | None = None) -> dict[str, object]:
        return {
            **base,
            "choices": [{"index": 0, "delta": dict(delta), "finish_reason": finish_reason}],
        }

    chunks: list[dict[str, object]] = [chunk({"role": "assistant", "content": ""})]
    content = message_map.get("content")
    if isinstance(content, str) and content:
        chunks.extend(chunk({"content": piece}) for piece in _content_pieces(content))
    tool_calls = message_map.get("tool_calls")
    if isinstance(tool_calls, Sequence) and tool_calls:
        rendered: list[dict[str, object]] = []
        for index, call in enumerate(tool_calls):
            if not isinstance(call, Mapping):
                continue
            function = call.get("function")
            function_map: Mapping[str, object] = function if isinstance(function, Mapping) else {}
            rendered.append(
                {
                    "index": index,
                    "id": call.get("id"),
                    "type": call.get("type", "function"),
                    "function": {
                        "name": function_map.get("name", ""),
                        "arguments": function_map.get("arguments", ""),
                    },
                }
            )
        if rendered:
            chunks.append(chunk({"tool_calls": rendered}))
    finish_reason = first.get("finish_reason")
    chunks.append(
        chunk({}, finish_reason=finish_reason if isinstance(finish_reason, str) else "stop")
    )
    usage = completion.get("usage")
    if include_usage and isinstance(usage, Mapping):
        chunks.append({**base, "choices": [], "usage": dict(usage)})
    events = [f"data: {json.dumps(event, ensure_ascii=False)}\n\n" for event in chunks]
    events.append("data: [DONE]\n\n")
    return events


def _complete_decision(
    state: _FacadeState,
    token: AgentToken,
    profile: AliasProfile,
    messages: tuple[GatewayMessage, ...],
    extra: Mapping[str, object],
    payload: _ChatCompletionIn,
) -> dict[str, object]:
    if state.decision_model is None:
        raise LocalEndpointError(
            503,
            code="decision_model_not_configured",
            message="advisor-decision requires a configured DecisionModelPort backend",
            error_type="server_error",
        )
    evidence_ids: tuple[uuid.UUID, ...] = ()
    raw_evidence = extra.get("evidence_ids")
    if raw_evidence is not None:
        if not isinstance(raw_evidence, list):
            raise LocalEndpointError(
                400, code="invalid_evidence_ids", message="evidence_ids must be a list of UUIDs"
            )
        try:
            evidence_ids = tuple(uuid.UUID(str(item)) for item in raw_evidence)
        except ValueError:
            raise LocalEndpointError(
                400,
                code="invalid_evidence_ids",
                message="evidence_ids must be a list of UUIDs",
            ) from None
    request_id = uuid.uuid4()
    namespace = uuid.NAMESPACE_URL
    decision_input = DecisionModelInput(
        mission_id=uuid.uuid5(namespace, f"local-endpoint:{request_id}:mission"),
        snapshot_id=uuid.uuid5(namespace, f"local-endpoint:{request_id}:snapshot"),
        evidence_ids=evidence_ids,
        consensus=(messages[-1].content if messages else "local decision request")[:2000],
        gate_passed=bool(evidence_ids),
    )
    # Same budget gate as the chat path: spend before dispatch so an
    # exhausted daily budget never reaches the decision backend.
    state.spend_budget(token)
    started = time.perf_counter_ns()
    try:
        proposal = state.decision_model.propose(decision_input, now=state.now())
    except Exception:
        raise LocalEndpointError(
            502,
            code="decision_model_failure",
            message="configured decision model failed to produce a proposal",
            error_type="server_error",
        ) from None
    if hasattr(proposal, "model_dump"):
        payload_dict = proposal.model_dump(mode="json")  # type: ignore[attr-defined]
    else:  # pragma: no cover - duck-typed test doubles
        payload_dict = {"adapter_name": getattr(proposal, "adapter_name", None)}
    content = json.dumps(payload_dict, sort_keys=True, default=str)
    adapter_name = str(
        getattr(proposal, "adapter_name", None)
        or getattr(getattr(proposal, "artifact", None), "adapter_name", None)
        or "decision_model"
    )
    synthetic_request = GatewayRequest(
        request_id=request_id,
        route=profile.resolved_route(),
        messages=messages,
        prompt_version=_PROMPT_VERSION,
        privacy_class="non_secret",
        data_class=GatewayDataClass.PUBLIC,
        task_kind="local_endpoint_decision",
    )
    synthetic_response = GatewayResponse(
        request_id=request_id,
        route=synthetic_request.route,
        content=content,
        latency_ms=max(0, (time.perf_counter_ns() - started) // 1_000_000),
        input_tokens=sum(_estimate_tokens(message.content) for message in messages),
        output_tokens=_estimate_tokens(content),
        estimated_cost_usd=0,
        actual_provider="advisorai-local",
        actual_model=adapter_name,
        actual_gateway="decision-model",
    )
    state.record(
        synthetic_request,
        adapter=adapter_name,
        response=synthetic_response,
        succeeded=True,
        started_ns=started,
    )
    return _chat_response(profile, synthetic_request, synthetic_response)


def _embed_all(state: _FacadeState, inputs: list[str]) -> tuple[list[tuple[float, ...]], str]:
    provider = state.embedding_provider
    if provider is None:
        if not state.embedding_fallback_to_hashing:
            raise LocalEndpointError(
                503,
                code="embedding_provider_not_configured",
                message="advisor-embeddings requires a configured local embedding provider",
                error_type="server_error",
            )
        provider = _hashing_fallback(state)
    try:
        vectors = [tuple(provider.embed(text)) for text in inputs]
    except Exception:
        if not state.embedding_fallback_to_hashing or provider is _hashing_fallback(state):
            raise LocalEndpointError(
                503,
                code="embedding_provider_unavailable",
                message="configured local embedding provider is unavailable",
                error_type="server_error",
            ) from None
        fallback = _hashing_fallback(state)
        vectors = [tuple(fallback.embed(text)) for text in inputs]
        return vectors, str(getattr(fallback, "version", "hashing-embed-v1"))
    return vectors, str(getattr(provider, "version", "local-embeddings"))


def _hashing_fallback(state: _FacadeState) -> HashingEmbedder:
    if state.hashing_fallback is None:
        state.hashing_fallback = HashingEmbedder()
    return state.hashing_fallback


def run_local_endpoint(
    app: Any,
    *,
    host: str = "127.0.0.1",
    port: int = DEFAULT_LOCAL_PORT,
) -> None:
    """Serve the facade.  The host is hard-locked to loopback before binding."""

    resolved_host = validate_loopback_host(host)
    resolved_port = validate_port(port)
    try:
        import uvicorn
    except ImportError as exc:  # pragma: no cover - environment dependent
        raise SystemExit("Install the dashboard extra first: uv sync --extra dashboard") from exc
    uvicorn.run(app, host=resolved_host, port=resolved_port, reload=False, proxy_headers=False)
