"""Storage catalogue snapshot drill (slice S4): export -> rebuild -> verify.

Runs ``run_snapshot_drill``: export an immutable (exclusive-create)
snapshot of the source catalogue, rebuild a fresh catalogue DB from
that snapshot, then verify row counts, per-entry sha256/version field
equality (tickers included), and query spot-checks. Prints a JSON
report and exits 0 only on ``PASS``; any mismatch, tamper, or refusal
is a named diff in the report and exit 1.

Safety: the drill never writes to the source DB's data (only reads it;
pass a *copy* of a real catalogue, since opening a SQLite DB can
checkpoint WAL) and never wipes an existing rebuilt DB or snapshot —
both paths must be fresh. If ``--snapshot`` already exists it is
verified as-is instead of re-exported. Snapshot schema v1 carries
entries only: placement decisions and archive events are reported as
uncovered, not rebuilt (see the report's ``coverage``/``uncovered``).
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPOSITORY_ROOT / "src"))

from advisorai.lake.catalogue import (  # noqa: E402
    CatalogueError,
    default_catalogue_path,
    run_snapshot_drill,
)


def _emit(payload: object) -> None:
    print(json.dumps(payload, indent=2, sort_keys=True))


def _write_immutable_report(path: Path, payload: dict[str, object]) -> None:
    """Exclusive-create JSON report, mirroring the snapshot write."""
    path.parent.mkdir(parents=True, exist_ok=True)
    encoded = (json.dumps(payload, sort_keys=True, indent=2) + "\n").encode()
    with path.open("xb") as handle:
        handle.write(encoded)
        handle.flush()
        os.fsync(handle.fileno())


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--db",
        type=Path,
        default=None,
        help="source catalogue SQLite path (default: default_catalogue_path(); pass a copy)",
    )
    parser.add_argument(
        "--snapshot",
        type=Path,
        default=None,
        help="snapshot path: exported if absent, verified if present "
        "(default: <rebuilt-db dir>/catalogue-snapshot.json)",
    )
    parser.add_argument(
        "--rebuilt-db", type=Path, required=True, help="fresh DB path to rebuild into"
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

    snapshot = args.snapshot or (args.rebuilt_db.parent / "catalogue-snapshot.json")
    try:
        report = run_snapshot_drill(args.db or default_catalogue_path(), snapshot, args.rebuilt_db)
    except (CatalogueError, OSError, ValueError) as exc:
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
    return 0 if report.verdict == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
