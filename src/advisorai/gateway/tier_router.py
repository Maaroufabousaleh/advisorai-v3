"""Tier classification (L0-L6) and context/privacy-aware routing.

``TierRouter`` is a ``ModelGatewayPort`` wrapping existing delegates
(local hooks, ``GeminiGatewayAdapter``, ``FreeFirstGatewayAdapter``, paid
profiles).  It is opt-in only: default profiles are untouched,
and a ``preference="tiered"`` profile admits a ``TierRouter`` through
``PolicyGateway`` with the same dynamic-identity rules as ``free_first``.

Tiers (minimum capability a request declares/needs; routing never
downgrades below it):

* L0 deterministic/local hook -- callable registry only, never an LLM.
* L1 short-context Gemma (``gemma-4-31b-it`` via Gemini REST), only while
  the estimated input fits ``short_context_max_tokens`` (default 8000;
  the 16k TPM is a *rate*, not a context limit -- see quota defaults).
* L2 Gemma-31B / muse choice by quota -- delegates tried in order, quota
  exhaustion moves to the next delegate/tier instead of queueing.
* L3 Gemini Flash routes and/or the OpenRouter free chain
  (``FreeFirstGatewayAdapter``; its own scheduler stays authoritative).
* L4 harder reasoning/tool/structured work (same free/flash delegates,
  higher floor).
* L5/L6 paid profiles -- dispatched *only* when the delegate attests
  ``paid_capability=True`` (it can bill) **and** ``budget_approved=True``;
  otherwise fail closed.  No paid model catalogue is built in.

Price attestation gate (label alone never dispatches): delegates expose
``zero_price_verified`` (default False/unverified) and ``paid_capability``
(default False).  L1-L4 dispatch *only* zero-price-verified delegates;
L5/L6 dispatch *only* paid-capable delegates with budget approval.
``TierRoute(zero_price_verified=..., paid_capability=...)`` may override
the adapter attributes explicitly; ``TierRoute.paid`` is a legacy label
kept for compatibility and is *not* sufficient to dispatch.

Privacy gate: ``restricted`` classification (explicit restricted/confidential
data, or unset privacy on an unclassified request on a tiered router) is
never dispatched to a public/external delegate.  Only L0 local hooks and
delegates explicitly configured ``privacy="private"`` may serve it.

Quota values below are CONFIG (owner-reported, conservative defaults for
the unverified numbers): Gemma-31B RPD 14400 / TPM 16000 with a
conservative RPM 10; Gemini Flash RPD 500; OpenRouter free 10/min +
200/day (owned by ``FreeFirstGatewayAdapter`` -- pass its
``DailyRequestBudget`` as the shared counter instead of double-counting).
"""

from __future__ import annotations

import json
import re
import threading
import time
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from math import ceil, isfinite
from pathlib import Path
from time import perf_counter_ns
from typing import Literal

from advisorai.ports import (
    DecisionImpact,
    GatewayChunk,
    GatewayDataClass,
    GatewayInvocationMode,
    GatewayRequest,
    GatewayResponse,
    GatewayRoute,
    ModelGatewayPort,
)

from .core import GatewayFailure, delegate_stream_chunks
from .free_route import DailyRequestBudget, PerModelCircuitBreaker


class TierLevel(StrEnum):
    L0 = "L0"
    L1 = "L1"
    L2 = "L2"
    L3 = "L3"
    L4 = "L4"
    L5 = "L5"
    L6 = "L6"

    @property
    def rank(self) -> int:
        return int(self.value[1:])

    @classmethod
    def coerce(cls, value: TierLevel | str | None) -> TierLevel | None:
        if value is None:
            return None
        if isinstance(value, cls):
            return value
        normalized = str(value).strip().upper()
        try:
            return cls(normalized)
        except ValueError:
            pass
        raise ValueError(f"unknown tier level: {value!r}")

    def at_least(self, other: TierLevel) -> TierLevel:
        return self if self.rank >= other.rank else other


_TIER_RE = re.compile(r"L[0-6]")

#: Task categories served deterministically with no LLM (L0 registry keys).
LOCAL_TASK_CATEGORIES: frozenset[str] = frozenset(
    {"deterministic", "local", "lookup", "templated", "format", "routing"}
)
#: Categories that need at least L3 capability.
CAPABLE_TASK_CATEGORIES: frozenset[str] = frozenset(
    {"research", "review", "analysis", "counterargument", "code_review", "synthesis"}
)


@dataclass(frozen=True, slots=True)
class RequestClassification:
    """Deterministic routing facts for one request."""

    task_category: str
    min_tier: TierLevel
    privacy_class: Literal["public", "restricted"]
    needs_tools: bool
    structured: bool
    est_input_tokens: int
    deadline_seconds: float | None
    warnings: tuple[str, ...] = ()
    explicit_min_tier: TierLevel | None = None


def estimate_input_tokens(
    request: GatewayRequest,
    token_counter: Callable[[str], int] | None = None,
) -> int:
    """Conservative estimate: serialized content/tools at ~4 chars/token.

    A reviewed ``token_counter`` (text -> int) replaces the heuristic.
    """

    text = "\n".join(message.content for message in request.messages)
    if request.tools:
        text += json.dumps(
            [tool.model_dump(mode="json") for tool in request.tools],
            sort_keys=True,
            ensure_ascii=False,
        )
    if token_counter is not None:
        counted = token_counter(text)
        if isinstance(counted, bool) or not isinstance(counted, int) or counted < 0:
            raise ValueError("tier token counter must return a non-negative integer")
        return max(1, counted)
    return max(1, ceil(len(text.encode("utf-8")) / 4))


def _privacy_class(request: GatewayRequest) -> Literal["public", "restricted"]:
    raw = request.privacy_class.strip().lower()
    if request.data_class in {GatewayDataClass.CONFIDENTIAL, GatewayDataClass.SECRET_EXECUTION}:
        return "restricted"
    if raw in {"restricted", "confidential", "secret", "credential", "private", "internal"}:
        return "restricted"
    if raw in {"public", "non_secret", "internal_sanitized"}:
        # Defaulted (unset) privacy on unclassified data defaults restricted
        # on the tiered path; an explicit public class or a classified
        # public/internal-sanitized payload stays public.
        if (
            "privacy_class" not in request.model_fields_set
            and request.data_class is GatewayDataClass.UNCLASSIFIED
        ):
            return "restricted"
        return "public"
    return "restricted"  # unknown privacy classes fail closed


def classify_request(
    request: GatewayRequest,
    *,
    min_tier: TierLevel | str | None = None,
    task_category: str | None = None,
    token_counter: Callable[[str], int] | None = None,
    short_context_max_tokens: int = 8000,
    long_context_tokens: int = 32000,
) -> RequestClassification:
    """Deterministic classification; explicit floor wins, rules only raise."""

    category = (task_category or request.task_kind or "research").strip().lower() or "research"
    est = estimate_input_tokens(request, token_counter)
    needs_tools = bool(request.tools) or request.invocation_mode in {
        GatewayInvocationMode.TOOL_OPTIONAL,
        GatewayInvocationMode.TOOL_REQUIRED,
    }
    structured = request.invocation_mode is GatewayInvocationMode.STRUCTURED_OUTPUT
    low_confidence = request.confidence is not None and request.confidence < 0.6
    conflicted = request.conflicting_evidence

    tier = TierLevel.L1
    if category in LOCAL_TASK_CATEGORIES:
        tier = TierLevel.L0
    if est > long_context_tokens:
        tier = tier.at_least(TierLevel.L4)
    elif est > short_context_max_tokens:
        tier = tier.at_least(TierLevel.L2)
    if category in CAPABLE_TASK_CATEGORIES:
        tier = tier.at_least(TierLevel.L3)
    if needs_tools:
        tier = tier.at_least(TierLevel.L3)
    if low_confidence or conflicted:
        tier = tier.at_least(TierLevel.L4)
    if request.decision_impact is DecisionImpact.PORTFOLIO_INFLUENCING:
        tier = tier.at_least(TierLevel.L4)
    if request.decision_impact is DecisionImpact.EXECUTION:
        tier = tier.at_least(TierLevel.L5)
        if low_confidence or conflicted:
            tier = TierLevel.L6
    explicit = TierLevel.coerce(min_tier) or TierLevel.coerce(request.min_tier)
    warnings: list[str] = []
    if explicit is not None:
        if explicit.rank > tier.rank:
            # Floor wins over the task-implied tier (including L0 local
            # categories): routing uses the floor, and the override is
            # surfaced in metadata instead of silently changing category.
            warnings.append(
                f"explicit_min_tier_{explicit.value}_above_task_tier_{tier.value}"
            )
            if category in LOCAL_TASK_CATEGORIES and explicit.rank > 0:
                warnings.append("local_task_category_overridden_by_explicit_min_tier")
        tier = tier.at_least(explicit)
    deadline = float(request.generation_budget.timeout_seconds)
    if not isfinite(deadline) or deadline <= 0:
        deadline = None
    return RequestClassification(
        task_category=category,
        min_tier=tier,
        privacy_class=_privacy_class(request),
        needs_tools=needs_tools,
        structured=structured,
        est_input_tokens=est,
        deadline_seconds=deadline,
        warnings=tuple(warnings),
        explicit_min_tier=explicit,
    )


# --------------------------------------------------------------------------
# Errors
# --------------------------------------------------------------------------


class TierRouterError(GatewayFailure):
    """Fail-closed tier routing error with sanitized attempt metadata."""

    def __init__(
        self,
        message: str,
        *,
        reason: str,
        failure_metadata: Mapping[str, object] | None = None,
        attempt_metadata: Sequence[Mapping[str, object]] = (),
    ) -> None:
        super().__init__(message)
        self.reason = reason
        self.failure_metadata = dict(failure_metadata or {})
        self.attempt_metadata = tuple(dict(item) for item in attempt_metadata)
        self.no_cross_provider_fallback = True
        self.retryable = False


# --------------------------------------------------------------------------
# Per-provider quota scheduling
# --------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class RouteQuotaConfig:
    """RPM + TPM token buckets and an optional daily request counter."""

    requests_per_minute: float | None = None
    tokens_per_minute: int | None = None
    requests_per_day: int | None = None
    daily_budget: DailyRequestBudget | None = None
    daily_budget_path: str | Path | None = None

    def __post_init__(self) -> None:
        for label, value in (
            ("requests_per_minute", self.requests_per_minute),
            ("tokens_per_minute", self.tokens_per_minute),
            ("requests_per_day", self.requests_per_day),
        ):
            if value is not None and value <= 0:
                raise ValueError(f"quota {label} must be positive or None")
        if self.daily_budget is not None and self.requests_per_day is not None:
            if self.daily_budget.limit != self.requests_per_day:
                raise ValueError("shared daily budget limit must match requests_per_day")


@dataclass(frozen=True, slots=True)
class QuotaDecision:
    acquired: bool
    reason: str
    wait_seconds: float = 0.0


#: CONFIG defaults (owner-reported, conservative where unverified).
GEMMA31_QUOTA = RouteQuotaConfig(
    requests_per_minute=10.0, tokens_per_minute=16000, requests_per_day=14400
)
GEMINI_FLASH_QUOTA = RouteQuotaConfig(requests_per_day=500)
OPENROUTER_FREE_QUOTA = RouteQuotaConfig(requests_per_day=200)


def _default_quota_for_route(route: GatewayRoute | None) -> RouteQuotaConfig | None:
    if route is None:
        return None
    model = route.model.lower()
    if "gemma" in model:
        return GEMMA31_QUOTA
    if "flash" in model:
        return GEMINI_FLASH_QUOTA
    return None


class QuotaScheduler:
    """One route's RPM/TPM token buckets plus a file-backed daily counter.

    Acquisition is non-blocking: when a bucket needs a wait, the router
    either skips to the next delegate (deadline-aware queue-skip) or, when
    configured, sleeps only if the wait fits the request deadline.
    """

    def __init__(
        self,
        config: RouteQuotaConfig,
        *,
        clock: Callable[[], float] = time.monotonic,
        wall_clock: Callable[[], datetime] | None = None,
    ) -> None:
        self.config = config
        self._clock = clock
        self._lock = threading.Lock()
        self._rpm_tokens = float(config.requests_per_minute) if config.requests_per_minute else 0.0
        self._tpm_tokens = float(config.tokens_per_minute) if config.tokens_per_minute else 0.0
        self._updated_at = self._clock()
        wall = wall_clock or (lambda: datetime.now(UTC))
        if config.daily_budget is not None:
            self.daily_budget: DailyRequestBudget | None = config.daily_budget
        elif config.requests_per_day is not None:
            self.daily_budget = DailyRequestBudget(
                config.requests_per_day, path=config.daily_budget_path, wall_clock=wall
            )
        else:
            self.daily_budget = None

    def _refill(self) -> None:
        now = self._clock()
        elapsed = max(0.0, now - self._updated_at)
        if self.config.requests_per_minute:
            cap = float(self.config.requests_per_minute)
            self._rpm_tokens = min(cap, self._rpm_tokens + elapsed * cap / 60.0)
        if self.config.tokens_per_minute:
            cap_t = float(self.config.tokens_per_minute)
            self._tpm_tokens = min(cap_t, self._tpm_tokens + elapsed * cap_t / 60.0)
        self._updated_at = now

    def peek_wait_seconds(self, est_input_tokens: int) -> tuple[float, str | None]:
        """(wait, impossible_reason) without consuming any bucket."""

        if (
            self.config.tokens_per_minute is not None
            and est_input_tokens > self.config.tokens_per_minute
        ):
            return float("inf"), "token_exceeds_tpm_limit"
        with self._lock:
            self._refill()
            wait = 0.0
            if self.config.requests_per_minute and self._rpm_tokens < 1.0:
                wait = max(
                    wait,
                    (1.0 - self._rpm_tokens) * 60.0 / float(self.config.requests_per_minute),
                )
            if self.config.tokens_per_minute and self._tpm_tokens < est_input_tokens:
                wait = max(
                    wait,
                    (est_input_tokens - self._tpm_tokens)
                    * 60.0
                    / float(self.config.tokens_per_minute),
                )
            return wait, None

    def try_acquire(
        self, est_input_tokens: int, *, deadline_seconds: float | None = None
    ) -> QuotaDecision:
        wait, impossible = self.peek_wait_seconds(est_input_tokens)
        if impossible is not None:
            return QuotaDecision(False, impossible, wait)
        if wait > 0:
            reason = "quota_exhausted"
            if deadline_seconds is not None and wait <= deadline_seconds:
                reason = "quota_wait_within_deadline"
            return QuotaDecision(False, reason, wait)
        if self.daily_budget is not None and self.daily_budget.count() >= self.daily_budget.limit:
            return QuotaDecision(False, "daily_quota_exhausted", 0.0)
        with self._lock:
            self._refill()
            if self.config.requests_per_minute:
                if self._rpm_tokens < 1.0:
                    return QuotaDecision(False, "quota_exhausted", 0.0)
                self._rpm_tokens -= 1.0
            if self.config.tokens_per_minute:
                if self._tpm_tokens < est_input_tokens:
                    if self.config.requests_per_minute:
                        self._rpm_tokens = min(
                            float(self.config.requests_per_minute), self._rpm_tokens + 1.0
                        )
                    return QuotaDecision(False, "quota_exhausted", 0.0)
                self._tpm_tokens -= float(est_input_tokens)
        if self.daily_budget is not None and not self.daily_budget.try_acquire():
            return QuotaDecision(False, "daily_quota_exhausted", 0.0)
        return QuotaDecision(True, "acquired", 0.0)


# --------------------------------------------------------------------------
# Tier router
# --------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class TierRoute:
    """One delegate plus its privacy/price-attestation/quota facts.

    ``zero_price_verified`` / ``paid_capability`` default to ``None``,
    meaning "read the adapter attribute" (both default False/unverified
    on adapters that do not attest).  An explicit override must not
    contradict the adapter: a zero-price override on a priced-declared
    or paid-capable adapter, or any ``paid_capability`` override that
    differs from the adapter's, is rejected at construction.  ``paid``
    is a legacy label kept for compatibility; it never dispatches by
    itself.
    """

    adapter: ModelGatewayPort
    privacy: Literal["public", "private"] = "public"
    paid: bool = False
    quota: RouteQuotaConfig | None = None
    zero_price_verified: bool | None = None
    paid_capability: bool | None = None

    def __post_init__(self) -> None:
        if self.zero_price_verified and self.paid_capability:
            raise ValueError(
                "tier delegate cannot attest both zero-price and paid capability"
            )
        adapter_paid_capability = getattr(self.adapter, "paid_capability", False) is True
        adapter_priced_declared = getattr(self.adapter, "priced_declared", False) is True
        if self.zero_price_verified and adapter_priced_declared:
            raise ValueError(
                "tier zero-price override contradicts priced adapter "
                "(priced_declared=True)"
            )
        if self.zero_price_verified and adapter_paid_capability:
            raise ValueError(
                "tier zero-price override contradicts adapter paid_capability=True"
            )
        if self.paid_capability is not None and bool(self.paid_capability) != (
            adapter_paid_capability
        ):
            raise ValueError(
                "tier paid_capability override contradicts adapter "
                f"paid_capability={adapter_paid_capability}"
            )


LocalHandler = Callable[[GatewayRequest], "GatewayResponse | Mapping[str, object]"]

PAID_TIERS: frozenset[TierLevel] = frozenset({TierLevel.L5, TierLevel.L6})


def _delegate_key(tier: TierLevel, index: int, entry: TierRoute) -> str:
    route = getattr(entry.adapter, "route", None)
    model = route.model if route is not None else getattr(entry.adapter, "name", "delegate")
    return f"{tier.value}:{model}:{index}"


def _breaker_key(entry: TierRoute) -> str:
    route = getattr(entry.adapter, "route", None)
    if route is not None:
        return route.model
    return str(getattr(entry.adapter, "name", "delegate"))


def _zero_price_verified(entry: TierRoute) -> bool:
    # An adapter that has since declared pricing (e.g. via catalogue
    # verification) can never serve as zero-price, whatever a TierRoute
    # override said at construction time.
    if getattr(entry.adapter, "priced_declared", False) is True:
        return False
    if entry.zero_price_verified is not None:
        return bool(entry.zero_price_verified)
    return getattr(entry.adapter, "zero_price_verified", False) is True


def _paid_capable(entry: TierRoute) -> bool:
    if entry.paid_capability is not None:
        return bool(entry.paid_capability)
    return getattr(entry.adapter, "paid_capability", False) is True


def _is_retryable(exc: BaseException) -> bool:
    status = getattr(exc, "status_code", None)
    if isinstance(status, int) and not isinstance(status, bool):
        return status == 429 or status >= 500
    metadata = getattr(exc, "failure_metadata", None)
    if isinstance(metadata, Mapping):
        for key in ("http_status", "status_code"):
            value = metadata.get(key)
            if isinstance(value, int) and not isinstance(value, bool):
                return value == 429 or value >= 500
    return bool(getattr(exc, "retryable", False))


class TierRouter:
    """ModelGatewayPort selecting delegates by tier, privacy, and quota."""

    is_remote = True

    def __init__(
        self,
        *,
        delegates: Mapping[TierLevel | str, object] | None = None,
        route: GatewayRoute | None = None,
        local_handlers: Mapping[str, LocalHandler] | None = None,
        quotas: Mapping[str, RouteQuotaConfig] | None = None,
        budget_approved: bool = False,
        short_context_max_tokens: int = 8000,
        long_context_tokens: int = 32000,
        token_counter: Callable[[str], int] | None = None,
        wait_for_quota: bool = False,
        clock: Callable[[], float] = time.monotonic,
        sleeper: Callable[[float], None] = time.sleep,
        circuit_breaker: PerModelCircuitBreaker | None = None,
        name: str = "tier_router",
    ) -> None:
        if short_context_max_tokens < 1 or long_context_tokens < short_context_max_tokens:
            raise ValueError("tier context limits are inconsistent")
        self.name = name
        self.budget_approved = bool(budget_approved)
        self.short_context_max_tokens = int(short_context_max_tokens)
        self.long_context_tokens = int(long_context_tokens)
        self._token_counter = token_counter
        self._wait_for_quota = bool(wait_for_quota)
        self._clock = clock
        self._sleeper = sleeper
        self._local_handlers = dict(local_handlers or {})
        for key, handler in self._local_handlers.items():
            if not key.strip() or not callable(handler):
                raise ValueError("tier local handlers require named callables")
        self._quotas = dict(quotas or {})
        self._breaker = circuit_breaker or PerModelCircuitBreaker(
            3, cooldown_seconds=180.0, clock=clock
        )
        self._delegates: dict[TierLevel, tuple[TierRoute, ...]] = {}
        for raw_tier, raw_entries in (delegates or {}).items():
            tier = TierLevel.coerce(raw_tier)
            assert tier is not None
            entries = raw_entries if isinstance(raw_entries, Sequence) and not isinstance(
                raw_entries, (str, bytes, Mapping)
            ) else (raw_entries,)
            normalized: list[TierRoute] = []
            for entry in entries:
                if isinstance(entry, TierRoute):
                    normalized.append(entry)
                elif hasattr(entry, "complete"):
                    normalized.append(TierRoute(adapter=entry))  # type: ignore[arg-type]
                else:
                    raise ValueError("tier delegates must be adapters or TierRoute objects")
            if not normalized:
                raise ValueError(f"tier {tier.value} delegate list cannot be empty")
            self._delegates[tier] = tuple(normalized)
        self._schedulers: dict[str, QuotaScheduler] = {}
        resolved_route = route
        if resolved_route is None:
            for tier in sorted(self._delegates, key=lambda item: item.rank):
                for entry in self._delegates[tier]:
                    candidate = getattr(entry.adapter, "route", None)
                    if candidate is not None:
                        resolved_route = candidate
                        break
                if resolved_route is not None:
                    break
        if resolved_route is None:
            raise ValueError("tier router requires a template route or a routed delegate")
        self.route = resolved_route

    # -- quota / breaker helpers -------------------------------------------

    def _scheduler_for(self, tier: TierLevel, index: int, entry: TierRoute) -> QuotaScheduler | None:
        key = _delegate_key(tier, index, entry)
        route = getattr(entry.adapter, "route", None)
        model_key = f"{tier.value}:{route.model}" if route is not None else key
        config = entry.quota or self._quotas.get(model_key) or self._quotas.get(tier.value)
        if config is None:
            config = _default_quota_for_route(route)
        if config is None:
            return None
        scheduler = self._schedulers.get(key)
        if scheduler is None:
            scheduler = QuotaScheduler(config, clock=self._clock)
            self._schedulers[key] = scheduler
        return scheduler

    def _breaker_for(self, entry: TierRoute) -> PerModelCircuitBreaker:
        own = getattr(entry.adapter, "circuit_breaker", None)
        return own if isinstance(own, PerModelCircuitBreaker) else self._breaker

    # -- local L0 ------------------------------------------------------------

    def _complete_local(
        self, request: GatewayRequest, classification: RequestClassification
    ) -> GatewayResponse:
        handler = self._local_handlers.get(classification.task_category) or self._local_handlers.get(
            "*"
        )
        if handler is None:
            raise TierRouterError(
                "no local handler declared for deterministic task",
                reason="no_local_handler",
                failure_metadata={
                    "error_type": "no_local_handler",
                    "task_category": classification.task_category,
                    "tier": TierLevel.L0.value,
                },
            )
        started = perf_counter_ns()
        handler_failed = False
        result: GatewayResponse | Mapping[str, object] | None = None
        try:
            result = handler(request)
        except TierRouterError:
            raise
        except Exception:
            handler_failed = True
        if handler_failed:
            raise TierRouterError(
                "local handler failed",
                reason="local_handler_failed",
                failure_metadata={"error_type": "local_handler_failed"},
            )
        if isinstance(result, GatewayResponse):
            if result.request_id != request.request_id:
                raise TierRouterError(
                    "local handler returned a response for another request",
                    reason="local_handler_response_mismatch",
                )
            response = result
        elif isinstance(result, Mapping):
            payload = dict(result)
            content = payload.pop("content", None)
            typed = payload.pop("typed_payload", None)
            if typed is None and payload:
                typed = payload
            if content is None:
                content = "local deterministic response"
            if not isinstance(content, str):
                raise TierRouterError(
                    "local handler content must be text",
                    reason="local_handler_invalid_response",
                )
            response = GatewayResponse(
                request_id=request.request_id,
                route=request.route,
                requested_route=request.route,
                content=content,
                typed_payload=typed if isinstance(typed, Mapping) else None,
                latency_ms=max(0, (perf_counter_ns() - started) // 1_000_000),
                input_tokens=0,
                output_tokens=0,
                estimated_cost_usd=0,
                invocation_mode=request.invocation_mode,
                output_kind=request.output_kind,
                actual_provider=request.route.provider,
                actual_model=request.route.model,
                actual_gateway=request.route.gateway,
            )
        else:
            raise TierRouterError(
                "local handler must return a GatewayResponse or mapping",
                reason="local_handler_invalid_response",
            )
        return self._enrich(response, classification, tier=TierLevel.L0, attempts=())

    # -- enrichment ----------------------------------------------------------

    @staticmethod
    def _enrich(
        response: GatewayResponse,
        classification: RequestClassification,
        *,
        tier: TierLevel,
        attempts: Sequence[Mapping[str, object]],
    ) -> GatewayResponse:
        routing = dict(response.routing_metadata or {})
        routing.update(
            {
                "tier": tier.value,
                "task_category": classification.task_category,
                "privacy_class": classification.privacy_class,
                "est_input_tokens": classification.est_input_tokens,
            }
        )
        if classification.warnings:
            routing["classification_warnings"] = list(classification.warnings)
        if classification.explicit_min_tier is not None:
            routing["explicit_min_tier"] = classification.explicit_min_tier.value
        merged_attempts = tuple(attempts) + tuple(response.attempt_metadata or ())
        return response.model_copy(
            update={"routing_metadata": routing, "attempt_metadata": merged_attempts}
        )

    # -- main entry ------------------------------------------------------------

    def complete(self, request: GatewayRequest) -> GatewayResponse:
        classification = classify_request(
            request,
            token_counter=self._token_counter,
            short_context_max_tokens=self.short_context_max_tokens,
            long_context_tokens=self.long_context_tokens,
        )
        if classification.min_tier is TierLevel.L0:
            return self._complete_local(request, classification)
        dispatch_started_at = self._clock()

        attempts: list[dict[str, object]] = []
        provider_failures: list[dict[str, object]] = []
        for rank in range(classification.min_tier.rank, TierLevel.L6.rank + 1):
            tier = TierLevel(f"L{rank}")
            entries = self._delegates.get(tier, ())
            for index, entry in enumerate(entries):
                key = _delegate_key(tier, index, entry)
                route = getattr(entry.adapter, "route", None)
                model = route.model if route is not None else key
                if (
                    tier is TierLevel.L1
                    and classification.est_input_tokens > self.short_context_max_tokens
                ):
                    attempts.append(
                        {
                            "tier": tier.value,
                            "delegate": key,
                            "model": model,
                            "reason": "context_exceeds_short_tier",
                            "est_input_tokens": classification.est_input_tokens,
                        }
                    )
                    continue
                if classification.privacy_class == "restricted" and entry.privacy != "private":
                    attempts.append(
                        {
                            "tier": tier.value,
                            "delegate": key,
                            "model": model,
                            "reason": "privacy_restricted",
                        }
                    )
                    continue
                # Price attestation gate: the legacy ``paid`` label never
                # dispatches by itself.  L1-L4 require a zero-price-verified
                # delegate; L5/L6 require a paid-capable delegate *and*
                # explicit budget approval.
                if tier in PAID_TIERS:
                    if _zero_price_verified(entry) and not _paid_capable(entry):
                        attempts.append(
                            {
                                "tier": tier.value,
                                "delegate": key,
                                "model": model,
                                "reason": "zero_price_delegate_at_paid_tier",
                            }
                        )
                        continue
                    if not _paid_capable(entry):
                        attempts.append(
                            {
                                "tier": tier.value,
                                "delegate": key,
                                "model": model,
                                "reason": "paid_capability_unverified",
                            }
                        )
                        continue
                    if not self.budget_approved:
                        attempts.append(
                            {
                                "tier": tier.value,
                                "delegate": key,
                                "model": model,
                                "reason": "paid_not_budget_approved",
                            }
                        )
                        continue
                elif not _zero_price_verified(entry):
                    attempts.append(
                        {
                            "tier": tier.value,
                            "delegate": key,
                            "model": model,
                            "reason": "zero_price_unverified",
                        }
                    )
                    continue
                breaker = self._breaker_for(entry)
                breaker_key = _breaker_key(entry)
                if not breaker.allows(breaker_key):
                    attempts.append(
                        {
                            "tier": tier.value,
                            "delegate": key,
                            "model": model,
                            "reason": "circuit_open",
                        }
                    )
                    continue
                scheduler = self._scheduler_for(tier, index, entry)
                if scheduler is not None:
                    decision = scheduler.try_acquire(
                        classification.est_input_tokens,
                        deadline_seconds=classification.deadline_seconds,
                    )
                    if not decision.acquired and decision.reason == "quota_wait_within_deadline" and self._wait_for_quota:
                        self._sleeper(decision.wait_seconds)
                        # Recheck the deadline *after* waiting: a sleeper
                        # that overshoots (or other elapsed work) must not
                        # turn an expired deadline into a dispatch.
                        if classification.deadline_seconds is not None:
                            remaining = classification.deadline_seconds - (
                                self._clock() - dispatch_started_at
                            )
                        else:
                            remaining = None
                        if remaining is not None and remaining <= 0:
                            decision = QuotaDecision(
                                False, "quota_deadline_exceeded_after_wait", 0.0
                            )
                        else:
                            decision = scheduler.try_acquire(
                                classification.est_input_tokens,
                                deadline_seconds=remaining,
                            )
                    if not decision.acquired:
                        breaker.release_probe(breaker_key)
                        attempts.append(
                            {
                                "tier": tier.value,
                                "delegate": key,
                                "model": model,
                                "reason": decision.reason,
                                "wait_seconds": decision.wait_seconds,
                            }
                        )
                        continue
                attempt_request = request
                if route is not None and route != request.route:
                    attempt_request = request.model_copy(update={"route": route})
                pending_no_fallback: dict[str, object] | None = None
                response: GatewayResponse | None = None
                try:
                    response = entry.adapter.complete(attempt_request)
                except Exception as exc:
                    breaker.record_failure(breaker_key, retryable=_is_retryable(exc))
                    failure: dict[str, object] = {
                        "tier": tier.value,
                        "delegate": key,
                        "model": model,
                        "reason": "delegate_failed",
                        "error_type": type(exc).__name__,
                    }
                    metadata = getattr(exc, "failure_metadata", None)
                    if isinstance(metadata, Mapping):
                        for field_name in ("error_type", "http_status"):
                            value = metadata.get(field_name)
                            if isinstance(value, (str, int)) and not isinstance(value, bool):
                                failure[field_name] = value
                    attempts.append(failure)
                    provider_failures.append(failure)
                    if getattr(exc, "no_cross_provider_fallback", False):
                        # Raise *outside* the except block below so the
                        # provider exception (which may embed keys/prompts
                        # in its chain) is not attached as context/cause.
                        pending_no_fallback = failure
                if pending_no_fallback is not None:
                    raise TierRouterError(
                        "tier delegate failed with fallback disabled",
                        reason="delegate_failed_no_fallback",
                        failure_metadata=pending_no_fallback,
                        attempt_metadata=tuple(attempts),
                    )
                if response is None:
                    continue
                assert response is not None
                if response.request_id != request.request_id:
                    breaker.record_failure(breaker_key, retryable=False)
                    raise TierRouterError(
                        "tier delegate returned a response for another request",
                        reason="delegate_response_mismatch",
                        attempt_metadata=tuple(attempts),
                    )
                breaker.record_success(breaker_key)
                return self._enrich(response, classification, tier=tier, attempts=tuple(attempts))
            if provider_failures and entries:
                # Provider failures do not escalate tiers (in particular,
                # never into a paid tier); quota/privacy/context skips do.
                raise TierRouterError(
                    "tier delegate failed; refusing tier escalation",
                    reason="delegate_failed",
                    failure_metadata={
                        "error_type": "delegate_failed",
                        "tier": tier.value,
                        "failures": tuple(provider_failures),
                    },
                    attempt_metadata=tuple(attempts),
                )
        reason = "no_eligible_delegate"
        if attempts and all(item.get("reason") == "privacy_restricted" for item in attempts):
            reason = "privacy_restricted"
        elif attempts and all(item.get("reason") == "paid_not_budget_approved" for item in attempts):
            reason = "paid_not_budget_approved"
        elif attempts and all(item.get("reason") == "zero_price_unverified" for item in attempts):
            reason = "zero_price_unverified"
        elif attempts and all(
            item.get("reason") == "paid_capability_unverified" for item in attempts
        ):
            reason = "paid_capability_unverified"
        raise TierRouterError(
            "no eligible tier delegate is available",
            reason=reason,
            failure_metadata={
                "error_type": reason,
                "tier": classification.min_tier.value,
                "privacy_class": classification.privacy_class,
                "attempts": tuple(attempts),
            },
            attempt_metadata=tuple(attempts),
        )

    @property
    def supports_tool_streaming(self) -> bool:
        """True only when every routed delegate attests tool streaming.

        Conservative conjunction across tiers: any complete-only delegate
        keeps tools-bearing streams on the caller's buffered rendering.
        """
        delegates = tuple(
            entry.adapter for entries in self._delegates.values() for entry in entries
        )
        return bool(delegates) and all(
            getattr(delegate, "supports_tool_streaming", False) is True
            for delegate in delegates
        )

    def stream_complete(self, request: GatewayRequest) -> Iterator[GatewayChunk]:
        """Stream through the same tier/price/quota gates as ``complete()``.

        Price attestation (zero-price-verified for L1-L4, paid-capable and
        budget-approved for L5/L6) and every other gate run *before* the
        delegate is dispatched, so a priced or otherwise ineligible stream
        aborts fail-closed with zero chunks emitted.  Fallback to the next
        delegate is permitted only before the first chunk reaches the
        caller; after that a delegate failure terminates the stream with
        ``TierRouterError`` and never switches models mid-completion.  The
        terminal chunk's response is enriched exactly like ``complete()``.
        Complete-only delegates fall back to one buffered terminal chunk
        (see ``delegate_stream_chunks``).  TEXT-mode enforcement stays with
        the concrete streaming adapter.
        """
        classification = classify_request(
            request,
            token_counter=self._token_counter,
            short_context_max_tokens=self.short_context_max_tokens,
            long_context_tokens=self.long_context_tokens,
        )
        if classification.min_tier is TierLevel.L0:
            response = self._complete_local(request, classification)
            yield GatewayChunk(
                request_id=request.request_id,
                content_delta=response.content,
                finish_reason=response.finish_reason,
                input_tokens=response.input_tokens,
                output_tokens=response.output_tokens,
                reasoning_tokens=response.reasoning_tokens,
                provider_request_id=response.provider_request_id,
                response=response,
            )
            return
        dispatch_started_at = self._clock()
        attempts: list[dict[str, object]] = []
        provider_failures: list[dict[str, object]] = []
        for rank in range(classification.min_tier.rank, TierLevel.L6.rank + 1):
            tier = TierLevel(f"L{rank}")
            entries = self._delegates.get(tier, ())
            for index, entry in enumerate(entries):
                key = _delegate_key(tier, index, entry)
                route = getattr(entry.adapter, "route", None)
                model = route.model if route is not None else key
                if (
                    tier is TierLevel.L1
                    and classification.est_input_tokens > self.short_context_max_tokens
                ):
                    attempts.append(
                        {
                            "tier": tier.value,
                            "delegate": key,
                            "model": model,
                            "reason": "context_exceeds_short_tier",
                            "est_input_tokens": classification.est_input_tokens,
                        }
                    )
                    continue
                if classification.privacy_class == "restricted" and entry.privacy != "private":
                    attempts.append(
                        {
                            "tier": tier.value,
                            "delegate": key,
                            "model": model,
                            "reason": "privacy_restricted",
                        }
                    )
                    continue
                if tier in PAID_TIERS:
                    if _zero_price_verified(entry) and not _paid_capable(entry):
                        attempts.append(
                            {
                                "tier": tier.value,
                                "delegate": key,
                                "model": model,
                                "reason": "zero_price_delegate_at_paid_tier",
                            }
                        )
                        continue
                    if not _paid_capable(entry):
                        attempts.append(
                            {
                                "tier": tier.value,
                                "delegate": key,
                                "model": model,
                                "reason": "paid_capability_unverified",
                            }
                        )
                        continue
                    if not self.budget_approved:
                        attempts.append(
                            {
                                "tier": tier.value,
                                "delegate": key,
                                "model": model,
                                "reason": "paid_not_budget_approved",
                            }
                        )
                        continue
                elif not _zero_price_verified(entry):
                    attempts.append(
                        {
                            "tier": tier.value,
                            "delegate": key,
                            "model": model,
                            "reason": "zero_price_unverified",
                        }
                    )
                    continue
                breaker = self._breaker_for(entry)
                breaker_key = _breaker_key(entry)
                if not breaker.allows(breaker_key):
                    attempts.append(
                        {
                            "tier": tier.value,
                            "delegate": key,
                            "model": model,
                            "reason": "circuit_open",
                        }
                    )
                    continue
                scheduler = self._scheduler_for(tier, index, entry)
                if scheduler is not None:
                    decision = scheduler.try_acquire(
                        classification.est_input_tokens,
                        deadline_seconds=classification.deadline_seconds,
                    )
                    if not decision.acquired and decision.reason == "quota_wait_within_deadline" and self._wait_for_quota:
                        self._sleeper(decision.wait_seconds)
                        if classification.deadline_seconds is not None:
                            remaining = classification.deadline_seconds - (
                                self._clock() - dispatch_started_at
                            )
                        else:
                            remaining = None
                        if remaining is not None and remaining <= 0:
                            decision = QuotaDecision(
                                False, "quota_deadline_exceeded_after_wait", 0.0
                            )
                        else:
                            decision = scheduler.try_acquire(
                                classification.est_input_tokens,
                                deadline_seconds=remaining,
                            )
                    if not decision.acquired:
                        breaker.release_probe(breaker_key)
                        attempts.append(
                            {
                                "tier": tier.value,
                                "delegate": key,
                                "model": model,
                                "reason": decision.reason,
                                "wait_seconds": decision.wait_seconds,
                            }
                        )
                        continue
                attempt_request = request
                if route is not None and route != request.route:
                    attempt_request = request.model_copy(update={"route": route})
                pending_no_fallback: dict[str, object] | None = None
                emitted = False
                stream = delegate_stream_chunks(entry.adapter, attempt_request)
                try:
                    for chunk in stream:
                        if chunk.response is None:
                            emitted = True
                            yield chunk
                            continue
                        response = GatewayResponse.model_validate(chunk.response)
                        if response.request_id != request.request_id:
                            breaker.record_failure(breaker_key, retryable=False)
                            raise TierRouterError(
                                "tier delegate returned a response for another request",
                                reason="delegate_response_mismatch",
                                attempt_metadata=tuple(attempts),
                            )
                        breaker.record_success(breaker_key)
                        enriched = self._enrich(
                            response, classification, tier=tier, attempts=tuple(attempts)
                        )
                        yield chunk.model_copy(update={"response": enriched})
                        return
                    # Iterator exhausted without a terminal chunk.
                    breaker.record_failure(breaker_key, retryable=False)
                    failure: dict[str, object] = {
                        "tier": tier.value,
                        "delegate": key,
                        "model": model,
                        "reason": "delegate_failed",
                        "error_type": "StreamTruncated",
                    }
                    if emitted:
                        raise TierRouterError(
                            "tier delegate stream ended without a terminal chunk",
                            reason="delegate_stream_truncated",
                            failure_metadata=failure,
                            attempt_metadata=tuple(attempts),
                        )
                    attempts.append(failure)
                    provider_failures.append(failure)
                except TierRouterError:
                    raise
                except Exception as exc:
                    breaker.record_failure(breaker_key, retryable=_is_retryable(exc))
                    if emitted:
                        raise TierRouterError(
                            "tier delegate stream failed after partial output",
                            reason="delegate_failed",
                            failure_metadata={
                                "error_type": "delegate_failed",
                                "tier": tier.value,
                                "delegate": key,
                                "model": model,
                            },
                            attempt_metadata=tuple(attempts),
                        ) from None
                    failure = {
                        "tier": tier.value,
                        "delegate": key,
                        "model": model,
                        "reason": "delegate_failed",
                        "error_type": type(exc).__name__,
                    }
                    metadata = getattr(exc, "failure_metadata", None)
                    if isinstance(metadata, Mapping):
                        for field_name in ("error_type", "http_status"):
                            value = metadata.get(field_name)
                            if isinstance(value, (str, int)) and not isinstance(value, bool):
                                failure[field_name] = value
                    attempts.append(failure)
                    provider_failures.append(failure)
                    if getattr(exc, "no_cross_provider_fallback", False):
                        pending_no_fallback = failure
                finally:
                    close = getattr(stream, "close", None)
                    if callable(close):
                        close()
                if pending_no_fallback is not None:
                    raise TierRouterError(
                        "tier delegate failed with fallback disabled",
                        reason="delegate_failed_no_fallback",
                        failure_metadata=pending_no_fallback,
                        attempt_metadata=tuple(attempts),
                    )
            if provider_failures and entries:
                raise TierRouterError(
                    "tier delegate failed; refusing tier escalation",
                    reason="delegate_failed",
                    failure_metadata={
                        "error_type": "delegate_failed",
                        "tier": tier.value,
                        "failures": tuple(provider_failures),
                    },
                    attempt_metadata=tuple(attempts),
                )
        reason = "no_eligible_delegate"
        if attempts and all(item.get("reason") == "privacy_restricted" for item in attempts):
            reason = "privacy_restricted"
        elif attempts and all(item.get("reason") == "paid_not_budget_approved" for item in attempts):
            reason = "paid_not_budget_approved"
        elif attempts and all(item.get("reason") == "zero_price_unverified" for item in attempts):
            reason = "zero_price_unverified"
        elif attempts and all(
            item.get("reason") == "paid_capability_unverified" for item in attempts
        ):
            reason = "paid_capability_unverified"
        raise TierRouterError(
            "no eligible tier delegate is available",
            reason=reason,
            failure_metadata={
                "error_type": reason,
                "tier": classification.min_tier.value,
                "privacy_class": classification.privacy_class,
                "attempts": tuple(attempts),
            },
            attempt_metadata=tuple(attempts),
        )


__all__ = [
    "CAPABLE_TASK_CATEGORIES",
    "GEMINI_FLASH_QUOTA",
    "GEMMA31_QUOTA",
    "LOCAL_TASK_CATEGORIES",
    "OPENROUTER_FREE_QUOTA",
    "PAID_TIERS",
    "LocalHandler",
    "QuotaDecision",
    "QuotaScheduler",
    "RequestClassification",
    "RouteQuotaConfig",
    "TierLevel",
    "TierRoute",
    "TierRouter",
    "TierRouterError",
    "classify_request",
    "estimate_input_tokens",
]
