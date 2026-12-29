"""Model lifecycle (catalogue snapshot/diff/quarantine/report) contracts.

All payloads are synthetic fakes; no network access anywhere in this
module.  The env-gated live path is ``scripts/run_model_lifecycle.py
--live`` (off by default) and is not exercised here.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from advisorai.gateway import free_route
from advisorai.gateway.lifecycle import (
    OperationalState,
    apply_quarantine_overlay,
    build_quarantine_overlay,
    build_scorecard,
    diff_entries,
    fetch_openrouter_catalogue,
    load_latest_snapshot,
    load_snapshot,
    make_snapshot,
    normalize_catalogue,
    promotion_candidates,
    render_weekly_report,
    run_lifecycle,
    write_snapshot,
)

TRACKED = ("meta/muse-ember-1.1:free", "openrouter/free")


def _entry(
    model_id: str,
    *,
    prompt: object = "0",
    completion: object = "0",
    request: object = None,
    aux: dict[str, Any] | None = None,
    ctx: object = 1_048_576,
    params: list[str] | None = None,
    pricing: bool = True,
) -> dict[str, Any]:
    entry: dict[str, Any] = {
        "id": model_id,
        "context_length": ctx,
        "architecture": {"output_modalities": ["text"]},
        "supported_parameters": (
            params if params is not None else ["tools", "response_format", "structured_outputs"]
        ),
    }
    if pricing:
        body: dict[str, Any] = {"prompt": prompt, "completion": completion}
        if request is not None:
            body["request"] = request
        if aux:
            body.update(aux)
        entry["pricing"] = body
    return entry


def _payload(*entries: dict[str, Any]) -> dict[str, Any]:
    return {"data": list(entries)}


def _by_id(entries: Any, model_id: str) -> Any:
    folded = model_id.split(":")[0]
    for entry in entries:
        if entry.model_id == model_id or entry.normalized_id == model_id:
            return entry
    raise AssertionError(f"{model_id!r} not in {[e.model_id for e in entries]} (folded {folded})")


def test_normalize_zero_price_ids_and_aux_gate() -> None:
    entries = normalize_catalogue(
        _payload(
            _entry("meta/muse-ember-1.1:free"),
            _entry("big/paid:free", prompt="0.0000001"),
            _entry("aux/priced:free", aux={"image": "0.001"}),
            _entry("req/priced:free", request="0.001"),
            _entry("noprice/nope:free", pricing=False),
            _entry("bad/price:free", prompt="not-a-number"),
            _entry("neg/price:free", prompt="0", completion="-1"),
        ),
        verified_at="2026-12-11T00:00:00+00:00",
    )
    assert _by_id(entries, "meta/muse-ember-1.1:free").is_verified_free
    assert not _by_id(entries, "big/paid:free").is_verified_free
    # Any nonzero aux pricing field defeats the zero-price gate (free_route parity).
    assert not _by_id(entries, "aux/priced:free").is_verified_free
    assert not _by_id(entries, "req/priced:free").is_verified_free
    # Unverifiable pricing is kept visible, never silently free.
    for model_id in ("noprice/nope:free", "bad/price:free", "neg/price:free"):
        entry = _by_id(entries, model_id)
        assert not entry.pricing_verifiable
        assert not entry.is_verified_free
    muse = _by_id(entries, "meta/muse-ember-1.1:free")
    assert muse.context_length == 1_048_576
    assert muse.supports_structured_outputs is True
    assert muse.supports_tools is True
    assert muse.verified_at == "2026-12-11T00:00:00+00:00"


def test_capabilities_unknown_when_supported_parameters_absent() -> None:
    entry = _entry("x/y:free")
    del entry["supported_parameters"]
    (normalized,) = normalize_catalogue(_payload(entry))
    assert normalized.supports_tools is None
    assert normalized.supports_structured_outputs is None
    assert normalized.supports_streaming is None


def test_dated_snapshots_dedup_to_normalized_base() -> None:
    entries = normalize_catalogue(
        _payload(
            _entry("meta/muse-ember-1.1-20260101:free"),
            _entry("meta/muse-ember-1.1-20260202:free"),
            _entry("meta/muse-ember-1.1:free", ctx=999),
        )
    )
    assert len(entries) == 1
    # Undated catalogue id wins over dated snapshots of the same base.
    assert entries[0].model_id == "meta/muse-ember-1.1:free"
    assert entries[0].revision is None

    dated_only = normalize_catalogue(
        _payload(
            _entry("meta/muse-ember-1.1-20260101:free"),
            _entry("meta/muse-ember-1.1-20260202:free"),
        )
    )
    assert len(dated_only) == 1
    assert dated_only[0].model_id == "meta/muse-ember-1.1-20260202:free"
    assert dated_only[0].revision == "20260202"
    assert dated_only[0].normalized_id == "meta/muse-ember-1.1:free"


def test_fetch_via_existing_transport_callable_and_adapter_shape() -> None:
    payload = _payload(_entry("meta/muse-ember-1.1:free"))

    class FakeAdapter:
        def get_models_catalogue(self) -> dict[str, Any]:
            return payload

    fetched = fetch_openrouter_catalogue(lambda: payload)
    assert _by_id(fetched, "meta/muse-ember-1.1:free").is_verified_free
    fetched2 = fetch_openrouter_catalogue(FakeAdapter())
    assert [e.model_id for e in fetched2] == ["meta/muse-ember-1.1:free"]


def _prev_current() -> tuple[Any, Any]:
    previous = normalize_catalogue(
        _payload(
            _entry("meta/muse-ember-1.1:free"),
            _entry("openrouter/free", ctx=200_000),
            _entry("liquid/lfm-3-1.7b:free", ctx=262_144),
            _entry("big/paid", prompt="0.000001"),
            _entry("ctx/change:free", ctx=1000),
        ),
        verified_at="2026-12-04T00:00:00+00:00",
    )
    current = normalize_catalogue(
        _payload(
            _entry("meta/muse-ember-1.1:free", prompt="0.000001"),  # free -> paid flip
            _entry("openrouter/free", ctx=200_000, pricing=False),  # free -> unverifiable flip
            # liquid/lfm removed entirely
            _entry("big/paid", prompt="0.000002"),  # paid -> paid price change
            _entry("ctx/change:free", ctx=2000),
            _entry("new/model:free"),  # added
        ),
        verified_at="2026-12-11T00:00:00+00:00",
    )
    return previous, current


def test_diff_detects_flips_and_unverifiable() -> None:
    previous, current = _prev_current()
    diff = diff_entries(previous, current)
    kinds = {f.normalized_id: f.kind for f in diff.flips}
    assert kinds == {
        "meta/muse-ember-1.1:free": "free_to_paid",
        "openrouter/free": "pricing_unverifiable",
    }
    assert [e.normalized_id for e in diff.added] == ["new/model:free"]
    assert [e.normalized_id for e in diff.removed] == ["liquid/lfm-3-1.7b:free"]
    assert [(c.model_id, c.field) for c in diff.price_changes] == [
        ("big/paid", "prompt"),
        ("meta/muse-ember-1.1:free", "prompt"),
        ("openrouter/free", "prompt"),
        ("openrouter/free", "completion"),
    ]
    assert [(c.model_id, c.previous, c.current) for c in diff.context_changes] == [
        ("ctx/change:free", 1000, 2000)
    ]
    # Reverse direction (paid/unverifiable -> free) never flips.
    assert diff_entries(current, previous).flips == ()


def test_paid_to_free_is_not_a_flip() -> None:
    previous = normalize_catalogue(_payload(_entry("x/y", prompt="0.5")))
    current = normalize_catalogue(_payload(_entry("x/y", prompt="0")))
    assert diff_entries(previous, current).flips == ()


def test_dated_snapshot_churn_normalized_in_diff() -> None:
    previous = normalize_catalogue(_payload(_entry("nvidia/nemotron-3.5-super-vl-20261015:free")))
    current = normalize_catalogue(_payload(_entry("nvidia/nemotron-3.5-super-vl-20261201:free")))
    diff = diff_entries(previous, current)
    assert diff.added == ()
    assert diff.removed == ()
    assert diff.flips == ()
    assert diff.price_changes == ()
    assert len(diff.revision_changes) == 1
    assert diff.revision_changes[0].previous_model_id.endswith("20261015:free")
    assert diff.revision_changes[0].current_model_id.endswith("20261201:free")


def test_quarantine_overlay_covers_flips_unverifiable_and_removed_tracked() -> None:
    previous, current = _prev_current()
    diff = diff_entries(previous, current)
    overlay = build_quarantine_overlay(
        diff,
        tracked_models=(*TRACKED, "liquid/lfm-3-1.7b:free", "untracked/flip:free"),
        generated_at="2026-12-11T00:00:00+00:00",
    )
    assert overlay["hot_swap"] is False
    assert overlay["apply_mode"] == "manual_review_required"
    reasons = {r["model_id"]: r["reason"] for r in overlay["quarantined_routes"]}
    assert reasons == {
        "meta/muse-ember-1.1:free": "free_to_paid",
        "openrouter/free": "pricing_unverifiable",
        "liquid/lfm-3-1.7b:free": "removed_from_catalogue",
    }
    assert overlay["summary"]["quarantined_count"] == 3
    # Untracked flips never quarantine.
    only_muse = build_quarantine_overlay(diff, tracked_models=("meta/muse-ember-1.1:free",))
    assert [r["model_id"] for r in only_muse["quarantined_routes"]] == ["meta/muse-ember-1.1:free"]


def test_apply_quarantine_overlay_marks_copies_only() -> None:
    previous, current = _prev_current()
    overlay = build_quarantine_overlay(diff_entries(previous, current), tracked_models=TRACKED)
    marked = apply_quarantine_overlay(current, overlay)
    by_id = {e.normalized_id: e for e in marked}
    assert by_id["meta/muse-ember-1.1:free"].operational_state is OperationalState.QUARANTINED
    assert by_id["new/model:free"].operational_state is OperationalState.ACTIVE
    # Originals untouched (pure function).
    original = {e.normalized_id: e for e in current}
    assert original["meta/muse-ember-1.1:free"].operational_state is OperationalState.ACTIVE


def test_snapshot_store_roundtrip_and_latest(tmp_path: Path) -> None:
    snap1 = make_snapshot(
        normalize_catalogue(_payload(_entry("a/b:free")), verified_at="2026-12-04T00:00:00+00:00"),
        taken_at="2026-12-04T09:00:00+00:00",
    )
    snap2 = make_snapshot(
        normalize_catalogue(_payload(_entry("a/b:free", prompt="0.25")), verified_at="2026-12-11T00:00:00+00:00"),
        taken_at="2026-12-11T09:00:00+00:00",
    )
    write_snapshot(snap1, tmp_path)
    write_snapshot(snap2, tmp_path)
    loaded = load_snapshot(tmp_path / "2026-12-04.jsonl")
    assert loaded.entries == snap1.entries
    latest = load_latest_snapshot(tmp_path)
    assert latest is not None and latest.taken_at == "2026-12-11T09:00:00+00:00"
    before = load_latest_snapshot(tmp_path, before_date="2026-12-11")
    assert before is not None and before.taken_at == "2026-12-04T09:00:00+00:00"
    # JSONL: header line carries the snapshot schema.
    first_line = json.loads((tmp_path / "2026-12-11.jsonl").read_text().splitlines()[0])
    assert first_line["schema"] == "advisorai.model-lifecycle.snapshot.v1"


def test_scorecard_aggregation_from_qual_matrix_shape() -> None:
    payload = {
        "schema": "advisorai.free-model-qual-matrix.v1",
        "calls": [
            {"task": "T1", "requested_model": "meta/muse-ember-1.1:free",
             "resolved_model": "meta/muse-ember-1.1-20261208:free",
             "status": "passed", "latency_ms": 1000, "billed_cost_usd": 0.0,
             "score": {"passed": True}},
            {"task": "T1", "requested_model": "meta/muse-ember-1.1:free",
             "status": "error", "latency_ms": 300, "billed_cost_usd": 0.0,
             "score": {"passed": False}},
            {"task": "T2", "requested_model": "meta/muse-ember-1.1:free",
             "status": "error", "latency_ms": 500, "score": {"passed": False}},
            {"task": "T1", "requested_model": "nvidia/nemotron-3.5-super-vl:free",
             "status": "failed_quality", "latency_ms": 2000, "estimated_cost_usd": 0.004,
             "score": {"passed": False}},
            {"task": "T2", "requested_model": "nvidia/nemotron-3.5-super-vl:free",
             "status": "passed", "latency_ms": 4000, "billed_cost_usd": 0.002,
             "score": {"passed": True}},
        ],
    }
    scorecard = build_scorecard(payload)
    assert scorecard.source_schema == "advisorai.free-model-qual-matrix.v1"
    muse_t1 = scorecard.for_model("meta/muse-ember-1.1:free")[0]
    assert (muse_t1.task_id, muse_t1.attempts, muse_t1.successes) == ("T1", 2, 1)
    assert muse_t1.success_rate == 0.5
    assert muse_t1.mean_latency_ms == 650.0
    assert muse_t1.mean_cost_per_call_usd == 0.0
    super_t2 = [r for r in scorecard.rows if r.model_id.startswith("nvidia/") and r.task_id == "T2"][0]
    assert super_t2.mean_cost_per_call_usd == 0.002
    assert super_t2.total_cost_usd == 0.002
    super_t1 = [r for r in scorecard.rows if r.model_id.startswith("nvidia/") and r.task_id == "T1"][0]
    assert super_t1.successes == 0
    assert super_t1.mean_cost_per_call_usd == 0.004  # estimated fallback


def test_weekly_report_rendering() -> None:
    previous, current = _prev_current()
    diff = diff_entries(previous, current)
    overlay = build_quarantine_overlay(diff, tracked_models=TRACKED)
    snapshot = make_snapshot(current, taken_at="2026-12-11T09:00:00+00:00")
    scorecard = build_scorecard(
        {"calls": [{"task": "T1", "requested_model": "x/y:free", "status": "passed",
                    "latency_ms": 10, "billed_cost_usd": 0.0, "score": {"passed": True}}]}
    )
    report = render_weekly_report(
        snapshot=snapshot,
        diff=diff,
        overlay=overlay,
        scorecard=scorecard,
        tracked_models=TRACKED,
        generated_at="2026-12-11T09:00:00+00:00",
    )
    assert "Providers checked: `openrouter`" in report
    assert "meta/muse-ember-1.1:free" in report and "free_to_paid" in report
    assert "pricing_unverifiable" in report
    assert "liquid/lfm-3-1.7b:free" in report  # removed
    assert "new/model:free" in report  # new model + candidate
    assert "Promotions applied: **none in v1**" in report
    assert "## Owner decisions pending" in report
    assert "x/y:free" in report and "1/1 (100%)" in report
    candidates = promotion_candidates(diff, tracked_models=TRACKED)
    assert [c.normalized_id for c in candidates] == ["new/model:free"]


def test_run_lifecycle_end_to_end_no_route_mutation(tmp_path: Path) -> None:
    chain_before = free_route.DEFAULT_FREE_FALLBACK_MODELS
    snapshot_dir = tmp_path / "catalogue"
    first = _payload(_entry("meta/muse-ember-1.1:free"), _entry("openrouter/free", ctx=200_000))
    result1 = run_lifecycle(
        catalogue_payload=first,
        snapshot_dir=snapshot_dir,
        summary_path=tmp_path / "summary.json",
        tracked_models=TRACKED,
        now="2026-12-04T09:00:00+00:00",
    )
    assert result1.overlay["quarantined_routes"] == []
    assert (snapshot_dir / "2026-12-04.jsonl").exists()

    second = _payload(
        _entry("meta/muse-ember-1.1:free", prompt="0.000001"),
        _entry("openrouter/free", ctx=200_000),
    )
    result2 = run_lifecycle(
        transport=lambda: second,  # existing-transport callable shape
        snapshot_dir=snapshot_dir,
        summary_path=tmp_path / "summary.json",
        tracked_models=TRACKED,
        scorecard_payload={
            "calls": [
                {"task": "T1", "requested_model": "meta/muse-ember-1.1:free",
                 "status": "passed", "latency_ms": 100, "billed_cost_usd": 0.0,
                 "score": {"passed": True}}
            ]
        },
        now="2026-12-11T09:00:00+00:00",
    )
    assert [f.normalized_id for f in result2.diff.flips] == ["meta/muse-ember-1.1:free"]
    assert result2.overlay["hot_swap"] is False
    assert [r["model_id"] for r in result2.overlay["quarantined_routes"]] == [
        "meta/muse-ember-1.1:free"
    ]
    on_disk = json.loads((snapshot_dir / "quarantine-overlay.json").read_text())
    assert on_disk["quarantined_routes"][0]["reason"] == "free_to_paid"
    assert (snapshot_dir / "report-2026-12-11.md").exists()
    assert (snapshot_dir / "scorecard.json").exists()
    summary = json.loads((tmp_path / "summary.json").read_text())
    assert summary["flips"][0]["normalized_id"] == "meta/muse-ember-1.1:free"
    # v1 never hot-swaps production routes.
    assert free_route.DEFAULT_FREE_FALLBACK_MODELS == chain_before
    assert "nvidia/nemotron-3.5-super-vl:free" in free_route.DEFAULT_FREE_FALLBACK_MODELS
    assert "meta/muse-ember-1.1:free" not in free_route.DEFAULT_FREE_FALLBACK_MODELS


def test_run_lifecycle_requires_exactly_one_source(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        run_lifecycle(snapshot_dir=tmp_path, summary_path=None)
    with pytest.raises(ValueError):
        run_lifecycle(
            catalogue_payload=_payload(),
            transport=lambda: _payload(),
            snapshot_dir=tmp_path,
            summary_path=None,
        )


def test_prefect_flow_wrapper_thin_and_unarmed(tmp_path: Path) -> None:
    pytest.importorskip("prefect")
    from advisorai.orchestration.lifecycle import (
        MODEL_LIFECYCLE_WEEKLY_CRON,
        model_lifecycle_weekly,
        run_model_lifecycle_body,
    )

    assert callable(model_lifecycle_weekly)
    assert MODEL_LIFECYCLE_WEEKLY_CRON == "0 9 * * 1"
    catalogue = tmp_path / "catalogue.json"
    catalogue.write_text(json.dumps(_payload(_entry("meta/muse-ember-1.1:free"))), encoding="utf-8")
    out = run_model_lifecycle_body(
        catalogue_file=catalogue,
        snapshot_dir=tmp_path / "snaps",
        summary_path=tmp_path / "summary.json",
    )
    assert out["hot_swap"] is False
    assert out["entry_count"] == 1
    assert out["quarantined_count"] == 0
