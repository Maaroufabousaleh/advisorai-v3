"""Prompt A/B live runner contracts (offline; fake adapters, no network)."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

import pytest

pytest.importorskip("pydantic_ai")

from run_prompt_ab_live import (  # noqa: E402
    MAX_CALLS,
    build_plan,
    run_ab,
    score_c1,
    score_e1,
    score_r1,
    task_preview,
)

from advisorai.integrations.llm import GatewayTransportError  # noqa: E402
from advisorai.ports import GatewayRequest, GatewayResponse  # noqa: E402

_GOOD = {
    "C1": '{"stance": "support", "claim": "SRC-A reports 18% growth.", '
    '"source_id": "SRC-A", "uncertainty": 0.2}',
    "R1": "A 2025 pilot followed 14000 adults. Walking 8000 steps daily gave a "
    "2.5% blood-pressure improvement, though the authors cautioned the sample was small.",
    "E1": '{"eps": 2.40, "revenue_growth": 0.18, "stance": "positive"}',
}


def _response(request: GatewayRequest, content: str, **updates: Any) -> GatewayResponse:
    variant = request.route.endpoint_variant or "prompt-ab-fake"
    route = request.route.model_copy(update={"endpoint_variant": variant})
    values: dict[str, Any] = {
        "request_id": request.request_id,
        "route": route,
        "content": content,
        "typed_payload": {"ok": True},
        "latency_ms": 3,
        "input_tokens": 100,
        "output_tokens": 10,
        "estimated_cost_usd": 0,
        "billed_cost_usd": 0,
        "finish_reason": "stop",
        "actual_provider": request.route.provider,
        "actual_model": request.route.model,
        "actual_gateway": request.route.gateway,
        "actual_endpoint_variant": variant,
        "input_price_per_million": 0.0,
        "output_price_per_million": 0.0,
        "request_price_usd": 0.0,
        "invocation_mode": request.invocation_mode,
    }
    values.update(updates)
    return GatewayResponse(**values)


class _FakeAdapter:
    def __init__(self, model_id: str, *, fail_429: bool = False, priced: bool = False) -> None:
        from run_prompt_ab_live import build_route

        self.route = build_route(model_id)
        self.fail_429 = fail_429
        self.priced = priced

    def complete(self, request: GatewayRequest) -> GatewayResponse:
        if self.fail_429:
            raise GatewayTransportError("rate limited (fake)", status_code=429)
        task = str(request.evidence_ids[0]).rsplit(":", 1)[-1].upper()
        updates = {"billed_cost_usd": 0.01} if self.priced else {}
        return _response(request, _GOOD[task], **updates)


def _run(tmp_path: Path, **fake_kwargs: Any) -> dict[str, Any]:
    ticks = iter(range(0, 100000, 100))

    def factory(model_id: str) -> _FakeAdapter:
        return _FakeAdapter(
            model_id,
            fail_429=fake_kwargs.get("fail_429", False) and "muse" in model_id,
            priced=fake_kwargs.get("priced", False) and "muse" in model_id,
        )

    return run_ab(
        adapter_factory=factory,
        catalogue_entries=[],
        spacing_seconds=20.0,
        sleep=lambda _s: None,
        monotonic=lambda: next(ticks),
        cache_path=tmp_path / "exact.jsonl",
    )


def test_scorers_pass_good_and_fail_bad() -> None:
    assert score_c1(_GOOD["C1"])["passed"]
    assert not score_c1('{"stance": "oppose"}')["passed"]  # type: ignore[arg-type]
    assert score_r1(_GOOD["R1"])["passed"]
    assert not score_r1("Short summary without the numbers.")["passed"]
    assert score_e1(_GOOD["E1"])["passed"]
    assert not score_e1('{"eps": 2.40, "revenue_growth": 0.12, "stance": "positive"}')["passed"]


def test_preview_compiles_smaller_and_keeps_facts() -> None:
    for task_id in ("C1", "R1", "E1"):
        preview = task_preview(task_id)
        assert preview["compiled_chars"] < preview["raw_chars"]  # type: ignore[operator]
        assert preview["blocks_deduplicated"] >= 2  # type: ignore[operator]


def test_plan_within_cap() -> None:
    plan = build_plan()
    assert len(plan) <= MAX_CALLS
    assert len(plan) == 11
    assert sum(1 for e in plan if e.get("kind") == "cache_repeat") == 1
    assert len(build_plan(super_vl_b_only=True)) == 3


def test_fake_run_completes_and_cache_repeat_hits(tmp_path: Path) -> None:
    payload = _run(tmp_path)
    assert payload["status"] == "completed"
    assert payload["model_calls_attempted"] == 11
    repeat = payload["summary"]["cache_repeat"]  # type: ignore[index]
    assert repeat["cache_hit"] is True
    assert repeat["provider_attempt"] is False


def test_429_aborts_only_that_arm_series(tmp_path: Path) -> None:
    payload = _run(tmp_path, fail_429=True)
    calls = payload["calls"]  # type: ignore[assignment]
    muse_calls = [c for c in calls if c["model_label"] == "muse"]
    assert [c["status"] for c in muse_calls] == ["error_429", "error_429"]
    reasons = {s["reason"] for s in payload["skipped"]}  # type: ignore[union-attr]
    assert "arm_aborted_after_429" in reasons
    assert "cache_repeat_skipped_no_prior_compiled_success" in reasons
    super_vl = [c for c in calls if c["model_label"] == "super-vl"]
    assert super_vl and all(c["status"] == "passed" for c in super_vl)


def test_priced_response_aborts_everything(tmp_path: Path) -> None:
    payload = _run(tmp_path, priced=True)
    assert payload["priced_abort"] is True
    assert payload["status"] == "aborted_priced"
    assert len(payload["calls"]) == 1  # type: ignore[arg-type]
    assert all(s["reason"] == "priced_abort" for s in payload["skipped"])  # type: ignore[union-attr]
