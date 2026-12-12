"""Thin Prefect wrapper for the weekly model-lifecycle pass.

``model_lifecycle_weekly`` delegates entirely to
:func:`advisorai.gateway.lifecycle.run_lifecycle`: catalogue payload in,
dated snapshot + diff + quarantine overlay + scorecard + report out.
It introduces no scheduler of its own and never modifies production
route configuration (v1 emits the overlay for manual application).

Schedule registration (documented, deliberately NOT armed): schedules
are deployment-level in Prefect 3, so register the deployment with a
weekly cron only when the owner chooses to arm it, e.g.::

    prefect deployment build src/advisorai/orchestration/lifecycle.py:model_lifecycle_weekly \
        -n model-lifecycle-weekly
    prefect deployment schedule create model-lifecycle-weekly/model-lifecycle-weekly \
        --cron "0 9 * * 1" --timezone UTC   # Mondays 09:00 UTC

No deployment/schedule is created by importing or running this module;
``scripts/run_model_lifecycle.py`` remains the manual entry point.
"""

from __future__ import annotations

import json
from pathlib import Path

from prefect import flow, task

from advisorai.gateway.lifecycle import (
    DEFAULT_SNAPSHOT_DIR,
    DEFAULT_SUMMARY_PATH,
    DEFAULT_TRACKED_FREE_MODELS,
    run_lifecycle,
)

#: Documented weekly schedule (Monday 09:00 UTC); not armed by this code.
MODEL_LIFECYCLE_WEEKLY_CRON = "0 9 * * 1"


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
    )
    return {
        "snapshot_at": result.snapshot.taken_at,
        "entry_count": len(result.snapshot.entries),
        "verified_free_count": len(result.snapshot.free_entries),
        "added": len(result.diff.added),
        "removed": len(result.diff.removed),
        "flips": len(result.diff.flips),
        "quarantined_count": result.overlay["summary"]["quarantined_count"],
        "hot_swap": result.overlay["hot_swap"],
        "paths": {name: str(path) for name, path in result.paths.items()},
    }


@task(retries=0)
def run_model_lifecycle_task(**kwargs: object) -> dict[str, object]:
    """Single-attempt task; failures surface to the caller, never retried
    silently against a live catalogue."""
    return run_model_lifecycle_body(**kwargs)  # type: ignore[arg-type]


@flow(log_prints=True)
def model_lifecycle_weekly(
    *,
    catalogue_file: str | Path | None = None,
    scorecard_file: str | Path | None = None,
    snapshot_dir: str | Path = DEFAULT_SNAPSHOT_DIR,
    summary_path: str | Path | None = DEFAULT_SUMMARY_PATH,
    tracked_models: tuple[str, ...] = DEFAULT_TRACKED_FREE_MODELS,
) -> dict[str, object]:
    """Weekly model-lifecycle pass (see module docstring for scheduling)."""
    return run_model_lifecycle_task(
        catalogue_file=catalogue_file,
        scorecard_file=scorecard_file,
        snapshot_dir=snapshot_dir,
        summary_path=summary_path,
        tracked_models=tracked_models,
    )
