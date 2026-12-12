"""Direct Gemini REST adapter over the canonical gateway contract.

Thin v1 surface: ``models/{id}:generateContent`` only (no streaming, no tool
calling).  Structured output goes through ``generationConfig.responseSchema``
plus ``responseMimeType=application/json`` and is validated against the same
``GATEWAY_OUTPUT_SCHEMAS`` the OpenAI-compatible adapter uses.  Tool
invocation modes fail closed rather than being silently dropped.

Transport is injected: either a ``SafeHttpClient`` (production) or a fake
callable ``(url, payload, headers, timeout) -> (status, body, headers)`` in
tests.  This module never calls the network on import or construction.

Credentials are by-name only: ``from_resolver`` resolves exactly one
``CredentialResolver`` scope and reads one configured env name (default
``GEMINI_API_KEY`` in the ``LITELLM`` scope, which is where ``GOOGLE_API_KEY``
also lives).  The key is sent as the ``x-goog-api-key`` header and is never
put in URLs, payloads, errors, or metadata.

Quota defaults here are *configuration values* (owner-reported, unverified
against the live API): callers pass explicit ``RouteQuotaConfig`` objects to
``TierRouter``; this adapter only captures sanitized rate-limit headers.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Mapping, Sequence
from math import ceil
from typing import Any

from advisorai.ports import (
    GATEWAY_OUTPUT_SCHEMAS,
    GatewayInvocationMode,
    GatewayRequest,
    GatewayRoute,
    GenerationBudget,
    validate_gateway_output,
)

from .adapters import TypedGatewayAdapter
from .free_route import parse_retry_after, ratelimit_metadata_from_headers

DEFAULT_GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta"
DEFAULT_GEMINI_CREDENTIAL_NAME = "GEMINI_API_KEY"
DEFAULT_GEMINI_CREDENTIAL_SCOPE = "litellm"
GEMMA_4_31B_MODEL_ID = "gemma-4-31b-it"

_FINISH_REASON_PATTERN = re.compile(r"[a-z0-9_-]{1,64}")
_ROLE_MAP = {"system": None, "user": "user", "assistant": "model", "model": "model"}

# Gemini finishReason -> canonical finish_reason token.
_FINISH_REASON_MAP = {
    "STOP": "stop",
    "MAX_TOKENS": "length",
    "SAFETY": "safety",
    "RECITATION": "recitation",
    "LANGUAGE": "language",
    "OTHER": "other",
    "BLOCKLIST": "blocklist",
    "PROHIBITED_CONTENT": "prohibited_content",
    "SPII": "spii",
    "MALFORMED_FUNCTION_CALL": "malformed_function_call",
    "IMAGE_SAFETY": "image_safety",
}

_REMOTE_SAFE_GENERATION_BUDGET = GenerationBudget(
    max_output_tokens=256,
    max_expected_cost_usd=0.001,
    max_billed_cost_usd=0.001,
    timeout_seconds=30,
    maximum_attempts=1,
)

# (url, payload, headers, timeout_seconds) -> (status, body, response_headers)
GeminiTransport = Callable[
    [str, Mapping[str, object], Mapping[str, str], float],
    tuple[int, object, Sequence[tuple[object, object]] | Mapping[str, object]],
]


class GeminiTransportError(RuntimeError):
    """Sanitized Gemini failure; never carries raw provider bodies or keys."""

    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        failure_metadata: Mapping[str, object] | None = None,
        retryable: bool = False,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.failure_metadata = dict(failure_metadata or {})
        self.attempt_metadata: tuple[Mapping[str, object], ...] = (
            (dict(self.failure_metadata),) if self.failure_metadata else ()
        )
        self.retryable = retryable
        self.no_cross_provider_fallback = True


def _sanitized_finish_reason(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    normalized = _FINISH_REASON_MAP.get(value.strip().upper())
    if normalized is not None:
        return normalized
    candidate = value.strip().lower()
    return candidate if _FINISH_REASON_PATTERN.fullmatch(candidate) else None


def _error_type_for_status(status: int) -> tuple[str, bool]:
    if status in {401, 403}:
        return "authentication_failed", False
    if status == 429:
        return "quota_exhausted", True
    if status == 400:
        return "invalid_request", False
    if status >= 500:
        return "provider_unavailable", True
    return "provider_error", False


class GeminiGatewayAdapter(TypedGatewayAdapter):
    """One pinned Gemini model via direct REST; no implicit fallback."""

    def __init__(
        self,
        route: GatewayRoute,
        *,
        transport: GeminiTransport | None = None,
        client: object | None = None,
        api_key: str | None = None,
        base_url: str = DEFAULT_GEMINI_BASE_URL,
        privacy_class: str = "non_secret",
        input_price_per_million: float | None = None,
        output_price_per_million: float | None = None,
        request_price_usd: float | None = None,
        reviewed_token_counter: Callable[[str], int] | None = None,
    ) -> None:
        if (transport is None) == (client is None):
            raise ValueError("gemini adapter requires exactly one of transport/client")
        if not api_key or not api_key.strip():
            raise ValueError("gemini adapter requires an API key (by-name, never blank)")
        if not base_url.startswith("https://") or "?" in base_url or "#" in base_url:
            raise ValueError("gemini base_url must be a bare HTTPS URL")
        for label, price in (
            ("input_price_per_million", input_price_per_million),
            ("output_price_per_million", output_price_per_million),
            ("request_price_usd", request_price_usd),
        ):
            if price is not None and price < 0:
                raise ValueError(f"gemini {label} cannot be negative")
        object.__setattr__(self, "_transport", transport)
        object.__setattr__(self, "_client", client)
        object.__setattr__(self, "_api_key", api_key.strip())
        object.__setattr__(self, "_base_url", base_url.rstrip("/"))
        object.__setattr__(self, "_input_price_per_million", input_price_per_million)
        object.__setattr__(self, "_output_price_per_million", output_price_per_million)
        object.__setattr__(self, "_request_price_usd", request_price_usd)
        object.__setattr__(self, "_reviewed_token_counter", reviewed_token_counter)
        object.__setattr__(self, "last_quota_metadata", {})
        super().__init__(
            name="gemini",
            route=route,
            transport=self._complete_payload,
            privacy_class=privacy_class,
            is_remote=True,
        )

    @classmethod
    def from_resolver(
        cls,
        route: GatewayRoute,
        resolver: object,
        *,
        client: object,
        credential_name: str = DEFAULT_GEMINI_CREDENTIAL_NAME,
        credential_scope: object = DEFAULT_GEMINI_CREDENTIAL_SCOPE,
        **kwargs: Any,
    ) -> GeminiGatewayAdapter:
        """Resolve one named key from one scope; fail closed when absent.

        ``resolver`` is a ``CredentialResolver`` (or compatible one-scope
        resolver).  Only ``resolver.get(scope, credential_name)`` is used, so
        a name outside the scope raises instead of leaking another scope.
        """

        get = getattr(resolver, "get", None)
        if not callable(get):
            raise ValueError("gemini from_resolver requires a CredentialResolver-like object")
        api_key = get(credential_scope, credential_name)
        if not api_key or not str(api_key).strip():
            raise ValueError(
                f"gemini credential {credential_name!r} is not populated in the requested scope"
            )
        return cls(route, client=client, api_key=str(api_key), **kwargs)

    # -- transport plumbing -------------------------------------------------

    def _post(
        self, url: str, payload: Mapping[str, object], headers: Mapping[str, str], timeout: float
    ) -> tuple[int, object, Sequence[tuple[object, object]]]:
        if self._client is not None:
            try:
                response = self._client.post_json(  # type: ignore[attr-defined]
                    url, payload, headers=headers, max_retries=0, timeout_seconds=timeout
                )
            except Exception as exc:  # HttpTransportError carries status/headers
                status = getattr(exc, "status_code", None)
                status = status if isinstance(status, int) and not isinstance(status, bool) else 0
                raw_headers = getattr(exc, "response_headers", ()) or ()
                pairs = tuple(raw_headers.items()) if isinstance(raw_headers, Mapping) else tuple(raw_headers)
                return status, {}, pairs
            body = response.body
            decoded: object = json.loads(body) if isinstance(body, (bytes, bytearray)) else body
            raw = response.headers or ()
            pairs = tuple(raw.items()) if isinstance(raw, Mapping) else tuple(raw)
            return int(response.status_code), decoded, pairs
        assert self._transport is not None
        status, body, raw_headers = self._transport(url, payload, headers, timeout)
        if isinstance(raw_headers, Mapping):
            pairs2: Sequence[tuple[object, object]] = tuple(raw_headers.items())
        else:
            pairs2 = tuple(raw_headers or ())
        decoded2: object = body
        if isinstance(body, (bytes, bytearray)):
            try:
                decoded2 = json.loads(bytes(body))
            except (json.JSONDecodeError, UnicodeDecodeError):
                decoded2 = {}
        return int(status), decoded2, pairs2

    @staticmethod
    def _effective_budget(request: GatewayRequest) -> GenerationBudget:
        if "generation_budget" not in request.model_fields_set:
            return _REMOTE_SAFE_GENERATION_BUDGET
        return request.generation_budget

    def _estimate_input_tokens(self, payload: Mapping[str, object]) -> int:
        serialized = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        counter = self._reviewed_token_counter
        if counter is not None:
            counted = counter(serialized)
            if isinstance(counted, bool) or not isinstance(counted, int) or counted < 1:
                raise GeminiTransportError(
                    "gemini reviewed tokenizer returned an invalid token count",
                    failure_metadata={"error_type": "invalid_tokenizer_result"},
                )
            return counted
        return max(1, ceil(len(serialized.encode("utf-8")) * 1.25))

    def _build_payload(
        self, request: GatewayRequest, budget: GenerationBudget
    ) -> dict[str, Any]:
        if request.invocation_mode in {
            GatewayInvocationMode.TOOL_OPTIONAL,
            GatewayInvocationMode.TOOL_REQUIRED,
        }:
            raise GeminiTransportError(
                "gemini adapter v1 does not support tool invocation modes",
                failure_metadata={"error_type": "unsupported_invocation_mode"},
            )
        contents: list[dict[str, object]] = []
        system_parts: list[dict[str, object]] = []
        for message in request.messages:
            role = message.role.strip().lower()
            if role == "system":
                system_parts.append({"text": message.content})
                continue
            contents.append(
                {"role": _ROLE_MAP.get(role, "user"), "parts": [{"text": message.content}]}
            )
        generation_config: dict[str, object] = {
            "temperature": 0,
            "maxOutputTokens": budget.max_output_tokens,
        }
        if request.invocation_mode is GatewayInvocationMode.STRUCTURED_OUTPUT:
            generation_config["responseMimeType"] = "application/json"
            generation_config["responseSchema"] = dict(
                GATEWAY_OUTPUT_SCHEMAS[request.output_kind].model_json_schema()
            )
        payload: dict[str, Any] = {"contents": contents, "generationConfig": generation_config}
        if system_parts:
            payload["systemInstruction"] = {"parts": system_parts}
        return payload

    def _complete_payload(self, request: GatewayRequest) -> Mapping[str, object]:
        budget = self._effective_budget(request)
        payload = self._build_payload(request, budget)
        estimated_input = self._estimate_input_tokens(payload)
        if budget.max_input_tokens is not None and estimated_input > budget.max_input_tokens:
            raise GeminiTransportError(
                "gemini input exceeds generation budget",
                failure_metadata={
                    "error_type": "budget_exceeded",
                    "budget": "max_input_tokens",
                    "estimated_input_tokens": estimated_input,
                    "max_input_tokens": budget.max_input_tokens,
                },
            )
        model = request.route.model
        model_id = model[len("models/") :] if model.startswith("models/") else model
        url = f"{self._base_url}/models/{model_id}:generateContent"
        headers = {
            "x-goog-api-key": self._api_key,
            "Content-Type": "application/json",
            "Accept": "application/json",
        }
        try:
            status, decoded, response_headers = self._post(
                url, payload, headers, float(budget.timeout_seconds)
            )
        except GeminiTransportError:
            raise
        except Exception as exc:
            raise GeminiTransportError(
                "gemini request failed",
                failure_metadata={"error_type": "transport_failed"},
            ) from exc
        quota = ratelimit_metadata_from_headers(response_headers)
        retry_after = _retry_after_from_headers(response_headers)
        if retry_after is not None:
            quota["retry_after_seconds"] = retry_after
        object.__setattr__(self, "last_quota_metadata", dict(quota))
        if status != 200:
            error_type, retryable = _error_type_for_status(status)
            metadata: dict[str, object] = {"error_type": error_type, "http_status": status}
            metadata.update(quota)
            raise GeminiTransportError(
                "gemini request failed",
                status_code=status if status else None,
                failure_metadata=metadata,
                retryable=retryable,
            )
        if not isinstance(decoded, Mapping):
            raise GeminiTransportError(
                "gemini returned a non-object response",
                failure_metadata={"error_type": "invalid_response", **quota},
            )
        return self._parse_success(decoded, request, budget, quota)

    def _parse_success(
        self,
        decoded: Mapping[str, object],
        request: GatewayRequest,
        budget: GenerationBudget,
        quota: Mapping[str, object],
    ) -> dict[str, object]:
        feedback = decoded.get("promptFeedback")
        if isinstance(feedback, Mapping) and feedback.get("blockReason"):
            raise GeminiTransportError(
                "gemini blocked the prompt",
                failure_metadata={
                    "error_type": "prompt_blocked",
                    "block_reason": str(feedback["blockReason"])[:32].lower(),
                    **quota,
                },
            )
        candidates = decoded.get("candidates")
        if not isinstance(candidates, list) or not candidates or not isinstance(candidates[0], Mapping):
            raise GeminiTransportError(
                "gemini response has no candidates",
                failure_metadata={"error_type": "missing_candidates", **quota},
            )
        candidate = candidates[0]
        finish_reason = _sanitized_finish_reason(candidate.get("finishReason"))
        content_obj = candidate.get("content")
        parts = content_obj.get("parts") if isinstance(content_obj, Mapping) else None
        text = ""
        if isinstance(parts, list):
            text = "".join(
                str(part.get("text", ""))
                for part in parts
                if isinstance(part, Mapping) and isinstance(part.get("text"), str)
            )
        observation: dict[str, object] = {**quota}
        if finish_reason is not None:
            observation["finish_reason"] = finish_reason
        if not text.strip():
            raise GeminiTransportError(
                "gemini response content is blank",
                failure_metadata={"error_type": "blank_content", **observation},
            )
        typed_payload: Mapping[str, object] | None = None
        if request.invocation_mode is GatewayInvocationMode.STRUCTURED_OUTPUT:
            try:
                parsed = json.loads(text)
            except json.JSONDecodeError as exc:
                raise GeminiTransportError(
                    "gemini returned malformed typed JSON",
                    failure_metadata={"error_type": "malformed_typed_json", **observation},
                ) from exc
            if not isinstance(parsed, Mapping):
                raise GeminiTransportError(
                    "gemini typed output must be an object",
                    failure_metadata={"error_type": "typed_output_not_object", **observation},
                )
            try:
                typed_payload = validate_gateway_output(request.output_kind, parsed)
            except (TypeError, ValueError) as exc:
                raise GeminiTransportError(
                    "gemini typed output violates the selected schema",
                    failure_metadata={"error_type": "invalid_typed_output", **observation},
                ) from exc
        usage = decoded.get("usageMetadata")
        usage = usage if isinstance(usage, Mapping) else {}
        input_tokens = _usage_int(usage.get("promptTokenCount"))
        output_tokens = _usage_int(usage.get("candidatesTokenCount"))
        if output_tokens > budget.max_output_tokens:
            raise GeminiTransportError(
                "gemini output exceeds generation budget",
                failure_metadata={
                    "error_type": "budget_exceeded",
                    "budget": "max_output_tokens",
                    "output_tokens": output_tokens,
                    **observation,
                },
            )
        if budget.max_input_tokens is not None and input_tokens > budget.max_input_tokens:
            raise GeminiTransportError(
                "gemini input exceeds generation budget",
                failure_metadata={
                    "error_type": "budget_exceeded",
                    "budget": "max_input_tokens",
                    "input_tokens": input_tokens,
                    **observation,
                },
            )
        reasoning_tokens = _usage_int(usage.get("thoughtsTokenCount"), default=None)
        in_price = self._input_price_per_million
        out_price = self._output_price_per_million
        req_price = self._request_price_usd
        estimated_cost = 0.0
        if in_price is not None or out_price is not None or req_price is not None:
            estimated_cost = (
                input_tokens * (in_price or 0.0) / 1_000_000
                + output_tokens * (out_price or 0.0) / 1_000_000
                + (req_price or 0.0)
            )
            if estimated_cost > budget.max_billed_cost_usd:
                raise GeminiTransportError(
                    "gemini billed cost exceeds generation budget",
                    failure_metadata={"error_type": "budget_exceeded", **observation},
                )
        result: dict[str, object] = {
            "content": text,
            "typed_payload": typed_payload,
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "estimated_cost_usd": estimated_cost,
            "billed_cost_usd": estimated_cost if (in_price is not None or out_price is not None) else 0.0,
            "input_price_per_million": in_price if in_price is not None else 0.0,
            "output_price_per_million": out_price if out_price is not None else 0.0,
            "request_price_usd": req_price if req_price is not None else 0.0,
            "actual_provider": request.route.provider,
            "actual_model": request.route.model,
            "actual_gateway": request.route.gateway,
            "actual_endpoint_variant": request.route.endpoint_variant or "generateContent",
            "routing_metadata": dict(observation),
        }
        if finish_reason is not None:
            result["finish_reason"] = finish_reason
        if reasoning_tokens is not None:
            result["reasoning_tokens"] = reasoning_tokens
        model_response_id = decoded.get("modelResponseId") or decoded.get("responseId")
        if isinstance(model_response_id, str) and model_response_id.strip():
            result["provider_request_id"] = model_response_id.strip()
        return result


def _retry_after_from_headers(
    headers: Sequence[tuple[object, object]] | Mapping[str, object],
) -> float | None:
    pairs = tuple(headers.items()) if isinstance(headers, Mapping) else tuple(headers or ())
    for key, value in pairs:
        if isinstance(key, str) and key.strip().lower() == "retry-after":
            return parse_retry_after(value)
    return None


def _usage_int(value: object, *, default: int | None = 0) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return default
    return value


__all__ = [
    "DEFAULT_GEMINI_BASE_URL",
    "DEFAULT_GEMINI_CREDENTIAL_NAME",
    "DEFAULT_GEMINI_CREDENTIAL_SCOPE",
    "GEMMA_4_31B_MODEL_ID",
    "GeminiGatewayAdapter",
    "GeminiTransport",
    "GeminiTransportError",
]
