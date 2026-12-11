"""I9 session traces: TraceStore-backed read path, honest when empty."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from uuid import uuid4

import pytest

from advisorai.api.dashboard import DashboardProjection, create_dashboard_app
from advisorai.api.security import AuthConfiguration
from advisorai.observability import StructuredTrace, TraceStore

SESSION_ID = "11111111-1111-1111-1111-111111111111"
CHECKPOINT_HASH = "b" * 64
CUTOFFS = ("2026-12-11T00:00:00+00:00", "2026-12-11T01:00:00+00:00")


def _seed(path):
    trace = StructuredTrace(
        at=datetime(2026, 12, 11, 2, 0, tzinfo=UTC),
        component="owner-session",
        event="session_checkpoint",
        severity="info",
        config_hash="a" * 64,
        fields={
            "session_id": SESSION_ID,
            "cycle_cutoffs": list(CUTOFFS),
            "checkpoint_hash": CHECKPOINT_HASH,
            "outcome": "clean_stop",
        },
    )
    TraceStore(path).write(trace)
    return trace


def test_session_traces_project_seeded_trace_store(tmp_path):
    path = tmp_path / "traces.sqlite3"
    seeded = _seed(path)
    views = DashboardProjection(trace_path=path).session_traces()
    assert len(views) == 1
    view = views[0]
    assert view.trace_id == str(seeded.trace_id)
    assert view.session_id == SESSION_ID
    assert [c.isoformat() for c in view.cycle_cutoffs] == list(CUTOFFS)
    assert view.checkpoint_hash == CHECKPOINT_HASH
    assert view.outcome == "clean_stop"
    assert view.component == "owner-session"
    assert view.event == "session_checkpoint"


def test_session_traces_fetch_by_id_and_filter_by_session(tmp_path):
    path = tmp_path / "traces.sqlite3"
    seeded = _seed(path)
    store = DashboardProjection(trace_path=path)
    fetched = store.session_trace(str(seeded.trace_id))
    assert fetched is not None and fetched.session_id == SESSION_ID
    assert store.session_traces(SESSION_ID)[0].trace_id == str(seeded.trace_id)
    assert store.session_traces(str(uuid4())) == ()


def test_session_trace_absent_or_malformed_id_returns_none(tmp_path):
    path = tmp_path / "traces.sqlite3"
    _seed(path)
    store = DashboardProjection(trace_path=path)
    assert store.session_trace(str(uuid4())) is None
    assert store.session_trace("not-a-uuid") is None


def test_session_traces_empty_store_and_unconfigured_are_empty(tmp_path):
    empty = tmp_path / "empty" / "traces.sqlite3"
    TraceStore(empty)  # creates the schema, writes nothing
    assert DashboardProjection(trace_path=empty).session_traces() == ()
    # Demo/unconfigured projection: same honest empty, never synthesized.
    assert DashboardProjection().session_traces() == ()
    assert DashboardProjection().session_trace(str(uuid4())) is None
    assert DashboardProjection(trace_path=tmp_path / "missing.sqlite3").session_traces() == ()


def test_session_traces_endpoint_handlers_return_seeded_rows(tmp_path):
    pytest.importorskip("fastapi")
    path = tmp_path / "traces.sqlite3"
    seeded = _seed(path)
    app = create_dashboard_app(
        projection=DashboardProjection(trace_path=path),
        config=AuthConfiguration(auth_required=False),
    )
    routes = {route.path: route for route in app.routes if getattr(route, "path", None)}
    assert "/api/v1/dashboard/session-traces" in routes
    assert "/api/v1/dashboard/session-traces/{trace_id}" in routes

    listed = asyncio.run(routes["/api/v1/dashboard/session-traces"].endpoint(object()))
    assert [view.trace_id for view in listed] == [str(seeded.trace_id)]

    fetched = asyncio.run(
        routes["/api/v1/dashboard/session-traces/{trace_id}"].endpoint(
            str(seeded.trace_id), object()
        )
    )
    assert fetched.session_id == SESSION_ID

    from fastapi import HTTPException

    with pytest.raises(HTTPException) as excinfo:
        asyncio.run(
            routes["/api/v1/dashboard/session-traces/{trace_id}"].endpoint(str(uuid4()), object())
        )
    assert excinfo.value.status_code == 404
