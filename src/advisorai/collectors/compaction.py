"""Sealed spool compaction (slice S6): compressed immutable archives, verified removal.

Sealed per-cycle ``raw-http.jsonl`` spool files (content-unique since S5, so
dedup reclaims nothing) are grouped by session + UTC day and written into a
single ``tar.gz`` archive. ``zstandard`` is not in the lockfile, so the
stdlib gzip fallback is used and recorded in every manifest
(``compression="gzip"``, ``requested_format``/``resolved_format``).

Safety contract (fail-closed at every step):

* Only regular, non-symlink files matching the scan pattern, at least
  ``min_size_bytes`` and older than the sealed-age guard (default 24 h by
  mtime; a future mtime is never eligible) are compactable. The live,
  appendable spool is therefore never touched.
* The archive is written to a temp name, fsynced, renamed into place and
  the directory fsynced; it is then re-opened and verified (archive
  SHA-256, exact member set, per-source SHA-256/bytes/row-count and
  first/last line hashes). The JSON manifest is written exclusive-create
  and fsynced. Only then — after re-checking every source is unchanged —
  are sources unlinked, one fsynced log line per removal. Rollback =
  the archive itself (members are the exact source bytes).
* Any verification failure keeps all sources intact and removes only the
  just-created archive; the outcome is recorded, never silently dropped.

Reader compatibility: ``RawHttpSpool`` (see ``collectors/sources.py``)
discovers archives via :func:`archive_dir_for` + the sibling manifest, so a
compacted cycle spool still reads through the normal ``read()`` path.
"""

from __future__ import annotations

import gzip
import hashlib
import io
import json
import os
import stat as stat_module
import tarfile
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from fnmatch import fnmatch
from pathlib import Path

CHUNK_BYTES = 1024 * 1024
SCHEMA = "advisorai.spool-compaction.v1"
ARCHIVE_SUFFIX = ".tar.gz"
MANIFEST_SUFFIX = ".tar.gz.manifest.json"
LOG_NAME = "compaction-log.jsonl"
GZIP_FALLBACK_NOTE = "zstandard not in lockfile; stdlib gzip fallback (tar.gz)"

HashFn = Callable[[Path], str]
StatFn = Callable[[Path], os.stat_result]
VerifyFn = Callable[[Path, "dict[str, object]"], None]


class CompactionVerificationError(RuntimeError):
    """An archive or its sources failed verification; nothing was removed."""


def _fsync_dir(path: Path) -> None:
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(CHUNK_BYTES), b""):
            digest.update(chunk)
    return digest.hexdigest()


@dataclass(frozen=True, slots=True)
class ContentStats:
    sha256: str
    size_bytes: int
    rows: int
    first_line_sha256: str | None
    last_line_sha256: str | None


def _scan_stream(handle: io.RawIOBase | io.BufferedIOBase) -> ContentStats:
    """Hash/row-count a byte stream in one pass (rows = non-blank lines)."""
    digest = hashlib.sha256()
    size = 0
    rows = 0
    first_hash: str | None = None
    last_hash: str | None = None
    buffer = bytearray()

    def account(line: bytes) -> None:
        nonlocal rows, first_hash, last_hash
        content = line.rstrip(b"\r\n")
        if not content.strip():
            return
        rows += 1
        line_hash = hashlib.sha256(content).hexdigest()
        if first_hash is None:
            first_hash = line_hash
        last_hash = line_hash

    while True:
        chunk = handle.read(CHUNK_BYTES)
        if not chunk:
            break
        digest.update(chunk)
        size += len(chunk)
        buffer.extend(chunk)
        while True:
            idx = buffer.find(b"\n")
            if idx < 0:
                break
            account(bytes(buffer[: idx + 1]))
            del buffer[: idx + 1]
    if buffer:
        account(bytes(buffer))
    return ContentStats(
        sha256=digest.hexdigest(),
        size_bytes=size,
        rows=rows,
        first_line_sha256=first_hash,
        last_line_sha256=last_hash,
    )


def scan_content(path: Path) -> ContentStats:
    with path.open("rb") as handle:
        return _scan_stream(handle)


@dataclass(frozen=True, slots=True)
class SourceInfo:
    path: Path
    member_name: str
    sha256: str
    size_bytes: int
    rows: int
    first_line_sha256: str | None
    last_line_sha256: str | None
    mtime_ns: int
    inode: int
    device: int

    def to_dict(self) -> dict[str, object]:
        return {
            "path": str(self.path),
            "member_name": self.member_name,
            "sha256": self.sha256,
            "size_bytes": self.size_bytes,
            "rows": self.rows,
            "first_line_sha256": self.first_line_sha256,
            "last_line_sha256": self.last_line_sha256,
            "mtime_ns": self.mtime_ns,
        }


@dataclass(frozen=True, slots=True)
class CompactionGroup:
    group_dir: Path
    group_date: str
    sources: tuple[SourceInfo, ...]

    @property
    def key(self) -> str:
        return f"{self.group_dir}#{self.group_date}"

    @property
    def total_bytes(self) -> int:
        return sum(s.size_bytes for s in self.sources)

    @property
    def total_rows(self) -> int:
        return sum(s.rows for s in self.sources)


def group_dir_for(path: Path) -> Path:
    """Session dir for a spool file.

    Per-cycle layout ``<run>/cycles/cycle-*/<source>/<file>`` maps to
    ``<run>/<source>``; anything else maps to the file's own directory.
    The same derivation is used by writers and by ``RawHttpSpool`` readers.
    """
    parts = Path(path).parts
    for idx, part in enumerate(parts[:-1]):
        if part == "cycles" and parts[idx + 1].startswith("cycle-"):
            head = parts[:idx]
            tail = parts[idx + 2 : -1]
            return Path(*head, *tail) if head or tail else Path("/")
    return Path(path).parent


def archive_dir_for(path: Path) -> Path:
    return group_dir_for(Path(path)) / "compacted"


@dataclass(frozen=True, slots=True)
class ScanReport:
    groups: tuple[CompactionGroup, ...]
    skipped: tuple[dict[str, object], ...]
    files_scanned: int
    eligible_files: int
    eligible_bytes: int
    capped: bool = False

    def to_dict(self) -> dict[str, object]:
        return {
            "mode": "dry-run",
            "files_scanned": self.files_scanned,
            "eligible_files": self.eligible_files,
            "eligible_bytes": self.eligible_bytes,
            "capped": self.capped,
            "group_count": len(self.groups),
            "groups": [
                {
                    "group_dir": str(g.group_dir),
                    "group_date": g.group_date,
                    "sources": [s.to_dict() for s in g.sources],
                    "source_count": len(g.sources),
                    "total_bytes": g.total_bytes,
                    "total_rows": g.total_rows,
                }
                for g in self.groups
            ],
            "skipped": list(self.skipped),
        }


def _already_compacted(path: Path) -> bool:
    archive_dir = archive_dir_for(path)
    if not archive_dir.is_dir():
        return False
    resolved = str(path.resolve())
    for manifest_path in sorted(archive_dir.glob(f"*{MANIFEST_SUFFIX}")):
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        for entry in manifest.get("sources", []):
            if str(entry.get("path", "")) == resolved:
                return True
    return False


def scan_spool_files(
    roots: Iterable[Path],
    *,
    name_pattern: str = "raw-http.jsonl",
    min_age_seconds: float = 24 * 3600,
    min_size_bytes: int = 1,
    now: datetime | None = None,
    max_files: int | None = None,
) -> ScanReport:
    """Collect sealed-eligible spool files, grouped by session + UTC day.

    Eligibility is stat-only except that eligible files are hashed and
    row-counted in the same pass (the snapshot later verification compares
    against). ``max_files`` bounds the scan for dry-run estimates.
    """
    moment = now or datetime.now(UTC)
    cutoff = moment.timestamp() - min_age_seconds
    skipped: list[dict[str, object]] = []
    eligible: list[tuple[Path, os.stat_result]] = []
    files_scanned = 0
    capped = False
    for root in roots:
        for dirpath, dirnames, filenames in os.walk(Path(root)):
            dirnames.sort()
            if "compacted" in Path(dirpath).parts:
                dirnames[:] = []
                continue
            for name in sorted(filenames):
                if not fnmatch(name, name_pattern):
                    continue
                path = Path(dirpath) / name
                info = path.lstat()
                files_scanned += 1
                if stat_module.S_ISLNK(info.st_mode) or not stat_module.S_ISREG(info.st_mode):
                    skipped.append({"path": str(path), "reason": "not_regular_file"})
                    continue
                if info.st_size < min_size_bytes:
                    skipped.append({"path": str(path), "reason": "too_small"})
                    continue
                if info.st_mtime > moment.timestamp():
                    skipped.append({"path": str(path), "reason": "future_mtime"})
                    continue
                if info.st_mtime > cutoff:
                    skipped.append({"path": str(path), "reason": "too_young_sealed_age_guard"})
                    continue
                if _already_compacted(path):
                    skipped.append({"path": str(path), "reason": "already_compacted"})
                    continue
                eligible.append((path.resolve(), info))
                if max_files is not None and len(eligible) >= max_files:
                    capped = True
                    break
            if capped:
                break
        if capped:
            break

    by_group: dict[tuple[Path, str], list[tuple[Path, os.stat_result]]] = {}
    for path, info in eligible:
        day = datetime.fromtimestamp(info.st_mtime, UTC).date().isoformat()
        by_group.setdefault((group_dir_for(path), day), []).append((path, info))

    groups: list[CompactionGroup] = []
    for (group_dir, day) in sorted(by_group, key=lambda k: (str(k[0]), k[1])):
        members = sorted(by_group[(group_dir, day)])
        common = os.path.commonpath([str(p) for p, _ in members])
        common_dir = Path(common) if all(len(m) > 1 for m in members) else members[0][0].parent
        if len(members) == 1:
            common_dir = members[0][0].parent
        sources: list[SourceInfo] = []
        for path, info in members:
            stats = scan_content(path)
            member = path.relative_to(common_dir).as_posix() if common_dir in path.parents \
                else path.name
            sources.append(
                SourceInfo(
                    path=path,
                    member_name=member,
                    sha256=stats.sha256,
                    size_bytes=stats.size_bytes,
                    rows=stats.rows,
                    first_line_sha256=stats.first_line_sha256,
                    last_line_sha256=stats.last_line_sha256,
                    mtime_ns=info.st_mtime_ns,
                    inode=info.st_ino,
                    device=info.st_dev,
                )
            )
        groups.append(
            CompactionGroup(group_dir=group_dir, group_date=day, sources=tuple(sources))
        )
    return ScanReport(
        groups=tuple(groups),
        skipped=tuple(skipped),
        files_scanned=files_scanned,
        eligible_files=sum(len(g.sources) for g in groups),
        eligible_bytes=sum(g.total_bytes for g in groups),
        capped=capped,
    )


@dataclass(frozen=True, slots=True)
class CompressionEstimate:
    sampled_files: int
    sampled_bytes: int
    sampled_compressed_bytes: int
    ratio: float
    projected_archive_bytes: int
    projected_reclaimable_bytes: int

    def to_dict(self) -> dict[str, object]:
        return {
            "sampled_files": self.sampled_files,
            "sampled_bytes": self.sampled_bytes,
            "sampled_compressed_bytes": self.sampled_compressed_bytes,
            "compression_ratio": round(self.ratio, 6),
            "projected_archive_bytes": self.projected_archive_bytes,
            "projected_reclaimable_bytes": self.projected_reclaimable_bytes,
            "method": "gzip stream over largest sampled sealed files (in-memory count)",
            "format": "tar.gz",
            "compression": "gzip",
            "compression_fallback_note": GZIP_FALLBACK_NOTE,
        }


class _CountingWriter(io.RawIOBase):
    def __init__(self) -> None:
        self.count = 0

    def write(self, data: bytes) -> int:  # type: ignore[override]
        self.count += len(data)
        return len(data)


def estimate_compression(
    sources: list[SourceInfo], *, total_bytes: int, sample_files: int = 3, level: int = 6
) -> CompressionEstimate:
    """Dry-run reclaim estimate: gzip-ratio measured on the largest samples."""
    sample = sorted(sources, key=lambda s: -s.size_bytes)[: max(0, sample_files)]
    raw = 0
    compressed = 0
    for source in sample:
        sink = _CountingWriter()
        with gzip.GzipFile(filename="", mode="wb", compresslevel=level, fileobj=sink, mtime=0) \
                as gz, source.path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(CHUNK_BYTES), b""):
                gz.write(chunk)
        raw += source.size_bytes
        compressed += sink.count
    ratio = (compressed / raw) if raw else 1.0
    projected = int(total_bytes * ratio)
    return CompressionEstimate(
        sampled_files=len(sample),
        sampled_bytes=raw,
        sampled_compressed_bytes=compressed,
        ratio=ratio,
        projected_archive_bytes=projected,
        projected_reclaimable_bytes=max(0, total_bytes - projected),
    )


def archive_name_for(group: CompactionGroup) -> str:
    digest = hashlib.sha256(
        "".join(s.sha256 for s in group.sources).encode("ascii")
    ).hexdigest()[:16]
    return f"spool-{group.group_date}-{digest}{ARCHIVE_SUFFIX}"


def build_manifest(
    group: CompactionGroup,
    *,
    archive_path: Path,
    archive_sha256: str,
    archive_bytes: int,
    level: int,
    now: datetime,
    status: str,
) -> dict[str, object]:
    return {
        "schema": SCHEMA,
        "status": status,
        "format": "tar.gz",
        "requested_format": "auto",
        "resolved_format": "tar.gz",
        "compression": "gzip",
        "compression_level": level,
        "compression_fallback_note": GZIP_FALLBACK_NOTE,
        "group_dir": str(group.group_dir),
        "group_date": group.group_date,
        "archive_file": archive_path.name,
        "archive_sha256": archive_sha256,
        "archive_bytes": archive_bytes,
        "source_count": len(group.sources),
        "total_source_bytes": group.total_bytes,
        "total_rows": group.total_rows,
        "sources": [s.to_dict() for s in group.sources],
        "removal_list": [str(s.path) for s in group.sources],
        "verified_checks": [
            "archive_sha256",
            "member_set_exact",
            "per_source_sha256_bytes_rows_first_last_line",
            "sources_unchanged_before_removal",
        ],
        "created_at": now.astimezone(UTC).isoformat(),
    }


def verify_archive(archive_path: Path, manifest: dict[str, object]) -> None:
    """Re-open a written archive and prove it against the manifest snapshot."""
    archive_path = Path(archive_path)
    actual_sha = _sha256_file(archive_path)
    if actual_sha != manifest["archive_sha256"]:
        raise CompactionVerificationError(
            f"archive sha256 mismatch: {actual_sha} != {manifest['archive_sha256']}"
        )
    if archive_path.stat().st_size != manifest["archive_bytes"]:
        raise CompactionVerificationError("archive size mismatch")
    expected = {str(s["member_name"]): s for s in manifest["sources"]}  # type: ignore[attr-defined]
    seen: dict[str, ContentStats] = {}
    with tarfile.open(archive_path, "r:gz") as tar:
        for member in tar.getmembers():
            if not member.isfile():
                raise CompactionVerificationError(f"non-file member {member.name}")
            extracted = tar.extractfile(member)
            if extracted is None:
                raise CompactionVerificationError(f"unreadable member {member.name}")
            seen[member.name] = _scan_stream(extracted)
    if set(seen) != set(expected):
        raise CompactionVerificationError(
            f"member set mismatch: {sorted(seen)} != {sorted(expected)}"
        )
    for name, entry in expected.items():
        stats = seen[name]
        for field_name, actual in (
            ("sha256", stats.sha256),
            ("size_bytes", stats.size_bytes),
            ("rows", stats.rows),
            ("first_line_sha256", stats.first_line_sha256),
            ("last_line_sha256", stats.last_line_sha256),
        ):
            if actual != entry[field_name]:
                raise CompactionVerificationError(
                    f"member {name} {field_name} mismatch: {actual!r} != {entry[field_name]!r}"
                )


@dataclass
class GroupOutcome:
    group_key: str
    status: str
    archive_path: str | None = None
    manifest_path: str | None = None
    removed: list[str] = field(default_factory=list)
    reason: str | None = None
    archive_bytes: int | None = None
    reclaimable_bytes: int | None = None

    def to_dict(self) -> dict[str, object]:
        return {
            "group_key": self.group_key,
            "status": self.status,
            "archive_path": self.archive_path,
            "manifest_path": self.manifest_path,
            "removed": self.removed,
            "removed_count": len(self.removed),
            "reason": self.reason,
            "archive_bytes": self.archive_bytes,
            "reclaimable_bytes": self.reclaimable_bytes,
        }


def _append_log(log_path: Path, record: dict[str, object]) -> None:
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with log_path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, sort_keys=True) + "\n")
        handle.flush()
        os.fsync(handle.fileno())


def _source_unchanged(source: SourceInfo, stat_fn: StatFn) -> bool:
    try:
        info = stat_fn(source.path)
    except OSError:
        return False
    if (info.st_mtime_ns, info.st_size, info.st_ino) != (
        source.mtime_ns,
        source.size_bytes,
        source.inode,
    ):
        return False
    return _sha256_file(source.path) == source.sha256


def compact_group(
    group: CompactionGroup,
    *,
    level: int = 6,
    now: datetime | None = None,
    stat_fn: StatFn = os.stat,
    verify_fn: VerifyFn = verify_archive,
    unlink_fn: Callable[[Path], None] = Path.unlink,
) -> GroupOutcome:
    """Archive one sealed group, verify, manifest (fsync), then remove sources."""
    moment = now or datetime.now(UTC)
    archive_dir = group.group_dir / "compacted"
    log_path = archive_dir / LOG_NAME
    outcome = GroupOutcome(group_key=group.key, status="skipped")

    def fail(reason: str) -> GroupOutcome:
        outcome.reason = reason
        _append_log(log_path, {"event": "compaction_skipped", "group_key": group.key,
                                "reason": reason, "sources": [str(s.path) for s in group.sources]})
        return outcome

    for source in group.sources:
        if not _source_unchanged(source, stat_fn):
            return fail("source_changed")
    archive_dir.mkdir(parents=True, exist_ok=True)
    archive_path = archive_dir / archive_name_for(group)
    manifest_path = archive_dir / (archive_path.name + ".manifest.json")
    created_archive = False
    if archive_path.exists():
        if not manifest_path.exists():
            return fail("archive_exists_without_manifest")
        try:
            existing = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return fail("manifest_unreadable")
        probe = build_manifest(group, archive_path=archive_path,
                               archive_sha256=str(existing.get("archive_sha256", "")),
                               archive_bytes=int(existing.get("archive_bytes", -1)),
                               level=level, now=moment, status="verified")
        try:
            verify_fn(archive_path, probe)
        except Exception:
            return fail("existing_archive_verification_failed")
        if [str(s["path"]) for s in existing.get("sources", [])] != [str(s.path) for s in group.sources]:  # type: ignore[attr-defined]
            return fail("existing_archive_sources_differ")
    else:
        temp_path = archive_dir / f".{archive_path.name}.tmp-{os.getpid()}"
        try:
            with tarfile.open(temp_path, "w:gz", compresslevel=level) as tar:
                for source in group.sources:
                    tar.add(source.path, arcname=source.member_name, recursive=False)
            with temp_path.open("rb") as handle:
                os.fsync(handle.fileno())
            for source in group.sources:
                info = stat_fn(source.path)
                if (info.st_mtime_ns, info.st_size) != (source.mtime_ns, source.size_bytes):
                    temp_path.unlink(missing_ok=True)
                    return fail("source_changed_during_write")
            os.replace(temp_path, archive_path)
            created_archive = True
            _fsync_dir(archive_dir)
        except OSError:
            temp_path.unlink(missing_ok=True)
            return fail("archive_write_failed")

    archive_sha = _sha256_file(archive_path)
    archive_bytes = archive_path.stat().st_size
    manifest = build_manifest(group, archive_path=archive_path, archive_sha256=archive_sha,
                              archive_bytes=archive_bytes, level=level, now=moment,
                              status="verified_pending_removal")
    try:
        verify_fn(archive_path, manifest)
    except Exception:
        if created_archive:
            archive_path.unlink(missing_ok=True)
            _fsync_dir(archive_dir)
        return fail("verification_failed_sources_intact")
    if not manifest_path.exists():
        with manifest_path.open("x", encoding="utf-8") as handle:
            handle.write(json.dumps(manifest, indent=2, sort_keys=True) + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        _fsync_dir(archive_dir)
    elif created_archive:
        # Manifest pre-existed but archive did not: refuse ambiguous state.
        return fail("manifest_exists_without_archive")

    outcome.archive_path = str(archive_path)
    outcome.manifest_path = str(manifest_path)
    outcome.archive_bytes = archive_bytes
    outcome.reclaimable_bytes = group.total_bytes - archive_bytes

    removed_dirs: set[Path] = set()
    for source in group.sources:
        if not _source_unchanged(source, stat_fn):
            outcome.status = "partial"
            outcome.reason = "source_changed_before_removal"
            _append_log(log_path, {"event": "compaction_partial", **outcome.to_dict()})
            return outcome
        unlink_fn(source.path)
        removed_dirs.add(source.path.parent)
        outcome.removed.append(str(source.path))
        _append_log(log_path, {"event": "source_removed", "group_key": group.key,
                                "path": str(source.path), "sha256": source.sha256,
                                "archive_path": str(archive_path),
                                "manifest_path": str(manifest_path)})
    for directory in removed_dirs:
        _fsync_dir(directory)
    outcome.status = "compacted"
    _append_log(log_path, {"event": "compaction_complete", **outcome.to_dict()})
    return outcome


def apply_compaction(
    groups: Iterable[CompactionGroup], *, level: int = 6, now: datetime | None = None,
    stat_fn: StatFn = os.stat, verify_fn: VerifyFn = verify_archive,
) -> list[GroupOutcome]:
    return [
        compact_group(g, level=level, now=now, stat_fn=stat_fn, verify_fn=verify_fn)
        for g in groups
    ]


def find_archived_member_lines(spool_path: Path) -> list[bytes]:
    """Decoded lines for ``spool_path`` from its compacted archive(s), if any.

    Used by ``RawHttpSpool``: discovery is via :func:`archive_dir_for` and
    the sibling manifest's absolute source-path list, so no other files are
    read. Returns [] when no archive covers this exact path.
    """
    spool_path = Path(spool_path)
    archive_dir = archive_dir_for(spool_path)
    if not archive_dir.is_dir():
        return []
    resolved = str(spool_path.resolve())
    lines: list[bytes] = []
    for manifest_path in sorted(archive_dir.glob(f"*{MANIFEST_SUFFIX}")):
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        member_name = next(
            (str(e["member_name"]) for e in manifest.get("sources", [])
             if str(e.get("path", "")) == resolved),
            None,
        )
        if member_name is None:
            continue
        archive_path = archive_dir / str(manifest["archive_file"])
        with tarfile.open(archive_path, "r:gz") as tar:
            member = tar.getmember(member_name)
            extracted = tar.extractfile(member)
            if extracted is None:
                continue
            lines.extend(extracted.read().splitlines())
    return lines
