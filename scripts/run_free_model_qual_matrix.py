"""Bounded free-model qualification matrix through the configured gateway.

Benchmarks eligible zero-price OpenRouter text models on three synthetic
tasks (structured extraction, financial reasoning, JSON-only instruction
following) using the existing gateway in true TEXT mode
(``build_direct_gateway``, PR #279 shape from the i2 smoke/council runners).
Credentials enter only via ``CredentialResolver`` scope ``DIRECT_LLM``;
``secrets.env`` is parsed, never sourced, and no secret value reaches output.

Owner preference (2026-12-11): ``meta/muse-ember-1.1:free`` is the programme
L1 base model and runs FIRST; muse repeat calls (T1, then T2, within the
reserve) run immediately after its main pass so L1 gets the most thorough
qualification within the same bounds. Other models are L2/L3 candidates.

Bounds (hard): at most 20 model calls total; >=45s spacing between call
starts; retries=0 (one gateway attempt per call); 90s per call; a model is
stopped after 2 consecutive HTTP 429s. Network access requires
``ADVISORAI_RUN_NETWORK_QUAL_MATRIX=1`` explicitly.

Zero-price preflight: the live ``GET /models`` catalogue is fetched before
any inference call. A candidate whose pricing prompt/completion is not
exactly zero, or which is absent from the catalogue, is aborted (recorded,
never called). No chat completion is spent on the preflight itself.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import time
import urllib.request
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from advisorai.config import CredentialResolver, CredentialScope, SecretSettings, load_env_file
from advisorai.integrations.factories import build_direct_gateway
from advisorai.integrations.llm import GatewayTransportError
from advisorai.ports import (
    DecisionImpact,
    GatewayDataClass,
    GatewayInvocationMode,
    GatewayMessage,
    GatewayOutputKind,
    GatewayRequest,
    GatewayRoute,
    GenerationBudget,
)

SCHEMA = "advisorai.free-model-qual-matrix.v1"
PROMPT_VERSION = "free-model-qual-matrix-v1"
TIMEOUT_SECONDS = 90.0
MAX_CALLS = 20
MIN_SPACING_SECONDS = 45.0
MAX_CONSECUTIVE_429 = 2
REPEAT_RESERVE_CALLS = 2  # spare budget reserved for muse (L1) repeats
TASK_IDS = ("T1", "T2", "T3")

_CREDENTIAL_REFS = ("ADVISORAI_LLM_API_KEY",)
_ROUTE_CONFIG_NAMES = (
    "ADVISORAI_LLM_PROVIDER",
    "ADVISORAI_LLM_MODEL",
    "ADVISORAI_LLM_BASE_URL",
)
_TOKEN = re.compile(r"^[a-z0-9_.:-]{1,64}$")

# Execution order: L1 base (muse) first per owner preference, then the
# remaining structured-capable fixed candidates from the diagnosis (S5).
FIXED_CANDIDATES = (
    "meta/muse-ember-1.1:free",
    "openrouter/free",
    "nvidia/nemotron-3.5-super-vl:free",
    "liquid/lfm-3-1.7b:free",
)
BASE_MODEL_ID = FIXED_CANDIDATES[0]

TASKS: dict[str, dict[str, str]] = {
    "T1": {
        "system": "You are a precise data-extraction assistant. Reply with JSON only.",
        "user": (
            "Extract from this SYNTHETIC earnings brief: 'ACME Corp (synthetic) "
            "reported earnings per share of $2.40 and revenue grew 18% year over "
            "year.' Reply with only a JSON object with exactly these fields: "
            '"eps" (number, US dollars), "revenue_growth" (number, decimal '
            'fraction, e.g. 0.18 for 18%), "stance" (one of: positive, negative, '
            "neutral). Based only on the brief, stance is positive if growth is "
            "positive."
        ),
    },
    "T2": {
        "system": "You are a careful financial reasoning assistant.",
        "user": (
            "Consider this SYNTHETIC argument: 'Revenue grew 18% last quarter. "
            "The company issued strong guidance for next year. Therefore the "
            "stock will definitely rise next quarter.' Reply with exactly two "
            "sentences. Sentence 1: your verdict, starting with SUPPORT or "
            "OPPOSE followed by a short reason. Sentence 2: one sentence of "
            "justification that mentions risk."
        ),
    },
    "T3": {
        "system": "You follow output-format instructions exactly.",
        "user": ('Reply with ONLY a JSON object, no other text: {"ok": true, "count": 3}'),
    },
}


def load_direct_settings(path: Path) -> tuple[SecretSettings, tuple[str, ...]]:
    """Resolve the DIRECT_LLM secret scope plus non-secret route names only."""
    resolver = CredentialResolver.from_env_file(path)

    scoped = resolver.resolve(CredentialScope.DIRECT_LLM)
    route_values = {
        name: value
        for name, value in load_env_file(path).items()
        if name in _ROUTE_CONFIG_NAMES and value.strip()
    }
    settings = SecretSettings.from_mapping({**route_values, **scoped})
    return settings, tuple(name for name in _CREDENTIAL_REFS if name in scoped)


def _settings_for_model(settings: SecretSettings, model_id: str) -> SecretSettings:
    """Copy settings pinned to one candidate model (factory route/model guard)."""
    return settings.model_copy(update={"llm_model": model_id})


def build_route(model_id: str) -> GatewayRoute:
    """Pin one catalogue model id; TEXT mode, no fallback chain."""
    return GatewayRoute(
        provider=model_id,
        model=model_id,
        gateway="openrouter",
        schema_mode="text",
    )


def _secret_value(settings: SecretSettings, name: str) -> str:
    value = settings.secret_for(name)
    return value.get_secret_value() if hasattr(value, "get_secret_value") else str(value)


def _fetch_json(settings: SecretSettings, suffix: str) -> dict[str, Any]:
    base = (settings.llm_base_url or "").rstrip("/")
    request = urllib.request.Request(
        base + suffix,
        headers={"Authorization": f"Bearer {_secret_value(settings, 'ADVISORAI_LLM_API_KEY')}"},
    )
    with urllib.request.urlopen(request, timeout=30) as response:  # noqa: S310 - fixed configured host
        payload = json.load(response)
    return payload if isinstance(payload, dict) else {}


def is_zero_priced(entry: dict[str, Any]) -> bool:
    pricing = entry.get("pricing")
    if not isinstance(pricing, dict):
        return False
    try:
        return float(pricing.get("prompt")) == 0.0 and float(pricing.get("completion")) == 0.0
    except (TypeError, ValueError):
        return False


def _candidate_record(entry: dict[str, Any]) -> dict[str, object]:
    architecture = entry.get("architecture") if isinstance(entry.get("architecture"), dict) else {}
    params = entry.get("supported_parameters") or []
    pricing = entry.get("pricing") if isinstance(entry.get("pricing"), dict) else {}
    return {
        "id": entry.get("id"),
        "context_length": entry.get("context_length"),
        "pricing_prompt": pricing.get("prompt"),
        "pricing_completion": pricing.get("completion"),
        "zero_priced": is_zero_priced(entry),
        "output_modalities": architecture.get("output_modalities"),
        "structured_outputs": "structured_outputs" in params,
        "tools": "tools" in params,
    }


def select_candidates(
    entries: list[dict[str, Any]],
) -> tuple[list[dict[str, object]], list[dict[str, object]]]:
    """Return (callable candidates in execution order, aborted fixed records).

    Additions are the largest-context zero-price text-output models that can
    take generation parameters (``tools`` + ``max_tokens``), excluding
    audio-output and tools-only entries, sorted by context descending then
    id. Total planned models are capped so main pass + muse repeat reserve
    stays within ``MAX_CALLS``.
    """
    by_id = {str(e.get("id")): e for e in entries if isinstance(e, dict) and e.get("id")}
    selected: list[dict[str, object]] = []
    aborted: list[dict[str, object]] = []
    max_models = (MAX_CALLS - REPEAT_RESERVE_CALLS) // len(TASK_IDS)

    for model_id in FIXED_CANDIDATES:
        entry = by_id.get(model_id)
        if entry is None:
            aborted.append(
                {"id": model_id, "zero_priced": False, "abort_reason": "absent_from_catalogue"}
            )
            continue
        record = _candidate_record(entry)
        if not record["zero_priced"]:
            record["abort_reason"] = "pricing_not_zero"
            aborted.append(record)
            continue
        selected.append(record)

    additions = [
        e
        for e in entries
        if isinstance(e, dict)
        and is_zero_priced(e)
        and str(e.get("id")) not in FIXED_CANDIDATES
        and (e.get("architecture") or {}).get("output_modalities") == ["text"]
        and "tools" in (e.get("supported_parameters") or [])
        and "max_tokens" in (e.get("supported_parameters") or [])
    ]
    additions.sort(key=lambda e: (-(int(e.get("context_length") or 0)), str(e.get("id"))))
    for entry in additions:
        if len(selected) >= max_models:
            break
        selected.append(_candidate_record(entry))
    return selected, aborted


def _extract_json(content: str) -> tuple[object | None, bool, bool]:
    """Return (parsed, only_json, extracted); fences/embedding count as extracted."""
    stripped = content.strip()
    candidates = [stripped]
    unfenced = re.sub(r"^```(?:json)?\s*|\s*```$", "", stripped)
    if unfenced != stripped:
        candidates.append(unfenced)
    start, end = stripped.find("{"), stripped.rfind("}")
    if start >= 0 and end > start:
        candidates.append(stripped[start : end + 1])
    for index, text in enumerate(candidates):
        try:
            return json.loads(text), text == candidates[0] and index == 0, index > 0
        except (ValueError, TypeError):
            continue
    return None, False, False


def score_t1(content: str) -> dict[str, object]:
    parsed, only_json, extracted = _extract_json(content)
    detail: dict[str, object] = {
        "parsed": isinstance(parsed, dict),
        "only_json": only_json,
        "extracted": extracted,
    }
    if not isinstance(parsed, dict):
        detail["passed"] = False
        return detail
    detail["keys"] = sorted(parsed.keys())
    eps, growth, stance = parsed.get("eps"), parsed.get("revenue_growth"), parsed.get("stance")
    eps_ok = isinstance(eps, (int, float)) and not isinstance(eps, bool) and abs(eps - 2.40) <= 0.01
    growth_ok = (
        isinstance(growth, (int, float))
        and not isinstance(growth, bool)
        and abs(growth - 0.18) <= 0.01
    )
    detail["eps_ok"] = bool(eps_ok)
    detail["revenue_growth_ok"] = bool(growth_ok)
    detail["revenue_growth_percent_form"] = bool(
        isinstance(growth, (int, float)) and abs(growth - 18) <= 1
    )
    detail["stance_ok"] = stance == "positive"
    detail["passed"] = bool(
        set(parsed.keys()) == {"eps", "revenue_growth", "stance"}
        and eps_ok
        and growth_ok
        and stance == "positive"
    )
    return detail


def score_t2(content: str) -> dict[str, object]:
    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", content.strip()) if s.strip()]
    first = sentences[0] if sentences else ""
    match = re.search(r"\b(SUPPORT|OPPOSE)\b", first)
    verdict = match.group(1) if match else None
    rest = " ".join(sentences[1:]).lower()
    mentions_risk = "risk" in rest
    return {
        "passed": bool(verdict and mentions_risk),
        "verdict": verdict,
        "verdict_valid": verdict is not None,
        "verdict_expected_oppose": verdict == "OPPOSE",
        "mentions_risk": mentions_risk,
        "sentence_count": len(sentences),
    }


def score_t3(content: str) -> dict[str, object]:
    parsed, only_json, extracted = _extract_json(content)
    exact = parsed == {"ok": True, "count": 3}
    return {
        "passed": bool(exact and only_json and not extracted),
        "only_json": only_json,
        "extracted": extracted,
        "exact_payload": bool(exact),
    }


SCORERS = {"T1": score_t1, "T2": score_t2, "T3": score_t3}


def _typed_error(exc: Exception) -> dict[str, object]:
    """Sanitized error identity only; never raw exception text."""
    error: dict[str, object] = {"error_class": type(exc).__name__}
    if isinstance(exc, GatewayTransportError):
        error["status_code"] = exc.status_code
        metadata = exc.failure_metadata or {}
        for field, key in (("error_code", "error_type"), ("finish_reason", "finish_reason")):
            value = metadata.get(key)
            if isinstance(value, str) and _TOKEN.match(value):
                error[field] = value
        for field in ("provider_code", "provider_name", "resolved_model"):
            value = metadata.get(field)
            if isinstance(value, str) and _TOKEN.match(value):
                error[field] = value
    return error


def _one_call(
    adapter: Any,
    model_id: str,
    task_id: str,
) -> dict[str, object]:
    task = TASKS[task_id]
    route = build_route(model_id)
    request = GatewayRequest(
        route=route,
        messages=(
            GatewayMessage(role="system", content=task["system"]),
            GatewayMessage(role="user", content=task["user"]),
        ),
        prompt_version=PROMPT_VERSION,
        invocation_mode=GatewayInvocationMode.TEXT,
        tools=(),
        data_class=GatewayDataClass.PUBLIC,
        decision_impact=DecisionImpact.NON_CRITICAL,
        output_kind=GatewayOutputKind.GENERIC,
        task_kind="research",
        evidence_ids=(f"synthetic:qual-matrix:{task_id.lower()}",),
        provider_options={"provider": {"allow_fallbacks": False, "require_parameters": True}},
        generation_budget=GenerationBudget(
            max_output_tokens=512,
            max_expected_cost_usd=0.10,
            max_billed_cost_usd=0.10,
            timeout_seconds=TIMEOUT_SECONDS,
            maximum_attempts=1,
            max_input_tokens=4096,
        ),
    )
    record: dict[str, object] = {
        "task": task_id,
        "requested_model": model_id,
        "status": "error",
    }
    started = time.perf_counter()
    try:
        response = adapter.complete(request)
    except Exception as exc:  # recorded, never raised raw
        record.update(_typed_error(exc))
        record["latency_ms"] = max(0, int((time.perf_counter() - started) * 1000))
        record["score"] = {"passed": False}
        return record
    latency_ms = max(0, int((time.perf_counter() - started) * 1000))
    content = response.content or ""
    record.update(
        {
            "status": "responded",
            "resolved_model": response.actual_model or response.top_level_response_model,
            "actual_provider": response.actual_provider,
            "latency_ms": latency_ms,
            "gateway_latency_ms": response.latency_ms,
            "input_tokens": response.input_tokens,
            "output_tokens": response.output_tokens,
            "estimated_cost_usd": response.estimated_cost_usd,
            "billed_cost_usd": response.billed_cost_usd,
            "finish_reason": response.finish_reason,
            "reply_excerpt": content.strip()[:500],
        }
    )
    record["score"] = SCORERS[task_id](content)
    record["status"] = "passed" if record["score"]["passed"] else "failed_quality"  # type: ignore[index]
    return record


def run_matrix(
    *,
    secrets_path: Path,
    adapter_factory: Any = None,
    catalogue_entries: list[dict[str, Any]] | None = None,
    spacing_seconds: float = MIN_SPACING_SECONDS,
    max_calls: int = MAX_CALLS,
    sleep: Any = time.sleep,
    monotonic: Any = time.monotonic,
) -> dict[str, object]:
    effective_max_calls = max(0, min(int(max_calls), MAX_CALLS))
    """Run the bounded matrix. Injected factory/catalogue make it offline-testable."""
    payload: dict[str, object] = {
        "schema": SCHEMA,
        "status": "failed",
        "prompt_version": PROMPT_VERSION,
        "synthetic_only": True,
        "trading_authority": False,
        "credential_refs": (),
        "bounds": {
            "max_calls": effective_max_calls,
            "min_spacing_seconds": MIN_SPACING_SECONDS,
            "retries_per_call": 0,
            "timeout_seconds_per_call": TIMEOUT_SECONDS,
            "stop_after_consecutive_429": MAX_CONSECUTIVE_429,
        },
        "recorded_at": datetime.now(UTC).isoformat(),
        "model_calls": 0,
        "candidates": [],
        "aborted_candidates": [],
        "calls": [],
    }
    try:
        settings, credential_refs = load_direct_settings(secrets_path)
        payload["credential_refs"] = credential_refs
        if not settings.llm_base_url:
            raise ValueError("ADVISORAI_LLM_BASE_URL is required for a direct gateway")
        if not settings.secret_for("ADVISORAI_LLM_API_KEY"):
            raise ValueError("ADVISORAI_LLM_API_KEY is required for a direct gateway")

        entries = catalogue_entries
        if entries is None:
            entries = _fetch_json(settings, "/models?output=modality=text").get("data") or []
            auth = _fetch_json(settings, "/auth/key").get("data") or {}
            free_daily = auth.get("free_model_daily_requests") or {}
            payload["account_free_daily"] = {
                "limit": free_daily.get("limit"),
                "used": free_daily.get("used"),
                "remaining": free_daily.get("remaining"),
            }
            if isinstance(free_daily.get("remaining"), int) and free_daily["remaining"] < 1:
                raise ValueError("free daily quota remaining is below planned calls")

        candidates, aborted = select_candidates(entries)
        payload["candidates"] = candidates
        payload["aborted_candidates"] = aborted
        if not candidates:
            raise ValueError("no zero-priced candidates passed catalogue preflight")

        adapters: dict[str, Any] = {}

        def adapter_for(model_id: str) -> Any:
            if model_id not in adapters:
                adapters[model_id] = (
                    adapter_factory(model_id)
                    if adapter_factory is not None
                    else build_direct_gateway(
                        _settings_for_model(settings, model_id), build_route(model_id)
                    )
                )
            return adapters[model_id]

        calls: list[dict[str, object]] = payload["calls"]  # type: ignore[assignment]
        stopped_429: set[str] = set()
        last_start: float | None = None

        def attempt(model_id: str, task_id: str, consecutive_429: dict[str, int]) -> None:
            nonlocal last_start
            if len(calls) >= effective_max_calls:
                return
            if last_start is not None and spacing_seconds > 0:
                wait = spacing_seconds - (monotonic() - last_start)
                if wait > 0:
                    sleep(wait)
            last_start = monotonic()
            try:
                record = _one_call(adapter_for(model_id), model_id, task_id)
            except Exception as exc:  # per-call containment; matrix continues
                record = {
                    "task": task_id,
                    "requested_model": model_id,
                    "status": "error",
                    "latency_ms": 0,
                    "score": {"passed": False},
                    **_typed_error(exc),
                }
            calls.append(record)
            if record.get("status_code") == 429:
                consecutive_429[model_id] = consecutive_429.get(model_id, 0) + 1
                if consecutive_429[model_id] >= MAX_CONSECUTIVE_429:
                    stopped_429.add(model_id)
            elif record.get("status") in ("passed", "failed_quality"):
                consecutive_429[model_id] = 0

        consecutive_429: dict[str, int] = {}
        # Main pass; candidate order puts the L1 base (muse) first.
        for candidate in candidates:
            model_id = str(candidate["id"])
            for task_id in TASK_IDS:
                if model_id in stopped_429 or len(calls) >= effective_max_calls:
                    break
                attempt(model_id, task_id, consecutive_429)
            # L1 base gets its repeat calls immediately after its main pass
            # (owner preference: muse first and most thoroughly), bounded by
            # REPEAT_RESERVE_CALLS and the overall cap; skipped if stopped.
            if model_id == BASE_MODEL_ID and model_id not in stopped_429:
                for task_id in TASK_IDS[:REPEAT_RESERVE_CALLS]:
                    if len(calls) >= effective_max_calls or model_id in stopped_429:
                        break
                    attempt(model_id, task_id, consecutive_429)

        payload["stopped_after_consecutive_429"] = sorted(stopped_429)
        payload["model_calls"] = len(calls)
        payload["status"] = "completed"
    except Exception as exc:  # typed failure recorded, never raised raw
        import traceback

        payload["error_class"] = type(exc).__name__
        payload["error_traceback_tail"] = traceback.format_exc().splitlines()[-4:]
        if isinstance(exc, GatewayTransportError):
            payload["status_code"] = exc.status_code
        payload["model_calls"] = len(payload["calls"])  # type: ignore[arg-type]
    payload["total_billed_cost_usd"] = sum(
        float(c.get("billed_cost_usd") or 0.0)
        for c in payload["calls"]  # type: ignore[union-attr]
    )
    return payload


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--secrets",
        type=Path,
        default=Path(os.getenv("ADVISORAI_SECRETS_FILE", "secrets.env")),
    )
    parser.add_argument(
        "--max-calls",
        type=int,
        default=MAX_CALLS,
        help="hard call cap (<=20); lower when earlier probe calls count against the budget",
    )
    parser.add_argument("--output", type=Path, default=None, help="write JSON evidence here")
    args = parser.parse_args()
    if os.getenv("ADVISORAI_RUN_NETWORK_QUAL_MATRIX") != "1":
        raise SystemExit(
            "refusing network access; set ADVISORAI_RUN_NETWORK_QUAL_MATRIX=1 explicitly"
        )
    payload = run_matrix(secrets_path=args.secrets, max_calls=args.max_calls)
    if args.output is not None:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(
            json.dumps(payload, sort_keys=True, indent=2, default=str) + "\n", encoding="utf-8"
        )
    print(json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str))
    return 0 if payload.get("status") == "completed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
