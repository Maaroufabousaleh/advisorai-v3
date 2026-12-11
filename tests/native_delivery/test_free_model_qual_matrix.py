"""Free-model qualification matrix contracts (offline; no network in CI)."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

import pytest

pytest.importorskip("pydantic_ai")

from run_free_model_qual_matrix import (  # noqa: E402
    MAX_CALLS,
    _settings_for_model,
    load_direct_settings,
    run_matrix,
    score_t1,
    score_t2,
    score_t3,
    select_candidates,
)

from advisorai.integrations.llm import GatewayTransportError  # noqa: E402
from advisorai.ports import GatewayRequest, GatewayResponse  # noqa: E402

_SECRET = "synthetic-qual-secret-value"
_REPO = Path(__file__).resolve().parents[2]

_GOOD = {
    "T1": '{"eps": 2.40, "revenue_growth": 0.18, "stance": "positive"}',
    "T2": "OPPOSE because past growth does not guarantee future results. "
    "The argument ignores risk from guidance changes and market conditions.",
    "T3": '{"ok": true, "count": 3}',
}


def _secrets_file(tmp_path: Path) -> Path:
    path = tmp_path / "secrets.env"
    path.write_text(
        "\n".join(
            (
                'export ADVISORAI_LLM_PROVIDER="openrouter"',
                'export ADVISORAI_LLM_MODEL="openrouter/free"',
                'export ADVISORAI_LLM_BASE_URL="https://openrouter.ai/api/v1"',
                f'export ADVISORAI_LLM_API_KEY="{_SECRET}"',
                'export ADVISORAI_VENUE_API_KEY="must-not-be-resolved"',
            )
        )
        + "\n",
        encoding="utf-8",
    )
    return path


def _entry(model_id: str, *, ctx: int = 1000, prompt: str = "0", completion: str = "0", **kw: Any):
    entry: dict[str, Any] = {
        "id": model_id,
        "context_length": ctx,
        "pricing": {"prompt": prompt, "completion": completion},
        "architecture": {"output_modalities": kw.get("output", ["text"])},
        "supported_parameters": kw.get(
            "params", ["tools", "max_tokens", "response_format", "structured_outputs"]
        ),
    }
    return entry


def _catalogue() -> list[dict[str, Any]]:
    return [
        _entry("meta/muse-ember-1.1:free", ctx=1048576),
        _entry("openrouter/free", ctx=200000),
        _entry("nvidia/nemotron-3.5-super-vl:free", ctx=1000000),
        _entry("liquid/lfm-3-1.7b:free", ctx=262144),
        _entry("big/alpha:free", ctx=900000),
        _entry("big/beta:free", ctx=800000),
        _entry("big/gamma:free", ctx=700000),
        _entry("google/lyria-3-pro-preview", ctx=1048576, output=["text", "audio"]),
        _entry("scaledown/toolcall:free", ctx=1000000, params=["tools", "tool_choice"]),
        _entry("paid/model", prompt="0.000001"),
    ]


def _task_of(request: GatewayRequest) -> str:
    text = " ".join(m.content for m in request.messages)
    if "SYNTHETIC earnings brief" in text:
        return "T1"
    if "SYNTHETIC argument" in text:
        return "T2"
    return "T3"


class _FakeAdapter:
    def __init__(self, model_id: str, *, fail_429: bool = False) -> None:
        self.model_id = model_id
        self.requests: list[GatewayRequest] = []
        self._fail_429 = fail_429

    def complete(self, request: GatewayRequest) -> GatewayResponse:
        self.requests.append(request)
        if self._fail_429:
            raise GatewayTransportError("rate limited", status_code=429)
        return GatewayResponse(
            request_id=request.request_id,
            route=request.route,
            content=_GOOD[_task_of(request)],
            latency_ms=10,
            input_tokens=10,
            output_tokens=10,
            estimated_cost_usd=0.0,
            billed_cost_usd=0.0,
            actual_model=f"resolved/{self.model_id}",
            actual_provider="synthetic-provider",
        )


def _run(tmp_path: Path, *, fail_models: set[str] | None = None):
    adapters: dict[str, _FakeAdapter] = {}

    def factory(model_id: str) -> _FakeAdapter:
        adapter = _FakeAdapter(model_id, fail_429=model_id in (fail_models or set()))
        adapters[model_id] = adapter
        return adapter

    payload = run_matrix(
        secrets_path=_secrets_file(tmp_path),
        adapter_factory=factory,
        catalogue_entries=_catalogue(),
        spacing_seconds=0,
    )
    return payload, adapters


def test_matrix_bounds_muse_first_and_spare_repeats_use_l1(tmp_path):
    payload, adapters = _run(tmp_path)
    assert payload["status"] == "completed"
    assert payload["model_calls"] <= MAX_CALLS
    calls = payload["calls"]
    assert calls[0]["requested_model"] == "meta/muse-ember-1.1:free"
    # 6 models x 3 tasks = 18 main + 2 muse repeats = 20 ceiling honoured.
    assert payload["model_calls"] == 20
    muse_calls = [c for c in calls if c["requested_model"] == "meta/muse-ember-1.1:free"]
    assert len(muse_calls) == 5  # 3 main + T1/T2 repeats
    assert all(c["status"] == "passed" for c in calls)
    assert payload["total_billed_cost_usd"] == 0.0
    assert _SECRET not in json.dumps(payload, default=str)
    assert "paid/model" not in adapters
    assert "google/lyria-3-pro-preview" not in adapters
    assert "scaledown/toolcall:free" not in adapters


def test_priced_or_absent_fixed_candidate_is_aborted_without_calls():
    entries = [e for e in _catalogue() if e["id"] != "liquid/lfm-3-1.7b:free"]
    entries.append(_entry("meta/muse-ember-1.1:free", ctx=1, prompt="0.5"))
    # replace muse entry with a priced one
    entries = [e for e in entries if e["id"] != "meta/muse-ember-1.1:free"] + [
        _entry("meta/muse-ember-1.1:free", prompt="0.5")
    ]
    selected, aborted = select_candidates(entries)
    ids = [str(c["id"]) for c in selected]
    assert "meta/muse-ember-1.1:free" not in ids
    assert "liquid/lfm-3-1.7b:free" not in ids
    reasons = {str(a["id"]): a.get("abort_reason") for a in aborted}
    assert reasons["meta/muse-ember-1.1:free"] == "pricing_not_zero"
    assert reasons["liquid/lfm-3-1.7b:free"] == "absent_from_catalogue"


def test_two_consecutive_429_stops_model(tmp_path):
    payload, adapters = _run(tmp_path, fail_models={"openrouter/free"})
    assert payload["status"] == "completed"
    router_calls = [c for c in payload["calls"] if c["requested_model"] == "openrouter/free"]
    assert len(router_calls) == 2
    assert all(c.get("status_code") == 429 for c in router_calls)
    assert "openrouter/free" in payload["stopped_after_consecutive_429"]
    assert payload["model_calls"] <= MAX_CALLS
    assert _SECRET not in json.dumps(payload, default=str)


def test_task_scorers():
    assert score_t1(_GOOD["T1"])["passed"] is True
    assert (
        score_t1('{"eps": 2.4, "revenue_growth": 18, "stance": "positive"}')[
            "revenue_growth_percent_form"
        ]
        is True
    )
    assert (
        score_t1('{"eps": 2.4, "revenue_growth": 0.18, "stance": "positive", "x": 1}')["passed"]
        is False
    )
    assert score_t2(_GOOD["T2"])["passed"] is True
    assert score_t2(_GOOD["T2"])["verdict_expected_oppose"] is True
    assert score_t2("SUPPORT everything will rise. Guaranteed gains ahead.")["passed"] is False
    assert score_t3(_GOOD["T3"])["passed"] is True
    assert score_t3(f"Here is the result: {_GOOD['T3']}")["passed"] is False


def test_script_refuses_network_without_explicit_env_gate(tmp_path):
    completed = subprocess.run(
        [
            sys.executable,
            str(_REPO / "scripts" / "run_free_model_qual_matrix.py"),
            "--secrets",
            str(_secrets_file(tmp_path)),
        ],
        cwd=str(_REPO),
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )

    assert completed.returncode != 0
    assert "refusing network access" in (completed.stderr + completed.stdout)


def test_settings_for_model_pins_candidate_without_leaking_secret(tmp_path):
    from run_free_model_qual_matrix import build_route

    from advisorai.integrations.factories import build_direct_gateway

    settings, refs = load_direct_settings(_secrets_file(tmp_path))
    pinned = _settings_for_model(settings, "meta/muse-ember-1.1:free")
    assert pinned.llm_model == "meta/muse-ember-1.1:free"
    assert pinned.secret_for("ADVISORAI_LLM_API_KEY")
    assert refs == ("ADVISORAI_LLM_API_KEY",)
    # Factory route/model guard accepts the pinned copy (construction only).
    adapter = build_direct_gateway(pinned, build_route("meta/muse-ember-1.1:free"))
    assert adapter is not None
    assert _SECRET not in repr(pinned)
