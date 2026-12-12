"""Prefect lifecycle schedules (§24.3): daily refresh, weekly report,
monthly roster-reassessment stub.

Flows (all thin wrappers over ``advisorai.gateway.lifecycle``; none of
them auto-promotes, hot-swaps routes, benchmarks, or spends):

- ``model_catalogue_daily_refresh`` — daily catalogue refresh: snapshot
  + diff + committed-summary refresh (artefacts only).
- ``model_lifecycle_weekly`` — weekly discovery + report: same pass
  plus candidate screening (new verified-free models -> CANDIDATE list,
  list-only; benchmarking stays owner-gated).
- ``model_roster_monthly_reassessment`` — monthly stub: emits
  planned-benchmark / roster-review triggers derived from docs and the
  roster config only.  No heavy runs, no benchmark spend.

Schedule registration: schedules are deployment-level in Prefect 3 and
are expressed here as plain :class:`LifecycleSchedule` specs plus
``CronSchedule`` objects (:func:`build_lifecycle_schedules`).  Nothing is
armed by importing or running this module in tests/CI.  An owner arms
them explicitly via ``scripts/serve_model_lifecycle.py --flow ...``
(one ``flow.serve`` process per flow; see that script).  The flow bodies
require a saved catalogue payload (``catalogue_file``); live fetching
stays in the env-gated ``scripts/run_model_lifecycle.py --live`` and is
never triggered silently by a schedule.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from prefect import flow, task

from advisorai.gateway.lifecycle import (
    DEFAULT_SNAPSHOT_DIR,
    DEFAULT_SUMMARY_PATH,
    DEFAULT_TRACKED_FREE_MODELS,
    run_lifecycle,
)

if TYPE_CHECKING:
    from prefect.client.schemas.schedules import CronSchedule

#: Daily catalogue refresh (07:00 UTC).
MODEL_LIFECYCLE_DAILY_CRON = "0 7 * * *"
#: Weekly discovery + report (Monday 09:00 UTC).
MODEL_LIFECYCLE_WEEKLY_CRON = "0 9 * * 1"
#: Monthly roster reassessment stub (1st, 10:00 UTC).
MODEL_LIFECYCLE_MONTHLY_CRON = "0 10 1 * *"

DEFAULT_ROSTER_PATH = Path("configs/models/phase0_model_roster.json")
DEFAULT_PLANS_DOCS_DIR = Path("docs/plans")


@dataclass(frozen=True, slots=True)
class LifecycleSchedule:
    """One servable lifecycle deployment schedule (data, not a daemon)."""

    key: str
    flow_name: str
    deployment_name: str
    cron: str
    timezone: str = "UTC"
    description: str = ""

    def to_cron_schedule(self) -> CronSchedule:
        from prefect.client.schemas.schedules import CronSchedule

        return CronSchedule(cron=self.cron, timezone=self.timezone, day_or=True)

    def to_dict(self) -> dict[str, object]:
        return {
            "key": self.key,
            "flow_name": self.flow_name,
            "deployment_name": self.deployment_name,
            "cron": self.cron,
            "timezone": self.timezone,
            "description": self.description,
        }


LIFECYCLE_SCHEDULES: tuple[LifecycleSchedule, ...] = (
    LifecycleSchedule(
        key="daily",
        flow_name="model_catalogue_daily_refresh",
        deployment_name="model-lifecycle-daily",
        cron=MODEL_LIFECYCLE_DAILY_CRON,
        description="Daily catalogue refresh (snapshot/diff/summary; artefacts only).",
    ),
    LifecycleSchedule(
        key="weekly",
        flow_name="model_lifecycle_weekly",
        deployment_name="model-lifecycle-weekly",
        cron=MODEL_LIFECYCLE_WEEKLY_CRON,
        description="Weekly discovery + report + candidate screening (list-only).",
    ),
    LifecycleSchedule(
        key="monthly",
        flow_name="model_roster_monthly_reassessment",
        deployment_name="model-lifecycle-monthly-roster",
        cron=MODEL_LIFECYCLE_MONTHLY_CRON,
        description="Monthly roster-reassessment stub (planned triggers only).",
    ),
)

SCHEDULES_BY_KEY: dict[str, LifecycleSchedule] = {s.key: s for s in LIFECYCLE_SCHEDULES}


def build_lifecycle_schedules() -> tuple[LifecycleSchedule, ...]:
    """Schedule specs (safe to inspect in tests; arms nothing)."""
    return LIFECYCLE_SCHEDULES


def build_serve_specs() -> tuple[dict[str, object], ...]:
    """JSON-serialisable serve specs for ``scripts/serve_model_lifecycle.py``."""
    return tuple(spec.to_dict() for spec in LIFECYCLE_SCHEDULES)


def _load_json(path: str | Path | None) -> object | None:
    if not path:
        return None
    return json.loads(Path(path).read_text(encoding="utf-8"))


def run_model_lifecycle_body(
    *,
    catalogue_file: str | Path | None = None,
    scorecard_file: str | Path | None = None,
    snapshot_dir: str | Path = DEFAULT_SNAPSHOT_DIR,
    summary_path: str | Path | None = DEFAULT_SUMMARY_PATH,
    tracked_models: tuple[str, ...] = DEFAULT_TRACKED_FREE_MODELS,
    task_profile: str | None = None,
) -> dict[str, object]:
    """Plain (Prefect-free) body: load inputs, run one lifecycle pass."""

    payload = _load_json(catalogue_file)
    if payload is None:
        raise ValueError(
            "catalogue_file is required in the flow; live fetching belongs "
            "to scripts/run_model_lifecycle.py --live (env-gated)"
        )
    result = run_lifecycle(
        catalogue_payload=payload,
        scorecard_payload=_load_json(scorecard_file),
        snapshot_dir=snapshot_dir,
        summary_path=summary_path,
        tracked_models=tracked_models,
        task_profile=task_profile,
    )
    return {
        "task_profile": task_profile or "long-context",
        "snapshot_at": result.snapshot.taken_at,
        "entry_count": len(result.snapshot.entries),
        "verified_free_count": len(result.snapshot.free_entries),
        "added": len(result.diff.added),
        "removed": len(result.diff.removed),
        "flips": len(result.diff.flips),
        "quarantined_count": result.overlay["summary"]["quarantined_count"],
        "hot_swap": result.overlay["hot_swap"],
        "candidates": [c.to_dict() for c in result.candidates],
        "candidate_count": sum(1 for c in result.candidates if c.is_candidate),
        "auto_benchmark": False,
        "auto_promotion": False,
        "paths": {name: str(path) for name, path in result.paths.items()},
    }


@task(retries=0)
def run_model_lifecycle_task(**kwargs: object) -> dict[str, object]:
    """Single-attempt task; failures surface to the caller, never retried
    silently against a live catalogue."""
    return run_model_lifecycle_body(**kwargs)  # type: ignore[arg-type]


@flow(log_prints=True)
def model_catalogue_daily_refresh(
    *,
    catalogue_file: str | Path | None = None,
    scorecard_file: str | Path | None = None,
    snapshot_dir: str | Path = DEFAULT_SNAPSHOT_DIR,
    summary_path: str | Path | None = DEFAULT_SUMMARY_PATH,
    tracked_models: tuple[str, ...] = DEFAULT_TRACKED_FREE_MODELS,
    task_profile: str | None = None,
) -> dict[str, object]:
    """Daily catalogue refresh (see module docstring for scheduling)."""
    out = run_model_lifecycle_task(
        catalogue_file=catalogue_file,
        scorecard_file=scorecard_file,
        snapshot_dir=snapshot_dir,
        summary_path=summary_path,
        tracked_models=tracked_models,
        task_profile=task_profile,
    )
    return {**out, "cadence": "daily", "schedule_cron": MODEL_LIFECYCLE_DAILY_CRON}


@flow(log_prints=True)
def model_lifecycle_weekly(
    *,
    catalogue_file: str | Path | None = None,
    scorecard_file: str | Path | None = None,
    snapshot_dir: str | Path = DEFAULT_SNAPSHOT_DIR,
    summary_path: str | Path | None = DEFAULT_SUMMARY_PATH,
    tracked_models: tuple[str, ...] = DEFAULT_TRACKED_FREE_MODELS,
    task_profile: str | None = None,
) -> dict[str, object]:
    """Weekly discovery + report pass (see module docstring)."""
    out = run_model_lifecycle_task(
        catalogue_file=catalogue_file,
        scorecard_file=scorecard_file,
        snapshot_dir=snapshot_dir,
        summary_path=summary_path,
        tracked_models=tracked_models,
        task_profile=task_profile,
    )
    return {**out, "cadence": "weekly", "schedule_cron": MODEL_LIFECYCLE_WEEKLY_CRON}


def test_run_weekly_lifecycle(
    *,
    catalogue_file: str | Path | None = None,
    scorecard_file: str | Path | None = None,
    snapshot_dir: str | Path = DEFAULT_SNAPSHOT_DIR,
    summary_path: str | Path | None = DEFAULT_SUMMARY_PATH,
    tracked_models: tuple[str, ...] = DEFAULT_TRACKED_FREE_MODELS,
    task_profile: str | None = None,
) -> dict[str, object]:
    """Scheduled-exec proof: run the weekly flow once, locally/ephemerally.

    Uses Prefect's test harness (ephemeral local server) when available;
    arms no schedule and contacts no live catalogue — ``catalogue_file``
    must be a saved payload.  Returns the flow output plus
    ``report_artifact_exists`` so tests/docs can prove the weekly run
    produces its report artefact.  This is NOT the armed schedule:
    production cadence starts only when the owner runs
    ``scripts/serve_model_lifecycle.py`` (see runbook).
    """

    kwargs: dict[str, object] = {
        "catalogue_file": catalogue_file,
        "scorecard_file": scorecard_file,
        "snapshot_dir": snapshot_dir,
        "summary_path": summary_path,
        "tracked_models": tracked_models,
        "task_profile": task_profile,
    }
    try:
        from prefect.testing.utilities import prefect_test_harness
    except Exception:
        out = model_lifecycle_weekly(**kwargs)  # type: ignore[arg-type]
    else:
        with prefect_test_harness(server_startup_timeout=180):
            out = model_lifecycle_weekly(**kwargs)  # type: ignore[arg-type]
    paths = out.get("paths") if isinstance(out.get("paths"), dict) else {}
    report_path = str(paths.get("report") or "")
    exists = bool(report_path) and Path(report_path).is_file()
    return {
        **out,
        "test_run": True,
        "scheduled": False,
        "report_artifact_exists": exists,
        "report_artifact_path": report_path,
    }


# ---------------------------------------------------------------------------
# Monthly roster-reassessment stub (planned triggers only; no heavy runs)
# ---------------------------------------------------------------------------


def planned_benchmark_triggers(
    *,
    docs_dir: str | Path = DEFAULT_PLANS_DOCS_DIR,
    roster_path: str | Path = DEFAULT_ROSTER_PATH,
) -> tuple[dict[str, object], ...]:
    """Lightweight triggers derived from docs + roster presence only.

    Scans ``docs_dir`` for planned-benchmark / qual-matrix docs and notes
    the roster config if present.  Emits review triggers; executes no
    benchmark, inference, or roster mutation.
    """

    triggers: list[dict[str, object]] = []
    directory = Path(docs_dir)
    if directory.is_dir():
        seen: set[Path] = set()
        for pattern in ("*benchmark*.md", "*qual-matrix*.md"):
            for path in sorted(directory.glob(pattern)):
                if path in seen:
                    continue
                seen.add(path)
                triggers.append(
                    {
                        "source": str(path),
                        "trigger": "planned_benchmark_review",
                        "action": "owner_review_only",
                        "benchmark_spend_authorized": False,
                        "heavy_run_executed": False,
                    }
                )
    roster = Path(roster_path)
    if roster.is_file():
        triggers.append(
            {
                "source": str(roster),
                "trigger": "roster_reassessment_review",
                "action": "owner_review_only",
                "benchmark_spend_authorized": False,
                "heavy_run_executed": False,
            }
        )
    return tuple(triggers)


def roster_reassessment_body(
    *,
    docs_dir: str | Path = DEFAULT_PLANS_DOCS_DIR,
    roster_path: str | Path = DEFAULT_ROSTER_PATH,
) -> dict[str, object]:
    """Plain stub body: planned triggers only, no heavy runs."""
    triggers = planned_benchmark_triggers(docs_dir=docs_dir, roster_path=roster_path)
    return {
        "status": "stub",
        "cadence": "monthly",
        "schedule_cron": MODEL_LIFECYCLE_MONTHLY_CRON,
        "planned_triggers": list(triggers),
        "trigger_count": len(triggers),
        "heavy_runs_executed": False,
        "auto_promotion": False,
        "benchmark_spend_authorized": False,
    }


@task(retries=0)
def roster_reassessment_task(**kwargs: object) -> dict[str, object]:
    """Single-attempt stub task (no retries against anything)."""
    return roster_reassessment_body(**kwargs)  # type: ignore[arg-type]


@flow(log_prints=True)
def model_roster_monthly_reassessment(
    *,
    docs_dir: str | Path = DEFAULT_PLANS_DOCS_DIR,
    roster_path: str | Path = DEFAULT_ROSTER_PATH,
) -> dict[str, object]:
    """Monthly roster-reassessment stub (planned triggers only)."""
    return roster_reassessment_task(docs_dir=docs_dir, roster_path=roster_path)


_FLOWS_BY_KEY = {
    "daily": model_catalogue_daily_refresh,
    "weekly": model_lifecycle_weekly,
    "monthly": model_roster_monthly_reassessment,
}


def serve_lifecycle_flow(key: str) -> None:
    """Arm one flow's deployment schedule via ``flow.serve`` (blocks).

    Owner-run only (``scripts/serve_model_lifecycle.py``); tests must
    never call this — they inspect schedule objects / stub ``serve``.
    """
    spec = SCHEDULES_BY_KEY[key]
    _FLOWS_BY_KEY[key].serve(
        name=spec.deployment_name,
        schedules=[spec.to_cron_schedule()],
    )
