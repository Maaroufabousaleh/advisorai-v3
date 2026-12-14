"""Laya sidecar ``DecisionModelPort`` adapter over loopback HTTP.

Laya (`laya==0.6.0`, checkpoint ``convaiinnovations/laya-typed-decisions``)
cannot enter the main environment: it hard-depends on ``vegaml`` ->
``transformers>=5.17`` while AdvisorAI pins ``transformers>=5.5,<5.6``
(docs/plans/laya-identification-2026-12-11.md §2.4). It therefore runs in an
isolated sidecar venv (`model_runtimes/laya-encoder/server.py`) exposing the
upstream TypeSafe Jev ``POST /v1/systemone`` wire shape on loopback only;
this adapter is the main-process half and speaks HTTP to it.

Fail-closed contract (mirrors :class:`RemoteDecisionAdapter`):

* privacy: only ``PUBLIC`` data with privacy class ``public`` may be
  dispatched. The sidecar is local, so restricted data *could* be sent to
  it, but v1 policy deliberately keeps the same public-only rule as the
  remote adapter — any other class yields a typed ABSTAIN with zero
  dispatch;
* evidence gate: ``gate_passed is False`` or no evidence ids yields a
  typed ABSTAIN without dispatch — the model can never rehabilitate a
  failed evidence gate (this makes abstention on the gate-fail set 1.0
  by construction, not a model property);
* transport, malformed, or schema-invalid responses (wrong model,
  unknown choice, probability keys other than long/short/flat,
  probabilities not summing to one, confidence out of range) yield a
  typed ABSTAIN, never a coerced or renormalised stance. The one
  preregistered exception (round 2, opt-in per instance via
  ``probability_sum_tolerance``) repairs a probability sum off by at
  most the tolerance by adding the residual to the argmax probability
  at this boundary, so the downstream sum-to-1 validator (1e-6) sees
  an exact 1; anything outside the tolerance still abstains, and the
  default tolerance 0 keeps the strict round-1 behaviour byte-identical;
* identity fields (mission, snapshot, artifact, evidence ids, expiry)
  are always stamped by this adapter from the request, never taken from
  the sidecar response;
* base URL must be loopback (127.0.0.1 / localhost / ::1); anything else
  is refused at construction.

Shadow-only: nothing in the default session wiring constructs this
adapter. ``ReferenceDecisionAdapter`` remains the qualified default.
"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any
from urllib.parse import urlparse

from pydantic import ValidationError

from advisorai.ports import GatewayDataClass

from . import DecisionModelArtifact, DecisionModelInput, DecisionProposal, DecisionStance

STATE_VERSION = "laya-sidecar-state-v1"
ADAPTER_VERSION = "laya-sidecar-v1"
DEFAULT_MODEL = "convaiinnovations/laya-typed-decisions"
DEFAULT_BASE_URL = "http://127.0.0.1:18765"
_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
_PROBABILITY_KEYS = frozenset({"long", "short", "flat"})
_PROBABILITY_ORDER = ("long", "short", "flat")
# Round-2 tolerance arm (docs/plans/decision-models-round2-prereg-2026-12-13.md §2).
PROBABILITY_SUM_TOLERANCE = Decimal("0.0002")

# Transport: (url, payload, timeout_seconds, headers) -> parsed JSON dict.
Transport = Callable[[str, dict[str, Any], float, dict[str, str]], dict[str, Any]]

_STANCE_INSTRUCTIONS = (
    "Given the evidence packet in the state, choose the trading stance the "
    "evidence supports: long if the evidence supports opening a long "
    "position, short if it supports a short position, flat if the evidence "
    "is weak, mixed, or insufficient for a directional position."
)
_CRITERIA = {
    "long": "evidence supports a long directional position",
    "short": "evidence supports a short directional position",
    "flat": "evidence is weak, mixed, conflicting, or insufficient to act",
}


@dataclass(frozen=True, slots=True)
class LayaCallRecord:
    """Sanitised per-dispatch metrics (no packet content recorded)."""

    latency_ms: int = 0
    http_status: int | None = None
    error_type: str | None = None
    failure_reason: str | None = None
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


def _urllib_transport(url: str, payload: dict[str, Any], timeout: float, headers: dict[str, str]) -> dict[str, Any]:
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", **headers},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310 - loopback-validated
        parsed = json.loads(response.read().decode("utf-8"))
    if not isinstance(parsed, dict):
        raise ValueError("sidecar response must be a JSON object")
    return parsed


class LayaSidecarAdapter:
    """``DecisionModelPort`` delegating synthesis to a loopback Laya sidecar.

    ``transport`` is injectable for offline tests; the default posts to
    ``{base_url}/v1/systemone`` with the upstream
    ``{model, state, questions}`` shape.
    """

    def __init__(
        self,
        artifact: DecisionModelArtifact,
        *,
        base_url: str = DEFAULT_BASE_URL,
        model: str = DEFAULT_MODEL,
        data_class: GatewayDataClass = GatewayDataClass.PUBLIC,
        privacy_class: str = "public",
        timeout_seconds: float = 60.0,
        horizon_hours: int = 1,
        api_key: str | None = None,
        transport: Transport | None = None,
        probability_sum_tolerance: Decimal = Decimal("0"),
        backend_label: str = "laya sidecar",
    ) -> None:
        parsed_url = urlparse(base_url)
        if parsed_url.scheme not in ("http", "https") or (parsed_url.hostname or "").lower() not in _LOOPBACK_HOSTS:
            raise ValueError("laya sidecar base_url must be a loopback HTTP(S) URL")
        if timeout_seconds <= 0 or horizon_hours < 1:
            raise ValueError("laya sidecar limits must be positive")
        if not (Decimal("0") <= probability_sum_tolerance < Decimal("1")):
            raise ValueError("probability_sum_tolerance must be in [0, 1)")
        self._artifact = artifact
        self._base_url = base_url.rstrip("/")
        self._model = model
        self._data_class = data_class
        self._privacy_class = privacy_class.strip().lower()
        self._timeout_seconds = float(timeout_seconds)
        self._horizon = timedelta(hours=int(horizon_hours))
        self._api_key = api_key
        self._probability_sum_tolerance = probability_sum_tolerance
        self._backend_label = backend_label
        self._transport: Transport = transport or _urllib_transport
        self.calls: list[LayaCallRecord] = []

    @property
    def artifact(self) -> DecisionModelArtifact:
        return self._artifact

    @property
    def last_call(self) -> LayaCallRecord | None:
        return self.calls[-1] if self.calls else None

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
            rationale=f"{self._backend_label} adapter abstained: {reason}",
        )

    def _state(self, request: DecisionModelInput) -> str:
        # Deterministic, versioned serialisation: the port input carries the
        # consensus text and flags, not numerics, so this mapping is the
        # replayable contract between adapter and sidecar.
        return json.dumps(
            {
                "state_version": STATE_VERSION,
                "consensus": request.consensus,
                "evidence_ids": [str(item) for item in request.evidence_ids],
                "missing_evidence": list(request.missing_evidence),
                "disagreement": list(request.disagreement),
                "gate_passed": request.gate_passed,
            },
            sort_keys=True,
        )

    def _validate_answer(self, payload: Any, request: DecisionModelInput, now: datetime) -> DecisionProposal:
        if not isinstance(payload, dict):
            raise ValueError("sidecar response must be a JSON object")
        if payload.get("model") != self._model:
            raise ValueError("sidecar response model does not match the pinned model")
        answers = payload.get("answers")
        if not isinstance(answers, dict) or set(answers) != {"stance"}:
            raise ValueError("sidecar answers must contain exactly the stance question")
        answer = answers["stance"]
        if not isinstance(answer, dict) or answer.get("type") != "choice":
            raise ValueError("stance answer must be a choice answer")
        choice = answer.get("choice")
        if choice not in _PROBABILITY_KEYS:
            raise ValueError("stance choice is not an admitted stance")
        probabilities_raw = answer.get("probabilities")
        if not isinstance(probabilities_raw, dict) or set(probabilities_raw) != _PROBABILITY_KEYS:
            raise ValueError("probabilities must cover exactly long/short/flat")
        probabilities = {key: _decimal(value) for key, value in probabilities_raw.items()}
        if any(not (Decimal("0") <= value <= Decimal("1")) for value in probabilities.values()):
            raise ValueError("probability out of range")
        total = sum(probabilities.values(), Decimal("0"))
        if total != Decimal("1"):
            if self._probability_sum_tolerance == 0 or abs(total - Decimal("1")) > self._probability_sum_tolerance:
                raise ValueError("probabilities must sum to one")
            # Tolerance mode: move the rounding residual onto the argmax
            # probability (ties: first in long/short/flat order), making
            # the sum exactly 1 for the downstream 1e-6 validator.
            argmax_key = max(_PROBABILITY_ORDER, key=lambda key: probabilities[key])
            repaired = probabilities[argmax_key] + (Decimal("1") - total)
            if not (Decimal("0") <= repaired <= Decimal("1")):
                raise ValueError("probability out of range after tolerance repair")
            probabilities[argmax_key] = repaired
        # `answer_confidence` is Laya's calibrated confidence; `confidence`
        # is its entropy-based companion. Prefer the calibrated field and
        # validate whichever is present; never invent one.
        confidence_raw = answer.get("answer_confidence", answer.get("confidence"))
        if confidence_raw is None:
            raise ValueError("stance answer carries no confidence")
        confidence = _decimal(confidence_raw)
        if not (Decimal("0") < confidence <= Decimal("1")):
            raise ValueError("confidence out of range for a non-abstain stance")
        for field in ("confidence", "answer_confidence"):
            if field in answer:
                value = _decimal(answer[field])
                if not (Decimal("0") <= value <= Decimal("1")):
                    raise ValueError(f"{field} out of range")
        stance = DecisionStance(choice)
        return DecisionProposal(
            mission_id=request.mission_id,
            snapshot_id=request.snapshot_id,
            model_artifact_id=self._artifact.artifact_id,
            adapter_name=self._artifact.adapter_name,
            stance=stance,
            probabilities=probabilities,
            calibrated_confidence=confidence,
            score=Decimal("0"),
            horizon="1h",
            uncertainty=Decimal("1") - confidence,
            evidence_ids=request.evidence_ids,
            missing_evidence=request.missing_evidence,
            disagreement=request.disagreement,
            expires_at=now + self._horizon,
            abstained=False,
            fallback_used=False,
            rationale=f"{self._backend_label}: typed choice over the evidence packet",
        )

    def propose(self, request: DecisionModelInput, *, now: datetime) -> DecisionProposal:
        current = now.astimezone(UTC) if now.tzinfo is not None else now.replace(tzinfo=UTC)
        if self._data_class is not GatewayDataClass.PUBLIC or self._privacy_class != "public":
            self.calls.append(LayaCallRecord(dispatched=False, error_type="privacy_not_public"))
            return self._abstain(request, current, "privacy_not_public", fallback=True)
        if not request.gate_passed or not request.evidence_ids:
            self.calls.append(LayaCallRecord(dispatched=False, error_type="evidence_gate_not_passed"))
            return self._abstain(request, current, "evidence_gate_not_passed", fallback=True)

        payload = {
            "model": self._model,
            "state": self._state(request),
            "questions": {
                "stance": {
                    "type": "choice",
                    "instructions": _STANCE_INSTRUCTIONS,
                    "criteria": dict(_CRITERIA),
                }
            },
        }
        headers = {"Authorization": f"Bearer {self._api_key}"} if self._api_key else {}
        started = time.perf_counter()
        try:
            response = self._transport(
                f"{self._base_url}/v1/systemone", payload, self._timeout_seconds, headers
            )
        except urllib.error.HTTPError as exc:
            self.calls.append(
                LayaCallRecord(
                    latency_ms=int((time.perf_counter() - started) * 1000),
                    http_status=exc.code,
                    error_type="http_error",
                    failure_reason=exc.reason,
                )
            )
            return self._abstain(request, current, f"transport_failure:{exc.code}", fallback=True)
        except Exception as exc:  # boundary: transport failure -> typed ABSTAIN
            self.calls.append(
                LayaCallRecord(
                    latency_ms=int((time.perf_counter() - started) * 1000),
                    error_type=type(exc).__name__,
                    failure_reason=str(exc)[:200],
                )
            )
            return self._abstain(request, current, f"transport_failure:{type(exc).__name__}", fallback=True)
        self.calls.append(LayaCallRecord(latency_ms=int((time.perf_counter() - started) * 1000)))
        try:
            return self._validate_answer(response, request, current)
        except (ValueError, ValidationError, KeyError, TypeError):
            return self._abstain(request, current, "schema_invalid", fallback=True)
