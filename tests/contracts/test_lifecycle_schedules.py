"""Lifecycle schedule specs (§24.3 activation) — objects only, no daemons.

These tests inspect Prefect schedule objects and stub ``Flow.serve``;
they never start a server, deployment, or flow run against a live
catalogue.  Arming is owner-run via ``scripts/serve_model_lifecycle.py``.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("prefect")

from advisorai.gateway.lifecycle import (  # noqa: E402
    diff_entries,
    normalize_catalogue,
    screen_candidates,
)
from advisorai.orchestration.lifecycle import (  # noqa: E402
    MODEL_LIFECYCLE_DAILY_CRON,
    MODEL_LIFECYCLE_MONTHLY_CRON,
    MODEL_LIFECYCLE_WEEKLY_CRON,
    SCHEDULES_BY_KEY,
    build_lifecycle_schedules,
    build_serve_specs,
    model_catalogue_daily_refresh,
    model_lifecycle_weekly,
    model_roster_monthly_reassessment,
    planned_benchmark_triggers,
    roster_reassessment_body,
    run_model_lifecycle_body,
    serve_lifecycle_flow,
)

TRACKED = ("meta/muse-ember-1.1:free", "openrouter/free")


def _entry(model_id: str, *, prompt: str = "0", ctx: int = 1_048_576) -> dict[str, Any]:
    return {
        "id": model_id,
        "context_length": ctx,
        "architecture": {"output_modalities": ["text"]},
        "supported_parameters": ["tools", "response_format", "structured_outputs"],
        "pricing": {"prompt": prompt, "completion": "0"},
    }


def _payload(*entries: dict[str, Any]) -> dict[str, Any]:
    return {"data": list(entries)}


def test_schedule_specs_crons_flow_and_deployment_names() -> None:
    specs = build_lifecycle_schedules()
    assert [s.key for s in specs] == ["daily", "weekly", "monthly"]
    assert MODEL_LIFECYCLE_DAILY_CRON == "0 7 * * *"
    assert MODEL_LIFECYCLE_WEEKLY_CRON == "0 9 * * 1"
    assert MODEL_LIFECYCLE_MONTHLY_CRON == "0 10 1 * *"

    by_key = {s.key: s for s in specs}
    assert by_key["daily"].cron == "0 7 * * *"
    assert by_key["daily"].flow_name == "model_catalogue_daily_refresh"
    assert by_key["daily"].deployment_name == "model-lifecycle-daily"
    assert by_key["weekly"].cron == "0 9 * * 1"
    assert by_key["weekly"].flow_name == "model_lifecycle_weekly"
    assert by_key["weekly"].deployment_name == "model-lifecycle-weekly"
    assert by_key["monthly"].cron == "0 10 1 * *"
    assert by_key["monthly"].flow_name == "model_roster_monthly_reassessment"
    assert by_key["monthly"].deployment_name == "model-lifecycle-monthly-roster"

    # Prefect slugifies flow function names (underscores -> hyphens).
    assert model_catalogue_daily_refresh.name == "model-catalogue-daily-refresh"
    assert model_lifecycle_weekly.name == "model-lifecycle-weekly"
    assert model_roster_monthly_reassessment.name == "model-roster-monthly-reassessment"
    assert SCHEDULES_BY_KEY["daily"].flow_name.replace("_", "-") == (
        model_catalogue_daily_refresh.name
    )


def test_schedule_specs_are_prefect_cron_objects() -> None:
    from prefect.client.schemas.schedules import CronSchedule

    for spec in build_lifecycle_schedules():
        schedule = spec.to_cron_schedule()
        assert isinstance(schedule, CronSchedule)
        assert schedule.cron == spec.cron
        assert schedule.timezone == "UTC"

    serve_specs = build_serve_specs()
    assert json.loads(json.dumps(serve_specs)) == [dict(s) for s in serve_specs]
    assert {s["key"]: s["cron"] for s in serve_specs} == {
        "daily": "0 7 * * *",
        "weekly": "0 9 * * 1",
        "monthly": "0 10 1 * *",
    }
    assert {s["key"]: s["timezone"] for s in serve_specs} == {
        "daily": "UTC",
        "weekly": "UTC",
        "monthly": "UTC",
    }


def test_serve_entrypoint_is_stubbed_not_armed(monkeypatch: pytest.MonkeyPatch) -> None:
    from prefect.flows import Flow

    calls: list[tuple[str, str, list[Any]]] = []

    def fake_serve(self: Any, name: str | None = None, schedules: Any = None, **_: Any) -> None:
        calls.append((self.name, name or "", list(schedules or [])))

    monkeypatch.setattr(Flow, "serve", fake_serve)
    serve_lifecycle_flow("weekly")
    assert len(calls) == 1
    flow_name, deployment_name, schedules = calls[0]
    assert flow_name == "model-lifecycle-weekly"
    assert deployment_name == "model-lifecycle-weekly"
    assert [s.cron for s in schedules] == ["0 9 * * 1"]
    assert [s.timezone for s in schedules] == ["UTC"]


def test_monthly_stub_emits_planned_triggers_only(tmp_path: Path) -> None:
    docs = tmp_path / "docs"
    docs.mkdir()
    (docs / "free-model-qual-matrix-2026-12-11.md").write_text("# plan\n", encoding="utf-8")
    (docs / "gpu-benchmark-plan.md").write_text("# plan\n", encoding="utf-8")
    (docs / "unrelated-notes.md").write_text("# notes\n", encoding="utf-8")
    roster = tmp_path / "roster.json"
    roster.write_text("{}", encoding="utf-8")

    triggers = planned_benchmark_triggers(docs_dir=docs, roster_path=roster)
    sources = {t["source"] for t in triggers}
    assert any("qual-matrix" in s for s in sources)
    assert any("benchmark" in s for s in sources)
    assert not any("unrelated" in s for s in sources)
    assert all(t["heavy_run_executed"] is False for t in triggers)
    assert all(t["benchmark_spend_authorized"] is False for t in triggers)

    out = roster_reassessment_body(docs_dir=docs, roster_path=roster)
    assert out["status"] == "stub"
    assert out["heavy_runs_executed"] is False
    assert out["benchmark_spend_authorized"] is False
    assert out["auto_promotion"] is False
    assert out["trigger_count"] == len(triggers)


def test_candidate_screening_criteria() -> None:
    at = "2026-12-11T00:00:00+00:00"
    new_entries = normalize_catalogue(
        _payload(
            _entry("newcomer/big-model:free", ctx=262_144),
            _entry("newcomer/small:free", ctx=4_096),
            _entry("meta/muse-ember-1.1:free"),
            _entry("big/paid-model", prompt="0.000001"),
        ),
        verified_at=at,
    )
    diff = diff_entries((), new_entries)
    verdicts = {v.model_id: v for v in screen_candidates(diff, tracked_models=TRACKED)}

    assert verdicts["newcomer/big-model:free"].is_candidate is True
    assert verdicts["newcomer/big-model:free"].failed_criteria == ()
    assert verdicts["newcomer/small:free"].is_candidate is False
    assert verdicts["newcomer/small:free"].failed_criteria == ("context_length>=32768",)
    assert verdicts["meta/muse-ember-1.1:free"].is_candidate is False
    assert "not_already_tracked" in verdicts["meta/muse-ember-1.1:free"].failed_criteria
    # Paid additions are outside the screening universe entirely.
    assert "big/paid-model" not in verdicts


def test_weekly_body_surfaces_candidates_without_benchmark(tmp_path: Path) -> None:
    catalogue = tmp_path / "catalogue.json"
    catalogue.write_text(
        json.dumps(_payload(_entry("newcomer/big-model:free", ctx=262_144))),
        encoding="utf-8",
    )
    out = run_model_lifecycle_body(
        catalogue_file=catalogue,
        snapshot_dir=tmp_path / "snaps",
        summary_path=tmp_path / "summary.json",
        tracked_models=TRACKED,
    )
    assert out["candidate_count"] == 1
    assert out["candidates"][0]["model_id"] == "newcomer/big-model:free"
    assert out["candidates"][0]["candidate"] is True
    assert out["auto_benchmark"] is False
    assert out["auto_promotion"] is False
    assert out["hot_swap"] is False
