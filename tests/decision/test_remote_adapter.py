"""RemoteDecisionAdapter: strict validation, fail-closed abstain, privacy gate.

Fake gateway only — no network, no credentials.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from decimal import Decimal
from uuid import uuid4

from advisorai.decision import (
    DecisionModelArtifact,
    DecisionModelInput,
    DecisionProposal,
    DecisionStance,
    RemoteDecisionAdapter,
)
from advisorai.ports import (
    GatewayDataClass,
    GatewayInvocationMode,
    GatewayRequest,
    GatewayResponse,
    GatewayRoute,
)

NOW = datetime(2026, 12, 11, 12, tzinfo=UTC)
ROUTE = GatewayRoute(provider="fake/model:free", model="fake/model:free", gateway="openrouter", schema_mode="text")


def _artifact():
    return DecisionModelArtifact(
        model_name="fake/model:free",
        adapter_name="remote-decision-v1",
        code_hash="c" * 64,
        config_hash="d" * 64,
        snapshot_id=uuid4(),
    )


class FakeGateway:
    """ModelGatewayPort double returning canned TEXT content."""

    def __init__(self, content: str = "", *, cost: float = 0.0, raises: Exception | None = None):
        self.content = content
        self.cost = cost
        self.raises = raises
        self.requests: list[GatewayRequest] = []

    @property
    def name(self) -> str:
        return "fake"

    def complete(self, request: GatewayRequest) -> GatewayResponse:
        self.requests.append(request)
        if self.raises is not None:
            raise self.raises
        return GatewayResponse(
            request_id=request.request_id,
            route=request.route,
            requested_route=request.route,
            content=self.content,
            invocation_mode=GatewayInvocationMode.TEXT,
            latency_ms=123,
            input_tokens=321,
            output_tokens=111,
            estimated_cost_usd=self.cost,
            billed_cost_usd=self.cost if self.cost else 0.0,
            actual_provider="fake",
            actual_model="fake/model:free",
            actual_gateway="openrouter",
            routing_metadata={"tier": "L1"},
        )


def _input(**updates):
    values = {
        "mission_id": uuid4(),
        "snapshot_id": uuid4(),
        "evidence_ids": (uuid4(), uuid4()),
        "consensus": "venue tape complete; momentum positive; base rate 45%",
        "gate_passed": True,
    }
    values.update(updates)
    return DecisionModelInput(**values)


def _valid_payload(**updates):
    payload = {
        "stance": "flat",
        "probabilities": {"long": 0.2, "short": 0.2, "flat": 0.6},
        "calibrated_confidence": 0.5,
        "score": 0,
        "uncertainty": 0.5,
        "horizon": "1h",
        "regime_class": None,
        "rationale": "synthetic packet is mixed",
    }
    payload.update(updates)
    return json.dumps(payload)


def _adapter(gateway, **kwargs):
    return RemoteDecisionAdapter(_artifact(), gateway, ROUTE, **kwargs)


def test_valid_model_output_becomes_typed_proposal_with_trusted_identity():
    gateway = FakeGateway(_valid_payload())
    request = _input()
    proposal = _adapter(gateway).propose(request, now=NOW)
    assert isinstance(proposal, DecisionProposal)
    assert proposal.stance is DecisionStance.FLAT
    assert proposal.probabilities["flat"] == Decimal("0.6")
    assert proposal.mission_id == request.mission_id
    assert proposal.snapshot_id == request.snapshot_id
    assert proposal.evidence_ids == request.evidence_ids
    assert len(gateway.requests) == 1
    sent = gateway.requests[0]
    assert sent.invocation_mode is GatewayInvocationMode.TEXT
    assert sent.data_class is GatewayDataClass.PUBLIC
    assert sent.privacy_class == "non_secret"
    assert sent.min_tier == "L1"
    # TierRouter classification stays public via data_class=PUBLIC.
    from advisorai.gateway.tier_router import classify_request

    assert classify_request(sent).privacy_class == "public"


def test_records_actual_model_cost_and_latency():
    adapter = _adapter(FakeGateway(_valid_payload()))
    adapter.propose(_input(), now=NOW)
    record = adapter.last_call
    assert record is not None and record.dispatched
    assert record.actual_model == "fake/model:free"
    assert record.latency_ms == 123
    assert record.input_tokens == 321 and record.output_tokens == 111
    assert record.estimated_cost_usd == 0.0
    assert record.tier == "L1"


def test_schema_invalid_outputs_abstain_never_coerced_stance():
    bad_outputs = [
        "not json at all",
        json.dumps({"stance": "LONG", "probabilities": {"long": 1}}),
        _valid_payload(stance="buy"),
        _valid_payload(stance="long", probabilities={"long": 0.9, "short": 0.5}),
        _valid_payload(calibrated_confidence=1.5),
        _valid_payload(extra_field="smuggled"),
        json.dumps({"stance": "long"}),
        _valid_payload(stance="abstain", calibrated_confidence=0.9),
    ]
    for content in bad_outputs:
        proposal = _adapter(FakeGateway(content)).propose(_input(), now=NOW)
        assert proposal.stance is DecisionStance.ABSTAIN, content
        assert proposal.abstained is True
        assert proposal.calibrated_confidence == Decimal("0")
        assert proposal.fallback_used is True

def test_transport_failure_records_sanitized_reason_and_status():
    class FakeTransportError(Exception):
        status_code = 429
        failure_metadata = {"error_type": "http_429"}

    adapter = _adapter(FakeGateway(raises=FakeTransportError("boom")))
    proposal = adapter.propose(_input(), now=NOW)
    assert proposal.stance is DecisionStance.ABSTAIN
    record = adapter.last_call
    assert record is not None
    assert record.failure_reason == "http_429"
    assert record.http_status == 429


def test_model_identity_smuggling_is_rejected():
    payload = _valid_payload(mission_id=str(uuid4()), snapshot_id=str(uuid4()))
    proposal = _adapter(FakeGateway(payload)).propose(_input(), now=NOW)
    assert proposal.stance is DecisionStance.ABSTAIN


def test_gate_failure_abstains_without_dispatch():
    gateway = FakeGateway(_valid_payload(stance="long", probabilities={"long": 1.0}))
    proposal = _adapter(gateway).propose(
        _input(gate_passed=False, evidence_ids=(), missing_evidence=("evidence_expired",)), now=NOW
    )
    assert proposal.stance is DecisionStance.ABSTAIN
    assert gateway.requests == []


def test_restricted_data_abstains_without_dispatch():
    for data_class in (GatewayDataClass.CONFIDENTIAL, GatewayDataClass.SECRET_EXECUTION, GatewayDataClass.UNCLASSIFIED):
        gateway = FakeGateway(_valid_payload())
        proposal = _adapter(gateway, data_class=data_class).propose(_input(), now=NOW)
        assert proposal.stance is DecisionStance.ABSTAIN
        assert gateway.requests == []


def test_transport_failure_and_priced_response_abstain():
    failing = FakeGateway(raises=RuntimeError("boom"))
    proposal = _adapter(failing).propose(_input(), now=NOW)
    assert proposal.stance is DecisionStance.ABSTAIN and proposal.fallback_used is True

    priced = FakeGateway(_valid_payload(), cost=0.01)
    proposal = _adapter(priced).propose(_input(), now=NOW)
    assert proposal.stance is DecisionStance.ABSTAIN
    assert "priced_response_rejected" in proposal.rationale


def test_model_abstain_is_typed_abstain():
    content = _valid_payload(stance="abstain", calibrated_confidence=0, probabilities={"flat": 1.0})
    proposal = _adapter(FakeGateway(content)).propose(_input(), now=NOW)
    assert proposal.stance is DecisionStance.ABSTAIN
    assert proposal.abstained is True
    assert proposal.calibrated_confidence == Decimal("0")
