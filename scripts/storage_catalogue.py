"""Storage catalogue CLI (slice S3): register/query/export/import/rebuild-scan.

The catalogue DB defaults to ``default_catalogue_path()``
($ADVISORAI_STATE_DIR/catalogue.sqlite3, else <repo>/var/advisorai/…);
pass --db to override (tests/evidence use a tmp path). Scans are
read-only over the scanned root: nothing is moved, copied, or deleted.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPOSITORY_ROOT / "src"))

from advisorai.lake.catalogue import (  # noqa: E402
    CatalogueError,
    StorageCatalogue,
    default_catalogue_path,
)


def _emit(payload: object) -> None:
    print(json.dumps(payload, indent=2, sort_keys=True))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=None, help="catalogue SQLite path")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("register")
    p.add_argument("path", type=Path)
    p.add_argument("--manifest", action="store_true", help="register via manifest patterns")
    p.add_argument("--dataset-name")
    p.add_argument("--provider")
    p.add_argument("--tier", default="warm", choices=["hot", "warm", "cold"])
    p.add_argument("--ticker", action="append", default=[])
    p.add_argument("--experiment-ref")
    p.add_argument("--artifact-type", default="file")
    p.add_argument("--version", default="v1")

    q = sub.add_parser("query")
    q.add_argument("--dataset-name")
    q.add_argument("--provider")
    q.add_argument("--ticker")
    q.add_argument("--date-start")
    q.add_argument("--date-end")
    q.add_argument("--checksum-prefix")
    q.add_argument("--sha256")
    q.add_argument("--artifact-type")
    q.add_argument("--tier", choices=["hot", "warm", "cold"])
    q.add_argument("--processing-tier")
    q.add_argument("--experiment-ref")
    q.add_argument("--version")
    q.add_argument("--limit", type=int)

    e = sub.add_parser("export")
    e.add_argument("destination", type=Path)

    i = sub.add_parser("import")
    i.add_argument("source", type=Path)

    r = sub.add_parser("rebuild-scan")
    r.add_argument("root", type=Path)
    r.add_argument("--tier", default="warm", choices=["hot", "warm", "cold"])
    r.add_argument("--provider")
    r.add_argument("--experiment-ref")
    r.add_argument("--no-hash-files", action="store_true")
    r.add_argument("--max-files", type=int)

    args = parser.parse_args(argv)
    catalogue = StorageCatalogue(args.db or default_catalogue_path())

    if args.command == "register":
        if args.manifest:
            entry, created = catalogue.register_manifest(args.path)
        else:
            entry, created = catalogue.register_path(
                args.path,
                dataset_name=args.dataset_name,
                provider=args.provider,
                tier=args.tier,
                tickers=args.ticker,
                experiment_ref=args.experiment_ref,
                artifact_type=args.artifact_type,
                version=args.version,
            )
        _emit({"created": created, "entry": entry.to_dict()})
    elif args.command == "query":
        rows = catalogue.query(
            dataset_name=args.dataset_name,
            provider=args.provider,
            ticker=args.ticker,
            date_start=args.date_start,
            date_end=args.date_end,
            checksum_prefix=args.checksum_prefix,
            sha256=args.sha256,
            artifact_type=args.artifact_type,
            tier=args.tier,
            processing_tier=args.processing_tier,
            experiment_ref=args.experiment_ref,
            version=args.version,
            limit=args.limit,
        )
        _emit({"count": len(rows), "entries": [r.to_dict() for r in rows]})
    elif args.command == "export":
        try:
            snapshot = catalogue.export_snapshot(args.destination)
        except CatalogueError as exc:
            _emit({"error": str(exc), "destination": str(args.destination)})
            return 1
        _emit(
            {
                "destination": str(args.destination),
                "count": snapshot["count"],
                "snapshot_sha256": snapshot["snapshot_sha256"],
            }
        )
    elif args.command == "import":
        try:
            _emit(catalogue.import_snapshot(args.source))
        except CatalogueError as exc:
            _emit({"error": str(exc), "source": str(args.source)})
            return 1
    elif args.command == "rebuild-scan":
        report = catalogue.rebuild_from_scan(
            args.root,
            tier=args.tier,
            provider=args.provider,
            experiment_ref=args.experiment_ref,
            hash_files=not args.no_hash_files,
            max_files=args.max_files,
        )
        _emit(report.to_dict())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
