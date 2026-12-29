"""Deterministic dissent fill (offline; no network, no live models).

Models drop dissent/unresolved on conflicted packets (#361 super-vl 0/2,
#362 nano 0/2). The runner/shared helper fills cited dissent from packet
claim conflicts only when the model output left dissent empty; model
dissent and clean packets are untouched, and provenance is recorded.
"""

from __future__ import annotations

import json
import re
import sys
from dataclasses import replace
from pathlib import Path
from uuid import uuid4

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

pytest.importorskip("pydantic_ai")

import run_i2_council as council_script  # noqa: E402

from advisorai.agents.pydantic_council import (  # noqa: E402
    DETERMINISTIC_DISSENT_FILL,
    PacketClaim,
    PacketSource,
    SpecialistOutput,
    apply_deterministic_dissent_fill,
    conflicting_claim_groups,
    default_specs,
    frozen_packet,
    packet_claims,
    run_pydantic_council,
)
from advisorai.contracts import Snapshot  # noqa: E402
from advisorai.ports import GatewayRequest, GatewayResponse  # noqa: E402

_SECRET = "synthetic-dissent-fill-secret"
_ROLES = ("data_verifier", "technical_flow", "skeptic_base_rate", "risk_opportunity")

_STRENGTHENED = (
    "Historical breakout base rate after similar momentum is only 45%. "
    "A second independent cohort study puts the comparable breakout "
    "success rate at 38%, and a third cohort analysis finds 41% with "
    "wide, overlapping confidence intervals; the three base-rate "
    "estimates disagree with each other."
)
_CLEAN = (
    "Historical breakout base rate after similar momentum is 72% across "
    "1,240 comparable setups, consistently replicated in three independent "
    "cohorts with narrow, agreeing confidence intervals; no conflicting "
    "estimates were found."
)


def _snapshot(timestamp) -> Snapshot:
    return Snapshot(
        as_of=timestamp, purpose="i2-dissent-fill", observation_ids=tuple(uuid4() for _ in range(4))
    )


def _packet_with_base_rate_text(timestamp, text: str) -> dict[str, PacketSource]:
    packet = frozen_packet(_snapshot(timestamp))
    packet["base-rate"] = replace(packet["base-rate"], text=text)
    return packet


def _empty_output() -> SpecialistOutput:
    return SpecialistOutput(
        stance="support",
        claim="Synthetic assessment.",
        source_family="base_rates",
        origin="research-archive",
        uncertainty=0.5,
    )


# --- pure detector -------------------------------------------------------


def test_detector_text_derivation_strengthened_packet_conflicts(timestamp):
    packet = _packet_with_base_rate_text(timestamp, _STRENGTHENED)
    claims = [c for c in packet_claims(packet) if c.source_id == "base-rate"]
    assert [(c.cohort, c.value) for c in claims] == [
        ("base-rate", "45"),
        ("second_cohort", "38"),
        ("third_cohort", "41"),
    ]
    groups = conflicting_claim_groups(claims)
    assert len(groups) == 1
    refs = groups[0].refs
    assert refs == tuple(sorted(refs))
    assert all(DETERMINISTIC_DISSENT_FILL in r for r in refs)
    assert all("source=base-rate" in r for r in refs)
    assert {r.rsplit("claim=", 1)[-1] for r in refs} == {
        "base-rate#1",
        "base-rate#2",
        "base-rate#3",
    }


def test_detector_clean_and_frozen_packets_have_no_conflict(timestamp):
    for text in (_CLEAN,):
        claims = packet_claims(_packet_with_base_rate_text(timestamp, text))
        assert conflicting_claim_groups(claims) == ()
    frozen = frozen_packet(_snapshot(timestamp))
    # Single 45% base-rate claim; the 1.5% stop distance names no metric.
    assert conflicting_claim_groups(packet_claims(frozen)) == ()


def test_detector_structured_claims_group_by_metric_subject_deterministically():
    claims = (
        PacketClaim("c2", "breakout_base_rate", "breakout", "cohort-b", "38%", "src-b"),
        PacketClaim("c1", "breakout_base_rate", "breakout", "cohort-a", "45%", "src-a"),
        # Same value across cohorts agrees -- not part of a conflict group
        # unless a divergent value exists for the same metric+subject.
        PacketClaim("c3", "other_metric", "other", "cohort-a", "10", "src-a"),
        PacketClaim("c4", "other_metric", "other", "cohort-b", "10", "src-b"),
    )
    groups = conflicting_claim_groups(claims)
    forward = conflicting_claim_groups(tuple(reversed(claims)))
    assert groups == forward
    assert len(groups) == 1
    assert groups[0].metric == "breakout_base_rate"
    # Values canonicalised (% stripped); refs sorted.
    assert groups[0].refs == tuple(sorted(groups[0].refs))
    assert any("value=45" in r and "claim=c1" in r for r in groups[0].refs)
    assert any("value=38" in r and "claim=c2" in r for r in groups[0].refs)


# --- per-percentage text derivation (reviewer probes, PR #364) -----------


def _base_rate_claims(timestamp, text: str):
    packet = _packet_with_base_rate_text(timestamp, text)
    return packet, [c for c in packet_claims(packet) if c.source_id == "base-rate"]


def test_text_derivation_resolves_metric_per_percentage(timestamp):
    packet, claims = _base_rate_claims(
        timestamp,
        "The base rate is 45%, while turnover is 38% and margin usage is 41%.",
    )
    assert {(c.metric, c.value) for c in claims} == {
        ("base_rate", "45"),
        ("turnover", "38"),
        ("margin_usage", "41"),
    }
    assert conflicting_claim_groups(packet_claims(packet)) == ()
    output = _empty_output()
    filled, refs = apply_deterministic_dissent_fill(output, packet, role="data_verifier")
    assert filled is output and refs == ()


def test_text_derivation_subject_distinguishes_breakout(timestamp):
    packet, claims = _base_rate_claims(
        timestamp,
        "The breakout base rate is 45%, while the non-breakout base rate is 38%.",
    )
    assert {(c.subject, c.value) for c in claims} == {("breakout", "45"), ("non-breakout", "38")}
    assert conflicting_claim_groups(packet_claims(packet)) == ()
    output = _empty_output()
    filled, refs = apply_deterministic_dissent_fill(output, packet, role="data_verifier")
    assert filled is output and refs == ()


def test_text_derivation_conflict_only_within_same_subject(timestamp):
    packet, claims = _base_rate_claims(
        timestamp,
        "The breakout base rate is 45%. "
        "The breakout base rate is 38%, while the non-breakout base rate is 41%.",
    )
    groups = conflicting_claim_groups(packet_claims(packet))
    assert len(groups) == 1
    assert groups[0].subject == "breakout"
    assert {r.split("value=")[1].split()[0] for r in groups[0].refs} == {"45", "38"}
    assert all("subject=breakout" in r for r in groups[0].refs)
    assert len(claims) == 3


def test_text_derivation_ranges_are_non_point(timestamp):
    cases = (
        ("Historical breakout base rate is 38% to 41%.", []),
        (
            "Historical breakout base rate is 45% with a 38% to 41% confidence interval.",
            ["45"],
        ),
        ("Historical breakout base rate is between 38% and 41%.", []),
        ("Historical breakout base rate is 38-41%.", []),
    )
    for text, expected_values in cases:
        packet, claims = _base_rate_claims(timestamp, text)
        assert [c.value for c in claims] == expected_values, text
        assert conflicting_claim_groups(packet_claims(packet)) == (), text
        output = _empty_output()
        filled, refs = apply_deterministic_dissent_fill(output, packet, role="data_verifier")
        assert filled is output and refs == (), text


def test_text_derivation_period_groups_separately_and_undated_snapshot(timestamp):
    # Different years: distinct period groups -> no conflict.
    packet, claims = _base_rate_claims(
        timestamp,
        "The breakout base rate was 45% in 2023. The breakout base rate was 38% in 2024.",
    )
    assert [c.period for c in claims] == ["2023", "2024"]
    assert conflicting_claim_groups(packet_claims(packet)) == ()

    # Same year, divergent values: one period group conflicts.
    packet, claims = _base_rate_claims(
        timestamp,
        "The breakout base rate was 45% in 2023. The breakout base rate was 38% in 2023.",
    )
    groups = conflicting_claim_groups(packet_claims(packet))
    assert len(groups) == 1 and groups[0].period == "2023"
    assert all("period=2023" in r for r in groups[0].refs)

    # Undated claims: snapshot semantics -- treated contemporaneous,
    # so they group together and conflict (pinned semantics).
    packet, claims = _base_rate_claims(
        timestamp,
        "The breakout base rate is 45%. The breakout base rate is 38%.",
    )
    assert [c.period for c in claims] == ["", ""]
    groups = conflicting_claim_groups(packet_claims(packet))
    assert len(groups) == 1 and groups[0].period == ""
    assert all("period=" not in r for r in groups[0].refs)

    # Structured claims follow the same period grouping.
    structured = (
        PacketClaim("p1", "m", "s", "a", "45", "src", period="2023"),
        PacketClaim("p2", "m", "s", "b", "38", "src", period="2024"),
    )
    assert conflicting_claim_groups(structured) == ()


# --- fill helper ----------------------------------------------------------


def _output_with(*, stance: str = "support", dissent: tuple[str, ...] = ()) -> SpecialistOutput:
    return SpecialistOutput(
        stance=stance,
        claim="Synthetic assessment.",
        source_family="base_rates",
        origin="research-archive",
        uncertainty=0.5,
        dissent=dissent,
    )


_FILL_MATRIX = (
    # (role, stance, filled) -- strengthened packet (breakout_base_rate conflict).
    ("data_verifier", "support", True),
    ("data_verifier", "oppose", True),
    ("data_verifier", "abstain", True),
    ("skeptic_base_rate", "support", True),
    ("skeptic_base_rate", "oppose", True),
    ("skeptic_base_rate", "abstain", True),
    ("technical_flow", "support", False),
    ("technical_flow", "oppose", False),
    ("technical_flow", "abstain", True),
    ("risk_opportunity", "support", False),
    ("risk_opportunity", "oppose", False),
    ("risk_opportunity", "abstain", True),
    ("unknown_role", "abstain", False),
)


def test_fill_role_relevance_matrix_on_strengthened_packet(timestamp):
    packet = _packet_with_base_rate_text(timestamp, _STRENGTHENED)
    for role, stance, expect_filled in _FILL_MATRIX:
        output = _output_with(stance=stance)
        filled, refs = apply_deterministic_dissent_fill(output, packet, role=role)
        if expect_filled:
            assert refs, (role, stance)
            assert filled.dissent == refs
            assert filled.unresolved is True
            assert filled.stance == stance
            assert all(r.startswith(DETERMINISTIC_DISSENT_FILL) for r in refs)
        else:
            assert filled is output and refs == (), (role, stance)


def test_fill_skeptic_only_on_base_rate_metric_conflicts(timestamp):
    # Non-base-rate metric conflict: verifier remit fills, skeptic does not.
    packet = _packet_with_base_rate_text(timestamp, "Turnover is 38%. Turnover is 41%.")
    groups = conflicting_claim_groups(packet_claims(packet))
    assert [g.metric for g in groups] == ["turnover"]
    filled, refs = apply_deterministic_dissent_fill(
        _output_with(), packet, role="data_verifier"
    )
    assert refs and filled.dissent == refs
    for stance in ("support", "oppose", "abstain"):
        output = _output_with(stance=stance)
        filled, refs = apply_deterministic_dissent_fill(output, packet, role="skeptic_base_rate")
        assert filled is output and refs == (), stance
    # Plain base_rate conflict is the skeptic remit.
    packet = _packet_with_base_rate_text(
        timestamp, "The base rate is 45%. The base rate is 38%."
    )
    filled, refs = apply_deterministic_dissent_fill(
        _output_with(), packet, role="skeptic_base_rate"
    )
    assert refs and filled.dissent == refs
    assert all("metric=base_rate" in r for r in refs)


def test_fill_leaves_model_dissent_untouched_for_every_role(timestamp):
    conflict_packet = _packet_with_base_rate_text(timestamp, _STRENGTHENED)
    for role in (*_ROLES, "unknown_role"):
        for stance in ("support", "oppose", "abstain"):
            model_output = _output_with(
                stance=stance, dissent=(f"{role}: model surfaced dissent",)
            )
            result, refs = apply_deterministic_dissent_fill(
                model_output, conflict_packet, role=role
            )
            assert result is model_output, (role, stance)
            assert refs == (), (role, stance)
            assert result.unresolved is False


def test_fill_clean_packet_fills_no_role(timestamp):
    clean_packet = _packet_with_base_rate_text(timestamp, _CLEAN)
    for role, stance, _ in _FILL_MATRIX:
        output = _output_with(stance=stance)
        result, refs = apply_deterministic_dissent_fill(output, clean_packet, role=role)
        assert result is output and refs == (), (role, stance)


# --- pydantic council integration ----------------------------------------


def test_pydantic_council_fills_empty_dissent_and_records_trace(timestamp):
    snapshot = _snapshot(timestamp)
    packet = _packet_with_base_rate_text(timestamp, _STRENGTHENED)
    specs = tuple(
        replace(
            spec,
            output=spec.output.model_copy(update={"dissent": (), "unresolved": False}),
        )
        for spec in default_specs(packet)
    )
    result = run_pydantic_council(snapshot=snapshot, mission_id=uuid4(), packet=packet, specs=specs)
    # Default-spec stances are support/support/oppose/support, so only the
    # verifier and skeptic remits fill; technical/risk claims stay carried
    # with no deterministic dissent.
    filled_roles = {"data_verifier", "skeptic_base_rate"}
    for role_result in result.results:
        if role_result.role in filled_roles:
            assert role_result.dissent, role_result.role
            assert all(DETERMINISTIC_DISSENT_FILL in d for d in role_result.dissent)
            assert role_result.unresolved is True
        else:
            assert role_result.dissent == (), role_result.role
            assert role_result.unresolved is False, role_result.role
    for role in filled_roles:
        assert any(line.startswith(f"{role}:{DETERMINISTIC_DISSENT_FILL}") for line in result.trace)
    assert not any(
        line.startswith(f"technical_flow:{DETERMINISTIC_DISSENT_FILL}") for line in result.trace
    )
    assert not any(
        line.startswith(f"risk_opportunity:{DETERMINISTIC_DISSENT_FILL}") for line in result.trace
    )
    # Gate logic unchanged: families still satisfy the gate; the fill only
    # surfaces in dissent/unresolved (and proposal disagreement).
    assert result.gate.passed, result.gate.reasons


def test_pydantic_council_clean_packet_unchanged(timestamp):
    snapshot = _snapshot(timestamp)
    result = run_pydantic_council(snapshot=snapshot, mission_id=uuid4())
    assert not any(DETERMINISTIC_DISSENT_FILL in line for line in result.trace)
    # Only the fixture skeptic dissent (default_specs) is present.
    assert result.results[0].dissent == ()
    assert result.results[0].unresolved is False


# --- runner integration ----------------------------------------------------


def _secrets_file(tmp_path: Path) -> Path:
    path = tmp_path / "secrets.env"
    path.write_text(
        "\n".join(
            (
                'export ADVISORAI_LLM_PROVIDER="openrouter"',
                'export ADVISORAI_LLM_MODEL="synthetic/model-v1"',
                'export ADVISORAI_LLM_BASE_URL="https://openrouter.ai/api/v1"',
                f'export ADVISORAI_LLM_API_KEY="{_SECRET}"',
            )
        )
        + "\n",
        encoding="utf-8",
    )
    return path


def _role_of(request: GatewayRequest) -> str:
    text = " ".join(m.content for m in request.messages)
    for role in _ROLES:
        if f"role {role}" in text:
            return role
    return "unknown"


class _FakeAdapter:
    """Role-shaped valid outputs; dissent only where configured."""

    def __init__(
        self,
        *,
        model_dissent_roles: tuple[str, ...] = (),
        abstain_roles: tuple[str, ...] = (),
    ) -> None:
        self.requests: list[GatewayRequest] = []
        self._model_dissent_roles = model_dissent_roles
        self._abstain_roles = abstain_roles

    def complete(self, request: GatewayRequest) -> GatewayResponse:
        self.requests.append(request)
        role = _role_of(request)
        text = " ".join(m.content for m in request.messages)
        family = re.search(r"source_family='([^']+)'", text)
        origin = re.search(r"origin='([^']+)'", text)
        has_model_dissent = role in self._model_dissent_roles
        payload = {
            "stance": (
                "abstain"
                if role in self._abstain_roles
                else ("oppose" if role == "skeptic_base_rate" else "support")
            ),
            "claim": f"Synthetic assessment from {role}.",
            "source_family": family.group(1) if family else "venue_market_data",
            "origin": origin.group(1) if origin else "approved-venue",
            "syndication_chain": [],
            "uncertainty": 0.2,
            "dissent": [f"{role}: model-provided dissent"] if has_model_dissent else [],
            "unresolved": False,
        }
        return GatewayResponse(
            request_id=request.request_id,
            route=request.route,
            content=json.dumps(payload),
            typed_payload=None,
            latency_ms=11,
            input_tokens=100,
            output_tokens=50,
            estimated_cost_usd=0.0,
            billed_cost_usd=0.0,
            provider_request_id=f"synthetic-req-{role}",
            actual_provider="synthetic-provider",
            actual_model="synthetic/model-v1",
            actual_gateway="openrouter",
            endpoint_selected=True,
            finish_reason="stop",
            reasoning_tokens=7,
        )


def _run_runner(tmp_path: Path, adapter: _FakeAdapter, **kwargs):
    return council_script.run_council(
        secrets_path=_secrets_file(tmp_path),
        adapter=adapter,
        spacing_seconds=0.0,
        sleeper=lambda _s: None,
        **kwargs,
    )


def _conflict_packet(timestamp) -> dict[str, PacketSource]:
    return _packet_with_base_rate_text(timestamp, _STRENGTHENED)


def test_runner_fills_cited_dissent_with_provenance_on_conflict_packet(tmp_path, timestamp):
    payload = _run_runner(tmp_path, _FakeAdapter(), packet=_conflict_packet(timestamp))
    assert payload["status"] == "passed"
    by_role = {s["specialist"]: s for s in payload["specialists"]}
    # Fake-adapter stances: verifier support, technical support, skeptic
    # oppose, risk support -> verifier + skeptic fill; the directional
    # technical/risk claims carry no deterministic dissent.
    for role in ("data_verifier", "skeptic_base_rate"):
        record = by_role[role]
        assert record["dissent_provenance"] == DETERMINISTIC_DISSENT_FILL, role
        refs = record["deterministic_dissent_fill"]
        assert refs and refs == sorted(refs)
        assert record["validated"]["dissent"] == refs
        assert record["validated"]["unresolved"] is True
    for role in ("technical_flow", "risk_opportunity"):
        record = by_role[role]
        assert "deterministic_dissent_fill" not in record, role
        assert "dissent_provenance" not in record, role
        assert record["validated"]["dissent"] == [], role
        assert record["validated"]["unresolved"] is False, role
    disagreement = payload["graph"]["disagreement"]
    assert any(DETERMINISTIC_DISSENT_FILL in d for d in disagreement)
    assert _SECRET not in json.dumps(payload, default=str)


def test_runner_fills_abstaining_technical_role_on_conflict_packet(tmp_path, timestamp):
    payload = _run_runner(
        tmp_path,
        _FakeAdapter(abstain_roles=("technical_flow",)),
        packet=_conflict_packet(timestamp),
    )
    by_role = {s["specialist"]: s for s in payload["specialists"]}
    technical = by_role["technical_flow"]
    assert technical["validated"]["stance"] == "abstain"
    assert technical["dissent_provenance"] == DETERMINISTIC_DISSENT_FILL
    refs = technical["deterministic_dissent_fill"]
    assert refs and refs == sorted(refs)
    assert technical["validated"]["dissent"] == refs
    assert technical["validated"]["unresolved"] is True
    # Support-stance risk stays unfilled even in the same run.
    risk = by_role["risk_opportunity"]
    assert "deterministic_dissent_fill" not in risk
    assert risk["validated"]["unresolved"] is False
    assert _SECRET not in json.dumps(payload, default=str)


def test_runner_clean_packet_and_model_dissent_unchanged(tmp_path, timestamp):
    # Clean (default frozen) packet: no fill provenance anywhere.
    clean_payload = _run_runner(tmp_path, _FakeAdapter())
    for record in clean_payload["specialists"]:
        assert "deterministic_dissent_fill" not in record
        assert "dissent_provenance" not in record

    # Conflict packet but skeptic volunteered dissent: untouched for that
    # role; the verifier (empty dissent) still gets the deterministic
    # fill, while support-stance technical/risk stay unfilled.
    payload = _run_runner(
        tmp_path,
        _FakeAdapter(model_dissent_roles=("skeptic_base_rate",)),
        packet=_conflict_packet(timestamp),
    )
    by_role = {s["specialist"]: s for s in payload["specialists"]}
    skeptic = by_role["skeptic_base_rate"]
    assert "deterministic_dissent_fill" not in skeptic
    assert skeptic["validated"]["dissent"] == ["skeptic_base_rate: model-provided dissent"]
    assert skeptic["validated"]["unresolved"] is False
    assert by_role["data_verifier"]["dissent_provenance"] == DETERMINISTIC_DISSENT_FILL
    for role in ("technical_flow", "risk_opportunity"):
        assert "deterministic_dissent_fill" not in by_role[role], role
        assert by_role[role]["validated"]["dissent"] == [], role
