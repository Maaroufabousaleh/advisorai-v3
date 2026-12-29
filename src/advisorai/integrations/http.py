"""Small HTTPS client with explicit host, retry, rate, and circuit guards."""

from __future__ import annotations

import json
import math
import ssl
import time
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from email.message import Message
from functools import partial
from threading import Lock
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, HTTPSHandler, Request, build_opener

from pydantic import BaseModel, ConfigDict, Field, field_validator

from advisorai.collectors.sources import HttpResponse, HttpTransport
from advisorai.config.secrets import redact, redacted_headers


class HttpTransportError(RuntimeError):
    """A safe, redacted external transport failure."""

    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        retriable: bool = False,
        response_body: bytes | None = None,
        response_headers: Sequence[tuple[str, str]] = (),
        error_type: str | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.retriable = retriable
        self.response_body = response_body
        self.response_headers = tuple((str(key), str(value)) for key, value in response_headers)
        self.error_type = error_type


@dataclass(frozen=True, slots=True)
class HttpRequestMetrics:
    """Cumulative transport attempts exposed without request contents."""

    attempt_count: int
    failed_count: int
    latency_ms_total: int

    def __post_init__(self) -> None:
        if (
            self.attempt_count < 0
            or self.failed_count < 0
            or self.failed_count > self.attempt_count
            or self.latency_ms_total < 0
        ):
            raise ValueError("HTTP request metrics must be non-negative and internally consistent")


class HttpClientConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    allowed_hosts: tuple[str, ...] = Field(min_length=1)
    timeout_seconds: float = Field(default=15.0, gt=0, le=120)
    max_retries: int = Field(default=2, ge=0, le=5)
    retry_backoff_seconds: float = Field(default=0.25, ge=0, le=30)
    requests_per_second: float = Field(default=5.0, gt=0, le=100)
    circuit_failure_threshold: int = Field(default=5, ge=1, le=100)
    circuit_reset_seconds: float = Field(default=60.0, gt=0, le=86_400)
    max_response_bytes: int = Field(default=16 * 1024 * 1024, ge=1, le=128 * 1024 * 1024)
    user_agent: str = Field(default="advisorai-v3/transition", min_length=1, max_length=200)

    @field_validator("allowed_hosts")
    @classmethod
    def normalize_hosts(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        hosts = tuple(item.strip().lower().rstrip(".") for item in value if item.strip())
        if not hosts:
            raise ValueError("at least one reviewed HTTPS host is required")
        if any("/" in item or ":" in item for item in hosts):
            raise ValueError("allowed_hosts must contain hostnames, not URLs or ports")
        return tuple(dict.fromkeys(hosts))


Requester = Callable[
    [str, str, Mapping[str, str], bytes | None, float],
    tuple[int, bytes, Sequence[tuple[str, str]]],
]

# Streaming counterpart of ``Requester``: opens the response and yields raw
# byte lines incrementally. Iteration must stop (and the underlying response
# must close) when the returned iterator is closed or exhausted.
StreamRequester = Callable[
    [str, str, Mapping[str, str], bytes | None, float],
    tuple[int, Sequence[tuple[str, str]], Iterator[bytes]],
]


class _NoRedirectHandler(HTTPRedirectHandler):
    """Keep an external connector on its operator-reviewed URL."""

    def redirect_request(self, request, fp, code, msg, headers, newurl):
        raise HTTPError(
            request.full_url,
            code,
            "external connector redirects are disabled",
            headers,
            fp,
        )


_NO_REDIRECT_OPENER = build_opener(
    _NoRedirectHandler,
    HTTPSHandler(context=ssl.create_default_context()),
)


def _urllib_request(
    method: str,
    url: str,
    headers: Mapping[str, str],
    body: bytes | None,
    timeout: float,
    *,
    max_response_bytes: int = 16 * 1024 * 1024,
) -> tuple[int, bytes, Sequence[tuple[str, str]]]:
    request = Request(url=url, data=body, method=method.upper(), headers=dict(headers))
    try:
        with _NO_REDIRECT_OPENER.open(request, timeout=timeout) as response:
            response_body = response.read(max_response_bytes + 1)
            if len(response_body) > max_response_bytes:
                raise HttpTransportError(
                    "external connector response exceeds configured size limit",
                    status_code=int(response.status),
                    error_type="response_too_large",
                )
            return int(response.status), response_body, tuple(response.headers.items())
    except HTTPError as exc:
        # HTTPError is also a response; retain the body for provider diagnostics
        # while never including it verbatim in the exception text.
        response_body = exc.read(max_response_bytes + 1)
        if len(response_body) > max_response_bytes:
            raise HttpTransportError(
                "external connector error response exceeds configured size limit",
                status_code=int(exc.code),
                error_type="response_too_large",
            ) from None
        return int(exc.code), response_body, tuple(exc.headers.items()) if exc.headers else ()


def _urllib_stream_request(
    method: str,
    url: str,
    headers: Mapping[str, str],
    body: bytes | None,
    timeout: float,
    *,
    max_response_bytes: int = 16 * 1024 * 1024,
) -> tuple[int, Sequence[tuple[str, str]], Iterator[bytes]]:
    request = Request(url=url, data=body, method=method.upper(), headers=dict(headers))
    try:
        response = _NO_REDIRECT_OPENER.open(request, timeout=timeout)
    except HTTPError as exc:
        # An error status is still a response: hand its capped body back as a
        # one-shot iterator so the caller can spool/diagnose it exactly like
        # the whole-body path, without ever reading past the size limit.
        response_body = exc.read(max_response_bytes + 1)
        if len(response_body) > max_response_bytes:
            raise HttpTransportError(
                "external connector error response exceeds configured size limit",
                status_code=int(exc.code),
                error_type="response_too_large",
            ) from None
        return (
            int(exc.code),
            tuple(exc.headers.items()) if exc.headers else (),
            iter((response_body,)),
        )

    def _lines() -> Iterator[bytes]:
        try:
            yield from response
        finally:
            response.close()

    return int(response.status), tuple(response.headers.items()), _lines()


def _headers_tuple(headers: Sequence[tuple[str, str]] | Message) -> tuple[tuple[str, str], ...]:
    return tuple((str(key), str(value)) for key, value in headers)


class SafeHttpClient:
    """Synchronous HTTPS transport suitable for collector worker threads."""

    def __init__(
        self,
        config: HttpClientConfig,
        *,
        base_url: str | None = None,
        requester: Requester | None = None,
        stream_requester: StreamRequester | None = None,
        secret_values: Mapping[str, str] | None = None,
        failed_response_sink: Callable[[HttpResponse], object] | None = None,
        clock: Callable[[], float] = time.monotonic,
        sleeper: Callable[[float], None] = time.sleep,
    ) -> None:
        self.config = config
        self.base_url = base_url.rstrip("/") if base_url else None
        if self.base_url is not None:
            parsed_base = urlsplit(self.base_url)
            if parsed_base.scheme != "https" or not parsed_base.hostname:
                raise ValueError("base_url must be an absolute HTTPS URL")
            if parsed_base.hostname.lower().rstrip(".") not in config.allowed_hosts:
                raise ValueError("base_url host must be listed in allowed_hosts")
        self._requester = (
            requester
            if requester is not None
            else partial(_urllib_request, max_response_bytes=config.max_response_bytes)
        )
        self._stream_requester = (
            stream_requester
            if stream_requester is not None
            else partial(_urllib_stream_request, max_response_bytes=config.max_response_bytes)
        )
        self._secret_values = dict(secret_values or {})
        self._failed_response_sink = failed_response_sink
        self._clock = clock
        self._sleeper = sleeper
        self._next_request_at = 0.0
        self._failure_count = 0
        self._circuit_opened_at: float | None = None
        self.request_count = 0
        self._metrics_lock = Lock()
        self._metric_attempt_count = 0
        self._metric_failed_count = 0
        self._metric_latency_ms_total = 0

    def register_secret_value(self, name: str, value: str) -> None:
        """Add a credential to transport error redaction without persisting it."""

        if not name.strip() or not value:
            raise ValueError("secret redaction entries require a name and value")
        self._secret_values[name] = value

    @property
    def request_metrics(self) -> HttpRequestMetrics:
        """Return a thread-safe aggregate with no URLs, headers, or payloads."""

        with self._metrics_lock:
            return HttpRequestMetrics(
                attempt_count=self._metric_attempt_count,
                failed_count=self._metric_failed_count,
                latency_ms_total=self._metric_latency_ms_total,
            )

    def _record_request_metric(self, *, started_at: float, failed: bool) -> None:
        elapsed_ms = max(0, math.ceil((self._clock() - started_at) * 1000))
        with self._metrics_lock:
            self._metric_attempt_count += 1
            self._metric_failed_count += int(failed)
            self._metric_latency_ms_total += elapsed_ms

    def _validate_url(self, url: str) -> None:
        parsed = urlsplit(url)
        if parsed.scheme != "https" or not parsed.hostname:
            raise HttpTransportError("external connectors require an absolute HTTPS URL")
        if parsed.username or parsed.password:
            raise HttpTransportError("external connector URLs cannot contain credentials")
        if any(token in parsed.path.lower() for token in ("/withdraw", "/transfer")):
            raise HttpTransportError("external connector rejected a transfer/withdrawal path")
        host = parsed.hostname.lower().rstrip(".")
        if host not in self.config.allowed_hosts:
            raise HttpTransportError(
                f"external host is not reviewed: {redact(host, secrets=self._secret_values)}"
            )

    def _before_request(self) -> None:
        now = self._clock()
        if self._circuit_opened_at is not None:
            if now - self._circuit_opened_at < self.config.circuit_reset_seconds:
                raise HttpTransportError("external connector circuit is open", retriable=True)
            self._circuit_opened_at = None
            self._failure_count = 0
        wait = self._next_request_at - now
        if wait > 0:
            self._sleeper(wait)
        self._next_request_at = max(self._next_request_at, self._clock()) + (
            1 / self.config.requests_per_second
        )

    def _failure(self) -> None:
        self._failure_count += 1
        if self._failure_count >= self.config.circuit_failure_threshold:
            self._circuit_opened_at = self._clock()

    def _success(self) -> None:
        self._failure_count = 0

    def request(
        self,
        method: str,
        url: str,
        *,
        headers: Mapping[str, str] | None = None,
        body: bytes | None = None,
        acceptable_statuses: frozenset[int] = frozenset({200}),
        max_retries: int | None = None,
        timeout_seconds: float | None = None,
    ) -> HttpResponse:
        self._validate_url(url)
        request_headers = {"User-Agent": self.config.user_agent, **dict(headers or {})}
        retries = self.config.max_retries if max_retries is None else max_retries
        if retries < 0 or retries > 5:
            raise ValueError("per-request max_retries must be between 0 and 5")
        timeout = self.config.timeout_seconds if timeout_seconds is None else timeout_seconds
        if timeout <= 0 or timeout > 120:
            raise ValueError("per-request timeout must be between 0 and 120 seconds")
        last_error: Exception | None = None
        for attempt in range(retries + 1):
            self._before_request()
            started_at = self._clock()
            try:
                self.request_count += 1
                status, response_body, response_headers = self._requester(
                    method.upper(), url, request_headers, body, timeout
                )
                if len(response_body) > self.config.max_response_bytes:
                    raise HttpTransportError(
                        "external connector response exceeds configured size limit",
                        status_code=status,
                        error_type="response_too_large",
                    )
            except (OSError, URLError, TimeoutError) as exc:
                self._record_request_metric(started_at=started_at, failed=True)
                self._failure()
                last_error = exc
                if attempt >= retries:
                    raise HttpTransportError(
                        "external connector request failed",
                        retriable=True,
                        error_type="timeout" if isinstance(exc, TimeoutError) else "network",
                    ) from exc
                self._sleeper(self.config.retry_backoff_seconds * (2**attempt))
                continue
            except HttpTransportError as exc:
                self._record_request_metric(started_at=started_at, failed=True)
                self._failure()
                raise exc
            except Exception:
                self._record_request_metric(started_at=started_at, failed=True)
                raise
            self._record_request_metric(
                started_at=started_at,
                failed=status not in acceptable_statuses,
            )
            response = HttpResponse(
                status_code=status,
                body=response_body,
                headers=_headers_tuple(response_headers),
                fetched_at=datetime.now(UTC),
                url=url,
            )
            if status in acceptable_statuses:
                self._success()
                return response
            if self._failed_response_sink is not None:
                try:
                    self._failed_response_sink(response)
                except Exception as exc:
                    raise HttpTransportError(
                        "external connector failed-response spool rejected the response",
                        status_code=status,
                        retriable=False,
                    ) from exc
            retriable = status == 429 or status >= 500
            self._failure() if retriable else None
            if retriable and attempt < retries:
                self._sleeper(self.config.retry_backoff_seconds * (2**attempt))
                continue
            safe_headers = redacted_headers(dict(response.headers), secrets=self._secret_values)
            detail = redact(
                response.body[:256].decode("utf-8", errors="replace"), secrets=self._secret_values
            )
            raise HttpTransportError(
                f"external connector returned HTTP {status}; headers={safe_headers}; body={detail!r}",
                status_code=status,
                retriable=retriable,
                response_body=response.body,
                response_headers=response.headers,
            )
        raise HttpTransportError(
            "external connector request failed", retriable=True
        ) from last_error

    def stream_lines(
        self,
        method: str,
        url: str,
        *,
        headers: Mapping[str, str] | None = None,
        body: bytes | None = None,
        acceptable_statuses: frozenset[int] = frozenset({200}),
        timeout_seconds: float | None = None,
    ) -> Iterator[str]:
        """Yield decoded response lines incrementally under the same guards
        as ``request``: HTTPS/host allowlist, pacing, circuit, and the
        cumulative ``max_response_bytes`` cap (aborted the moment the cap is
        crossed mid-stream).

        ``timeout_seconds`` keeps the whole-body path's semantics: it is the
        per-read socket timeout passed to the opener, not a total deadline;
        callers enforcing a total budget check elapsed time between lines.
        No retries happen here: retrying after the first yielded line could
        duplicate output, so any pre-first-byte retry policy belongs to the
        caller. Validation and dispatch are deferred until the first
        ``next()``; an unacceptable status is raised (after spooling the
        capped error body through the failed-response sink, mirroring
        ``request``) before any line is yielded. Closing the returned
        iterator closes the underlying response.
        """
        self._validate_url(url)
        request_headers = {"User-Agent": self.config.user_agent, **dict(headers or {})}
        timeout = self.config.timeout_seconds if timeout_seconds is None else timeout_seconds
        if timeout <= 0 or timeout > 120:
            raise ValueError("per-request timeout must be between 0 and 120 seconds")
        self._before_request()
        started_at = self._clock()
        recorded = False
        failed = False
        byte_lines: Iterator[bytes] | None = None
        try:
            self.request_count += 1
            try:
                status, response_headers, byte_lines = self._stream_requester(
                    method.upper(), url, request_headers, body, timeout
                )
            except HttpTransportError:
                failed = True
                self._failure()
                raise
            except (OSError, URLError, TimeoutError) as exc:
                failed = True
                self._failure()
                raise HttpTransportError(
                    "external connector request failed",
                    retriable=True,
                    error_type="timeout" if isinstance(exc, TimeoutError) else "network",
                ) from exc
            if status not in acceptable_statuses:
                failed = True
                error_body = bytearray()
                for raw in byte_lines:
                    chunk = raw.encode("utf-8") if isinstance(raw, str) else raw
                    error_body.extend(chunk)
                    if len(error_body) > self.config.max_response_bytes:
                        self._failure()
                        raise HttpTransportError(
                            "external connector error response exceeds configured size limit",
                            status_code=status,
                            error_type="response_too_large",
                        )
                response = HttpResponse(
                    status_code=status,
                    body=bytes(error_body),
                    headers=_headers_tuple(response_headers),
                    fetched_at=datetime.now(UTC),
                    url=url,
                )
                if self._failed_response_sink is not None:
                    try:
                        self._failed_response_sink(response)
                    except Exception as exc:
                        raise HttpTransportError(
                            "external connector failed-response spool rejected the response",
                            status_code=status,
                            retriable=False,
                        ) from exc
                retriable = status == 429 or status >= 500
                if retriable:
                    self._failure()
                safe_headers = redacted_headers(
                    dict(response.headers), secrets=self._secret_values
                )
                detail = redact(
                    response.body[:256].decode("utf-8", errors="replace"),
                    secrets=self._secret_values,
                )
                raise HttpTransportError(
                    f"external connector returned HTTP {status}; headers={safe_headers}; body={detail!r}",
                    status_code=status,
                    retriable=retriable,
                    response_body=response.body,
                    response_headers=response.headers,
                )
            self._success()
            total = 0
            for raw in byte_lines:
                chunk = raw.encode("utf-8") if isinstance(raw, str) else raw
                total += len(chunk)
                if total > self.config.max_response_bytes:
                    failed = True
                    self._failure()
                    raise HttpTransportError(
                        "external connector response exceeds configured size limit",
                        status_code=status,
                        error_type="response_too_large",
                    )
                try:
                    line = chunk.decode("utf-8")
                except UnicodeDecodeError as exc:
                    failed = True
                    self._failure()
                    raise HttpTransportError(
                        "external connector response line is not valid UTF-8",
                        status_code=status,
                        error_type="invalid_response_encoding",
                    ) from exc
                if line.endswith("\r\n"):
                    line = line[:-2]
                elif line.endswith(("\n", "\r")):
                    line = line[:-1]
                yield line
        except (OSError, URLError, TimeoutError) as exc:
            failed = True
            self._failure()
            raise HttpTransportError(
                "external connector request failed",
                retriable=True,
                error_type="timeout" if isinstance(exc, TimeoutError) else "network",
            ) from exc
        except Exception:
            failed = True
            raise
        finally:
            if byte_lines is not None:
                close = getattr(byte_lines, "close", None)
                if callable(close):
                    try:
                        close()
                    except Exception:
                        pass
            if not recorded:
                recorded = True
                self._record_request_metric(started_at=started_at, failed=failed)

    def get(
        self,
        url: str,
        *,
        headers: Mapping[str, str] | None = None,
        max_retries: int | None = None,
        timeout_seconds: float | None = None,
    ) -> HttpResponse:
        return self.request(
            "GET",
            url,
            headers=headers,
            max_retries=max_retries,
            timeout_seconds=timeout_seconds,
        )

    def post_json(
        self,
        url: str,
        payload: Mapping[str, object],
        *,
        headers: Mapping[str, str] | None = None,
        max_retries: int | None = None,
        timeout_seconds: float | None = None,
    ) -> HttpResponse:
        encoded = json.dumps(
            payload, sort_keys=True, separators=(",", ":"), allow_nan=False
        ).encode()
        merged = {
            "Content-Type": "application/json",
            "Accept": "application/json",
            **dict(headers or {}),
        }
        return self.request(
            "POST",
            url,
            headers=merged,
            body=encoded,
            acceptable_statuses=frozenset({200, 201, 202, 204}),
            max_retries=max_retries,
            timeout_seconds=timeout_seconds,
        )


class SourceHttpTransport(HttpTransport):
    """Adapter from the concrete client to the existing source collector port."""

    def __init__(self, client: SafeHttpClient) -> None:
        self.client = client

    def get(self, url: str) -> HttpResponse:
        return self.client.get(url)


__all__ = ["HttpClientConfig", "HttpTransportError", "SafeHttpClient", "SourceHttpTransport"]
