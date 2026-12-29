"""Sealed spool compaction tool (slice S6): dry-run report by default.

Dry-run (default) scans sealed-eligible ``raw-http.jsonl`` spool files
(sealed-age guard default 24 h by mtime; live/appendable files are never
eligible), groups them by session + UTC day, measures the gzip compression
ratio on the largest sampled files, and reports projected reclaimable
bytes. It writes nothing (sampling is in-memory counting).

``--apply`` compacts each group into a verified ``tar.gz`` archive under
``<group-dir>/compacted/`` (``zstandard`` is not in the lockfile; the
stdlib gzip fallback is recorded in every manifest). Per group, in order:
archive written + fsynced, re-opened and verified (archive SHA-256, exact
member set, per-source SHA-256/bytes/rows/first+last line hashes),
manifest written + fsynced — only then are sources removed, one fsynced
``compaction-log.jsonl`` line per removal (rollback = the archive itself).
Verification failure keeps every source intact and removes only the
just-created archive. ``RawHttpSpool.read()`` discovers compacted archives
through the sibling manifest, so existing readers keep working. Point this
only at sealed spools; never at a spool still being appended to.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPOSITORY_ROOT / "src"))

from advisorai.collectors.compaction import (  # noqa: E402
    apply_compaction,
    estimate_compression,
    scan_spool_files,
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "roots",
        nargs="*",
        type=Path,
        help="directories to scan (default: <repo>/artifacts)",
    )
    parser.add_argument(
        "--pattern",
        default="raw-http.jsonl",
        help="filename glob to consider (default: raw-http.jsonl)",
    )
    parser.add_argument(
        "--min-age-hours",
        type=float,
        default=24.0,
        help="sealed-age guard: only files at least this many hours old (default: 24)",
    )
    parser.add_argument("--min-size-bytes", type=int, default=1)
    parser.add_argument(
        "--sample-files",
        type=int,
        default=3,
        help="largest eligible files sampled for the dry-run ratio (default: 3)",
    )
    parser.add_argument(
        "--max-files",
        type=int,
        default=None,
        help="bound the scan to the first N eligible files (by path order)",
    )
    parser.add_argument(
        "--limit-groups",
        type=int,
        default=None,
        help="report/apply only the first N groups",
    )
    parser.add_argument("--gzip-level", type=int, default=6)
    parser.add_argument(
        "--apply",
        action="store_true",
        help="write verified archives and remove sources (default: dry-run report only)",
    )
    parser.add_argument("--json-out", type=Path, default=None)
    args = parser.parse_args(argv)

    roots = [root.resolve() for root in args.roots] or [REPOSITORY_ROOT / "artifacts"]
    for root in roots:
        if not root.is_dir():
            parser.error(f"not a directory: {root}")
    report = scan_spool_files(
        roots,
        name_pattern=args.pattern,
        min_age_seconds=args.min_age_hours * 3600,
        min_size_bytes=args.min_size_bytes,
        max_files=args.max_files,
    )
    groups = report.groups
    if args.limit_groups is not None:
        groups = groups[: args.limit_groups]
    payload: dict[str, object] = report.to_dict()
    payload["groups"] = [
        {
            "group_dir": str(g.group_dir),
            "group_date": g.group_date,
            "sources": [s.to_dict() for s in g.sources],
            "source_count": len(g.sources),
            "total_bytes": g.total_bytes,
            "total_rows": g.total_rows,
        }
        for g in groups
    ]
    payload["eligible_files"] = sum(len(g.sources) for g in groups)
    payload["eligible_bytes"] = sum(g.total_bytes for g in groups)
    payload["group_count"] = len(groups)
    estimate = estimate_compression(
        [s for g in groups for s in g.sources],
        total_bytes=int(payload["eligible_bytes"]),
        sample_files=args.sample_files,
        level=args.gzip_level,
    )
    payload["estimate"] = estimate.to_dict()
    payload["projected_reclaimable_bytes"] = estimate.projected_reclaimable_bytes
    if args.apply:
        outcomes = apply_compaction(groups, level=args.gzip_level)
        payload = {
            "mode": "apply",
            "scan": payload,
            "outcomes": [o.to_dict() for o in outcomes],
            "compacted_groups": sum(1 for o in outcomes if o.status == "compacted"),
            "reclaimable_bytes": sum(o.reclaimable_bytes or 0 for o in outcomes),
        }
    else:
        payload["mode"] = "dry-run"
    text = json.dumps(payload, indent=2, sort_keys=True) + "\n"
    if args.json_out is not None:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(text, encoding="utf-8")
    else:
        print(text, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
