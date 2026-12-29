"""Free-first routing and resource-aware scheduling inside the canonical gateway.

This module is *not* a competing gateway.  ``FreeFirstGatewayAdapter`` is a
``ModelGatewayPort`` that a ``RouteProfile`` with ``preference="free_first"``
admits through ``PolicyGateway`` exactly like any other remote adapter.  It
only changes *which verified-free model* a request is dispatched to:

* candidates are the configured pinned model, then an explicitly
  configured router alias (only when ``router_model``/chain names it),
  then an explicit free-model fallback chain (default: the two
  structured-capable zero-price ids ``nvidia/nemotron-3.5-super-vl:free``,
  ``liquid/lfm-3-1.7b:free`` — the former ``meta/muse-ember-1.1:free``
  primary was retired upstream, HTTP 404, and removed; its paid slug is
  never substituted — revalidated against the live catalogue at call
  time).  The
  ``openrouter/free`` router alias is never a default candidate: when
  explicitly configured, its resolved model must still verify
  post-dispatch (see ``_response_cost_verdict``);
* a candidate is dispatched only when the model catalogue (injected or
  fetched via the existing OpenAI-compatible transport ``GET /models``,
  TTL-cached in-process with an optional file cache) shows **every**
  pricing field (prompt/completion/image/reasoning/cache*/…) at exactly
  zero, and — when the catalogue reports ``supported_parameters`` — the
  capability the invocation mode needs (``structured_outputs``/``tools``);
* there is no paid fallback path: when no verified-free candidate can serve
  the request the adapter raises :class:`FreeRouteError` (fail closed);
* scheduling matches the observed free-pool failure mode (per-model
  admission 429s recovering after 180–490 s, not account quota at
  1000/day): concurrency 1 in-flight, a 10/min global token bucket
  (configurable), per-model circuit breaking, ``Retry-After`` honoured
  uncapped (bounded only by the overall deadline; seconds *and*
  HTTP-date), otherwise 60 s → 180 s → 490 s backoff steps with jitter,
  bounded retries across free candidates only, and a shared file-backed
  daily request budget (default 200/day, configurable).
* a ``blank_content`` failure whose ``finish_reason`` is ``length``
  (reasoning consumed the output-token cap) rotates to the next verified
  free candidate instead of terminating; other blank/non-retryable
  failures stay terminal and fail closed;
* a provider-resolved dated snapshot id (``<base>-YYYYMMDD[:tag]`` with a
  real calendar date) is accepted only with explicit zero cost evidence
  when its normalized undated id is catalogue-verified free and the dated
  id itself has no priced catalogue entry; breaker accounting keys on
  the normalized id.

Invocation modes (structured output, tool, and TEXT) are untouched: the
adapter forwards the aligned request (with single-attempt generation
budget, so retry ownership stays with this scheduler) to a per-model
delegate adapter built by ``adapter_factory`` (or a plain ``transport``),
so every existing capability/admission check in those delegates applies.

Recording: when a ``GatewayRecorder`` is injected here (standalone use) the
adapter records every attempt itself; behind ``PolicyGateway`` the gateway
records from ``attempt_metadata`` instead.  Pass a recorder to only one.
"""

from __future__ import annotations

import copy
import json
import os
import random
import re
import threading
import time
from collections.abc import Callable, Iterator, Mapping, Sequence
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from math import isfinite
from pathlib import Path
from time import perf_counter_ns

try:  # POSIX file locking for the shared daily-budget counter.
    import fcntl
except ImportError:  # pragma: no cover - non-POSIX platforms
    fcntl = None  # type: ignore[assignment]

from advisorai.ports import (
    GatewayChunk,
    GatewayInvocationMode,
    GatewayRequest,
    GatewayResponse,
    GatewayRoute,
    ModelGatewayPort,
)

from .adapters import TypedGatewayAdapter
from .core import GatewayAttempt, GatewayFailure, GatewayRecorder, delegate_stream_chunks

FREE_ROUTER_MODEL = "openrouter/free"
#: Default explicit chain (all pricing-zero, structured-capable at diagnosis
#: time; still re-verified against the live catalogue on every call).
DEFAULT_FREE_FALLBACK_MODELS: tuple[str, ...] = (
    "nvidia/nemotron-3.5-super-vl:free",
    "liquid/lfm-3-1.7b:free",
)
DEFAULT_FREE_DAILY_REQUEST_BUDGET = 200
DEFAULT_FREE_REQUESTS_PER_MINUTE = 10.0
DEFAULT_FREE_BACKOFF_STEPS_SECONDS: tuple[float, ...] = (60.0, 180.0, 490.0)
_DEFAULT_CATALOGUE_TTL_SECONDS = 300.0
_MAX_RETRY_AFTER_SECONDS = 86_400.0
_RATELIMIT_HEADERS = {
    "x-ratelimit-limit": "x_ratelimit_limit",
    "x-ratelimit-remaining": "x_ratelimit_remaining",
    "x-ratelimit-reset": "x_ratelimit_reset",
}


class FreeRouteError(GatewayFailure):
    """Fail-closed free-route error: no verified free candidate served.

    Carries the same sanitized ``attempt_metadata``/``failure_metadata``
    shape as ``GatewayTransportError`` so ``PolicyGateway`` records every
    attempt without ever touching raw provider payloads.
    """

    def __init__(
        self,
        message: str,
        *,
        reason: str,
        status_code: int | None = None,
        failure_metadata: Mapping[str, object] | None = None,
        attempt_metadata: Sequence[Mapping[str, object]] = (),
        retryable: bool = False,
    ) -> None:
        super().__init__(message)
        self.reason = reason
        self.status_code = status_code
        self.failure_metadata = dict(failure_metadata or {})
        self.attempt_metadata = tuple(dict(item) for item in attempt_metadata)
        self.retryable = retryable
        # A free-route failure must never cascade into a paid profile.
        self.no_cross_provider_fallback = True


# --------------------------------------------------------------------------
# Catalogue parsing / zero-price verification
# --------------------------------------------------------------------------

Pricing = tuple[float, float, float | None, bool]


def _pricing_number(value: object) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        number = float(value)
    elif isinstance(value, str) and value.strip():
        try:
            number = float(value.strip())
        except ValueError:
            return None
    else:
        return None
    return number if isfinite(number) and number >= 0 else None


def _catalogue_entries(payload: object) -> list[tuple[str, Mapping[str, object]]]:
    if isinstance(payload, Mapping):
        data = payload.get("data")
        if isinstance(data, list):
            return [
                (str(item["id"]), item)
                for item in data
                if isinstance(item, Mapping) and item.get("id")
            ]
        return [(str(model), item) for model, item in payload.items() if isinstance(item, Mapping)]
    if isinstance(payload, list):
        return [
            (str(item["id"]), item)
            for item in payload
            if isinstance(item, Mapping) and item.get("id")
        ]
    return []


def parse_model_catalogue(payload: object) -> dict[str, Pricing]:
    """Parse an OpenAI-compatible ``GET /models`` payload.

    Returns ``model -> (prompt, completion, request, aux_all_zero)`` prices.
    ``aux_all_zero`` is False when any other present pricing field
    (image/reasoning/cache*/audio/…) is nonzero or unparseable — the
    zero-price gate must consider every pricing field, not just
    prompt/completion. Malformed entries are dropped.
    """

    catalogue: dict[str, Pricing] = {}
    for model, entry in _catalogue_entries(payload):
        pricing = entry.get("pricing")
        if not isinstance(pricing, Mapping):
            continue
        prompt = _pricing_number(pricing.get("prompt"))
        completion = _pricing_number(pricing.get("completion"))
        if prompt is None or completion is None:
            continue
        aux_all_zero = True
        for key, value in pricing.items():
            if key in {"prompt", "completion", "request"}:
                continue
            number = _pricing_number(value)
            if number is None or number != 0:
                aux_all_zero = False
        catalogue[model] = (
            prompt,
            completion,
            _pricing_number(pricing.get("request")),
            aux_all_zero,
        )
    return catalogue


def parse_supported_parameters(payload: object) -> dict[str, frozenset[str]]:
    """Parse ``supported_parameters`` per model (absent entry = unknown)."""

    supported: dict[str, frozenset[str]] = {}
    for model, entry in _catalogue_entries(payload):
        raw = entry.get("supported_parameters")
        if isinstance(raw, list):
            supported[model] = frozenset(str(item) for item in raw if isinstance(item, str))
    return supported


def is_verified_free(catalogue: Mapping[str, Pricing], model: str) -> bool:
    """True only when every catalogue pricing field proves zero cost."""

    pricing = catalogue.get(model)
    if pricing is None:
        return False
    prompt, completion, request = pricing[0], pricing[1], pricing[2]
    aux_all_zero = pricing[3] if len(pricing) > 3 else True
    return prompt == 0 and completion == 0 and (request is None or request == 0) and aux_all_zero


_DATED_SNAPSHOT_RE = re.compile(r"^(?P<base>.+)-(?P<date>\d{8})(?P<suffix>:[A-Za-z0-9_-]+)?$")


def _dated_snapshot_base(model: str) -> str | None:
    """Undated base id for a well-formed dated snapshot, else ``None``.

    Well-formed means ``-YYYYMMDD`` naming a real calendar date sits
    immediately before an optional ``:<tag>`` suffix (or the end of the
    id): ``meta/muse-ember-1.1-20261208:free`` normalizes to
    ``meta/muse-ember-1.1:free``.  Malformed dates (wrong digit count,
    impossible calendar dates, trailing segments) return ``None``.
    """
    match = _DATED_SNAPSHOT_RE.match(model)
    if match is None:
        return None
    try:
        datetime.strptime(match["date"], "%Y%m%d")
    except ValueError:
        return None
    base = match["base"]
    if not base or base.endswith("-"):
        return None
    return f"{base}{match['suffix'] or ''}"


def _normalized_model_id(model: str) -> str:
    """Model id used for breaker accounting: dated snapshots fold to base."""
    return _dated_snapshot_base(model) or model


def parse_retry_after(value: object, *, now: datetime | None = None) -> float | None:
    """Parse a ``Retry-After`` value (seconds or HTTP-date), uncapped by 60 s."""

    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        seconds = float(value)
        return min(max(0.0, seconds), _MAX_RETRY_AFTER_SECONDS) if isfinite(seconds) else None
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        seconds = float(value.strip())
        if isfinite(seconds) and seconds >= 0:
            return min(seconds, _MAX_RETRY_AFTER_SECONDS)
    except ValueError:
        pass
    try:
        target = parsedate_to_datetime(value)
        if target.tzinfo is None:
            target = target.replace(tzinfo=UTC)
        reference = now or datetime.now(UTC)
        if reference.tzinfo is None:
            reference = reference.replace(tzinfo=UTC)
        return min(max(0.0, target.timestamp() - reference.timestamp()), _MAX_RETRY_AFTER_SECONDS)
    except (TypeError, ValueError, OverflowError):
        return None


def ratelimit_metadata_from_headers(
    headers: Sequence[tuple[object, object]] | Mapping[str, object] | None,
) -> dict[str, object]:
    """Whitelist numeric ``X-RateLimit-*`` headers into sanitized metadata."""

    if headers is None:
        return {}
    pairs: Sequence[tuple[object, object]] = (
        tuple(headers.items()) if isinstance(headers, Mapping) else headers
    )
    result: dict[str, object] = {}
    for key, value in pairs:
        if not isinstance(key, str):
            continue
        field = _RATELIMIT_HEADERS.get(key.strip().lower())
        if field is None:
            continue
        number = _pricing_number(value.strip() if isinstance(value, str) else value)
        if number is not None:
            result[field] = int(number) if float(number).is_integer() else number
    return result


class ModelCatalogueCache:
    """TTL-cached model catalogue with an optional shared file cache.

    Fail-closed: a fetch failure with no fresh cache raises
    :class:`FreeRouteError` rather than dispatching to unverified models.
    Stale data is never used to verify zero pricing.
    """

    def __init__(
        self,
        fetcher: Callable[[], object],
        *,
        ttl_seconds: float = _DEFAULT_CATALOGUE_TTL_SECONDS,
        file_cache_path: str | Path | None = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        if ttl_seconds <= 0:
            raise ValueError("catalogue TTL must be positive")
        self._fetcher = fetcher
        self._ttl = float(ttl_seconds)
        self._file_cache_path = Path(file_cache_path) if file_cache_path else None
        self._clock = clock
        self._lock = threading.Lock()
        self._cached: dict[str, Pricing] | None = None
        self._cached_at: float | None = None
        self._supported: dict[str, frozenset[str]] = {}

    def get(self) -> dict[str, Pricing]:
        with self._lock:
            now = self._clock()
            if (
                self._cached is not None
                and self._cached_at is not None
                and now - self._cached_at < self._ttl
            ):
                return dict(self._cached)
            file_data = self._read_file_cache(now)
            if file_data is not None:
                self._cached, self._supported, self._cached_at = file_data, self._supported, now
                return dict(file_data)
            try:
                payload = self._fetcher()
            except FreeRouteError:
                raise
            except Exception as exc:
                raise FreeRouteError(
                    "free model catalogue is unavailable", reason="catalogue_unavailable"
                ) from exc
            self._cached = parse_model_catalogue(payload)
            self._supported = parse_supported_parameters(payload)
            self._cached_at = now
            self._write_file_cache(payload, now)
            return dict(self._cached)

    def supported_parameters(self) -> dict[str, frozenset[str]]:
        self.get()
        with self._lock:
            return dict(self._supported)

    def is_free(self, model: str) -> bool:
        return is_verified_free(self.get(), model)

    def _read_file_cache(self, now: float) -> dict[str, Pricing] | None:
        if self._file_cache_path is None:
            return None
        try:
            raw = json.loads(self._file_cache_path.read_text(encoding="utf-8"))
            fetched_at = float(raw["fetched_at"])
            if not isfinite(fetched_at) or fetched_at > now + 60.0:
                return None  # future timestamp beyond clock skew: stale
            if now - fetched_at >= self._ttl:
                return None
            self._supported = parse_supported_parameters(raw["data"])
            catalogue = parse_model_catalogue(raw["data"])
            return catalogue or None
        except Exception:
            return None

    def _write_file_cache(self, payload: object, now: float) -> None:
        if self._file_cache_path is None:
            return
        try:
            self._file_cache_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self._file_cache_path.with_suffix(self._file_cache_path.suffix + ".tmp")
            tmp.write_text(
                json.dumps({"fetched_at": now, "data": payload}, default=str), encoding="utf-8"
            )
            os.replace(tmp, self._file_cache_path)
        except (OSError, TypeError, ValueError):
            return  # In-memory TTL cache still applies; file cache is optional.


# --------------------------------------------------------------------------
# Shared daily budget (file-backed, locked) and global rate limiter
# --------------------------------------------------------------------------


class DailyRequestBudget:
    """Shared daily request counter; fails closed when exhausted/corrupt."""

    def __init__(
        self,
        limit: int = DEFAULT_FREE_DAILY_REQUEST_BUDGET,
        *,
        path: str | Path | None = None,
        wall_clock: Callable[[], datetime] | None = None,
    ) -> None:
        if limit < 1:
            raise ValueError("daily request budget limit must be positive")
        self.limit = int(limit)
        self.path = Path(path) if path else None
        self._wall_clock = wall_clock or (lambda: datetime.now(UTC))
        self._lock = threading.Lock()
        self._memory: dict[str, int] = {}

    def _today(self) -> str:
        now = self._wall_clock()
        if now.tzinfo is None:
            now = now.replace(tzinfo=UTC)
        return now.astimezone(UTC).date().isoformat()

    def count(self) -> int:
        today = self._today()
        if self.path is None:
            with self._lock:
                return self._memory.get(today, 0)
        return int(self._read(today)["count"])  # type: ignore[arg-type]

    def try_acquire(self) -> bool:
        """Consume one request slot. False = budget exhausted (fail closed)."""

        today = self._today()
        if self.path is None:
            with self._lock:
                current = self._memory.get(today, 0)
                if current >= self.limit:
                    return False
                self._memory[today] = current + 1
                return True
        with self._lock:
            return self._acquire_file(today)

    def _read(self, today: str) -> dict[str, object]:
        assert self.path is not None
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {"date": today, "count": 0}
        except (OSError, json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise FreeRouteError(
                "daily request budget store is unreadable", reason="budget_unavailable"
            ) from exc
        if (
            not isinstance(raw, Mapping)
            or not isinstance(raw.get("date"), str)
            or not isinstance(raw.get("count"), int)
            or isinstance(raw.get("count"), bool)
            or raw["count"] < 0
        ):
            raise FreeRouteError(
                "daily request budget store is corrupt", reason="budget_unavailable"
            )
        if raw["date"] != today:
            return {"date": today, "count": 0}
        return {"date": today, "count": int(raw["count"])}

    def _acquire_file(self, today: str) -> bool:
        assert self.path is not None
        self.path.parent.mkdir(parents=True, exist_ok=True)
        lock_path = self.path.with_name(self.path.name + ".lock")
        lock_handle = lock_path.open("a+")
        try:
            if fcntl is not None:
                fcntl.flock(lock_handle.fileno(), fcntl.LOCK_EX)
            state = self._read(today)
            if int(state["count"]) >= self.limit:  # type: ignore[arg-type]
                return False
            state["count"] = int(state["count"]) + 1  # type: ignore[arg-type]
            tmp = self.path.with_suffix(self.path.suffix + ".tmp")
            tmp.write_text(json.dumps(state), encoding="utf-8")
            os.replace(tmp, self.path)
            return True
        finally:
            if fcntl is not None:
                fcntl.flock(lock_handle.fileno(), fcntl.LOCK_UN)
            lock_handle.close()


class TokenBucketRateLimiter:
    """Global sustained-rate limiter (token bucket, configurable burst)."""

    def __init__(
        self,
        requests_per_minute: float | None = DEFAULT_FREE_REQUESTS_PER_MINUTE,
        *,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if requests_per_minute is not None and requests_per_minute <= 0:
            raise ValueError("requests_per_minute must be positive or None")
        self.requests_per_minute = requests_per_minute
        self._clock = clock
        self._lock = threading.Lock()
        self._tokens = float(requests_per_minute) if requests_per_minute else 0.0
        self._updated_at = self._clock()

    def _refill(self) -> None:
        if self.requests_per_minute is None:
            return
        now = self._clock()
        elapsed = max(0.0, now - self._updated_at)
        capacity = float(self.requests_per_minute)
        self._tokens = min(capacity, self._tokens + elapsed * capacity / 60.0)
        self._updated_at = now

    def wait_seconds(self) -> float:
        if self.requests_per_minute is None:
            return 0.0
        with self._lock:
            self._refill()
            if self._tokens >= 1.0:
                return 0.0
            return (1.0 - self._tokens) * 60.0 / float(self.requests_per_minute)

    def try_acquire(self) -> bool:
        if self.requests_per_minute is None:
            return True
        with self._lock:
            self._refill()
            if self._tokens < 1.0:
                return False
            self._tokens -= 1.0
            return True


# --------------------------------------------------------------------------
# Per-model circuit breaker
# --------------------------------------------------------------------------


class _BreakerState:
    __slots__ = ("consecutive_failures", "opened_at", "probe_inflight")

    def __init__(self) -> None:
        self.consecutive_failures = 0
        self.opened_at: float | None = None
        self.probe_inflight = False


class PerModelCircuitBreaker:
    """Open after N consecutive retryable failures; half-open probe closes."""

    def __init__(
        self,
        failure_threshold: int = 3,
        *,
        cooldown_seconds: float = 60.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if failure_threshold < 1:
            raise ValueError("circuit breaker failure threshold must be positive")
        if cooldown_seconds <= 0:
            raise ValueError("circuit breaker cooldown must be positive")
        self.failure_threshold = int(failure_threshold)
        self.cooldown_seconds = float(cooldown_seconds)
        self._clock = clock
        self._lock = threading.Lock()
        self._states: dict[str, _BreakerState] = {}

    def allows(self, model_key: str) -> bool:
        with self._lock:
            state = self._states.setdefault(model_key, _BreakerState())
            if state.opened_at is None:
                return True
            if state.probe_inflight:
                return False
            if self._clock() - state.opened_at >= self.cooldown_seconds:
                state.probe_inflight = True  # half-open: single probe
                return True
            return False

    def is_open(self, model_key: str) -> bool:
        with self._lock:
            state = self._states.get(model_key)
            return bool(
                state
                and state.opened_at is not None
                and not state.probe_inflight
                and self._clock() - state.opened_at < self.cooldown_seconds
            )

    def probe_inflight(self, model_key: str) -> bool:
        with self._lock:
            state = self._states.get(model_key)
            return bool(state and state.probe_inflight)

    def release_probe(self, model_key: str) -> None:
        """Release a claimed half-open probe without recording an outcome."""

        with self._lock:
            state = self._states.get(model_key)
            if state is not None:
                state.probe_inflight = False

    def record_success(self, model_key: str) -> None:
        with self._lock:
            self._states[model_key] = _BreakerState()

    def record_failure(self, model_key: str, *, retryable: bool) -> None:
        with self._lock:
            state = self._states.setdefault(model_key, _BreakerState())
            was_probe = state.probe_inflight
            state.probe_inflight = False  # never wedge a half-open probe
            if not retryable:
                if was_probe:
                    # Model responded (non-capacity failure): close breaker.
                    self._states[model_key] = _BreakerState()
                return
            state.consecutive_failures += 1
            if was_probe or state.consecutive_failures >= self.failure_threshold:
                state.opened_at = self._clock()


# --------------------------------------------------------------------------
# Error classification helpers
# --------------------------------------------------------------------------


def _status_of(exc: BaseException) -> int | None:
    status = getattr(exc, "status_code", None)
    if isinstance(status, int) and not isinstance(status, bool):
        return status
    metadata = getattr(exc, "failure_metadata", None)
    if isinstance(metadata, Mapping):
        for key in ("http_status", "status_code"):
            value = metadata.get(key)
            if isinstance(value, int) and not isinstance(value, bool):
                return value
    return None


def _retry_after_of(exc: BaseException, *, now: datetime) -> float | None:
    metadata = getattr(exc, "failure_metadata", None)
    if isinstance(metadata, Mapping):
        for key in ("retry_after_seconds", "retry_after"):
            parsed = parse_retry_after(metadata.get(key), now=now)
            if parsed is not None:
                return parsed
    headers = getattr(exc, "response_headers", None)
    if headers is not None:
        pairs = tuple(headers.items()) if isinstance(headers, Mapping) else headers
        if isinstance(pairs, Sequence) and not isinstance(pairs, (str, bytes)):
            for key, value in pairs:
                if isinstance(key, str) and key.lower() == "retry-after":
                    return parse_retry_after(value, now=now)
    return None


def _whitelisted_failure_fields(exc: BaseException) -> dict[str, object]:
    """Sanitized provider/rate-limit fields safe for durable metadata."""

    result: dict[str, object] = {}
    metadata = getattr(exc, "failure_metadata", None)
    if isinstance(metadata, Mapping):
        for key in (
            "provider_code",
            "provider_name",
            "limit_source",
            "finish_reason",
            "reasoning_tokens",
            "x_ratelimit_limit",
            "x_ratelimit_remaining",
            "x_ratelimit_reset",
        ):
            value = metadata.get(key)
            if isinstance(value, (str, int, float)) and not isinstance(value, bool):
                result[key] = value
    headers = getattr(exc, "response_headers", None)
    if headers is not None:
        pairs = headers.items() if isinstance(headers, Mapping) else headers
        if isinstance(pairs, Sequence) and not isinstance(pairs, (str, bytes)):
            result.update(ratelimit_metadata_from_headers(pairs))
    return result


def _is_retryable_status(status: int | None, exc: BaseException) -> bool:
    if status is not None:
        return status == 429 or status >= 500
    return bool(getattr(exc, "retryable", False) or getattr(exc, "retriable", False))


def _failure_metadata_str(exc: BaseException, key: str) -> str | None:
    metadata = getattr(exc, "failure_metadata", None)
    if isinstance(metadata, Mapping):
        value = metadata.get(key)
        if isinstance(value, str) and value:
            return value
    return None


def _is_blank_content_length(exc: BaseException) -> bool:
    """Blank content because reasoning exhausted the output cap.

    Defined narrowly: ``error_type == "blank_content"`` *and*
    ``finish_reason == "length"``.  That is model-specific capacity
    exhaustion (the same request may succeed on another candidate, or on
    this one with a larger output budget), so rotation is retryable.
    Blank content with any other or absent finish reason is a malformed
    provider response and stays terminal, like auth/paid failures.
    """
    return (
        _failure_metadata_str(exc, "error_type") == "blank_content"
        and _failure_metadata_str(exc, "finish_reason") == "length"
    )


def _required_capability(mode: GatewayInvocationMode) -> str | None:
    if mode is GatewayInvocationMode.STRUCTURED_OUTPUT:
        return "structured_outputs"
    if mode in {GatewayInvocationMode.TOOL_OPTIONAL, GatewayInvocationMode.TOOL_REQUIRED}:
        return "tools"
    return None


# --------------------------------------------------------------------------
# Free-first adapter
# --------------------------------------------------------------------------


class FreeFirstGatewayAdapter:
    """ModelGatewayPort rotating only across catalogue-verified free models."""

    is_remote = True
    # TierRouter attestation: this adapter dispatches only to
    # catalogue-verified zero-price models (enforced per call) and never bills.
    zero_price_verified = True
    paid_capability = False

    def __init__(
        self,
        *,
        route: GatewayRoute,
        name: str = "free_first",
        adapter_factory: Callable[[GatewayRoute], ModelGatewayPort] | None = None,
        transport: Callable[[GatewayRequest], Mapping[str, object]] | None = None,
        catalogue: Callable[[], object] | Mapping[str, object] | ModelCatalogueCache | None = None,
        candidate_models: Sequence[str] | None = None,
        pinned_model: str | None = None,
        router_model: str | None = None,
        daily_budget: DailyRequestBudget | None = None,
        daily_budget_limit: int = DEFAULT_FREE_DAILY_REQUEST_BUDGET,
        daily_budget_path: str | Path | None = None,
        max_retries: int = 2,
        breaker_threshold: int = 3,
        breaker_cooldown_seconds: float = 180.0,
        requests_per_minute: float | None = DEFAULT_FREE_REQUESTS_PER_MINUTE,
        max_concurrency: int = 1,
        backoff_steps_seconds: Sequence[float] = DEFAULT_FREE_BACKOFF_STEPS_SECONDS,
        overall_deadline_seconds: float | None = None,
        catalogue_ttl_seconds: float = _DEFAULT_CATALOGUE_TTL_SECONDS,
        catalogue_file_cache_path: str | Path | None = None,
        clock: Callable[[], float] = time.monotonic,
        wall_clock: Callable[[], datetime] | None = None,
        sleeper: Callable[[float], None] = time.sleep,
        jitter: Callable[[float], float] | None = None,
        recorder: GatewayRecorder | None = None,
    ) -> None:
        if (adapter_factory is None) == (transport is None):
            raise ValueError("free-first adapter requires exactly one of adapter_factory/transport")
        if catalogue is None:
            raise ValueError("free-first adapter requires a model catalogue source")
        if not 0 <= max_retries <= 10:
            raise ValueError("free-first max_retries must be between 0 and 10")
        if max_concurrency < 1:
            raise ValueError("free-first max_concurrency must be at least 1")
        steps = tuple(float(step) for step in backoff_steps_seconds)
        if not steps or any(step < 0 or not isfinite(step) for step in steps):
            raise ValueError("free-first backoff steps must be finite and non-negative")
        chain = tuple(
            str(model).strip()
            for model in (
                DEFAULT_FREE_FALLBACK_MODELS if candidate_models is None else candidate_models
            )
        )
        if any(not model for model in chain) or len(chain) != len(set(chain)):
            raise ValueError("free-first candidate models must be unique and non-blank")
        self.name = name
        self.route = route
        self._transport = transport
        self._adapter_factory = adapter_factory
        self.pinned_model = (pinned_model or route.model).strip()
        if not self.pinned_model or (router_model is not None and not router_model.strip()):
            raise ValueError("free-first pinned/router models cannot be blank")
        self.router_model = router_model.strip() if router_model is not None else None
        self.candidate_models = chain
        self.max_retries = int(max_retries)
        self.max_concurrency = int(max_concurrency)
        self.backoff_steps_seconds = steps
        self.overall_deadline_seconds = overall_deadline_seconds
        self._clock = clock
        self._wall_clock = wall_clock or (lambda: datetime.now(UTC))
        self._sleeper = sleeper
        self._jitter = jitter or (lambda maximum: random.uniform(0, maximum))
        self.recorder = recorder
        self._inflight = threading.BoundedSemaphore(int(max_concurrency))
        if isinstance(catalogue, ModelCatalogueCache):
            self.catalogue_cache = catalogue
        elif isinstance(catalogue, Mapping):
            snapshot = catalogue
            self.catalogue_cache = ModelCatalogueCache(
                lambda: snapshot, ttl_seconds=catalogue_ttl_seconds
            )
        else:
            self.catalogue_cache = ModelCatalogueCache(
                catalogue,
                ttl_seconds=catalogue_ttl_seconds,
                file_cache_path=catalogue_file_cache_path,
            )
        self.daily_budget = daily_budget or DailyRequestBudget(
            daily_budget_limit, path=daily_budget_path, wall_clock=self._wall_clock
        )
        self.rate_limiter = TokenBucketRateLimiter(requests_per_minute, clock=clock)
        self.circuit_breaker = PerModelCircuitBreaker(
            breaker_threshold, cooldown_seconds=breaker_cooldown_seconds, clock=clock
        )
        self._adapter_cache: dict[str, ModelGatewayPort] = {}
        self._tool_streaming_probe: bool | None = None

    @property
    def supports_tool_streaming(self) -> bool:
        """True only when the factory-built delegates attest tool streaming.

        Transport-based delegates are plain ``TypedGatewayAdapter``s (no
        attestation) and stay buffered at callers. The probe builds one
        delegate for the template route (no dispatch) and caches the
        verdict; any probe failure fails closed to buffered.
        """
        if getattr(self, "_tool_streaming_probe", None) is not None:
            return self._tool_streaming_probe
        if self._adapter_factory is None:
            self._tool_streaming_probe = False
            return False
        try:
            probe = self._adapter_factory(self.route)
        except Exception:
            self._tool_streaming_probe = False
            return False
        self._tool_streaming_probe = (
            getattr(probe, "supports_tool_streaming", False) is True
        )
        return self._tool_streaming_probe

    def with_candidate_chain(self, models: Sequence[str]) -> FreeFirstGatewayAdapter:
        """Shallow copy with a replaced fallback chain (shared scheduler state)."""

        clone = copy.copy(self)
        chain = tuple(str(model).strip() for model in models)
        if any(not model for model in chain) or len(chain) != len(set(chain)):
            raise ValueError("free-first candidate models must be unique and non-blank")
        clone.candidate_models = chain
        return clone

    def candidate_model_list(self, *, pinned_model: str | None = None) -> tuple[str, ...]:
        ordered = [
            pinned_model or self.pinned_model,
            *([self.router_model] if self.router_model else []),
            *self.candidate_models,
        ]
        result: list[str] = []
        for model in ordered:
            name = model.strip()
            if name and name not in result:
                result.append(name)
        return tuple(result)

    def _is_alias_model(self, model: str) -> bool:
        return model == FREE_ROUTER_MODEL or (
            self.router_model is not None and model == self.router_model
        )

    def _response_cost_verdict(
        self,
        response: GatewayResponse,
        *,
        candidate: str,
        catalogue: Mapping[str, Pricing],
    ) -> tuple[bool, str]:
        """Zero-cost evidence for a dispatched response (fail closed).

        Accept requires no present cost > 0 and either explicit zero cost
        fields present in the response, or a catalogue-verified candidate
        whose model matches the response model.  An alias/resolved model
        different from the candidate requires BOTH: resolved model in the
        zero-price catalogue AND explicit zero cost present.  A dated
        snapshot (``<base>-YYYYMMDD[:tag]``) of a zero-price catalogue id
        also passes with explicit zero cost, unless the dated id itself
        has a priced catalogue entry; malformed dates never pass.
        """

        # expected_cost_usd is deliberately excluded: adapters derive it
        # from estimated cost, so it would mask genuinely absent cost fields.
        present = [
            value
            for value in (
                response.billed_cost_usd,
                response.input_price_per_million,
                response.output_price_per_million,
                response.request_price_usd,
            )
            if value is not None
        ]
        if any(value > 0 for value in present) or response.estimated_cost_usd > 0:
            return False, "paid_present"
        explicit_zero = bool(present) and all(value == 0 for value in present)
        resolved = response.actual_model or response.route.model
        if (
            not self._is_alias_model(candidate)
            and resolved == candidate
            and response.route.model == candidate
        ):
            if explicit_zero:
                return True, "explicit_zero"
            if is_verified_free(catalogue, candidate):
                return True, "catalogue_match"
            return False, "unverified"
        # Alias / provider-resolved candidates never accept catalogue_match
        # on the candidate alone: explicit zero cost AND a catalogue-verified
        # resolved model are both required.  A dated snapshot of a verified
        # free model also passes when the dated id itself has no priced
        # catalogue entry (providers resolve undated ids to dated snapshots
        # the catalogue does not list); a priced dated entry never passes,
        # even when its undated base is free.
        if not explicit_zero:
            return False, "absent_cost"
        if is_verified_free(catalogue, resolved):
            return True, "alias_resolved_zero"
        normalized = _dated_snapshot_base(resolved)
        if normalized is not None:
            if resolved in catalogue:
                return False, "dated_snapshot_priced"
            if is_verified_free(catalogue, normalized):
                return True, "alias_dated_resolved_zero"
        return False, "alias_unverified"

    def _delegate(self, candidate_route: GatewayRoute) -> ModelGatewayPort:
        if self._adapter_factory is not None:
            return self._adapter_factory(candidate_route)
        cached = self._adapter_cache.get(candidate_route.model)
        if cached is None:
            assert self._transport is not None
            cached = TypedGatewayAdapter(
                self.name, candidate_route, self._transport, is_remote=True
            )
            self._adapter_cache[candidate_route.model] = cached
        return cached

    def _record_attempt(
        self,
        *,
        request: GatewayRequest,
        route: GatewayRoute,
        succeeded: bool,
        latency_ms: int,
        error: str | None,
        attempt_number: int,
        fallback_reason: str | None,
        finish_reason: str | None,
        failure_metadata: Mapping[str, object] | None = None,
        response: GatewayResponse | None = None,
    ) -> None:
        """Record through the standalone recorder when one was injected.

        Behind ``PolicyGateway`` the gateway records from
        ``attempt_metadata`` instead; pass a recorder to only one of the two.
        """

        if self.recorder is None:
            return
        metadata = dict(failure_metadata or {})
        if finish_reason:
            metadata.setdefault("finish_reason", finish_reason)
        if fallback_reason:
            metadata.setdefault("fallback_reason", fallback_reason)
        attempt = GatewayAttempt(
            adapter=self.name,
            route=route,
            succeeded=succeeded,
            latency_ms=latency_ms,
            error=error,
            profile_id=self.name,
            attempt_number=attempt_number,
            provider_attempt_number=1,
            failure_metadata=metadata,
            finish_reason=finish_reason,
            fallback_reason=fallback_reason,
        )
        self.recorder.record(attempt)
        self.recorder.record_call(request, attempt, response)

    def _retry_delay(self, *, attempts_used: int, retry_after: float | None) -> float:
        index = min(max(0, attempts_used - 1), len(self.backoff_steps_seconds) - 1)
        step = self.backoff_steps_seconds[index]
        delay = step + max(0.0, float(self._jitter(step * 0.25)))
        if retry_after is not None:
            # Honoured uncapped (bounded only by the overall deadline).
            delay = max(delay, float(retry_after))
        return delay

    def complete(self, request: GatewayRequest) -> GatewayResponse:
        candidates = self.candidate_model_list()
        catalogue = self.catalogue_cache.get()  # raises FreeRouteError, fail closed
        supported = self.catalogue_cache.supported_parameters()
        required = _required_capability(request.invocation_mode)

        def verified(model: str) -> bool:
            if not is_verified_free(catalogue, model):
                return False
            params = supported.get(model)
            return params is None or required is None or required in params

        verified_models = tuple(m for m in candidates if verified(m))
        attempts: list[dict[str, object]] = []
        if not verified_models:
            metadata: dict[str, object] = {
                "error_type": "no_verified_free_candidate",
                "candidate_models": candidates,
                "verified_free_models": (),
            }
            raise FreeRouteError(
                "no verified free model candidate is available",
                reason="no_verified_free_candidate",
                failure_metadata=metadata,
                attempt_metadata=(metadata,),
            )
        budget_seconds = (
            self.overall_deadline_seconds
            if self.overall_deadline_seconds is not None
            else request.generation_budget.timeout_seconds
        )
        deadline = self._clock() + float(budget_seconds)
        dispatches = 0
        last_reason = "no_verified_free_candidate"
        last_status: int | None = None

        for model in verified_models:
            if dispatches > self.max_retries:
                break
            remaining_before = deadline - self._clock()
            if remaining_before <= 0:
                last_reason = "deadline_exhausted"
                break
            model_key = f"{self.route.gateway}/{_normalized_model_id(model)}"
            candidate_route = self.route.model_copy(update={"model": model})
            # Single-attempt delegate budget bounded by the overall
            # deadline: this scheduler owns retries.
            single_budget = request.generation_budget.model_copy(update={"maximum_attempts": 1})
            candidate_request = request.model_copy(
                update={"route": candidate_route, "generation_budget": single_budget}
            )
            if not self.circuit_breaker.allows(model_key):
                metadata = {
                    "error_type": "circuit_open",
                    "model": model,
                    "provider": candidate_route.provider,
                    "gateway": candidate_route.gateway,
                    "attempt_index": dispatches,
                    "fallback_reason": "circuit_open",
                }
                attempts.append(metadata)
                last_reason = "circuit_open"
                self._record_attempt(
                    request=candidate_request,
                    route=candidate_route,
                    succeeded=False,
                    latency_ms=0,
                    error="FreeRouteError: circuit_open",
                    attempt_number=len(attempts) - 1,
                    fallback_reason="circuit_open",
                    finish_reason=None,
                    failure_metadata=metadata,
                )
                continue
            if not self.daily_budget.try_acquire():
                metadata = {
                    "error_type": "daily_budget_exhausted",
                    "model": model,
                    "provider": candidate_route.provider,
                    "gateway": candidate_route.gateway,
                    "attempt_index": dispatches,
                    "fallback_reason": "daily_budget_exhausted",
                    "daily_limit": self.daily_budget.limit,
                }
                attempts.append(metadata)
                self.circuit_breaker.release_probe(model_key)
                raise FreeRouteError(
                    "free daily request budget exhausted",
                    reason="daily_budget_exhausted",
                    failure_metadata=metadata,
                    attempt_metadata=tuple(attempts),
                )
            wait = self.rate_limiter.wait_seconds()
            remaining = deadline - self._clock()
            if wait > 0 and wait >= remaining:
                self.circuit_breaker.release_probe(model_key)
                raise FreeRouteError(
                    "free route global rate limit cannot be satisfied before deadline",
                    reason="rate_limit_exhausted",
                    attempt_metadata=tuple(attempts),
                )
            if wait > 0:
                self._sleeper(wait)
            if not self.rate_limiter.try_acquire():
                self.circuit_breaker.release_probe(model_key)
                raise FreeRouteError(
                    "free route global rate limit exhausted",
                    reason="rate_limit_exhausted",
                    attempt_metadata=tuple(attempts),
                )
            if not self._inflight.acquire(
                blocking=True, timeout=max(0.0, deadline - self._clock())
            ):
                self.circuit_breaker.release_probe(model_key)
                raise FreeRouteError(
                    "free route concurrency limit reached before deadline",
                    reason="concurrency_limit",
                    attempt_metadata=tuple(attempts),
                )

            remaining_dispatch = deadline - self._clock()
            if remaining_dispatch <= 0:
                self._inflight.release()
                self.circuit_breaker.release_probe(model_key)
                raise FreeRouteError(
                    "free model deadline exhausted before dispatch",
                    reason="deadline_exhausted",
                    attempt_metadata=tuple(attempts),
                )
            dispatch_budget = candidate_request.generation_budget.model_copy(
                update={
                    "timeout_seconds": min(
                        candidate_request.generation_budget.timeout_seconds,
                        remaining_dispatch,
                    )
                }
            )
            dispatch_request = candidate_request.model_copy(
                update={"generation_budget": dispatch_budget}
            )

            started = perf_counter_ns()
            try:
                response = self._delegate(candidate_route).complete(dispatch_request)
            except Exception as exc:
                latency = max(0, (perf_counter_ns() - started) // 1_000_000)
                dispatches += 1
                status = _status_of(exc)
                # blank_content/length is model-specific reasoning-cap
                # exhaustion: rotate like a 429.  Every other non-retryable
                # failure (auth, paid, malformed blank) stays terminal.
                blank_length = _is_blank_content_length(exc)
                retryable = _is_retryable_status(status, exc) or blank_length
                retry_after = _retry_after_of(exc, now=self._wall_clock())
                reason_token = (
                    f"http_{status}"
                    if status is not None
                    else ("blank_content_length" if blank_length else "transport_error")
                )
                for item in getattr(exc, "attempt_metadata", ()) or ():
                    if isinstance(item, Mapping):
                        attempts.append(dict(item))
                metadata = {
                    "error_type": reason_token,
                    "model": model,
                    "provider": candidate_route.provider,
                    "gateway": candidate_route.gateway,
                    "http_status": status,
                    "attempt_index": dispatches - 1,
                    "fallback_reason": reason_token,
                    "retry_after_seconds": retry_after,
                    **_whitelisted_failure_fields(exc),
                }
                metadata = {k: v for k, v in metadata.items() if v is not None}
                attempts.append(metadata)
                self.circuit_breaker.record_failure(model_key, retryable=retryable)
                self._record_attempt(
                    request=candidate_request,
                    route=candidate_route,
                    succeeded=False,
                    latency_ms=latency,
                    error=f"{type(exc).__name__}: provider failure",
                    attempt_number=dispatches - 1,
                    fallback_reason=reason_token,
                    finish_reason=_failure_metadata_str(exc, "finish_reason"),
                    failure_metadata=metadata,
                )
                last_reason, last_status = reason_token, status
                if not retryable:
                    raise FreeRouteError(
                        "free model request failed without retry",
                        reason=reason_token,
                        status_code=status,
                        failure_metadata=metadata,
                        attempt_metadata=tuple(attempts),
                    ) from exc
                if dispatches > self.max_retries or model == verified_models[-1]:
                    break
                delay = self._retry_delay(attempts_used=dispatches, retry_after=retry_after)
                if delay >= deadline - self._clock():
                    last_reason = "deadline_exhausted"
                    break
                if delay > 0:
                    self._sleeper(delay)
                continue
            finally:
                self._inflight.release()
                self.circuit_breaker.release_probe(model_key)

            latency = max(0, (perf_counter_ns() - started) // 1_000_000)
            dispatches += 1
            if response.request_id != request.request_id:
                metadata = {
                    "error_type": "response_request_mismatch",
                    "model": model,
                    "provider": candidate_route.provider,
                    "gateway": candidate_route.gateway,
                    "attempt_index": dispatches - 1,
                    "fallback_reason": "response_request_mismatch",
                }
                attempts.append(metadata)
                self._record_attempt(
                    request=candidate_request,
                    route=candidate_route,
                    succeeded=False,
                    latency_ms=latency,
                    error="FreeRouteError: response_request_mismatch",
                    attempt_number=dispatches - 1,
                    fallback_reason="response_request_mismatch",
                    finish_reason=None,
                    failure_metadata=metadata,
                )
                self.circuit_breaker.release_probe(model_key)
                raise FreeRouteError(
                    "free model returned a response for another request",
                    reason="response_request_mismatch",
                    failure_metadata=metadata,
                    attempt_metadata=tuple(attempts),
                )
            cost_ok, cost_evidence = self._response_cost_verdict(
                response, candidate=model, catalogue=catalogue
            )
            if not cost_ok:
                metadata = {
                    "error_type": "paid_response_rejected",
                    "model": model,
                    "resolved_model": response.actual_model or response.route.model,
                    "cost_evidence": cost_evidence,
                    "provider": candidate_route.provider,
                    "gateway": candidate_route.gateway,
                    "attempt_index": dispatches - 1,
                    "fallback_reason": "paid_response_rejected",
                }
                attempts.append(metadata)
                last_reason = "paid_response_rejected"
                self._record_attempt(
                    request=candidate_request,
                    route=candidate_route,
                    succeeded=False,
                    latency_ms=latency,
                    error="FreeRouteError: paid_response_rejected",
                    attempt_number=dispatches - 1,
                    fallback_reason="paid_response_rejected",
                    finish_reason=response.finish_reason,
                    failure_metadata=metadata,
                )
                self.circuit_breaker.release_probe(model_key)
                if dispatches > self.max_retries or model == verified_models[-1]:
                    break
                continue
            self.circuit_breaker.record_success(model_key)
            resolved_model = response.actual_model or response.route.model
            resolved_key = f"{self.route.gateway}/{_normalized_model_id(resolved_model)}"
            if resolved_key != model_key:
                self.circuit_breaker.record_success(resolved_key)
            fallback_reason = last_reason if dispatches > 1 else None
            self._record_attempt(
                request=candidate_request,
                route=response.route,
                succeeded=True,
                latency_ms=latency,
                error=None,
                attempt_number=dispatches - 1,
                fallback_reason=fallback_reason,
                finish_reason=response.finish_reason,
                response=response,
            )
            routing = {
                **dict(response.routing_metadata),
                "free_first": True,
                "candidate_model": model,
                "resolved_model": resolved_model,
                "normalized_model": _normalized_model_id(resolved_model),
                "alias_model": self._is_alias_model(model),
                "cost_evidence": cost_evidence,
                "attempt_index": dispatches - 1,
            }
            if fallback_reason:
                routing["fallback_reason"] = fallback_reason
            return response.model_copy(
                update={"attempt_metadata": tuple(attempts), "routing_metadata": routing}
            )

        raise FreeRouteError(
            "no verified free model candidate served the request",
            reason=last_reason,
            status_code=last_status,
            failure_metadata=dict(attempts[-1]) if attempts else {},
            attempt_metadata=tuple(attempts),
            retryable=last_status == 429
            or (last_status is not None and last_status >= 500)
            or last_reason == "blank_content_length",
        )

    def stream_complete(self, request: GatewayRequest) -> Iterator[GatewayChunk]:
        """Stream through the verified-free rotation with the same gates.

        Catalogue verification, circuit/budget/rate admission and the
        single-attempt delegate budget all run before dispatch, exactly as
        in ``complete()``; zero-price is therefore fail-closed before the
        first chunk.  Rotation to the next verified-free candidate happens
        only when the failure occurs *before* the first chunk reaches the
        caller (mirroring ``complete()`` retryability, including honoring
        ``no_cross_provider_fallback`` from the delegate).  A mid-stream
        failure or a paid terminal response after partial output terminates
        the stream with ``FreeRouteError`` — never a model switch.  The
        terminal chunk carries the response enriched with the same
        ``attempt_metadata``/``routing_metadata`` shape as ``complete()``.
        Complete-only delegates fall back to one buffered terminal chunk.
        """
        candidates = self.candidate_model_list()
        catalogue = self.catalogue_cache.get()  # raises FreeRouteError, fail closed
        supported = self.catalogue_cache.supported_parameters()
        required = _required_capability(request.invocation_mode)

        def verified(model: str) -> bool:
            if not is_verified_free(catalogue, model):
                return False
            params = supported.get(model)
            return params is None or required is None or required in params

        verified_models = tuple(m for m in candidates if verified(m))
        attempts: list[dict[str, object]] = []
        if not verified_models:
            metadata: dict[str, object] = {
                "error_type": "no_verified_free_candidate",
                "candidate_models": candidates,
                "verified_free_models": (),
            }
            raise FreeRouteError(
                "no verified free model candidate is available",
                reason="no_verified_free_candidate",
                failure_metadata=metadata,
                attempt_metadata=(metadata,),
            )
        budget_seconds = (
            self.overall_deadline_seconds
            if self.overall_deadline_seconds is not None
            else request.generation_budget.timeout_seconds
        )
        deadline = self._clock() + float(budget_seconds)
        dispatches = 0
        last_reason = "no_verified_free_candidate"
        last_status: int | None = None

        for model in verified_models:
            if dispatches > self.max_retries:
                break
            if deadline - self._clock() <= 0:
                last_reason = "deadline_exhausted"
                break
            model_key = f"{self.route.gateway}/{_normalized_model_id(model)}"
            candidate_route = self.route.model_copy(update={"model": model})
            single_budget = request.generation_budget.model_copy(update={"maximum_attempts": 1})
            candidate_request = request.model_copy(
                update={"route": candidate_route, "generation_budget": single_budget}
            )
            if not self.circuit_breaker.allows(model_key):
                metadata = {
                    "error_type": "circuit_open",
                    "model": model,
                    "provider": candidate_route.provider,
                    "gateway": candidate_route.gateway,
                    "attempt_index": dispatches,
                    "fallback_reason": "circuit_open",
                }
                attempts.append(metadata)
                last_reason = "circuit_open"
                self._record_attempt(
                    request=candidate_request,
                    route=candidate_route,
                    succeeded=False,
                    latency_ms=0,
                    error="FreeRouteError: circuit_open",
                    attempt_number=len(attempts) - 1,
                    fallback_reason="circuit_open",
                    finish_reason=None,
                    failure_metadata=metadata,
                )
                continue
            if not self.daily_budget.try_acquire():
                metadata = {
                    "error_type": "daily_budget_exhausted",
                    "model": model,
                    "provider": candidate_route.provider,
                    "gateway": candidate_route.gateway,
                    "attempt_index": dispatches,
                    "fallback_reason": "daily_budget_exhausted",
                    "daily_limit": self.daily_budget.limit,
                }
                attempts.append(metadata)
                self.circuit_breaker.release_probe(model_key)
                raise FreeRouteError(
                    "free daily request budget exhausted",
                    reason="daily_budget_exhausted",
                    failure_metadata=metadata,
                    attempt_metadata=tuple(attempts),
                )
            wait = self.rate_limiter.wait_seconds()
            remaining = deadline - self._clock()
            if wait > 0 and wait >= remaining:
                self.circuit_breaker.release_probe(model_key)
                raise FreeRouteError(
                    "free route global rate limit cannot be satisfied before deadline",
                    reason="rate_limit_exhausted",
                    attempt_metadata=tuple(attempts),
                )
            if wait > 0:
                self._sleeper(wait)
            if not self.rate_limiter.try_acquire():
                self.circuit_breaker.release_probe(model_key)
                raise FreeRouteError(
                    "free route global rate limit exhausted",
                    reason="rate_limit_exhausted",
                    attempt_metadata=tuple(attempts),
                )
            if not self._inflight.acquire(
                blocking=True, timeout=max(0.0, deadline - self._clock())
            ):
                self.circuit_breaker.release_probe(model_key)
                raise FreeRouteError(
                    "free route concurrency limit reached before deadline",
                    reason="concurrency_limit",
                    attempt_metadata=tuple(attempts),
                )
            remaining_dispatch = deadline - self._clock()
            if remaining_dispatch <= 0:
                self._inflight.release()
                self.circuit_breaker.release_probe(model_key)
                raise FreeRouteError(
                    "free model deadline exhausted before dispatch",
                    reason="deadline_exhausted",
                    attempt_metadata=tuple(attempts),
                )
            dispatch_request = candidate_request.model_copy(
                update={
                    "generation_budget": candidate_request.generation_budget.model_copy(
                        update={
                            "timeout_seconds": min(
                                candidate_request.generation_budget.timeout_seconds,
                                remaining_dispatch,
                            )
                        }
                    )
                }
            )
            started = perf_counter_ns()
            emitted = False
            stream = delegate_stream_chunks(self._delegate(candidate_route), dispatch_request)
            try:
                terminal: GatewayChunk | None = None
                failure_exc: Exception | None = None
                try:
                    for chunk in stream:
                        if chunk.response is None:
                            emitted = True
                            yield chunk
                            continue
                        terminal = chunk
                        break
                except Exception as exc:  # noqa: BLE001 - classified below
                    failure_exc = exc
                if failure_exc is not None:
                    latency = max(0, (perf_counter_ns() - started) // 1_000_000)
                    dispatches += 1
                    status = _status_of(failure_exc)
                    blank_length = _is_blank_content_length(failure_exc)
                    retryable = _is_retryable_status(status, failure_exc) or blank_length
                    if getattr(failure_exc, "no_cross_provider_fallback", False):
                        retryable = False
                    retry_after = _retry_after_of(failure_exc, now=self._wall_clock())
                    reason_token = (
                        f"http_{status}"
                        if status is not None
                        else ("blank_content_length" if blank_length else "transport_error")
                    )
                    for item in getattr(failure_exc, "attempt_metadata", ()) or ():
                        if isinstance(item, Mapping):
                            attempts.append(dict(item))
                    metadata = {
                        "error_type": reason_token,
                        "model": model,
                        "provider": candidate_route.provider,
                        "gateway": candidate_route.gateway,
                        "http_status": status,
                        "attempt_index": dispatches - 1,
                        "fallback_reason": reason_token,
                        "retry_after_seconds": retry_after,
                        **_whitelisted_failure_fields(failure_exc),
                    }
                    metadata = {k: v for k, v in metadata.items() if v is not None}
                    attempts.append(metadata)
                    self.circuit_breaker.record_failure(model_key, retryable=retryable)
                    self._record_attempt(
                        request=candidate_request,
                        route=candidate_route,
                        succeeded=False,
                        latency_ms=latency,
                        error=f"{type(failure_exc).__name__}: provider failure",
                        attempt_number=dispatches - 1,
                        fallback_reason=reason_token,
                        finish_reason=_failure_metadata_str(failure_exc, "finish_reason"),
                        failure_metadata=metadata,
                    )
                    last_reason, last_status = reason_token, status
                    if emitted or not retryable:
                        raise FreeRouteError(
                            "free model stream failed" + (" after partial output" if emitted else ""),
                            reason=reason_token,
                            status_code=status,
                            failure_metadata=metadata,
                            attempt_metadata=tuple(attempts),
                        ) from failure_exc
                    if dispatches > self.max_retries or model == verified_models[-1]:
                        break
                    delay = self._retry_delay(attempts_used=dispatches, retry_after=retry_after)
                    if delay >= deadline - self._clock():
                        last_reason = "deadline_exhausted"
                        break
                    if delay > 0:
                        self._sleeper(delay)
                    continue
                if terminal is None:
                    latency = max(0, (perf_counter_ns() - started) // 1_000_000)
                    dispatches += 1
                    metadata = {
                        "error_type": "stream_truncated",
                        "model": model,
                        "provider": candidate_route.provider,
                        "gateway": candidate_route.gateway,
                        "attempt_index": dispatches - 1,
                        "fallback_reason": "stream_truncated",
                    }
                    attempts.append(metadata)
                    self.circuit_breaker.record_failure(model_key, retryable=False)
                    self._record_attempt(
                        request=candidate_request,
                        route=candidate_route,
                        succeeded=False,
                        latency_ms=latency,
                        error="FreeRouteError: stream_truncated",
                        attempt_number=dispatches - 1,
                        fallback_reason="stream_truncated",
                        finish_reason=None,
                        failure_metadata=metadata,
                    )
                    raise FreeRouteError(
                        "free model stream ended without a terminal chunk",
                        reason="stream_truncated",
                        failure_metadata=metadata,
                        attempt_metadata=tuple(attempts),
                    )
                response = GatewayResponse.model_validate(terminal.response)
                latency = max(0, (perf_counter_ns() - started) // 1_000_000)
                dispatches += 1
                if response.request_id != request.request_id:
                    metadata = {
                        "error_type": "response_request_mismatch",
                        "model": model,
                        "provider": candidate_route.provider,
                        "gateway": candidate_route.gateway,
                        "attempt_index": dispatches - 1,
                        "fallback_reason": "response_request_mismatch",
                    }
                    attempts.append(metadata)
                    self._record_attempt(
                        request=candidate_request,
                        route=candidate_route,
                        succeeded=False,
                        latency_ms=latency,
                        error="FreeRouteError: response_request_mismatch",
                        attempt_number=dispatches - 1,
                        fallback_reason="response_request_mismatch",
                        finish_reason=None,
                        failure_metadata=metadata,
                    )
                    raise FreeRouteError(
                        "free model returned a response for another request",
                        reason="response_request_mismatch",
                        failure_metadata=metadata,
                        attempt_metadata=tuple(attempts),
                    )
                cost_ok, cost_evidence = self._response_cost_verdict(
                    response, candidate=model, catalogue=catalogue
                )
                if not cost_ok:
                    metadata = {
                        "error_type": "paid_response_rejected",
                        "model": model,
                        "resolved_model": response.actual_model or response.route.model,
                        "cost_evidence": cost_evidence,
                        "provider": candidate_route.provider,
                        "gateway": candidate_route.gateway,
                        "attempt_index": dispatches - 1,
                        "fallback_reason": "paid_response_rejected",
                    }
                    attempts.append(metadata)
                    last_reason = "paid_response_rejected"
                    self._record_attempt(
                        request=candidate_request,
                        route=candidate_route,
                        succeeded=False,
                        latency_ms=latency,
                        error="FreeRouteError: paid_response_rejected",
                        attempt_number=dispatches - 1,
                        fallback_reason="paid_response_rejected",
                        finish_reason=response.finish_reason,
                        failure_metadata=metadata,
                    )
                    if emitted:
                        raise FreeRouteError(
                            "free model stream failed after partial output",
                            reason="paid_response_rejected",
                            failure_metadata=metadata,
                            attempt_metadata=tuple(attempts),
                        )
                    if dispatches > self.max_retries or model == verified_models[-1]:
                        break
                    continue
                self.circuit_breaker.record_success(model_key)
                resolved_model = response.actual_model or response.route.model
                resolved_key = f"{self.route.gateway}/{_normalized_model_id(resolved_model)}"
                if resolved_key != model_key:
                    self.circuit_breaker.record_success(resolved_key)
                fallback_reason = last_reason if dispatches > 1 else None
                self._record_attempt(
                    request=candidate_request,
                    route=response.route,
                    succeeded=True,
                    latency_ms=latency,
                    error=None,
                    attempt_number=dispatches - 1,
                    fallback_reason=fallback_reason,
                    finish_reason=response.finish_reason,
                    response=response,
                )
                routing = {
                    **dict(response.routing_metadata),
                    "free_first": True,
                    "candidate_model": model,
                    "resolved_model": resolved_model,
                    "normalized_model": _normalized_model_id(resolved_model),
                    "alias_model": self._is_alias_model(model),
                    "cost_evidence": cost_evidence,
                    "attempt_index": dispatches - 1,
                }
                if fallback_reason:
                    routing["fallback_reason"] = fallback_reason
                enriched = response.model_copy(
                    update={"attempt_metadata": tuple(attempts), "routing_metadata": routing}
                )
                yield terminal.model_copy(update={"response": enriched})
                return
            finally:
                close = getattr(stream, "close", None)
                if callable(close):
                    close()
                self._inflight.release()
                self.circuit_breaker.release_probe(model_key)

        raise FreeRouteError(
            "no verified free model candidate served the request",
            reason=last_reason,
            status_code=last_status,
            failure_metadata=dict(attempts[-1]) if attempts else {},
            attempt_metadata=tuple(attempts),
            retryable=last_status == 429
            or (last_status is not None and last_status >= 500)
            or last_reason == "blank_content_length",
        )


__all__ = [
    "DEFAULT_FREE_BACKOFF_STEPS_SECONDS",
    "DEFAULT_FREE_DAILY_REQUEST_BUDGET",
    "DEFAULT_FREE_FALLBACK_MODELS",
    "DEFAULT_FREE_REQUESTS_PER_MINUTE",
    "FREE_ROUTER_MODEL",
    "DailyRequestBudget",
    "FreeFirstGatewayAdapter",
    "FreeRouteError",
    "ModelCatalogueCache",
    "PerModelCircuitBreaker",
    "TokenBucketRateLimiter",
    "is_verified_free",
    "parse_model_catalogue",
    "parse_retry_after",
    "parse_supported_parameters",
    "ratelimit_metadata_from_headers",
]
