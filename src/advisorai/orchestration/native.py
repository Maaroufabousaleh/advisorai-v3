"""Native Prefect 3 flow + native Hamilton driver for bounded research jobs.

Replaces the phase-gated callable wrappers in ``runtimes.py`` for the I3
demonstration: the flow/task identities, retry history and run counts come
from the actual Prefect runtime, and features come from the actual Hamilton
driver (no parallel scheduler/DAG is introduced).

Idempotency: the research task writes its artifact through
:func:`write_once`, keyed by the SHA-256 of its canonical payload.  A retry
(or a whole-flow rerun) that recomputes identical bytes finds the existing
file, verifies its digest and leaves it untouched -- never a duplicate.
"""

from __future__ import annotations

import hashlib
import importlib.metadata
import json
import os
from datetime import datetime
from pathlib import Path

from prefect import flow, task
from prefect.context import get_run_context

from advisorai.features import hamilton_graph
from advisorai.features.hamilton_graph import FEATURE_NAMES, FrozenBar

#: Features resolved by the Hamilton driver for the I3 demo (>= 5, incl.
#: rolling and lagged features).
HAMILTON_FEATURES: tuple[str, ...] = FEATURE_NAMES


def write_once(path: Path, payload: bytes) -> tuple[str, bool]:
    """Write ``payload`` to ``path`` iff absent; verify digest if present.

    Returns ``(sha256_hex, wrote)``.  Existing identical content is left
    untouched (``wrote is False``); different existing content is an error,
    never an overwrite.
    """
    digest = hashlib.sha256(payload).hexdigest()
    if path.exists():
        existing = hashlib.sha256(path.read_bytes()).hexdigest()
        if existing != digest:
            raise ValueError(f"artifact exists with different content: {path}")
        return digest, False
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_bytes(payload)
    os.replace(tmp, path)
    return digest, True


def build_hamilton_driver():
    """Build the native Hamilton driver over :mod:`advisorai.features.hamilton_graph`."""
    from hamilton import driver

    return driver.Builder().with_modules(hamilton_graph).build()


def compute_pit_features(
    bars: tuple[FrozenBar, ...], as_of: datetime, *, driver=None
) -> dict[str, object]:
    """Compute cutoff-safe features via the native Hamilton driver."""
    drv = driver if driver is not None else build_hamilton_driver()
    result = drv.execute(
        list(HAMILTON_FEATURES),
        inputs={"bars": tuple(bars), "as_of": as_of},
    )
    return dict(result)


def _bar_from_row(row: tuple[str, float, str]) -> FrozenBar:
    close_iso, close, available_iso = row
    return FrozenBar(
        close_time=datetime.fromisoformat(close_iso),
        close=float(close),
        available_at=datetime.fromisoformat(available_iso),
    )


def _next_attempt(counter_path: Path) -> int:
    path = counter_path.parent / f"{counter_path.name}.count"
    path.parent.mkdir(parents=True, exist_ok=True)
    count = int(path.read_text().strip()) if path.exists() else 0
    count += 1
    tmp = path.with_suffix(".tmp")
    tmp.write_text(str(count))
    os.replace(tmp, path)
    return count


def _research_job_body(
    *,
    job_id: str,
    bar_rows: tuple[tuple[str, float, str], ...],
    as_of_iso: str,
    output_dir: str,
    fail_first_attempts: int = 0,
) -> dict[str, object]:
    """Bounded research job body: Hamilton features -> one immutable artifact.

    Attempts ``<= fail_first_attempts`` write the idempotent checkpoint and
    then fail; recovery is by the caller's retry/resume policy (Prefect task
    retries in :func:`run_research_job`, or an external resume run after a
    server restart via :func:`run_research_job_once`).
    """
    out = Path(output_dir)
    ctx = get_run_context()
    attempt = _next_attempt(out / ".attempts" / job_id)

    bars = tuple(_bar_from_row(row) for row in bar_rows)
    as_of = datetime.fromisoformat(as_of_iso)
    features = compute_pit_features(bars, as_of)

    payload_obj = {
        "job_id": job_id,
        "as_of": as_of_iso,
        "features": features,
        "input_sha256": hashlib.sha256(
            json.dumps(bar_rows, sort_keys=True).encode()
        ).hexdigest(),
    }
    payload = json.dumps(payload_obj, sort_keys=True, default=str).encode()
    artifact = out / f"{job_id}.json"
    digest, wrote = write_once(artifact, payload)  # checkpoint / final write

    if attempt <= fail_first_attempts:
        raise RuntimeError(
            f"deliberate failure on attempt {attempt} (checkpoint written)"
        )
    flow_run = getattr(ctx, "flow_run", None)
    task_run = getattr(ctx, "task_run", None)
    return {
        "job_id": job_id,
        "attempt": attempt,
        "flow_run_id": str(flow_run.id) if flow_run else None,
        "prefect_run_count": task_run.run_count if task_run else None,
        "task_run_id": str(task_run.id) if task_run else None,
        "artifact": str(artifact),
        "artifact_sha256": digest,
        "wrote_artifact": wrote,
        "features": features,
    }


@task(retries=2, retry_delay_seconds=0)
def run_research_job(**kwargs: object) -> dict[str, object]:
    """Research job with Prefect's bounded in-process retry policy."""
    return _research_job_body(**kwargs)  # type: ignore[arg-type]


@task(retries=0)
def run_research_job_once(**kwargs: object) -> dict[str, object]:
    """Single-attempt research job, for externally resumed runs."""
    return _research_job_body(**kwargs)  # type: ignore[arg-type]


@flow(log_prints=True)
def research_flow(
    *,
    job_id: str,
    bar_rows: tuple[tuple[str, float, str], ...],
    as_of_iso: str,
    output_dir: str,
    fail_first_attempts: int = 0,
) -> dict[str, object]:
    """Native Prefect flow wrapping the bounded research job task."""
    ctx = get_run_context()
    result = run_research_job(
        job_id=job_id,
        bar_rows=bar_rows,
        as_of_iso=as_of_iso,
        output_dir=output_dir,
        fail_first_attempts=fail_first_attempts,
    )
    return {
        **result,
        "flow_run_id": str(ctx.flow_run.id) if ctx.flow_run else None,
        "prefect_version": importlib.metadata.version("prefect"),
        "hamilton_version": importlib.metadata.version("sf-hamilton"),
    }


@flow(log_prints=True)
def research_flow_once(
    *,
    job_id: str,
    bar_rows: tuple[tuple[str, float, str], ...],
    as_of_iso: str,
    output_dir: str,
    fail_first_attempts: int = 0,
    flow_id_file: str = "",
) -> dict[str, object]:
    """Single-attempt flow for externally resumed runs (e.g. after a
    Prefect server restart).  ``flow_id_file``, if given, receives the flow
    run id as soon as the run starts, so a failed first attempt's persisted
    run can be inspected on the restarted server."""
    ctx = get_run_context()
    flow_run_id = str(ctx.flow_run.id) if ctx.flow_run else None
    if flow_id_file and flow_run_id:
        Path(flow_id_file).write_text(flow_run_id)
    result = run_research_job_once(
        job_id=job_id,
        bar_rows=bar_rows,
        as_of_iso=as_of_iso,
        output_dir=output_dir,
        fail_first_attempts=fail_first_attempts,
    )
    return {
        **result,
        "flow_run_id": flow_run_id,
        "prefect_version": importlib.metadata.version("prefect"),
        "hamilton_version": importlib.metadata.version("sf-hamilton"),
    }
