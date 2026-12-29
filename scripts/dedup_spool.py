"""Spool dedup tool (slice S5): dry-run report by default, verified apply on request.

Dry-run (default) groups identical sealed spool files by size, then SHA-256,
and reports reclaimable bytes. It writes nothing. ``--apply`` replaces each
duplicate with a hardlink to the canonical file only after re-verifying the
hash immediately before replacement, appends one JSONL manifest line per
outcome (path, sha256, canonical path, inode before/after), never deletes
the canonical file, and skips (with a recorded reason) files changed during
the run or on a different filesystem. Point this only at *sealed* spool
files — never at a spool still being appended to.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPOSITORY_ROOT / "src"))

from advisorai.collectors.dedup import apply_dedup, scan_duplicates  # noqa: E402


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
    parser.add_argument("--min-size-bytes", type=int, default=1)
    parser.add_argument(
        "--max-hash-bytes",
        type=int,
        default=None,
        help="skip hashing size-groups larger than this (bounds dry-run IO)",
    )
    parser.add_argument(
        "--limit-groups",
        type=int,
        default=None,
        help="report/apply only the first N duplicate groups (by reclaimable bytes)",
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="replace duplicates with hardlinks to canonical (default: dry-run report only)",
    )
    parser.add_argument(
        "--manifest",
        type=Path,
        default=None,
        help="JSONL outcome log for --apply (default: <first root>/dedup-manifest.jsonl)",
    )
    parser.add_argument("--json-out", type=Path, default=None)
    args = parser.parse_args(argv)

    roots = [root.resolve() for root in args.roots] or [REPOSITORY_ROOT / "artifacts"]
    for root in roots:
        if not root.is_dir():
            parser.error(f"not a directory: {root}")
    report = scan_duplicates(
        roots,
        name_pattern=args.pattern,
        min_size_bytes=args.min_size_bytes,
        max_hash_bytes=args.max_hash_bytes,
    )
    groups = report.groups
    if args.limit_groups is not None:
        groups = groups[: args.limit_groups]
    payload: dict[str, object] = report.to_dict()
    payload["groups"] = [group.to_dict() for group in groups]
    payload["reclaimable_bytes"] = sum(group.reclaimable_bytes for group in groups)
    payload["duplicate_groups"] = len(groups)
    if args.apply:
        manifest = args.manifest or (roots[0] / "dedup-manifest.jsonl")
        result = apply_dedup(groups, manifest_path=manifest)
        payload = {
            "mode": "apply",
            "manifest": str(manifest),
            "scan": payload,
            "result": result.to_dict(),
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
