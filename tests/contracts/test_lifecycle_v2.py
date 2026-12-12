"""Lifecycle v2: per-task screening, bounded qualification, shadow, test-run.

All offline: fake transports only, no live calls, no credentials.
"""

from __future__ import annotations

import importlib.util
import json
import re
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from advisorai.gateway.lifecycle import (
    QUALIFICATION_HARD_CAP,
    TaskCategory,
    diff_entries,
    normalize_catalogue,
    qualify_candidate,
    render_qualification_proposal,
    screen_candidates,
)

TRACKED = ("meta/muse-ember-1.1:free", "openrouter/free")
AT = "2026-12-11T00:00:00+00:00"


def _entry(model_id: str, *, ctx: int, params: list[str]) -> dict[str, Any]:
    return {
        "id": model_id,
        "context_length": ctx,
        "architecture": {"output_modalities": ["text"]},
        "supported_parameters": params,
        "pricing": {"prompt": "0", "completion": "0"},
    }


def _payload(*entries: dict[str, Any]) -> dict[str, Any]:
    return {"data": list(entries)}


def _good_content(prompt: str) -> str:
    if "JSON object" in prompt:
        keys = re.findall(r'"([a-z_]+)"', prompt)
        return json.dumps({k: "ok" for k in keys})
    if "function add" in prompt:
        return "def add(a, b):\n    return a + b"
    if "summing a list" in prompt:
        return "return total"
    if "assert testing" in prompt:
        return "assert add(2, 3) == 5"
    if "for loop over items" in prompt:
        return "for item in items:\n    pass"
    tokens = re.findall(r"\b([A-Z][A-Z0-9]*(?:-[A-Z0-9]+)+)\b", prompt)
    return tokens[0] if tokens else "no-token"


def _fake_transport(
    calls: list[str],
    *,
    responder: Callable[[str], str] = _good_content,
    cost: Any = 0,
    latency: int = 10,
):
    def transport(request: Any) -> dict[str, Any]:
        prompt = request.messages[0].content
        calls.append(request.route.model)
        resolved_cost = cost(len(calls)) if callable(cost) else cost
        out: dict[str, Any] = {"content": responder(prompt), "latency_ms": latency}
        if resolved_cost is not None:
            out["billed_cost_usd"] = resolved_cost
        return out

    return transport


# ---------------------------------------------------------------------------
# Per-task screening
# ---------------------------------------------------------------------------


def test_short_context_model_passes_extraction_but_not_long_context() -> None:
    entries = normalize_catalogue(
        _payload(_entry("new/small:free", ctx=4_096, params=[])),
        verified_at=AT,
    )
    diff = diff_entries((), entries)

    extraction = screen_candidates(diff, tracked_models=TRACKED, profile="extraction")
    assert extraction[0].is_candidate is True
    assert extraction[0].task_profile == "extraction"
    assert extraction[0].to_dict()["task_profile"] == "extraction"

    # Default (and the explicit migrated profile) keep the v1 32K bar.
    for kwargs in ({}, {"profile": TaskCategory.LONG_CONTEXT}, {"profile": "long-context"}):
        verdict = screen_candidates(diff, tracked_models=TRACKED, **kwargs)[0]
        assert verdict.is_candidate is False
        assert verdict.failed_criteria == ("context_length>=32768",)
        assert verdict.task_profile == "long-context"


def test_per_task_capability_requirements_fail_closed_on_unknown() -> None:
    entries = normalize_catalogue(
        _payload(
            _entry("new/typed:free", ctx=8_192, params=["structured_outputs"]),
            _entry("new/plain:free", ctx=8_192, params=[]),
        ),
        verified_at=AT,
    )
    diff = diff_entries((), entries)

    typed = {v.model_id: v for v in screen_candidates(diff, tracked_models=TRACKED, profile="typed-decision")}
    assert typed["new/typed:free"].is_candidate is True
    # Catalogue silence (None) is not support: fail closed, named.
    assert typed["new/plain:free"].is_candidate is False
    assert "supports_structured_outputs" in typed["new/plain:free"].failed_criteria

    coding = {v.model_id: v for v in screen_candidates(diff, tracked_models=TRACKED, profile="coding")}
    assert coding["new/typed:free"].is_candidate is False
    assert "supports_tools" in coding["new/typed:free"].failed_criteria
    assert "context_length>=16384" in coding["new/typed:free"].failed_criteria


# ---------------------------------------------------------------------------
# Bounded qualification runner
# ---------------------------------------------------------------------------


def _baseline_payload() -> dict[str, Any]:
    call = {
        "requested_model": "incumbent/model:free",
        "task": "extraction",
        "status": "passed",
        "latency_ms": 20,
        "billed_cost_usd": 0,
    }
    return {"calls": [dict(call) for _ in range(3)]}


def test_qualification_promote_proposal_scorecard_and_artifacts(tmp_path: Path) -> None:
    calls: list[str] = []
    baseline = tmp_path / "baseline.json"
    baseline.write_text(json.dumps(_baseline_payload()), encoding="utf-8")

    report = qualify_candidate(
        candidate_model_id="candidate/model:free",
        transport=_fake_transport(calls),
        profile="extraction",
        incumbent_model_id="incumbent/model:free",
        incumbent_baseline=baseline,
        budget=4,
        output_dir=tmp_path / "out",
    )

    assert calls == ["candidate/model:free"] * 4
    assert report.calls_made == 4
    assert report.proposal == "promote"
    assert report.auto_promotion is False
    assert report.served_candidate_output is False
    assert report.candidate_summary is not None
    assert report.candidate_summary["success_rate"] == 1.0
    assert report.incumbent_baseline is not None
    assert report.incumbent_baseline["success_rate"] == 1.0

    paths = dict(report.paths)
    assert Path(paths["report"]).is_file()
    proposal_text = Path(paths["proposal"]).read_text(encoding="utf-8")
    assert "promote" in proposal_text.lower()
    assert "incumbent/model:free" in proposal_text  # rollback diff names incumbent
    assert render_qualification_proposal(report).splitlines()[0].startswith("# Qualification proposal")


def test_qualification_hard_cap_refuses_before_any_call() -> None:
    calls: list[str] = []
    with pytest.raises(ValueError, match="hard cap"):
        qualify_candidate(
            candidate_model_id="candidate/model:free",
            transport=_fake_transport(calls),
            profile="extraction",
            budget=QUALIFICATION_HARD_CAP + 1,
        )
    assert calls == []


def test_priced_response_aborts_immediately() -> None:
    calls: list[str] = []

    def cost(call_no: int) -> float:
        return 0 if call_no == 1 else 0.001

    report = qualify_candidate(
        candidate_model_id="candidate/model:free",
        transport=_fake_transport(calls, cost=cost),
        profile="extraction",
        budget=6,
    )
    assert len(calls) == 2  # aborted on the priced call; no further calls
    assert report.aborted is True
    assert report.abort_reason == "priced_response_abort"
    assert report.proposal == "reject"
    assert report.calls_made == 2


def test_cost_unverified_response_aborts() -> None:
    calls: list[str] = []
    report = qualify_candidate(
        candidate_model_id="candidate/model:free",
        transport=_fake_transport(calls, cost=None),
        profile="short-reasoning",
        budget=4,
    )
    assert len(calls) == 1
    assert report.aborted is True
    assert report.abort_reason == "cost_unverified"
    assert report.proposal == "reject"


def test_qualification_reject_and_more_data_proposals() -> None:
    wrong_calls: list[str] = []
    rejected = qualify_candidate(
        candidate_model_id="candidate/model:free",
        transport=_fake_transport(wrong_calls, responder=lambda prompt: "wrong"),
        profile="extraction",
        budget=3,
    )
    assert rejected.proposal == "reject"
    assert rejected.candidate_summary is not None
    assert rejected.candidate_summary["success_rate"] == 0.0

    thin_calls: list[str] = []
    thin = qualify_candidate(
        candidate_model_id="candidate/model:free",
        transport=_fake_transport(thin_calls),
        profile="extraction",
        budget=2,
    )
    assert thin.proposal == "more-data"  # too few calls to propose promotion


def test_shadow_records_pairs_and_never_serves(tmp_path: Path) -> None:
    candidate_calls: list[str] = []
    incumbent_calls: list[str] = []
    report = qualify_candidate(
        candidate_model_id="candidate/model:free",
        transport=_fake_transport(candidate_calls),
        incumbent_model_id="incumbent/model:free",
        incumbent_transport=_fake_transport(incumbent_calls, latency=25),
        profile="short-reasoning",
        budget=3,
        shadow=True,
        output_dir=tmp_path / "shadow",
    )
    assert candidate_calls == ["candidate/model:free"] * 3
    assert incumbent_calls == ["incumbent/model:free"] * 3
    assert report.mode == "shadow"
    assert report.served_candidate_output is False
    assert report.auto_promotion is False
    assert len(report.shadow_records) == 3
    for record in report.shadow_records:
        assert record["candidate_passed"] is True
        assert record["incumbent_passed"] is True
        assert record["served_candidate_output"] is False
        assert record["candidate_content"]


def test_shadow_requires_incumbent_transport() -> None:
    with pytest.raises(ValueError, match="shadow mode requires"):
        qualify_candidate(
            candidate_model_id="candidate/model:free",
            transport=_fake_transport([]),
            profile="extraction",
            budget=2,
            shadow=True,
        )


def test_versioned_fixture_file_drives_runner(tmp_path: Path) -> None:
    fixture_file = tmp_path / "fixtures.v9.json"
    fixture_file.write_text(
        json.dumps(
            {
                "version": "qual-fixtures.v9-test",
                "fixtures": [
                    {
                        "fixture_id": "custom-1",
                        "task_profile": "extraction",
                        "prompt": "Reply with CUSTOM-TOKEN-1",
                        "required_substrings": ["CUSTOM-TOKEN-1"],
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    from advisorai.gateway.lifecycle import load_qualification_fixture_set

    version, fixtures = load_qualification_fixture_set(fixture_file)
    calls: list[str] = []
    report = qualify_candidate(
        candidate_model_id="candidate/model:free",
        transport=_fake_transport(calls),
        profile="extraction",
        fixtures=fixtures,
        fixture_set_version=version,
        budget=3,
    )
    assert report.fixture_set_version == "qual-fixtures.v9-test"
    assert report.calls_made == 3
    assert report.candidate_summary is not None
    assert report.candidate_summary["success_rate"] == 1.0


def test_qualify_script_refuses_without_live_gate(monkeypatch: pytest.MonkeyPatch) -> None:
    script = Path(__file__).resolve().parents[2] / "scripts" / "qualify_candidate.py"
    spec = importlib.util.spec_from_file_location("qualify_candidate_script", script)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    monkeypatch.setattr(sys, "argv", ["qualify_candidate.py", "--candidate", "candidate/model:free"])
    monkeypatch.delenv("ADVISORAI_RUN_MODEL_QUALIFICATION_LIVE", raising=False)
    with pytest.raises(SystemExit, match="refusing"):
        module.main()


# ---------------------------------------------------------------------------
# Scheduled-exec proof (weekly flow test-run, local ephemeral)
# ---------------------------------------------------------------------------


def test_weekly_flow_test_run_produces_report_artifact(tmp_path: Path) -> None:
    pytest.importorskip("prefect")
    from advisorai.orchestration.lifecycle import test_run_weekly_lifecycle

    catalogue = tmp_path / "catalogue.json"
    catalogue.write_text(
        json.dumps(_payload(_entry("new/small:free", ctx=4_096, params=[]))),
        encoding="utf-8",
    )
    out = test_run_weekly_lifecycle(
        catalogue_file=catalogue,
        snapshot_dir=tmp_path / "snaps",
        summary_path=tmp_path / "summary.json",
        tracked_models=TRACKED,
        task_profile="extraction",
    )
    assert out["test_run"] is True
    assert out["scheduled"] is False
    assert out["task_profile"] == "extraction"
    assert out["report_artifact_exists"] is True
    report_path = Path(str(out["report_artifact_path"]))
    assert report_path.is_file()
    assert "Model lifecycle weekly report" in report_path.read_text(encoding="utf-8")
    assert out["auto_promotion"] is False
    assert out["candidate_count"] == 1
