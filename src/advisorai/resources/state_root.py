"""Live state-root grounding (slice S0) and read-only storage inventory.

The live state root is ``ADVISORAI_STATE_DIR`` when set. The fallback
``<repo>/var/advisorai`` is a *checkout* directory: it is only live when the
operator runs from that checkout with the variable unset, and inventory
figures measured there are a floor for one checkout, not cluster truth
(inventory memo §2). ``resolve_state_root`` makes that distinction explicit
in every report instead of silently conflating the two.
"""

from __future__ import annotations

import hashlib
import os
import shutil
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

STATE_DIR_ENV = "ADVISORAI_STATE_DIR"
DEFAULT_STATE_RELATIVE = Path("var") / "advisorai"


@dataclass(frozen=True, slots=True)
class StateRootResolution:
    path: Path
    source: str  # "env:ADVISORAI_STATE_DIR" | "default:checkout_var"
    env_var: str = STATE_DIR_ENV
    is_checkout_default: bool = False
    repo_root: Path | None = None

    @property
    def is_live_env_root(self) -> bool:
        return self.source.startswith("env:")


def resolve_state_root(
    *,
    environ: Mapping[str, str] | None = None,
    repo_root: Path | None = None,
    cwd: Path | None = None,
) -> StateRootResolution:
    env = os.environ if environ is None else environ
    raw = env.get(STATE_DIR_ENV, "").strip()
    base = cwd or Path.cwd()
    if raw:
        candidate = Path(raw).expanduser()
        if not candidate.is_absolute():
            candidate = base / candidate
        return StateRootResolution(
            path=candidate.resolve(),
            source=f"env:{STATE_DIR_ENV}",
            is_checkout_default=False,
            repo_root=repo_root.resolve() if repo_root else None,
        )
    root = (repo_root or base) / DEFAULT_STATE_RELATIVE
    return StateRootResolution(
        path=root.resolve(),
        source="default:checkout_var",
        is_checkout_default=True,
        repo_root=repo_root.resolve() if repo_root else None,
    )


def classify_storage_category(relative_path: Path) -> str:
    """Map a path relative to a state/checkout root onto an S1 category."""
    parts = tuple(part.lower() for part in relative_path.parts)
    name = parts[-1] if parts else ""
    if any(part in {"backups", "backup"} for part in parts):
        return "backups"
    if name.endswith(".parquet") or "lake" in parts:
        return "lake"
    if name == "raw-http.jsonl" or "spool" in parts or name.endswith("-spool.jsonl"):
        return "spool"
    if "evidence" in parts:
        return "evidence"
    if "artifacts" in parts:
        return "artifacts"
    if name.endswith((".sqlite3", ".db")) or "ledger" in name:
        return "ledgers"
    return "other"


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


@dataclass(frozen=True, slots=True)
class StorageInventoryReport:
    root: Path
    resolution: StateRootResolution
    exists: bool
    total_bytes: int
    total_files: int
    categories: Mapping[str, Mapping[str, int]]
    largest_files: tuple[Mapping[str, object], ...]
    duplicate_groups: tuple[Mapping[str, object], ...]
    hashed_files: int
    skipped_oversize_files: int
    disk_total_bytes: int | None
    disk_free_bytes: int | None
    spool_growth: Mapping[str, object] | None

    def to_dict(self) -> dict[str, object]:
        return {
            "schema": "advisorai.storage-inventory.v1",
            "state_root": str(self.root),
            "state_root_source": self.resolution.source,
            "is_checkout_default": self.resolution.is_checkout_default,
            "exists": self.exists,
            "total_bytes": self.total_bytes,
            "total_files": self.total_files,
            "categories": {k: dict(v) for k, v in sorted(self.categories.items())},
            "largest_files": [dict(item) for item in self.largest_files],
            "duplicate_groups": [dict(item) for item in self.duplicate_groups],
            "duplicate_wasted_bytes": sum(
                int(item["wasted_bytes"]) for item in self.duplicate_groups
            ),
            "hashed_files": self.hashed_files,
            "skipped_oversize_files": self.skipped_oversize_files,
            "disk_total_bytes": self.disk_total_bytes,
            "disk_free_bytes": self.disk_free_bytes,
            "spool_growth": dict(self.spool_growth) if self.spool_growth else None,
            "read_only": True,
        }


def walk_storage(
    root: Path,
    *,
    resolution: StateRootResolution | None = None,
    top_n: int = 20,
    hash_duplicates: bool = True,
    max_hash_bytes: int = 256 * 1024 * 1024,
) -> StorageInventoryReport:
    """Read-only walk: per-category bytes/counts, largest files, duplicate groups.

    Never writes, moves, or deletes. Files larger than ``max_hash_bytes`` are
    counted but not hashed (``skipped_oversize_files``); a group is reported
    only when >1 hashed file shares a digest.
    """
    root = Path(root)
    if resolution is None:
        resolution = StateRootResolution(path=root.resolve(), source="explicit:path")
    categories: dict[str, dict[str, int]] = {}
    sized: list[tuple[int, str]] = []
    by_hash: dict[str, list[tuple[int, str]]] = {}
    hashed = 0
    skipped = 0
    spool_bytes = 0
    spool_mtimes: list[float] = []
    total_bytes = 0
    total_files = 0
    if root.is_dir():
        for path in sorted(root.rglob("*")):
            if not path.is_file() or path.is_symlink():
                continue
            try:
                stat = path.stat()
            except OSError:
                continue
            relative = path.relative_to(root)
            category = classify_storage_category(relative)
            bucket = categories.setdefault(category, {"bytes": 0, "files": 0})
            bucket["bytes"] += stat.st_size
            bucket["files"] += 1
            total_bytes += stat.st_size
            total_files += 1
            sized.append((stat.st_size, relative.as_posix()))
            if category == "spool":
                spool_bytes += stat.st_size
                spool_mtimes.append(stat.st_mtime)
            if hash_duplicates:
                if stat.st_size > max_hash_bytes:
                    skipped += 1
                else:
                    by_hash.setdefault(_sha256_file(path), []).append(
                        (stat.st_size, relative.as_posix())
                    )
                    hashed += 1
    largest = tuple(
        {"path": rel, "bytes": size}
        for size, rel in sorted(sized, reverse=True)[: max(top_n, 0)]
    )
    duplicates = []
    for digest, members in sorted(by_hash.items()):
        if len(members) < 2:
            continue
        size = members[0][0]
        duplicates.append(
            {
                "sha256": digest,
                "bytes_each": size,
                "count": len(members),
                "wasted_bytes": size * (len(members) - 1),
                "paths": [rel for _size, rel in members[:5]],
            }
        )
    duplicates.sort(key=lambda item: -int(item["wasted_bytes"]))
    growth: dict[str, object] | None = None
    if spool_mtimes:
        span_seconds = max(spool_mtimes) - min(spool_mtimes)
        growth = {
            "spool_bytes": spool_bytes,
            "spool_files": categories.get("spool", {}).get("files", 0),
            "mtime_span_seconds": span_seconds,
            # Crude lower-bound rate: bytes present divided by the span over
            # which spool files were touched. The durable-collector measured
            # rate (~18 GiB/day, inventory §2) is the planning figure; this
            # estimate only applies when spool files cover a real span.
            "estimated_bytes_per_day": (
                spool_bytes / (span_seconds / 86400) if span_seconds > 3600 else None
            ),
            "method": "spool_bytes / (newest-oldest spool mtime span); None if span <= 1h",
        }
    disk_total: int | None = None
    disk_free: int | None = None
    probe_root = root
    while not probe_root.exists() and probe_root.parent != probe_root:
        probe_root = probe_root.parent
    if probe_root.exists():
        usage = shutil.disk_usage(probe_root)
        disk_total, disk_free = usage.total, usage.free
    return StorageInventoryReport(
        root=root.resolve() if resolution.source != "explicit:path" else root,
        resolution=resolution,
        exists=root.is_dir(),
        total_bytes=total_bytes,
        total_files=total_files,
        categories=categories,
        largest_files=largest,
        duplicate_groups=tuple(duplicates),
        hashed_files=hashed,
        skipped_oversize_files=skipped,
        disk_total_bytes=disk_total,
        disk_free_bytes=disk_free,
        spool_growth=growth,
    )
