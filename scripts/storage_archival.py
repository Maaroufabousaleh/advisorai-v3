"""Storage archival planner CLI (slice S8): dry-run transfer-job manifest.

Reads the catalogue (entries + archive events) and prints the incremental
S8 plan as JSON — per-provider bounded transfer jobs with per-entry
manifests for the future S9 queue. Planning is pure: no backend is
instantiated or invoked, no transfer runs, no file is moved/copied, and
the catalogue is not written (there is deliberately no ``--apply``;
recording verified archive events is S9's job, after real transfers).
Qualified providers are names only, from ``archival.providers`` in the
config or repeatable ``--provider`` overrides.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPOSITORY_ROOT / "src"))

from advisorai.lake.archival import ArchivalConfig, plan_archival_for_catalogue  # noqa: E402
from advisorai.lake.catalogue import StorageCatalogue, default_catalogue_path  # noqa: E402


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
        "--provider",
        action="append",
        default=None,
        help="qualified archive provider name (repeatable; overrides config providers)",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=None,
        help="also write the plan JSON to this path (parent dirs created)",
    )
    args = parser.parse_args(argv)

    catalogue = StorageCatalogue(args.db or default_catalogue_path())
    config = ArchivalConfig.from_yaml(args.config)
    plan = plan_archival_for_catalogue(
        catalogue,
        config,
        providers=args.provider,
        now=args.now or _now(),
    )
    payload: dict[str, object] = plan.to_dict()
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(
            json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
    _emit(payload)
    return 0


def _now() -> str:
    from datetime import UTC, datetime

    return datetime.now(UTC).isoformat()


if __name__ == "__main__":
    raise SystemExit(main())
