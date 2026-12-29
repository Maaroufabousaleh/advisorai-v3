"""Read-only storage inventory (slice S0).

Walks the live state root (``ADVISORAI_STATE_DIR`` when set, else the
checkout default ``<repo>/var/advisorai`` — flagged as such in the report)
and emits per-category bytes/file-counts, largest files, and duplicate hash
groups as JSON. Never writes, moves, or deletes anything; the only optional
write is an explicit ``--json-out`` path chosen by the operator.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPOSITORY_ROOT / "src"))

from advisorai.resources.state_root import (  # noqa: E402
    resolve_state_root,
    walk_storage,
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--state-root",
        type=Path,
        default=None,
        help="explicit root to walk (default: resolve ADVISORAI_STATE_DIR)",
    )
    parser.add_argument("--top-n", type=int, default=20)
    parser.add_argument(
        "--no-hash",
        action="store_true",
        help="skip duplicate hashing (faster; duplicate_groups empty)",
    )
    parser.add_argument(
        "--max-hash-bytes",
        type=int,
        default=256 * 1024 * 1024,
        help="files larger than this are counted but not hashed",
    )
    parser.add_argument("--json-out", type=Path, default=None)
    args = parser.parse_args(argv)

    if args.state_root is None:
        resolution = resolve_state_root(repo_root=REPOSITORY_ROOT)
        root = resolution.path
    else:
        root = args.state_root.expanduser().resolve()
        resolution = resolve_state_root(repo_root=REPOSITORY_ROOT)
        from dataclasses import replace

        resolution = replace(
            resolution, path=root, source="explicit:--state-root", is_checkout_default=False
        )
    report = walk_storage(
        root,
        resolution=resolution,
        top_n=args.top_n,
        hash_duplicates=not args.no_hash,
        max_hash_bytes=args.max_hash_bytes,
    )
    payload = json.dumps(report.to_dict(), indent=2, sort_keys=True) + "\n"
    if args.json_out is not None:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(payload, encoding="utf-8")
    else:
        print(payload, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
