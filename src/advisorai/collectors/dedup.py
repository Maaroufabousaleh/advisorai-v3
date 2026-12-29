"""Content-addressed dedup for spool payloads and sealed spool files (slice S5).

Two layers:

* :class:`ContentAddressedStore` — the write path. Identical bytes are stored
  once under ``objects/<sha256[:2]>/<sha256>``; every later identical write
  verifies the canonical object and records a reference in
  ``manifest.jsonl`` (refcount = manifest lines per hash) instead of copying
  bytes. A canonical object whose re-hash disagrees raises
  :class:`DedupHashMismatch` — fail-closed, never overwritten.
* :func:`scan_duplicates` / :func:`apply_dedup` — the sealed-file tool path
  (``scripts/dedup_spool.py``). Whole spool files (e.g. per-cycle
  ``raw-http.jsonl`` copies) are grouped by size first, then SHA-256; only
  size-colliding files are hashed. ``apply_dedup`` replaces duplicates with
  hardlinks to the canonical file only after re-verifying each file's hash
  immediately before replacement, and logs every outcome to a JSONL manifest.

The live appendable spool file is never hardlinked by the tool path: appending
through one hardlink would corrupt the other name. Write-path dedup therefore
lives at the payload-blob layer (see ``RawHttpSpool(dedup_root=...)``); the
tool path is for sealed files only. The canonical file is never deleted.
"""

from __future__ import annotations

import hashlib
import json
import os
import stat as stat_module
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field
from fnmatch import fnmatch
from pathlib import Path

CHUNK_BYTES = 1024 * 1024

HashFn = Callable[[Path], str]
StatFn = Callable[[Path], os.stat_result]


class DedupHashMismatch(RuntimeError):
    """An existing canonical object does not hash to its content address."""


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path, *, chunk_bytes: int = CHUNK_BYTES) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(chunk_bytes), b""):
            digest.update(chunk)
    return digest.hexdigest()


@dataclass(frozen=True, slots=True)
class StoredObject:
    sha256: str
    path: Path
    size_bytes: int
    created: bool
    refcount: int


def _fsync_dir(path: Path) -> None:
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _append_manifest_line(manifest_path: Path, record: dict[str, object]) -> None:
    with manifest_path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, sort_keys=True) + "\n")
        handle.flush()
        os.fsync(handle.fileno())


class ContentAddressedStore:
    """Hash-named blob store: identical bytes stored once, references recorded."""

    def __init__(self, root: Path) -> None:
        self.root = Path(root)
        self.objects_dir = self.root / "objects"
        self.manifest_path = self.root / "manifest.jsonl"
        self.objects_dir.mkdir(parents=True, exist_ok=True)
        self._refcounts: dict[str, int] = defaultdict(int)
        if self.manifest_path.exists():
            for line in self.manifest_path.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    self._refcounts[str(json.loads(line)["sha256"])] += 1

    def object_path(self, sha256: str) -> Path:
        return self.objects_dir / sha256[:2] / sha256

    def refcount(self, sha256: str) -> int:
        return self._refcounts.get(sha256, 0)

    def _record(
        self, sha256: str, size_bytes: int, path: Path, ref: str, created: bool
    ) -> StoredObject:
        _append_manifest_line(
            self.manifest_path,
            {
                "sha256": sha256,
                "size_bytes": size_bytes,
                "path": str(path),
                "ref": ref,
                "created": created,
            },
        )
        self._refcounts[sha256] += 1
        return StoredObject(
            sha256=sha256,
            path=path,
            size_bytes=size_bytes,
            created=created,
            refcount=self._refcounts[sha256],
        )

    def _verify_canonical(self, canonical: Path, sha256: str) -> None:
        actual = sha256_file(canonical)
        if actual != sha256:
            raise DedupHashMismatch(
                f"canonical object {canonical} hashes to {actual}, expected {sha256}"
            )

    def _link_from_temp(self, temp: Path, canonical: Path, sha256: str) -> bool:
        """Hardlink temp into place exclusively; returns True if we created it."""
        canonical.parent.mkdir(parents=True, exist_ok=True)
        try:
            os.link(temp, canonical)
        except FileExistsError:
            self._verify_canonical(canonical, sha256)
            return False
        _fsync_dir(canonical.parent)
        return True

    def put_bytes(self, data: bytes, *, ref: str) -> StoredObject:
        sha256 = sha256_bytes(data)
        canonical = self.object_path(sha256)
        if canonical.exists():
            self._verify_canonical(canonical, sha256)
            return self._record(sha256, len(data), canonical, ref, created=False)
        canonical.parent.mkdir(parents=True, exist_ok=True)
        temp = canonical.with_name(f".{sha256}.tmp-{os.getpid()}")
        try:
            with temp.open("wb") as handle:
                handle.write(data)
                handle.flush()
                os.fsync(handle.fileno())
            created = self._link_from_temp(temp, canonical, sha256)
        finally:
            temp.unlink(missing_ok=True)
        return self._record(sha256, len(data), canonical, ref, created=created)

    def put_file(self, source: Path, *, ref: str) -> StoredObject:
        source = Path(source)
        sha256 = sha256_file(source)
        canonical = self.object_path(sha256)
        if canonical.exists():
            self._verify_canonical(canonical, sha256)
            size = canonical.stat().st_size
            return self._record(sha256, size, canonical, ref, created=False)
        canonical.parent.mkdir(parents=True, exist_ok=True)
        temp = canonical.with_name(f".{sha256}.tmp-{os.getpid()}")
        digest = hashlib.sha256()
        size = 0
        try:
            with source.open("rb") as src, temp.open("wb") as dst:
                for chunk in iter(lambda: src.read(CHUNK_BYTES), b""):
                    digest.update(chunk)
                    size += len(chunk)
                    dst.write(chunk)
                dst.flush()
                os.fsync(dst.fileno())
            if digest.hexdigest() != sha256:
                raise DedupHashMismatch(
                    f"source {source} changed while being stored; refusing to publish"
                )
            created = self._link_from_temp(temp, canonical, sha256)
        finally:
            temp.unlink(missing_ok=True)
        return self._record(sha256, size, canonical, ref, created=created)


@dataclass(frozen=True, slots=True)
class DuplicateGroup:
    sha256: str
    size_bytes: int
    paths: tuple[Path, ...]

    @property
    def canonical(self) -> Path:
        return self.paths[0]

    @property
    def reclaimable_bytes(self) -> int:
        return self.size_bytes * (len(self.paths) - 1)

    def to_dict(self) -> dict[str, object]:
        return {
            "sha256": self.sha256,
            "size_bytes": self.size_bytes,
            "paths": [str(p) for p in self.paths],
            "canonical": str(self.canonical),
            "reclaimable_bytes": self.reclaimable_bytes,
        }


@dataclass(frozen=True, slots=True)
class DuplicateReport:
    groups: tuple[DuplicateGroup, ...]
    files_scanned: int
    bytes_scanned: int
    files_hashed: int
    skipped_symlinks: int = 0

    @property
    def reclaimable_bytes(self) -> int:
        return sum(group.reclaimable_bytes for group in self.groups)

    @property
    def duplicate_files(self) -> int:
        return sum(len(group.paths) - 1 for group in self.groups)

    def to_dict(self) -> dict[str, object]:
        return {
            "mode": "dry-run",
            "files_scanned": self.files_scanned,
            "bytes_scanned": self.bytes_scanned,
            "files_hashed": self.files_hashed,
            "skipped_symlinks": self.skipped_symlinks,
            "duplicate_groups": len(self.groups),
            "duplicate_files": self.duplicate_files,
            "reclaimable_bytes": self.reclaimable_bytes,
            "groups": [group.to_dict() for group in self.groups],
        }


def scan_duplicates(
    roots: list[Path],
    *,
    name_pattern: str = "raw-http.jsonl",
    min_size_bytes: int = 1,
    max_hash_bytes: int | None = None,
    hash_fn: HashFn = sha256_file,
    stat_fn: StatFn = os.stat,
) -> DuplicateReport:
    """Group identical sealed files by size, then hash only size collisions."""
    by_size: dict[int, list[Path]] = defaultdict(list)
    files_scanned = 0
    bytes_scanned = 0
    skipped_symlinks = 0
    for root in roots:
        root = Path(root)
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames.sort()
            for name in sorted(filenames):
                if not fnmatch(name, name_pattern):
                    continue
                path = Path(dirpath) / name
                info = path.lstat()
                if stat_module.S_ISLNK(info.st_mode):
                    skipped_symlinks += 1
                    continue
                if not stat_module.S_ISREG(info.st_mode):
                    continue
                files_scanned += 1
                bytes_scanned += info.st_size
                if info.st_size >= min_size_bytes:
                    by_size[info.st_size].append(path)
    groups: list[DuplicateGroup] = []
    files_hashed = 0
    for size in sorted(by_size):
        paths = by_size[size]
        if len(paths) < 2:
            continue
        if max_hash_bytes is not None and size > max_hash_bytes:
            continue
        by_hash: dict[str, list[Path]] = defaultdict(list)
        for path in sorted(paths):
            files_hashed += 1
            by_hash[hash_fn(path)].append(path)
        for sha256 in sorted(by_hash):
            members = tuple(sorted(by_hash[sha256]))
            if len(members) >= 2:
                groups.append(DuplicateGroup(sha256=sha256, size_bytes=size, paths=members))
    groups.sort(key=lambda g: (-g.reclaimable_bytes, g.sha256))
    return DuplicateReport(
        groups=tuple(groups),
        files_scanned=files_scanned,
        bytes_scanned=bytes_scanned,
        files_hashed=files_hashed,
        skipped_symlinks=skipped_symlinks,
    )


@dataclass
class ApplyResult:
    replaced: list[dict[str, object]] = field(default_factory=list)
    skipped: list[dict[str, object]] = field(default_factory=list)

    @property
    def reclaimable_bytes(self) -> int:
        return sum(int(r["size_bytes"]) for r in self.replaced)

    def to_dict(self) -> dict[str, object]:
        return {
            "replaced": self.replaced,
            "skipped": self.skipped,
            "replaced_count": len(self.replaced),
            "skipped_count": len(self.skipped),
            "reclaimable_bytes": self.reclaimable_bytes,
        }


def _stat_key(info: os.stat_result) -> tuple[int, int, int, int]:
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns)


def apply_dedup(
    groups: tuple[DuplicateGroup, ...] | list[DuplicateGroup],
    *,
    manifest_path: Path,
    hash_fn: HashFn = sha256_file,
    stat_fn: StatFn = os.stat,
    link_fn: Callable[[Path, Path], None] = os.link,
    replace_fn: Callable[[Path, Path], None] = os.replace,
) -> ApplyResult:
    """Replace duplicates with hardlinks to canonical, verifying before each swap.

    Every duplicate is re-hashed immediately before replacement and its
    ``(dev, ino, size, mtime_ns)`` re-checked against the snapshot taken at
    hash time; any change skips the file. Cross-device duplicates are
    skipped (a hardlink cannot span filesystems). The canonical file is
    never written or deleted. One JSONL manifest line is appended per
    duplicate outcome.
    """
    manifest_path = Path(manifest_path)
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    result = ApplyResult()
    counter = 0

    def record(entry: dict[str, object]) -> None:
        _append_manifest_line(manifest_path, entry)
        if entry["action"] == "replaced":
            result.replaced.append(entry)
        else:
            result.skipped.append(entry)

    def skip(path: Path, group: DuplicateGroup, reason: str, inode_before: int | None) -> None:
        record(
            {
                "action": "skipped",
                "path": str(path),
                "sha256": group.sha256,
                "canonical_path": str(group.canonical),
                "size_bytes": group.size_bytes,
                "inode_before": inode_before,
                "inode_after": None,
                "reason": reason,
            }
        )

    for group in groups:
        canonical = group.canonical
        try:
            canon_info = stat_fn(canonical)
        except OSError:
            for dup in group.paths[1:]:
                skip(dup, group, "canonical_missing", None)
            continue
        if hash_fn(canonical) != group.sha256:
            for dup in group.paths[1:]:
                skip(dup, group, "canonical_hash_changed", canon_info.st_ino)
            continue
        for dup in group.paths[1:]:
            try:
                info = stat_fn(dup)
            except OSError:
                skip(dup, group, "missing", None)
                continue
            if info.st_dev == canon_info.st_dev and info.st_ino == canon_info.st_ino:
                skip(dup, group, "already_linked", info.st_ino)
                continue
            if info.st_dev != canon_info.st_dev:
                skip(dup, group, "cross_device", info.st_ino)
                continue
            if info.st_size != group.size_bytes:
                skip(dup, group, "size_changed", info.st_ino)
                continue
            # Re-verify immediately before replacement (race guard).
            if hash_fn(dup) != group.sha256:
                skip(dup, group, "hash_changed_during_run", info.st_ino)
                continue
            at_hash = _stat_key(stat_fn(dup))
            if at_hash != _stat_key(info):
                skip(dup, group, "changed_during_run", info.st_ino)
                continue
            counter += 1
            temp = dup.with_name(f".{dup.name}.dedup-{os.getpid()}-{counter}.tmp")
            try:
                link_fn(canonical, temp)
                if _stat_key(stat_fn(dup)) != at_hash:
                    temp.unlink(missing_ok=True)
                    skip(dup, group, "changed_during_run", info.st_ino)
                    continue
                replace_fn(temp, dup)
            except OSError as exc:
                temp.unlink(missing_ok=True)
                skip(dup, group, f"link_failed:{exc.errno}", info.st_ino)
                continue
            after = stat_fn(dup)
            verified = (
                after.st_dev == canon_info.st_dev
                and after.st_ino == canon_info.st_ino
                and hash_fn(dup) == group.sha256
            )
            record(
                {
                    "action": "replaced" if verified else "replaced_unverified",
                    "path": str(dup),
                    "sha256": group.sha256,
                    "canonical_path": str(canonical),
                    "size_bytes": group.size_bytes,
                    "inode_before": info.st_ino,
                    "inode_after": after.st_ino,
                    "reason": None if verified else "post_replace_verification_failed",
                }
            )
    return result
