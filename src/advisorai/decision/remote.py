"""Remote DecisionModelPort adapter over a TEXT-mode model gateway.

This is the remote counterpart to ``ReferenceDecisionAdapter`` (docs/decisions/
0009 names ``LayaAdapter`` as the initial local reference; no qualified local
neural backend exists — see the benchmark evidence doc). It synthesises a
typed ``DecisionProposal`` only; it has no order, risk, or portfolio
authority, exactly like the reference adapter.

Fail-closed contract (mirrors the reference gate):

* privacy: only ``PUBLIC`` data may be dispatched. Any other configured
  data class (or a non-public privacy class) yields a typed ABSTAIN
  without dispatch;
* evidence gate: ``gate_passed is False`` or no evidence ids yields a
  typed ABSTAIN without dispatch — a remote model can never rehabilitate
  a failed evidence gate;
* transport/parse/schema failure (including any non-zero cost when
  ``require_zero_cost`` is set) yields a typed ABSTAIN, never a coerced
  or normalised stance;
* identity fields (mission, snapshot, artifact, evidence ids, expiry)
  are always stamped by this adapter from the request, never taken from
  model output.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any

from pydantic import ValidationError

from advisorai.ports import (
    DecisionImpact,
    GatewayDataClass,
    GatewayInvocationMode,
    GatewayMessage,
    GatewayOutputKind,
    GatewayRequest,
    GatewayResponse,
    GatewayRoute,
    GenerationBudget,
    ModelGatewayPort,
)

from . import DecisionModelArtifact, DecisionModelInput, DecisionProposal, DecisionStance

PROMPT_VERSION = "remote-decision-adapter-v1"
_STANCES = frozenset({"long", "short", "flat", "abstain"})
_PROBABILITY_KEYS = frozenset({"long", "short", "flat"})
_ALLOWED_FIELDS = frozenset(
    {
        "stance",
        "probabilities",
        "calibrated_confidence",
        "score",
        "uncertainty",
        "horizon",
        "regime_class",
        "rationale",
    }
)
_REQUIRED_FIELDS = frozenset(
    {"stance", "probabilities", "calibrated_confidence", "uncertainty", "horizon", "rationale"}
)


@dataclass(frozen=True, slots=True)
class RemoteCallRecord:
    """Sanitised per-dispatch metrics (no prompt/content recorded)."""

    actual_model: str | None = None
    actual_provider: str | None = None
    latency_ms: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    estimated_cost_usd: float = 0.0
    billed_cost_usd: float | None = None
    finish_reason: str | None = None
    tier: str | None = None
    failure_reason: str | None = None
    http_status: int | None = None
    error_type: str | None = None
    dispatched: bool = True


def _decimal(value: Any) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        raise ValueError("numeric field must be a number")
    try:
        parsed = Decimal(str(value))
    except InvalidOperation as error:
        raise ValueError("numeric field must be a number") from error
    if not parsed.is_finite():
        raise ValueError("numeric field must be finite")
    return parsed


def _parse_model_json(content: str) -> dict[str, Any]:
    text = content.strip()
    if text.startswith("```"):
        lines = text.splitlines()
        if lines and lines[-1].strip() == "```":
            text = "\n".join(lines[1:-1]).strip()
    parsed = json.loads(text)
    if not isinstance(parsed, dict):
        raise ValueError("model output must be a JSON object")
    return parsed


class RemoteDecisionAdapter:
    """``DecisionModelPort`` delegating synthesis to a TEXT gateway.

    ``gateway`` is any ``ModelGatewayPort`` (typically a ``TierRouter``
    whose L1 primary is a catalogue-verified free delegate, or a pinned
    free-first adapter). The adapter sends ``min_tier="L1"`` and
    ``privacy_class="public"``; tier/privacy/price enforcement remains
    the gateway's job, and this adapter additionally refuses to dispatch
    anything but public data itself.
    """

    def __init__(
        self,
        artifact: DecisionModelArtifact,
        gateway: ModelGatewayPort,
        route: GatewayRoute,
        *,
        data_class: GatewayDataClass = GatewayDataClass.PUBLIC,
        privacy_class: str = "public",
        min_tier: str | None = "L1",
        max_output_tokens: int = 4096,
        timeout_seconds: float = 90.0,
        horizon_hours: int = 1,
        require_zero_cost: bool = True,
    ) -> None:
        if max_output_tokens < 1 or horizon_hours < 1:
            raise ValueError("remote decision limits must be positive")
        self._artifact = artifact
        self._gateway = gateway
        self._route = route
        self._data_class = data_class
        self._privacy_class = privacy_class.strip().lower()
        self._min_tier = min_tier
        self._max_output_tokens = int(max_output_tokens)
        self._timeout_seconds = float(timeout_seconds)
        self._horizon = timedelta(hours=int(horizon_hours))
        self._require_zero_cost = bool(require_zero_cost)
        self.calls: list[RemoteCallRecord] = []

    @property
    def artifact(self) -> DecisionModelArtifact:
        return self._artifact

    @property
    def last_call(self) -> RemoteCallRecord | None:
        return self.calls[-1] if self.calls else None

    # -- abstain construction ------------------------------------------------

    def _abstain(
        self, request: DecisionModelInput, now: datetime, reason: str, *, fallback: bool
    ) -> DecisionProposal:
        return DecisionProposal(
            mission_id=request.mission_id,
            snapshot_id=request.snapshot_id,
            model_artifact_id=self._artifact.artifact_id,
            adapter_name=self._artifact.adapter_name,
            stance=DecisionStance.ABSTAIN,
            calibrated_confidence=Decimal("0"),
            score=Decimal("0"),
            horizon="1h",
            uncertainty=Decimal("1"),
            evidence_ids=(),
            missing_evidence=request.missing_evidence or (reason,),
            disagreement=request.disagreement,
            expires_at=now + self._horizon,
            abstained=True,
            fallback_used=fallback,
            rationale=f"remote adapter abstained: {reason}",
        )

    # -- prompt --------------------------------------------------------------

    def _prompt(self, request: DecisionModelInput) -> tuple[GatewayMessage, ...]:
        system = (
            "You synthesize one typed trading-research decision proposal from a "
            "SYNTHETIC PUBLIC evidence packet. You have no trading authority. "
            "Reply with ONLY one JSON object, no prose, no markdown fences, with "
            "exactly these fields: \"stance\" (exactly one of \"long\", \"short\", "
            "\"flat\", \"abstain\"), \"probabilities\" (object with keys subset of "
            "\"long\",\"short\",\"flat\" whose values sum to 1), "
            "\"calibrated_confidence\" (number 0..1), \"score\" (number), "
            "\"uncertainty\" (number 0..1), \"horizon\" (string), \"regime_class\" "
            "(string or null), \"rationale\" (one sentence). Choose \"abstain\" if "
            "the evidence is missing, expired, or conflicting."
        )
        user = json.dumps(
            {
                "consensus": request.consensus,
                "evidence_ids": [str(item) for item in request.evidence_ids],
                "missing_evidence": list(request.missing_evidence),
                "disagreement": list(request.disagreement),
                "gate_passed": request.gate_passed,
            },
            sort_keys=True,
        )
        return (GatewayMessage(role="system", content=system), GatewayMessage(role="user", content=user))

    # -- validation ------------------------------------------------------------

    def _validate_payload(
        self, payload: dict[str, Any], request: DecisionModelInput, now: datetime
    ) -> DecisionProposal:
        keys = set(payload)
        if not _REQUIRED_FIELDS <= keys or not keys <= _ALLOWED_FIELDS:
            raise ValueError("model output fields do not match the decision schema")
        stance_raw = payload["stance"]
        if stance_raw not in _STANCES:
            raise ValueError("model stance is not an admitted stance")
        stance = DecisionStance(stance_raw)
        confidence = _decimal(payload["calibrated_confidence"])
        uncertainty = _decimal(payload["uncertainty"])
        score = _decimal(payload.get("score", 0))
        if not (Decimal("0") <= confidence <= Decimal("1")):
            raise ValueError("calibrated_confidence out of range")
        if not (Decimal("0") <= uncertainty <= Decimal("1")):
            raise ValueError("uncertainty out of range")
        horizon = payload["horizon"]
        rationale = payload["rationale"]
        if not isinstance(horizon, str) or not horizon.strip():
            raise ValueError("horizon must be a non-blank string")
        if not isinstance(rationale, str):
            raise ValueError("rationale must be a string")
        regime = payload.get("regime_class")
        if regime is not None and not isinstance(regime, str):
            raise ValueError("regime_class must be a string or null")
        probabilities_raw = payload["probabilities"]
        if not isinstance(probabilities_raw, dict) or not set(probabilities_raw) <= _PROBABILITY_KEYS:
            raise ValueError("probabilities keys are not admitted")
        probabilities = {key: _decimal(value) for key, value in probabilities_raw.items()}
        if stance is DecisionStance.ABSTAIN:
            if confidence != Decimal("0"):
                raise ValueError("abstain stance requires zero confidence")
            if probabilities and sum(probabilities.values(), Decimal("0")) != Decimal("1"):
                raise ValueError("proposal probabilities must sum to one")
            return self._abstain(request, now, "model_abstained", fallback=False)
        if not probabilities:
            raise ValueError("non-abstain stance requires probabilities")
        return DecisionProposal(
            mission_id=request.mission_id,
            snapshot_id=request.snapshot_id,
            model_artifact_id=self._artifact.artifact_id,
            adapter_name=self._artifact.adapter_name,
            stance=stance,
            probabilities=probabilities,
            calibrated_confidence=confidence,
            score=score,
            horizon=horizon.strip(),
            regime_class=regime.strip() if isinstance(regime, str) and regime.strip() else None,
            uncertainty=uncertainty,
            evidence_ids=request.evidence_ids,
            missing_evidence=request.missing_evidence,
            disagreement=request.disagreement,
            expires_at=now + self._horizon,
            abstained=False,
            fallback_used=False,
            rationale=rationale.strip(),
        )

    # -- port ------------------------------------------------------------------

    def propose(self, request: DecisionModelInput, *, now: datetime) -> DecisionProposal:
        current = now.astimezone(UTC) if now.tzinfo is not None else now.replace(tzinfo=UTC)
        if self._data_class is not GatewayDataClass.PUBLIC or self._privacy_class != "public":
            self.calls.append(RemoteCallRecord(dispatched=False, error_type="privacy_not_public"))
            return self._abstain(request, current, "privacy_not_public", fallback=True)
        if not request.gate_passed or not request.evidence_ids:
            self.calls.append(RemoteCallRecord(dispatched=False, error_type="evidence_gate_not_passed"))
            return self._abstain(request, current, "evidence_gate_not_passed", fallback=True)

        gateway_request = GatewayRequest(
            route=self._route,
            messages=self._prompt(request),
            prompt_version=PROMPT_VERSION,
            invocation_mode=GatewayInvocationMode.TEXT,
            data_class=GatewayDataClass.PUBLIC,
            # The OpenAI-compatible delegate pins privacy_class="non_secret"
            # (TypedGatewayAdapter refuses any other value); TierRouter
            # still classifies this request public via data_class=PUBLIC.
            privacy_class="non_secret",
            min_tier=self._min_tier,
            task_kind="decision_proposal",
            decision_impact=DecisionImpact.RESEARCH,
            conflicting_evidence=bool(request.disagreement),
            output_kind=GatewayOutputKind.GENERIC,
            evidence_ids=tuple(str(item) for item in request.evidence_ids),
            # Proven TEXT-mode shape (qual-matrix/i2 runners): forbid paid
            # fallback endpoints and require declared generation parameters.
            provider_options={"provider": {"allow_fallbacks": False, "require_parameters": True}},
            generation_budget=GenerationBudget(
                max_output_tokens=self._max_output_tokens,
                # Delegate-level bound matches the proven free runners; the
                # zero-cost guarantee is enforced by catalogue verification
                # in the free gateway plus the priced-response rejection below.
                max_expected_cost_usd=0.10,
                max_billed_cost_usd=0.10,
                timeout_seconds=self._timeout_seconds,
                maximum_attempts=1,
                max_input_tokens=4096,
            ),
        )
        started = time.perf_counter()
        try:
            response: GatewayResponse = self._gateway.complete(gateway_request)
        except Exception as exc:  # boundary: transport failure -> typed ABSTAIN
            # Prefer the innermost sanitised reason: wrapper gateways (e.g.
            # TierRouter) re-label failures, so their generic reason would
            # mask the provider/gateway token recorded in metadata.
            metadata = getattr(exc, "failure_metadata", None)
            metadata = metadata if isinstance(metadata, dict) else {}
            attempts = getattr(exc, "attempt_metadata", ()) or ()
            last_attempt = attempts[-1] if attempts and isinstance(attempts[-1], dict) else {}
            reason = (
                metadata.get("error_type")
                or last_attempt.get("error_type")
                or getattr(exc, "reason", None)
            )
            status = (
                metadata.get("http_status")
                or metadata.get("status_code")
                or last_attempt.get("http_status")
                or getattr(exc, "status_code", None)
            )
            self.calls.append(
                RemoteCallRecord(
                    latency_ms=int((time.perf_counter() - started) * 1000),
                    error_type=type(exc).__name__,
                    failure_reason=str(reason) if reason is not None else None,
                    http_status=int(status) if isinstance(status, int) else None,
                )
            )
            return self._abstain(request, current, f"gateway_failure:{type(exc).__name__}", fallback=True)

        routing = response.routing_metadata or {}
        record = RemoteCallRecord(
            actual_model=response.actual_model or response.resolved_model or response.route.model,
            actual_provider=response.actual_provider or response.route.provider,
            latency_ms=response.latency_ms or int((time.perf_counter() - started) * 1000),
            input_tokens=response.input_tokens,
            output_tokens=response.output_tokens,
            estimated_cost_usd=response.estimated_cost_usd,
            billed_cost_usd=response.billed_cost_usd,
            finish_reason=response.finish_reason,
            tier=str(routing.get("tier")) if routing.get("tier") is not None else None,
        )
        self.calls.append(record)
        if self._require_zero_cost and (
            response.estimated_cost_usd > 0
            or (response.billed_cost_usd or 0.0) > 0
            or (response.input_price_per_million or 0.0) > 0
            or (response.output_price_per_million or 0.0) > 0
            or (response.request_price_usd or 0.0) > 0
        ):
            return self._abstain(request, current, "priced_response_rejected", fallback=True)
        try:
            payload = _parse_model_json(response.content or "")
            return self._validate_payload(payload, request, current)
        except (ValueError, ValidationError, json.JSONDecodeError):
            return self._abstain(request, current, "schema_invalid", fallback=True)
