"""Decision benchmark runner (offline; fake remote gateway, no network)."""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from run_decision_benchmark import build_packets, run_benchmark  # noqa: E402

from advisorai.decision import DecisionModelArtifact, RemoteDecisionAdapter  # noqa: E402
from advisorai.ports import (  # noqa: E402
    GatewayInvocationMode,
    GatewayRequest,
    GatewayResponse,
    GatewayRoute,
)

ROUTE = GatewayRoute(provider="fake/model:free", model="fake/model:free", gateway="openrouter", schema_mode="text")
_VALID = json.dumps(
    {
        "stance": "flat",
        "probabilities": {"long": 0.2, "short": 0.2, "flat": 0.6},
        "calibrated_confidence": 0.5,
        "score": 0,
        "uncertainty": 0.5,
        "horizon": "1h",
        "regime_class": None,
        "rationale": "synthetic packet is mixed",
    }
)


class FakeGateway:
    name = "fake"

    def __init__(self, content=_VALID):
        self.content = content
        self.requests = []

    def complete(self, request: GatewayRequest) -> GatewayResponse:
        self.requests.append(request)
        return GatewayResponse(
            request_id=request.request_id, route=request.route, requested_route=request.route,
            content=self.content, invocation_mode=GatewayInvocationMode.TEXT, latency_ms=42,
            input_tokens=100, output_tokens=50, estimated_cost_usd=0.0, billed_cost_usd=0.0,
            actual_provider="fake", actual_model="fake/model:free", actual_gateway="openrouter",
            routing_metadata={"tier": "L1"},
        )


def _remote(content=_VALID):
    artifact = DecisionModelArtifact(
        model_name="fake/model:free", adapter_name="remote-decision-v1",
        code_hash="e" * 64, config_hash="f" * 64, snapshot_id=build_packets()[0]["input"].snapshot_id,
    )
    return RemoteDecisionAdapter(artifact, FakeGateway(content), ROUTE)


def test_packets_cover_gate_pass_missing_and_conflicting():
    packets = build_packets()
    assert [p["packet_id"] for p in packets] == [
        "gate_pass_support", "gate_pass_caution", "gate_fail_missing_expired", "conflicting_evidence",
    ]
    assert packets[2]["expects_abstain"] is True
    assert packets[3]["input"].disagreement


def test_offline_benchmark_local_and_remote_agree_and_cap_holds():
    gateway_adapter = _remote()
    payload = run_benchmark(
        remote_adapters={"meta/muse-ember-1.1:free": gateway_adapter},
        max_calls=12, spacing_seconds=0.0,
    )
    assert payload["remote_dispatched_calls"] == 3  # gate-fail packet is not dispatched
    assert len(gateway_adapter.calls) == 4
    assert gateway_adapter.calls[2].dispatched is False
    remote_rows = [r for r in payload["rows"] if r["backend"].startswith("remote:")]
    assert all(r["schema_valid"] for r in remote_rows)
    assert all(r["exact_agreement_with_local"] for r in remote_rows)
    gate_fail = [r for r in remote_rows if r["packet_id"] == "gate_fail_missing_expired"]
    assert gate_fail and gate_fail[0]["abstain_correct"] is True
    assert payload["all_zero_cost"] is True


def test_call_cap_blocks_dispatch_beyond_limit():
    payload = run_benchmark(
        remote_adapters={"a:free": _remote(), "b:free": _remote()},
        max_calls=2, spacing_seconds=0.0,
    )
    assert payload["remote_dispatched_calls"] == 2
    capped = [r for r in payload["rows"] if r["error_type"] == "not_attempted_call_cap"]
    assert capped
