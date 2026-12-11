"""I2 real-model smoke script contracts (offline; no network in CI).

The live path is env-gated twice: this module never touches the network
(fake adapters only), and the script itself refuses to run unless
``ADVISORAI_RUN_NETWORK_SMOKE=1``. All credentials are synthetic fixtures.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

import pytest

pytest.importorskip("pydantic_ai")

from run_i2_smoke import USER_PROMPT, run_smoke  # noqa: E402

from advisorai.integrations.llm import GatewayTransportError  # noqa: E402
from advisorai.ports import (  # noqa: E402
    GatewayDataClass,
    GatewayInvocationMode,
    GatewayRequest,
    GatewayResponse,
)

_SECRET = "synthetic-smoke-secret-value"
_REPO = Path(__file__).resolve().parents[2]


def _secrets_file(tmp_path: Path, *, key: str = _SECRET) -> Path:
    path = tmp_path / "secrets.env"
    # Values are fixtures; the parse must never execute the file.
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


class _FakeAdapter:
    def __init__(self, *, fail_with: Exception | None = None, content: str | None = None) -> None:
        self.requests: list[GatewayRequest] = []
        self._fail_with = fail_with
        self._content = content

    def complete(self, request: GatewayRequest) -> GatewayResponse:
        self.requests.append(request)
        if self._fail_with is not None:
            raise self._fail_with
        payload = {
            "stance": "support",
            "claim": "Synthetic tape is complete and timestamps are monotone.",
            "source_family": "venue_market_data",
            "origin": "approved-venue",
            "syndication_chain": [],
            "uncertainty": 0.1,
            "dissent": [],
            "unresolved": False,
        }
        return GatewayResponse(
            request_id=request.request_id,
            route=request.route,
            content=self._content if self._content is not None else json.dumps(payload),
            # TEXT mode: raw content only, no typed payload from the gateway.
            typed_payload=None,
            latency_ms=12,
            input_tokens=40,
            output_tokens=20,
            estimated_cost_usd=0.0,
            billed_cost_usd=0.0,
            finish_reason="stop",
            reasoning_tokens=7,
            provider_request_id="synthetic-provider-request",
            actual_provider="synthetic-provider",
            actual_model="synthetic/model-v1",
            actual_gateway="openrouter",
            endpoint_selected=True,
        )


def test_i2_smoke_runs_one_synthetic_specialist_call_through_fake_gateway(tmp_path):
    adapter = _FakeAdapter()
    payload = run_smoke(secrets_path=_secrets_file(tmp_path), adapter=adapter)

    assert payload["status"] == "passed"
    assert payload["model_calls"] == 1
    assert payload["network_attempts"] == 1
    assert payload["synthetic_only"] is True
    assert payload["trading_authority"] is False
    assert payload["credential_refs"] == ("ADVISORAI_LLM_API_KEY",)
    assert payload["requested_gateway"] == "openrouter"
    assert payload["actual_model"] == "synthetic/model-v1"
    assert payload["specialist_output"]["stance"] == "support"  # type: ignore[index]

    assert len(adapter.requests) == 1
    request = adapter.requests[0]
    assert request.data_class is GatewayDataClass.PUBLIC
    # Attempt-4 TEXT shape pin: no response_format/tool declaration in TEXT
    # mode; JSON-as-text is parsed and SpecialistOutput-validated in-script.
    assert request.invocation_mode is GatewayInvocationMode.TEXT
    assert request.route.schema_mode == "text"
    assert request.tools == ()
    assert payload["invocation_mode"] == "text"
    assert payload["finish_reason"] == "stop"
    assert payload["reasoning_tokens"] == 7
    assert request.generation_budget.maximum_attempts == 1
    assert request.generation_budget.timeout_seconds <= 120
    assert request.provider_options["provider"]["allow_fallbacks"] is False  # type: ignore[index]
    # The synthetic packet, not secrets, is what the model saw.
    assert "65000" in request.messages[-1].content
    assert len(USER_PROMPT) < 2000
    assert _SECRET not in json.dumps(payload, default=str)
    assert "must-not-be-resolved" not in json.dumps(payload, default=str)


def test_i2_smoke_records_typed_gateway_failure_without_leaking_secrets(tmp_path):
    adapter = _FakeAdapter(
        fail_with=GatewayTransportError(
            "direct model gateway request failed",
            status_code=401,
            failure_metadata={
                "error_type": "blank_content",
                "finish_reason": "length",
                "reasoning_tokens": 512,
            },
        )
    )
    payload = run_smoke(secrets_path=_secrets_file(tmp_path), adapter=adapter)

    assert payload["status"] == "failed"
    assert payload["error_class"] == "GatewayTransportError"
    assert payload["status_code"] == 401
    assert payload["error_code"] == "blank_content"
    assert payload["finish_reason"] == "length"
    assert payload["reasoning_tokens"] == 512
    assert payload["model_calls"] == 1
    assert _SECRET not in json.dumps(payload, default=str)


def test_i2_smoke_text_reply_must_parse_and_validate_as_specialist_output(tmp_path):
    # Malformed JSON-as-text fails honestly in-script (no coercion).
    bad_json = _FakeAdapter(content="not-json")
    payload = run_smoke(secrets_path=_secrets_file(tmp_path), adapter=bad_json)
    assert payload["status"] == "failed"
    assert payload["model_calls"] == 1
    assert len(bad_json.requests) == 1
    # Valid JSON that is not a SpecialistOutput also fails honestly.
    wrong_shape = _FakeAdapter(content=json.dumps({"stance": "support"}))
    payload2 = run_smoke(secrets_path=_secrets_file(tmp_path), adapter=wrong_shape)
    assert payload2["status"] == "failed"
    assert payload2["model_calls"] == 1
    assert _SECRET not in json.dumps(payload, default=str)


def test_i2_smoke_fails_closed_without_key_and_never_dispatches(tmp_path):
    adapter = _FakeAdapter()
    payload = run_smoke(secrets_path=_secrets_file(tmp_path, key=""), adapter=adapter)

    assert payload["status"] == "failed"
    assert payload["error_class"] == "ValueError"
    assert payload["model_calls"] == 0
    assert payload["network_attempts"] == 0
    assert adapter.requests == []


def test_i2_smoke_script_refuses_network_without_explicit_env_gate(tmp_path):
    completed = subprocess.run(
        [sys.executable, "scripts/run_i2_smoke.py", "--secrets", str(tmp_path / "secrets.env")],
        cwd=_REPO,
        capture_output=True,
        text=True,
        env={"PATH": "/usr/bin:/bin", "PYTHONPATH": "src"},
        timeout=60,
    )
    assert completed.returncode != 0
    assert "refusing network access" in (completed.stderr + completed.stdout)
