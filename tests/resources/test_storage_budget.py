"""S0/S1 storage grounding + budget policy tests.

All volumes are fakes (injected ``disk_usage_fn`` / tmp_path trees); nothing
here fills or probes a real disk for its assertions.
"""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path

import pytest

from advisorai.lake import DataLake
from advisorai.resources.state_root import (
    classify_storage_category,
    resolve_state_root,
    walk_storage,
)
from advisorai.resources.storage_budget import (
    GIB,
    PressureLevel,
    StorageBudgetConfig,
    StorageBudgetExceeded,
    StorageUsage,
    parse_size,
    usage_from_disk,
)


def _config(**overrides) -> StorageBudgetConfig:
    base = dict(
        total_bytes=100 * GIB,
        category_bytes={"lake": 10 * GIB, "spool": 10 * GIB},
        reserve_bytes=5 * GIB,
    )
    base.update(overrides)
    return StorageBudgetConfig(**base)


def _usage(lake=0, spool=0, free=None, total=1000 * GIB) -> StorageUsage:
    return StorageUsage(
        category_bytes={"lake": lake, "spool": spool},
        disk_total_bytes=total,
        disk_free_bytes=free,
    )


# -- parsing ---------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (1024, 1024),
        ("1024", 1024),
        ("1KiB", 1024),
        ("1KB", 1000),
        ("512MiB", 512 * 1024**2),
        ("1.5GiB", 3 * 1024**3 // 2),
        ("2GB", 2 * 1000**3),
        ("100 GiB", 100 * GIB),
    ],
)
def test_parse_size_units(raw, expected):
    assert parse_size(raw) == expected


@pytest.mark.parametrize("bad", ["-1GiB", "10XB", "abc", "", True, -5, float("inf")])
def test_parse_size_rejects_garbage(bad):
    with pytest.raises(ValueError):
        parse_size(bad)  # type: ignore[arg-type]


def test_config_from_mapping_and_yaml(tmp_path):
    cfg = StorageBudgetConfig.from_mapping(
        {
            "total": "50GiB",
            "reserve": "5GiB",
            "categories": {"lake": "20GiB"},
            "enforcement": {"enabled": True},
        }
    )
    assert cfg.total_bytes == 50 * GIB
    assert cfg.category_bytes == {"lake": 20 * GIB}
    assert cfg.enforcement_enabled is True

    path = tmp_path / "storage.yaml"
    path.write_text(
        "storage:\n  total: 100GiB\n  reserve: 10GiB\n"
        "  categories:\n    lake: 25GiB\n    spool: 30GiB\n",
        encoding="utf-8",
    )
    loaded = StorageBudgetConfig.from_yaml(path)
    assert loaded.total_bytes == 100 * GIB
    assert loaded.category_bytes["spool"] == 30 * GIB
    assert loaded.enforcement_enabled is False  # warn-only default


def test_shipped_storage_yaml_loads():
    cfg = StorageBudgetConfig.from_yaml(Path(__file__).parents[2] / "configs" / "storage.yaml")
    assert cfg.total_bytes == 100 * GIB
    assert set(cfg.category_bytes) == {
        "lake",
        "spool",
        "artifacts",
        "ledgers",
        "backups",
        "evidence",
    }
    assert sum(cfg.category_bytes.values()) == cfg.total_bytes
    assert cfg.enforcement_enabled is False


def test_config_rejects_unknown_keys_and_categories():
    with pytest.raises(ValueError, match="unknown storage budget keys"):
        StorageBudgetConfig.from_mapping({"totl": "1GiB"})
    with pytest.raises(ValueError, match="unknown storage category"):
        _config(category_bytes={"nope": GIB})


# -- pressure levels -------------------------------------------------------


def test_pressure_levels_transition_ok_warn_critical_exceeded():
    cfg = _config()
    assert cfg.evaluate(_usage(lake=0, free=100 * GIB)).level is PressureLevel.OK
    # 80% of lake cap -> warning; 95% -> critical; >=100% -> exceeded.
    assert cfg.evaluate(_usage(lake=8 * GIB, free=100 * GIB)).level is PressureLevel.WARNING
    assert (
        cfg.evaluate(_usage(lake=19 * GIB // 2, free=100 * GIB)).level
        is PressureLevel.CRITICAL
    )
    over = cfg.evaluate(_usage(lake=10 * GIB, free=100 * GIB))
    assert over.level is PressureLevel.EXCEEDED
    assert "category_over_budget:lake" in over.reasons


def test_reserve_breach_levels():
    cfg = _config()  # reserve 5 GiB
    assert cfg.evaluate(_usage(free=11 * GIB)).level is PressureLevel.OK
    assert cfg.evaluate(_usage(free=9 * GIB)).level is PressureLevel.WARNING
    assert cfg.evaluate(_usage(free=6 * GIB)).level is PressureLevel.CRITICAL
    breached = cfg.evaluate(_usage(free=4 * GIB))
    assert breached.level is PressureLevel.EXCEEDED
    assert breached.reserve_breached is True
    assert "reserve_breached" in breached.reasons


def test_total_budget_exceeded():
    cfg = _config(total_bytes=12 * GIB)
    report = cfg.evaluate(_usage(lake=6 * GIB, spool=6 * GIB, free=100 * GIB))
    assert report.level is PressureLevel.EXCEEDED
    assert "total_over_budget" in report.reasons


# -- admission -------------------------------------------------------------


def test_admit_allows_under_budget():
    decision = _config().admit("lake", GIB, _usage(lake=0, free=100 * GIB))
    assert decision.allowed is True
    assert decision.would_refuse is False


def test_admit_warn_only_when_enforcement_disabled():
    decision = _config().admit("lake", 20 * GIB, _usage(lake=0, free=100 * GIB))
    assert decision.allowed is True
    assert decision.would_refuse is True
    assert decision.enforcement_applied is False
    assert "category_over_budget:lake" in decision.reasons


def test_admit_refuses_when_enforcement_enabled_and_check_raises():
    cfg = _config(enforcement_enabled=True)
    decision = cfg.admit("lake", 20 * GIB, _usage(lake=0, free=100 * GIB))
    assert decision.allowed is False
    assert decision.enforcement_applied is True
    with pytest.raises(StorageBudgetExceeded):
        cfg.check("lake", 20 * GIB, _usage(lake=0, free=100 * GIB))


def test_admit_reserve_projection_refuses():
    cfg = _config(enforcement_enabled=True)
    # free 6 GiB, writing 2 GiB leaves 4 GiB < 5 GiB reserve.
    decision = cfg.admit("lake", 2 * GIB, _usage(lake=0, free=6 * GIB))
    assert decision.allowed is False
    assert "reserve_breached" in decision.reasons


def test_unknown_category_fail_closed_even_warn_only():
    cfg = _config()
    decision = cfg.admit("mystery", 1, _usage(free=100 * GIB))
    assert decision.allowed is False
    assert "unknown_category:mystery" in decision.reasons
    with pytest.raises(StorageBudgetExceeded):
        cfg.check("mystery", 1, _usage(free=100 * GIB))


def test_usage_from_disk_fake_volume(tmp_path):
    def fake(_path):
        return (200 * GIB, 190 * GIB, 10 * GIB)

    usage = usage_from_disk(tmp_path, {"lake": 3}, disk_usage_fn=fake)
    assert usage.disk_total_bytes == 200 * GIB
    assert usage.disk_free_bytes == 10 * GIB
    assert usage.total_bytes == 3


# -- S0 state-root grounding + inventory -----------------------------------


def test_resolve_state_root_env_vs_checkout_default(tmp_path):
    env = resolve_state_root(environ={"ADVISORAI_STATE_DIR": "/srv/live/state"}, repo_root=tmp_path)
    assert env.path == Path("/srv/live/state")
    assert env.source == "env:ADVISORAI_STATE_DIR"
    assert env.is_checkout_default is False

    default = resolve_state_root(environ={}, repo_root=tmp_path)
    assert default.path == (tmp_path / "var" / "advisorai").resolve()
    assert default.is_checkout_default is True

    relative = resolve_state_root(
        environ={"ADVISORAI_STATE_DIR": "state/live"}, repo_root=tmp_path, cwd=tmp_path
    )
    assert relative.path == (tmp_path / "state" / "live").resolve()


def test_classify_categories():
    assert classify_storage_category(Path("bronze/ds/date=2026-01-01/x.parquet")) == "lake"
    assert classify_storage_category(Path("run/raw-http.jsonl")) == "spool"
    assert classify_storage_category(Path("backups/b1/state.sqlite3")) == "backups"
    assert classify_storage_category(Path("ledgers.sqlite3")) == "ledgers"
    assert classify_storage_category(Path("evidence/run/report.json")) == "evidence"
    assert classify_storage_category(Path("artifacts/phase3/x.json")) == "artifacts"
    assert classify_storage_category(Path("misc/notes.txt")) == "other"


def test_walk_storage_counts_duplicates_and_largest(tmp_path):
    root = tmp_path / "state"
    (root / "lake" / "bronze").mkdir(parents=True)
    (root / "spool").mkdir(parents=True)
    (root / "lake" / "bronze" / "a.parquet").write_bytes(b"dup-data")
    (root / "lake" / "bronze" / "b.parquet").write_bytes(b"dup-data")
    (root / "spool" / "raw-http.jsonl").write_bytes(b"x" * 100)
    (root / "ledgers.sqlite3").write_bytes(b"ledger")

    report = walk_storage(root, top_n=2)
    payload = report.to_dict()
    assert payload["read_only"] is True
    assert payload["categories"]["lake"] == {"bytes": 16, "files": 2}
    assert payload["categories"]["spool"]["bytes"] == 100
    assert payload["largest_files"][0]["bytes"] == 100
    assert len(payload["duplicate_groups"]) == 1
    assert payload["duplicate_groups"][0]["wasted_bytes"] == 8
    assert payload["duplicate_wasted_bytes"] == 8


def test_walk_storage_missing_root_is_reported_not_created(tmp_path):
    missing = tmp_path / "nope"
    report = walk_storage(missing)
    assert report.exists is False
    assert report.total_bytes == 0
    assert not missing.exists()


# -- DataLake S1 hook -------------------------------------------------------


def _bronze_kwargs(payload: bytes, timestamp):
    return {
        "dataset": "native_market_messages",
        "payload": payload,
        "source_family": "native_venue",
        "origin": "approved-venue",
        "first_available_at": timestamp,
        "ingested_at": timestamp + timedelta(seconds=1),
        "parser_version": "native-v1",
    }


def test_lake_write_refused_before_writing_when_enforced(tmp_path, timestamp):
    cfg = _config(
        category_bytes={"lake": 1},
        enforcement_enabled=True,
        reserve_bytes=0,
    )

    def fake_free(_path):
        return (100 * GIB, 0, 100 * GIB)

    lake = DataLake(tmp_path / "lake", budget=cfg, disk_usage_fn=fake_free)
    with pytest.raises(StorageBudgetExceeded):
        lake.write_bronze(**_bronze_kwargs(b"payload", timestamp))
    # Nothing materialized: no parquet/manifest under the lake.
    assert not list((tmp_path / "lake").rglob("*.parquet"))
    assert not list((tmp_path / "lake").rglob("*.manifest.json"))


def test_lake_write_proceeds_with_warning_when_warn_only(tmp_path, timestamp, caplog):
    cfg = _config(category_bytes={"lake": 1}, reserve_bytes=0)

    def fake_free(_path):
        return (100 * GIB, 0, 100 * GIB)

    lake = DataLake(tmp_path / "lake", budget=cfg, disk_usage_fn=fake_free)
    manifest = lake.write_bronze(**_bronze_kwargs(b"payload", timestamp))
    assert (tmp_path / "lake" / manifest.uri).exists()
    assert "would refuse" in caplog.text


def test_lake_dedup_rewrite_not_refused_even_when_enforced(tmp_path, timestamp):
    cfg = _config(category_bytes={"lake": 10 * GIB}, enforcement_enabled=True, reserve_bytes=0)

    def fake_free(_path):
        return (100 * GIB, 0, 100 * GIB)

    lake = DataLake(tmp_path / "lake", budget=cfg, disk_usage_fn=fake_free)
    first = lake.write_bronze(**_bronze_kwargs(b"payload", timestamp))
    # Identical rewrite verifies and returns the existing artifact.
    assert lake.write_bronze(**_bronze_kwargs(b"payload", timestamp)) == first
