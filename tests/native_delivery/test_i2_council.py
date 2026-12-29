"""I2 council runner contracts (offline; fake adapters, no network in CI).

Pins the bounded council contract: every specialist attempted through TEXT
mode with retries=0 shape, >=spacing between call starts, per-specialist
typed failures recorded as partial (never coerced to PASS), cumulative
cost cap stops further attempts, fail-closed without a key, env gate, and
no secret leakage. Graph join produces a gate + typed proposal.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

pytest.importorskip("pydantic_ai")

import run_i2_council as council_script  # noqa: E402
from run_i2_council import (  # noqa: E402
    FREE_FIRST_CHAIN,
    FREE_FIRST_MAX_OUTPUT_TOKENS,
    FREE_FIRST_PINNED_MODEL,
    MAX_TOTAL_COST_USD,
    run_council,
)

from advisorai.integrations.llm import GatewayTransportError  # noqa: E402
from advisorai.ports import (  # noqa: E402
    GatewayDataClass,
    GatewayInvocationMode,
    GatewayRequest,
    GatewayResponse,
)

_SECRET = "synthetic-council-secret-value"
_REPO = Path(__file__).resolve().parents[2]
_ROLES = ("data_verifier", "technical_flow", "skeptic_base_rate", "risk_opportunity")


def _secrets_file(tmp_path: Path, *, key: str = _SECRET) -> Path:
    path = tmp_path / "secrets.env"
    path.write_text(
        "\n".join(
            (
                'export ADVISORAI_LLM_PROVIDER="openrouter"',
                'export ADVISORAI_LLM_MODEL="synthetic/model-v1"',
                'export ADVISORAI_LLM_BASE_URL="https://openrouter.ai/api/v1"',
                f'export ADVISORAI_LLM_API_KEY="{key}"',
                'export ADVISORAI_VENUE_API_KEY="must-not-be-resolved"',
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
    """Returns a role-shaped valid SpecialistOutput JSON-as-text per specialist."""

    def __init__(
        self,
        *,
        fail_roles: dict[str, Exception] | None = None,
        billed_cost_usd: float = 0.0,
    ) -> None:
        self.requests: list[GatewayRequest] = []
        self._fail_roles = fail_roles or {}
        self._billed = billed_cost_usd

    def complete(self, request: GatewayRequest) -> GatewayResponse:
        self.requests.append(request)
        role = _role_of(request)
        if role in self._fail_roles:
            raise self._fail_roles[role]
        text = " ".join(m.content for m in request.messages)
        family_match = re.search(r"source_family='([^']+)'", text)
        origin_match = re.search(r"origin='([^']+)'", text)
        stance = "oppose" if role == "skeptic_base_rate" else "support"
        payload = {
            "stance": stance,
            "claim": f"Synthetic assessment from {role}.",
            "source_family": family_match.group(1) if family_match else "venue_market_data",
            "origin": origin_match.group(1) if origin_match else "approved-venue",
            "syndication_chain": [],
            "uncertainty": 0.2,
            "dissent": [f"{role}: synthetic dissent"] if role == "skeptic_base_rate" else [],
            "unresolved": role == "skeptic_base_rate",
        }
        return GatewayResponse(
            request_id=request.request_id,
            route=request.route,
            content=json.dumps(payload),
            typed_payload=None,
            latency_ms=11,
            input_tokens=100,
            output_tokens=50,
            estimated_cost_usd=self._billed,
            billed_cost_usd=self._billed,
            provider_request_id=f"synthetic-req-{role}",
            actual_provider="synthetic-provider",
            actual_model="synthetic/model-v1",
            actual_gateway="openrouter",
            endpoint_selected=True,
            finish_reason="stop",
            reasoning_tokens=7,
        )


def _run(tmp_path: Path, adapter: _FakeAdapter, **kwargs):
    return run_council(
        secrets_path=_secrets_file(tmp_path),
        adapter=adapter,
        spacing_seconds=0.0,
        sleeper=lambda _s: None,
        **kwargs,
    )


def test_council_attempts_all_specialists_text_mode_retries0_and_joins_graph(tmp_path):
    adapter = _FakeAdapter()
    payload = _run(tmp_path, adapter)

    assert payload["status"] == "passed"
    assert payload["model_calls"] == 4
    assert payload["network_attempts"] == 4
    assert [s["specialist"] for s in payload["specialists"]] == list(_ROLES)
    assert all(s["status"] == "passed" for s in payload["specialists"])
    for record in payload["specialists"]:
        assert record["actual_model"] == "synthetic/model-v1"
        assert record["finish_reason"] == "stop"
        assert record["reasoning_tokens"] == 7
        assert record["input_tokens"] == 100
        assert record["output_tokens"] == 50
        assert record["validated"]["stance"] in ("support", "oppose")
    # Every request used true TEXT mode, one attempt, PUBLIC synthetic data.
    assert len(adapter.requests) == 4
    for request in adapter.requests:
        assert request.invocation_mode is GatewayInvocationMode.TEXT
        assert request.tools == ()
        assert request.data_class is GatewayDataClass.PUBLIC
        assert request.generation_budget.maximum_attempts == 1
        assert request.generation_budget.timeout_seconds == 90
    # Graph evidence: gate computed, typed proposal, dissent retained.
    graph = payload["graph"]
    assert graph["gate_passed"] is True
    assert graph["proposal_abstained"] is False
    assert set(graph["roles_with_evidence"]) == set(_ROLES)
    assert any("skeptic_base_rate" in d for d in graph["disagreement"])
    assert _SECRET not in json.dumps(payload, default=str)
    assert "must-not-be-resolved" not in json.dumps(payload, default=str)


def test_council_spacing_waits_between_call_starts(tmp_path):
    adapter = _FakeAdapter()
    waits: list[float] = []
    payload = run_council(
        secrets_path=_secrets_file(tmp_path),
        adapter=adapter,
        spacing_seconds=20.0,
        sleeper=waits.append,
    )
    assert payload["status"] == "passed"
    # 4 calls -> spacing enforced before calls 2..4 (first call immediate).
    assert len(waits) == 3
    assert all(0 < w <= 20.0 for w in waits)
    assert len(adapter.requests) == 4


def test_council_per_specialist_failure_is_partial_not_pass(tmp_path):
    adapter = _FakeAdapter(
        fail_roles={
            "technical_flow": GatewayTransportError(
                "synthetic 429",
                status_code=429,
                failure_metadata={"error_type": "http_429"},
            )
        }
    )
    payload = _run(tmp_path, adapter)

    assert payload["status"] == "partial"
    by_role = {s["specialist"]: s for s in payload["specialists"]}
    assert by_role["technical_flow"]["status"] == "failed"
    assert by_role["technical_flow"]["error"]["status_code"] == 429
    assert by_role["technical_flow"]["error"]["error_code"] == "http_429"
    # Remaining specialists were still attempted after the failure.
    assert by_role["data_verifier"]["status"] == "passed"
    assert by_role["skeptic_base_rate"]["status"] == "passed"
    assert by_role["risk_opportunity"]["status"] == "passed"
    assert payload["model_calls"] == 4
    # Failed role abstains with no evidence; graph still records the rest.
    assert "technical_flow" in payload["graph"]["roles_abstained"]
    assert "technical_flow" not in payload["graph"]["roles_with_evidence"]
    assert _SECRET not in json.dumps(payload, default=str)


def test_council_cost_cap_stops_further_attempts(tmp_path):
    adapter = _FakeAdapter(billed_cost_usd=MAX_TOTAL_COST_USD)
    payload = _run(tmp_path, adapter)

    assert payload["status"] == "partial"
    assert payload["total_billed_cost_usd"] >= MAX_TOTAL_COST_USD
    assert payload["model_calls"] == 1
    statuses = [s["status"] for s in payload["specialists"]]
    assert statuses[0] == "passed"
    assert statuses[1:] == ["not_attempted_budget_cap"] * 3
    assert len(adapter.requests) == 1


def test_council_fails_closed_without_key_and_never_dispatches(tmp_path):
    adapter = _FakeAdapter()
    payload = run_council(
        secrets_path=_secrets_file(tmp_path, key=""),
        adapter=adapter,
        spacing_seconds=0.0,
        sleeper=lambda _s: None,
    )
    assert payload["status"] == "failed"
    assert payload["model_calls"] == 0
    assert adapter.requests == []
    assert all(s["status"] == "failed" for s in payload["specialists"])


def test_council_script_refuses_network_without_explicit_env_gate(tmp_path):
    completed = subprocess.run(
        [sys.executable, str(_REPO / "scripts" / "run_i2_council.py")],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        env={"PATH": "/usr/bin:/bin", "PYTHONPATH": str(_REPO / "src")},
        timeout=60,
    )
    assert completed.returncode != 0
    assert "refusing network access" in (completed.stderr + completed.stdout)


def test_free_first_mode_pins_super_vl_first_with_zero_budgets(tmp_path, monkeypatch):
    captured: dict[str, object] = {}
    adapter = _FakeAdapter()

    def fake_build(settings, route, **kwargs):
        captured.update(kwargs)
        captured["route_model"] = route.model
        return adapter

    monkeypatch.setattr(council_script, "build_free_first_gateway", fake_build)
    waits: list[float] = []
    payload = run_council(
        secrets_path=_secrets_file(tmp_path),
        mode="free_first",
        sleeper=waits.append,
    )
    assert payload["status"] == "passed"
    assert payload["mode"] == "free_first"
    assert payload["free_first_pinned_model"] == FREE_FIRST_PINNED_MODEL
    # Primary is super-vl (#348: 4/4 first-try $0); retired muse slug is
    # absent from the council path and never re-pinned as a fallback.
    assert FREE_FIRST_PINNED_MODEL == "nvidia/nemotron-3.5-super-vl:free"
    assert captured["pinned_model"] == "nvidia/nemotron-3.5-super-vl:free"
    assert payload["free_first_pinned_model"] == "nvidia/nemotron-3.5-super-vl:free"
    # Explicit fallback chain after the primary, prior chain order minus
    # the dead muse slug: super-vl, ultra, router. No liquid, no
    # router_model slot, no per-role (skeptic) special case: the same
    # chain serves every specialist (see run_i2_council pin comment).
    expected_chain = (
        "nvidia/nemotron-3.5-super-vl:free",
        "nvidia/nemotron-3-ultra-550b-a55b:free",
        "openrouter/free",
    )
    assert expected_chain[0] == FREE_FIRST_PINNED_MODEL
    assert "meta/muse-ember-1.1:free" not in expected_chain
    assert tuple(FREE_FIRST_CHAIN) == expected_chain
    assert tuple(captured["candidate_models"]) == expected_chain
    assert payload["free_first_candidate_models"] == list(expected_chain)
    assert "router_model" not in captured
    assert str(captured["daily_budget_path"]).endswith(
        "artifacts/i2-council-free-budget.json"
    )
    assert captured["overall_deadline_seconds"] == 1800.0
    assert waits == []  # gateway owns spacing in free mode
    assert FREE_FIRST_MAX_OUTPUT_TOKENS == 4096
    assert payload["free_first_max_output_tokens"] == 4096
    for request in adapter.requests:
        assert request.invocation_mode is GatewayInvocationMode.TEXT
        assert request.generation_budget.max_billed_cost_usd == 0.0
        assert request.generation_budget.max_expected_cost_usd == 0.0
        assert request.generation_budget.max_output_tokens == 4096
    assert payload["graph"]["gate_passed"] is True
    assert _SECRET not in json.dumps(payload, default=str)


def test_free_first_priced_response_is_rejected_and_recorded(tmp_path):
    adapter = _FakeAdapter(billed_cost_usd=0.01)
    payload = run_council(
        secrets_path=_secrets_file(tmp_path),
        adapter=adapter,
        mode="free_first",
        spacing_seconds=0.0,
        sleeper=lambda _s: None,
    )
    by_role = {s["specialist"]: s for s in payload["specialists"]}
    first = by_role["data_verifier"]
    assert first["status"] == "failed"
    assert first["error"]["error_class"] == "_PricedResponseRejectedError"
    assert first["billed_cost_usd"] == 0.01
    assert payload["status"] == "failed"
    assert payload["total_billed_cost_usd"] >= 0.01
    assert [s["status"] for s in payload["specialists"][1:]] == ["not_attempted_budget_cap"] * 3
    assert _SECRET not in json.dumps(payload, default=str)


def test_free_first_wall_deadline_records_not_attempted_without_dispatch(tmp_path):
    adapter = _FakeAdapter()
    ticks = iter([0.0, 100.0, 200.0, 300.0, 400.0, 500.0, 600.0, 700.0])
    payload = run_council(
        secrets_path=_secrets_file(tmp_path),
        adapter=adapter,
        mode="free_first",
        wall_budget_seconds=10.0,
        sleeper=lambda _s: None,
        clock=lambda: next(ticks),
    )
    assert payload["status"] == "failed"
    assert payload["deadline_exceeded"] is True
    assert payload["model_calls"] == 0
    assert adapter.requests == []
    assert all(s["status"] == "not_attempted_deadline" for s in payload["specialists"])


def test_free_first_dispatch_count_uses_attempt_index_not_forwarded_entries(tmp_path):
    adapter = _FakeAdapter(
        fail_roles={
            "data_verifier": GatewayTransportError(
                "synthetic blank",
                failure_metadata={"error_type": "transport_error"},
                attempt_metadata=(
                    {"error_type": "blank_content", "finish_reason": "length"},
                    {"attempt_index": 0, "model": "nvidia/nemotron-3.5-super-vl:free"},
                ),
            )
        }
    )
    payload = run_council(
        secrets_path=_secrets_file(tmp_path),
        adapter=adapter,
        mode="free_first",
        spacing_seconds=0.0,
        sleeper=lambda _s: None,
    )
    by_role = {s["specialist"]: s for s in payload["specialists"]}
    assert by_role["data_verifier"]["network_attempts"] == 1
    assert payload["model_calls"] == 4
    assert payload["network_attempts"] == 4
    attempts = by_role["data_verifier"]["error"]["attempts"]
    assert attempts[1]["model"] == "nvidia/nemotron-3.5-super-vl:free"
