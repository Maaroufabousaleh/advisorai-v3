"""Storage retention planner CLI (slice S14): dry-run deletion plan.

Prints the retention plan as JSON — no file is moved, copied, or deleted,
and the catalogue is not written. Pass a *copy* of the catalogue DB so the
source DB stays pristine. Sealed/pinned attestations are JSON files of
identity lists (sha256 strings, or ``[sha256, version]`` pairs); with no
sealed attestation every entry is excluded ``not_sealed`` (fail-closed).
There is no execute mode: destructive eviction needs explicit owner
authorization beyond this slice.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPOSITORY_ROOT / "src"))

from advisorai.lake.catalogue import StorageCatalogue, default_catalogue_path  # noqa: E402
from advisorai.lake.retention import RetentionConfig, plan_retention_for_catalogue  # noqa: E402


def _load_identities(path: Path | None) -> list[object]:
    if path is None:
        return []
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(payload, list):
        raise SystemExit(f"identity file {path} must contain a JSON list")
    return payload


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=None, help="catalogue SQLite path (pass a copy)")
    parser.add_argument("--config", type=Path, default=REPOSITORY_ROOT / "configs" / "storage.yaml")
    parser.add_argument("--now", default=None, help="planning instant (ISO); default: now")
    parser.add_argument(
        "--sealed-json",
        type=Path,
        default=None,
        help="JSON list of sealed identities (sha256 or [sha256, version])",
    )
    parser.add_argument(
        "--pinned-json",
        type=Path,
        default=None,
        help="JSON list of pinned/in-use identities (same shapes as --sealed-json)",
    )
    parser.add_argument(
        "--categories-json",
        type=Path,
        default=None,
        help="JSON object mapping identity -> category (overrides path derivation)",
    )
    args = parser.parse_args(argv)

    db_path = args.db or default_catalogue_path()
    if not Path(db_path).exists():
        # Never create an empty catalogue and present its empty plan as truth.
        parser.error(f"catalogue DB does not exist: {db_path} (refusing to create one)")
    categories = None
    if args.categories_json is not None:
        payload = json.loads(Path(args.categories_json).read_text(encoding="utf-8"))
        if not isinstance(payload, dict):
            raise SystemExit(f"categories file {args.categories_json} must contain a JSON object")
        categories = payload
    catalogue = StorageCatalogue(db_path)
    config = RetentionConfig.from_yaml(args.config)
    plan = plan_retention_for_catalogue(
        catalogue,
        config,
        sealed=_load_identities(args.sealed_json),
        pinned=_load_identities(args.pinned_json),
        categories=categories,
        now=args.now or _now(),
    )
    print(json.dumps(plan.to_dict(), indent=2, sort_keys=True))
    return 0


def _now() -> str:
    from datetime import UTC, datetime

    return datetime.now(UTC).isoformat()


if __name__ == "__main__":
    raise SystemExit(main())
