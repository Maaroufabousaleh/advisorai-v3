"""LayaSidecarAdapter: strict validation, fail-closed abstain, privacy gate."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from uuid import uuid4

import pytest

from advisorai.decision import (
    PROBABILITY_SUM_TOLERANCE,
    DecisionModelArtifact,
    DecisionModelInput,
    DecisionProposal,
    DecisionStance,
    LayaSidecarAdapter,
)
from advisorai.ports import GatewayDataClass

NOW = datetime(2026, 12, 11, 12, tzinfo=UTC)
MODEL = "convaiinnovations/laya-typed-decisions"


def _artifact():
    return DecisionModelArtifact(
        model_name=MODEL,
        adapter_name="laya-sidecar-v1",
        code_hash="c" * 64,
        config_hash="d" * 64,
        snapshot_id=uuid4(),
    )


def _input(**updates):
    values = {
        "mission_id": uuid4(),
        "snapshot_id": uuid4(),
        "evidence_ids": (uuid4(), uuid4()),
        "consensus": "venue tape complete; momentum strongly positive; breakout with volume",
        "gate_passed": True,
    }
    values.update(updates)
    return DecisionModelInput(**values)


def _valid_response(**answer_updates):
    answer = {
        "type": "choice",
        "choice": "long",
        "probabilities": {"long": 0.7, "short": 0.1, "flat": 0.2},
        "confidence": 0.39,
        "answer_confidence": 0.7,
    }
    answer.update(answer_updates)
    return {"model": MODEL, "answers": {"stance": answer}, "usage": {"input_tokens": 40, "output_tokens": 0}}


class FakeTransport:
    def __init__(self, response=None, *, raises=None):
        self.response = _valid_response() if response is None else response
        self.raises = raises
        self.calls = []

    def __call__(self, url, payload, timeout, headers):
        self.calls.append({"url": url, "payload": payload, "timeout": timeout, "headers": headers})
        if self.raises is not None:
            raise self.raises
        return self.response


def _adapter(transport, **kwargs):
    return LayaSidecarAdapter(_artifact(), transport=transport, **kwargs)


def test_valid_choice_becomes_typed_proposal_with_trusted_identity():
    transport = FakeTransport()
    request = _input()
    proposal = _adapter(transport).propose(request, now=NOW)
    assert isinstance(proposal, DecisionProposal)
    assert proposal.stance is DecisionStance.LONG
    assert proposal.calibrated_confidence == Decimal("0.7")
    assert proposal.uncertainty == Decimal("0.3")
    assert proposal.evidence_ids == request.evidence_ids
    assert proposal.mission_id == request.mission_id
    assert proposal.abstained is False
    assert len(transport.calls) == 1
    sent = transport.calls[0]
    assert sent["url"].endswith("/v1/systemone")
    assert sent["payload"]["model"] == MODEL
    assert sent["payload"]["questions"]["stance"]["type"] == "choice"
    assert set(sent["payload"]["questions"]["stance"]["criteria"]) == {"long", "short", "flat"}


def test_gate_failure_abstains_without_dispatch():
    transport = FakeTransport()
    proposal = _adapter(transport).propose(_input(gate_passed=False), now=NOW)
    assert proposal.stance is DecisionStance.ABSTAIN
    assert proposal.calibrated_confidence == Decimal("0")
    assert transport.calls == []


def test_no_evidence_abstains_without_dispatch():
    transport = FakeTransport()
    proposal = _adapter(transport).propose(_input(evidence_ids=()), now=NOW)
    assert proposal.stance is DecisionStance.ABSTAIN
    assert transport.calls == []


def test_restricted_data_abstains_without_dispatch():
    for data_class in (GatewayDataClass.CONFIDENTIAL, GatewayDataClass.SECRET_EXECUTION):
        transport = FakeTransport()
        proposal = _adapter(transport, data_class=data_class).propose(_input(), now=NOW)
        assert proposal.stance is DecisionStance.ABSTAIN
        assert "privacy_not_public" in proposal.rationale
        assert transport.calls == []


def test_transport_failure_abstains():
    transport = FakeTransport(raises=ConnectionError("refused"))
    adapter = _adapter(transport)
    proposal = adapter.propose(_input(), now=NOW)
    assert proposal.stance is DecisionStance.ABSTAIN
    assert proposal.fallback_used is True
    assert adapter.last_call is not None and adapter.last_call.error_type == "ConnectionError"


@pytest.mark.parametrize(
    "response",
    [
        _valid_response(choice="sideways"),
        _valid_response(probabilities={"long": 0.7, "short": 0.1, "flat": 0.21}),
        _valid_response(probabilities={"long": 0.7, "short": 0.3}),
        _valid_response(probabilities={"long": 0.7, "short": 0.1, "flat": 0.2, "abstain": 0.0}),
        _valid_response(answer_confidence=1.5),
        _valid_response(answer_confidence=0),
        _valid_response(type="score"),
        {**_valid_response(), "model": "some/other-model"},
        {"model": MODEL, "answers": {}},
        {"model": MODEL, "answers": {"stance": _valid_response()["answers"]["stance"], "extra": {}}},
        {"error": {"type": "inference_failed", "message": "boom"}},
    ],
)
def test_invalid_responses_abstain_never_coerced(response):
    proposal = _adapter(FakeTransport(response)).propose(_input(), now=NOW)
    assert proposal.stance is DecisionStance.ABSTAIN
    assert proposal.fallback_used is True
    assert "schema_invalid" in proposal.rationale


def test_non_loopback_base_url_refused_at_construction():
    for url in ("http://192.168.1.5:18765", "https://example.com:18765", "ftp://127.0.0.1:18765"):
        with pytest.raises(ValueError, match="loopback"):
            LayaSidecarAdapter(_artifact(), base_url=url, transport=FakeTransport())


def test_loopback_variants_accepted():
    for url in ("http://127.0.0.1:18765", "http://localhost:18765", "http://[::1]:18765"):
        assert LayaSidecarAdapter(_artifact(), base_url=url, transport=FakeTransport()) is not None


# --- Round-2 tolerance arm (prereg 2026-12-13 §2) -----------------------------

_TOLERANT = {"probability_sum_tolerance": PROBABILITY_SUM_TOLERANCE}


def _tolerant_adapter(response):
    return _adapter(FakeTransport(response), **_TOLERANT)


def test_tolerance_constant_is_2e4():
    assert PROBABILITY_SUM_TOLERANCE == Decimal("0.0002")


@pytest.mark.parametrize(
    "probabilities,expected_argmax",
    [
        # sum 0.9998 (residual +0.0002): repaired onto argmax long.
        ({"long": 0.6998, "short": 0.1, "flat": 0.2}, "long"),
        # sum 1.0002 (residual -0.0002): repaired onto argmax long.
        ({"long": 0.7002, "short": 0.1, "flat": 0.2}, "long"),
        # sum 0.9999 with argmax short: residual lands on short, not choice.
        ({"long": 0.1, "short": 0.6999, "flat": 0.2}, "short"),
    ],
)
def test_tolerance_repairs_rounding_residual_to_argmax(probabilities, expected_argmax):
    proposal = _tolerant_adapter(_valid_response(probabilities=probabilities)).propose(_input(), now=NOW)
    assert proposal.stance is DecisionStance.LONG
    assert proposal.abstained is False
    assert sum(proposal.probabilities.values(), Decimal("0")) == Decimal("1")
    expected = {key: Decimal(str(value)) for key, value in probabilities.items()}
    expected[expected_argmax] += Decimal("1") - sum(expected.values(), Decimal("0"))
    assert proposal.probabilities == expected


@pytest.mark.parametrize(
    "probabilities",
    [
        {"long": 0.71, "short": 0.1, "flat": 0.2},  # sum 1.01: adversarial +0.01
        {"long": 0.61, "short": 0.1, "flat": 0.2},  # sum 0.91: off by 0.09
        {"long": 0.7, "short": 0.1, "flat": 0.1},  # sum 0.9: adversarial -0.1
        {"long": 0.7103, "short": 0.1, "flat": 0.2},  # sum 1.0103: outside tolerance
        {"long": 0.7003, "short": 0.1, "flat": 0.2},  # sum 1.0003: just outside ±2e-4
        {"long": 0.6997, "short": 0.1, "flat": 0.2},  # sum 0.9997: just outside ±2e-4
    ],
)
def test_tolerance_adversarial_sums_abstain(probabilities):
    proposal = _tolerant_adapter(_valid_response(probabilities=probabilities)).propose(_input(), now=NOW)
    assert proposal.stance is DecisionStance.ABSTAIN
    assert proposal.fallback_used is True
    assert "schema_invalid" in proposal.rationale


def test_strict_mode_rejects_every_non_one_sum_including_tolerance_band():
    for probabilities in (
        {"long": 0.6998, "short": 0.1, "flat": 0.2},
        {"long": 0.7002, "short": 0.1, "flat": 0.2},
    ):
        proposal = _adapter(FakeTransport(_valid_response(probabilities=probabilities))).propose(
            _input(), now=NOW
        )
        assert proposal.stance is DecisionStance.ABSTAIN
        assert "schema_invalid" in proposal.rationale


def test_tolerance_repair_tie_breaks_to_long_first():
    # long and short tie at the argmax; the residual lands on long (fixed
    # long > short > flat order), deterministically.
    response = _valid_response(
        choice="short",
        probabilities={"long": 0.4, "short": 0.4, "flat": 0.1998},
    )
    proposal = _tolerant_adapter(response).propose(_input(), now=NOW)
    assert proposal.abstained is False
    assert proposal.probabilities["long"] == Decimal("0.4002")
    assert proposal.probabilities["short"] == Decimal("0.4")
    assert sum(proposal.probabilities.values(), Decimal("0")) == Decimal("1")


def test_negative_tolerance_refused_at_construction():
    with pytest.raises(ValueError, match="probability_sum_tolerance"):
        _adapter(FakeTransport(), probability_sum_tolerance=Decimal("-0.001"))


def test_kev_shaped_response_validates_with_confidence_only():
    # Upstream kev.serve: model "kev-latest", choice answers carry
    # `confidence` and `probabilities` but no `answer_confidence`.
    answer = {
        "type": "choice",
        "choice": "short",
        "confidence": 0.44,
        "probabilities": {"long": 0.2, "short": 0.55, "flat": 0.2498},
    }
    response = {"model": "kev-latest", "answers": {"stance": answer}, "usage": {"input_tokens": 40}}
    adapter = _adapter(
        FakeTransport(response),
        model="kev-latest",
        backend_label="kev sidecar",
        **_TOLERANT,
    )
    proposal = adapter.propose(_input(), now=NOW)
    assert proposal.stance is DecisionStance.SHORT
    assert proposal.calibrated_confidence == Decimal("0.44")
    assert sum(proposal.probabilities.values(), Decimal("0")) == Decimal("1")
    assert proposal.probabilities["short"] == Decimal("0.5502")
    assert proposal.rationale.startswith("kev sidecar:")


def test_kev_shaped_response_rejected_under_wrong_pinned_model():
    answer = {
        "type": "choice",
        "choice": "short",
        "confidence": 0.44,
        "probabilities": {"long": 0.2, "short": 0.55, "flat": 0.25},
    }
    response = {"model": "kev-latest", "answers": {"stance": answer}}
    proposal = _adapter(FakeTransport(response), **_TOLERANT).propose(_input(), now=NOW)
    assert proposal.stance is DecisionStance.ABSTAIN
    assert "schema_invalid" in proposal.rationale
