"""Storage placement CLI (slice S7): dry-run tier plan, optional metadata apply.

Default action is a dry-run plan printed as JSON — no file is moved,
copied, or deleted, and the catalogue is not written. ``--apply`` records
the plan into the catalogue (tier updates + decision log) on the DB given
by ``--db``; pass a copy for evidence runs so the source DB stays pristine.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPOSITORY_ROOT / "src"))

from advisorai.lake.catalogue import StorageCatalogue, default_catalogue_path  # noqa: E402
from advisorai.lake.placement import PlacementConfig, plan_for_catalogue  # noqa: E402
from advisorai.resources.storage_budget import PressureLevel  # noqa: E402


def _emit(payload: object) -> None:
    print(json.dumps(payload, indent=2, sort_keys=True))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=None, help="catalogue SQLite path")
    parser.add_argument(
        "--config", type=Path, default=REPOSITORY_ROOT / "configs" / "storage.yaml"
    )
    parser.add_argument("--now", default=None, help="planning instant (ISO); default: now")
    parser.add_argument(
        "--pressure",
        default="ok",
        choices=[p.value for p in PressureLevel],
        help="S1 pressure level for shedding decisions",
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="record decisions into the catalogue (metadata only, never moves files)",
    )
    args = parser.parse_args(argv)

    catalogue = StorageCatalogue(args.db or default_catalogue_path())
    config = PlacementConfig.from_yaml(args.config)
    plan = plan_for_catalogue(
        catalogue, config, now=args.now or _now(), pressure_level=args.pressure
    )
    payload: dict[str, object] = plan.to_dict()
    if args.apply:
        payload["applied"] = catalogue.apply_placement_plan(plan)
    _emit(payload)
    return 0


def _now() -> str:
    from datetime import UTC, datetime

    return datetime.now(UTC).isoformat()


if __name__ == "__main__":
    raise SystemExit(main())
