"""Periodic integrity drill (slice S11): verify-only re-check of archived
objects and lake manifests against the catalogue.

Runs ``run_integrity_drill``: archived entries (latest verified
``archive_events`` per provider) are sampled deterministically
(``--seed`` + ``--sample-size``, or all) and re-read through their
backend — ``get`` only, never ``put`` — then re-hashed against the
catalogue SHA-256. Lake manifests under ``--lake-root`` are re-verified
against catalogue rows and the actual artifact bytes. Every checked
entry records one ``integrity_drill_events`` ledger row in the
catalogue (outcome ok/mismatch/missing/error). Exit 0 only on PASS
(or on a completed ``--dry-run``); any mismatch/missing entry is a
named diff in the JSON report and exit 1.

This manual/scheduled runner wires local-filesystem backends only
(``--local-backend name=root``, the S9 drill backend). Real remote
providers stay unqualified (COLD NOT QUALIFIED until S13): pass them
via ``--qualified-provider`` only once qualified, or use the explicit
``--allow-unqualified-override`` knowing it is not qualification
evidence. Pass a *copy* of a real catalogue DB (opening SQLite can
checkpoint WAL); drill events are written to that copy.

Safety: the drill never writes to backends (get-only) and never
touches lake data; its only writes are the drill ledger rows in the
catalogue DB it was given and the optional immutable JSON report.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPOSITORY_ROOT / "src"))

from advisorai.archive.local import LocalFilesystemBackend  # noqa: E402
from advisorai.lake.catalogue import (  # noqa: E402
    CatalogueError,
    StorageCatalogue,
    default_catalogue_path,
)
from advisorai.lake.integrity_drills import (  # noqa: E402
    IntegrityDrillConfig,
    IntegrityDrillError,
    run_integrity_drill,
)


def _emit(payload: object) -> None:
    print(json.dumps(payload, indent=2, sort_keys=True))


def _write_immutable_report(path: Path, payload: dict[str, object]) -> None:
    """Exclusive-create JSON report, mirroring the S4 drill script."""
    path.parent.mkdir(parents=True, exist_ok=True)
    encoded = (json.dumps(payload, sort_keys=True, indent=2) + "\n").encode()
    with path.open("xb") as handle:
        handle.write(encoded)
        handle.flush()
        os.fsync(handle.fileno())


def _parse_local_backend(spec: str) -> tuple[str, Path]:
    name, sep, root = spec.partition("=")
    if not sep or not name.strip() or not root.strip():
        raise IntegrityDrillError(f"--local-backend must be NAME=ROOT, got {spec!r}")
    return name.strip().lower(), Path(root.strip())


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--db",
        type=Path,
        default=None,
        help="catalogue SQLite path (default: default_catalogue_path(); pass a copy)",
    )
    parser.add_argument(
        "--lake-root",
        type=Path,
        default=None,
        help="lake root whose *.manifest.json files are re-verified (optional)",
    )
    parser.add_argument(
        "--local-backend",
        action="append",
        default=[],
        metavar="NAME=ROOT",
        help="local-filesystem archive backend (repeatable)",
    )
    parser.add_argument(
        "--provider",
        action="append",
        default=[],
        help="restrict the archived population to this provider (repeatable)",
    )
    parser.add_argument("--seed", type=int, default=0, help="deterministic sampling seed")
    parser.add_argument(
        "--sample-size",
        type=int,
        default=None,
        help="sample this many archived entries (default: all)",
    )
    parser.add_argument(
        "--qualified-provider",
        action="append",
        default=[],
        help="provider treated as qualified for this run (repeatable)",
    )
    parser.add_argument(
        "--allow-unqualified-override",
        action="store_true",
        help="explicitly drill unqualified providers anyway (loudly recorded; "
        "not qualification evidence)",
    )
    parser.add_argument("--drill-id", default=None, help="ledger drill id (default: generated)")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="compute population/sample only: no backend calls, no ledger rows",
    )
    parser.add_argument(
        "--report", type=Path, default=None, help="optional immutable JSON report path"
    )
    args = parser.parse_args(argv)

    if args.report is not None and args.report.exists():
        _emit(
            {
                "verdict": "FAIL",
                "diffs": [f"report_already_exists: {args.report} (reports are immutable)"],
            }
        )
        return 1

    try:
        backends = {
            name: LocalFilesystemBackend(root, name=name)
            for name, root in (_parse_local_backend(s) for s in args.local_backend)
        }
        catalogue = StorageCatalogue(args.db or default_catalogue_path())
        report = run_integrity_drill(
            catalogue,
            backends,
            lake_root=args.lake_root,
            seed=args.seed,
            sample_size=args.sample_size,
            providers=tuple(args.provider) or None,
            config=IntegrityDrillConfig(
                qualified_providers=tuple(args.qualified_provider),
                allow_unqualified_override=args.allow_unqualified_override,
            ),
            drill_id=args.drill_id,
            dry_run=args.dry_run,
        )
    except (CatalogueError, IntegrityDrillError, OSError, ValueError) as exc:
        _emit({"verdict": "FAIL", "diffs": [f"drill_error: {exc}"]})
        return 1

    payload = report.to_dict()
    _emit(payload)
    if args.report is not None:
        try:
            _write_immutable_report(args.report, payload)
        except FileExistsError:
            _emit({"error": f"report already exists, refusing to overwrite: {args.report}"})
            return 1
    return 0 if report.verdict in ("PASS", "DRY_RUN") else 1


if __name__ == "__main__":
    raise SystemExit(main())
