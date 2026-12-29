"""Local searchable storage catalogue (slice S3, incl. S4 snapshots).

A rebuildable SQLite *projection* over existing AdvisorAI data assets —
lake datasets (``*.manifest.json``), spool/compaction archives
(``*.tar.gz.manifest.json``), evidence manifests, and research artifacts.
Manifests and files remain the truth; nothing here moves, copies, or
deletes real data, and the catalogue can always be rebuilt from a scan
(``rebuild_from_scan``). This is deliberately not DuckLake, which was
measured and rejected (gate-matrix:1051); the shape follows the
``ResearchRegistry`` WAL/idempotent pattern and the inventory memo
(docs/evidence/storage-lifecycle-inventory-2026-12-29.md, S3/S4/S7).

Schema axes kept separate, per inventory §1.5: ``tier`` here is the
*placement* tier (``hot``/``warm``/``cold``); the lake's processing tier
(bronze/silver/gold) is ``processing_tier``.

Identity: a row is unique on ``(sha256, version)``. Re-registering the
same checksum+version is a no-op returning the existing row; the same
checksum under a different version coexists as its own row.

Default DB location: ``$ADVISORAI_STATE_DIR/catalogue.sqlite3`` when the
env var is set, else ``<repo>/var/advisorai/catalogue.sqlite3`` (the
gitignored checkout state root). Tests and evidence runs pass an
explicit path under tmp. Stdlib ``sqlite3`` only.
"""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime
from pathlib import Path, PurePosixPath

SCHEMA = "advisorai.storage-catalogue.v1"
SNAPSHOT_SCHEMA = "advisorai.storage-catalogue-snapshot.v1"
CHUNK_BYTES = 1024 * 1024
PLACEMENT_TIERS = ("hot", "warm", "cold")
DRILL_OUTCOMES = ("ok", "mismatch", "missing", "error")
_HEX = set("0123456789abcdef")


class CatalogueError(RuntimeError):
    """Catalogue integrity failure (bad snapshot hash, corrupt manifest…)."""


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _iso(value: date | datetime | str | None) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("datetime values must include a timezone")
        return value.astimezone(UTC).isoformat()
    if isinstance(value, date):
        return value.isoformat()
    return str(value)


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(CHUNK_BYTES), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _canonical(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()


def _write_immutable_bytes(destination: Path, payload: bytes) -> None:
    """Exclusive-create write (S4): fail if ``destination`` already exists.

    Mirrors ``qualify_rclone_archive._write_immutable_evidence``: ``xb``
    open, flush+fsync the file, then fsync the parent directory so the
    directory entry itself is durable. A snapshot is evidence — it is
    never overwritten in place; pick a fresh path for a new snapshot.
    """
    destination.parent.mkdir(parents=True, exist_ok=True)
    try:
        with destination.open("xb") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
    except FileExistsError as exc:
        raise CatalogueError(
            f"immutable snapshot already exists, refusing to overwrite: {destination}"
        ) from exc
    except OSError:
        # Never published successfully: remove the partial file so a
        # retry is not blocked by our own incomplete write. (A hard
        # crash mid-write can still strand a partial file; that path
        # then stays refused and the operator picks a new name.)
        destination.unlink(missing_ok=True)
        raise
    _fsync_dir(destination.parent)


def _fsync_dir(path: Path) -> None:
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


@dataclass(frozen=True, slots=True)
class CatalogueEntry:
    """One catalogued data asset. ``sha256``+``version`` is its identity."""

    dataset_id: str
    dataset_name: str
    sha256: str
    version: str = "v1"
    provider: str | None = None
    source: str | None = None  # source family / origin label
    tier: str = "warm"  # placement: hot|warm|cold
    processing_tier: str | None = None  # lake bronze|silver|gold, when known
    tickers: tuple[str, ...] = ()
    date_start: str | None = None  # ISO date or datetime
    date_end: str | None = None
    experiment_ref: str | None = None  # experiment / campaign ref
    artifact_type: str = "file"
    size_bytes: int = 0
    provenance: str | None = None  # source path / URL / run that produced it
    source_path: str | None = None
    created_at: str | None = None
    registered_at: str | None = None  # filled by the catalogue on insert
    # S7 access hint: last tracked access; None falls back to registered_at.
    last_accessed_at: str | None = None
    # S8: fail-closed default — an entry is irreplaceable (must reach the
    # required number of archive providers before it counts as archived)
    # unless a producer explicitly marks it replaceable. Legacy rows and
    # legacy snapshots without the field therefore stay irreplaceable.
    irreplaceable: bool = True

    def __post_init__(self) -> None:
        object.__setattr__(self, "sha256", self.sha256.lower())
        object.__setattr__(self, "tickers", tuple(sorted({t.upper() for t in self.tickers})))
        object.__setattr__(self, "date_start", _iso(self.date_start))  # type: ignore[arg-type]
        object.__setattr__(self, "date_end", _iso(self.date_end))  # type: ignore[arg-type]
        object.__setattr__(
            self, "last_accessed_at", _iso(self.last_accessed_at)  # type: ignore[arg-type]
        )
        if isinstance(self.irreplaceable, str) or not isinstance(self.irreplaceable, (bool, int)):
            raise ValueError("irreplaceable must be a boolean")
        object.__setattr__(self, "irreplaceable", bool(self.irreplaceable))
        if not self.dataset_id.strip() or not self.dataset_name.strip():
            raise ValueError("dataset_id and dataset_name are required")
        if len(self.sha256) != 64 or any(c not in _HEX for c in self.sha256):
            raise ValueError("sha256 must be a lowercase 64-hex SHA-256 digest")
        if self.tier not in PLACEMENT_TIERS:
            raise ValueError(f"tier must be one of {PLACEMENT_TIERS}")
        if not self.version.strip():
            raise ValueError("version is required")
        if self.size_bytes < 0:
            raise ValueError("size_bytes cannot be negative")
        if self.date_start and self.date_end and self.date_end < self.date_start:
            raise ValueError("date_end precedes date_start")

    def to_dict(self) -> dict[str, object]:
        return {
            "dataset_id": self.dataset_id,
            "dataset_name": self.dataset_name,
            "provider": self.provider,
            "source": self.source,
            "tier": self.tier,
            "processing_tier": self.processing_tier,
            "tickers": list(self.tickers),
            "date_start": self.date_start,
            "date_end": self.date_end,
            "experiment_ref": self.experiment_ref,
            "artifact_type": self.artifact_type,
            "sha256": self.sha256,
            "size_bytes": self.size_bytes,
            "provenance": self.provenance,
            "source_path": self.source_path,
            "version": self.version,
            "created_at": self.created_at,
            "registered_at": self.registered_at,
            "last_accessed_at": self.last_accessed_at,
            "irreplaceable": self.irreplaceable,
        }

    @classmethod
    def from_dict(cls, payload: dict[str, object]) -> CatalogueEntry:
        known = {f for f in cls.__dataclass_fields__}  # type: ignore[attr-defined]
        kwargs = {
            k: (tuple(v) if k == "tickers" and v is not None else v)
            for k, v in payload.items()
            if k in known
        }
        return cls(**kwargs)  # type: ignore[arg-type]


@dataclass(frozen=True, slots=True)
class RebuildReport:
    root: str
    registered: int = 0
    already_present: int = 0
    manifest_entries: int = 0
    file_entries: int = 0
    skipped: tuple[dict[str, object], ...] = field(default_factory=tuple)

    def to_dict(self) -> dict[str, object]:
        return {
            "root": self.root,
            "registered": self.registered,
            "already_present": self.already_present,
            "manifest_entries": self.manifest_entries,
            "file_entries": self.file_entries,
            "skipped": list(self.skipped),
        }


def entry_from_lake_manifest(manifest_path: Path, lake_root: Path) -> CatalogueEntry:
    """Hash-pinned entry from a DataLake ``*.manifest.json`` (truth = manifest)."""
    try:
        payload = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise CatalogueError(f"unreadable lake manifest {manifest_path}: {exc}") from exc
    required = ("dataset", "content_hash", "tier", "uri", "first_available_at")
    missing = [k for k in required if k not in payload]
    if missing:
        raise CatalogueError(f"lake manifest {manifest_path} missing {missing}")
    artifact = lake_root / str(payload["uri"])
    size = artifact.stat().st_size if artifact.is_file() else 0
    day = str(payload["first_available_at"])[:10]
    return CatalogueEntry(
        dataset_id=str(payload.get("artifact_id") or payload["content_hash"]),
        dataset_name=str(payload["dataset"]),
        provider=None,
        source=None,
        tier="warm",
        processing_tier=str(payload["tier"]),
        date_start=day,
        date_end=day,
        artifact_type="lake-parquet",
        sha256=str(payload["content_hash"]),
        size_bytes=size,
        provenance=str(manifest_path.resolve()),
        source_path=str(artifact.resolve()) if artifact.is_file() else str(payload["uri"]),
        version=str(payload.get("schema_version") or "v1"),
        created_at=str(payload["first_available_at"]),
    )


def entry_from_compaction_manifest(manifest_path: Path) -> CatalogueEntry:
    """Entry for a spool compaction archive from its ``*.tar.gz.manifest.json``."""
    try:
        payload = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise CatalogueError(f"unreadable compaction manifest {manifest_path}: {exc}") from exc
    # Suffix chain is "<name>.tar.gz.manifest.json": name.tar.gz is the archive.
    archive = Path(str(manifest_path)[: -len(".manifest.json")])
    digest = str(payload.get("archive_sha256") or "")
    if len(digest) != 64:
        # Fall back to hashing the archive itself; never guess a checksum.
        if not archive.is_file():
            raise CatalogueError(f"compaction manifest {manifest_path} has no archive hash")
        digest = _sha256_file(archive)
    size = archive.stat().st_size if archive.is_file() else int(payload.get("archive_bytes") or 0)
    return CatalogueEntry(
        dataset_id=archive.stem or archive.name,
        dataset_name=archive.name.removesuffix(".tar.gz") or "spool-compaction",
        tier="cold",
        artifact_type="spool-archive",
        sha256=digest,
        size_bytes=size,
        provenance=str(manifest_path.resolve()),
        source_path=str(archive.resolve()),
        version=str(payload.get("schema") or "v1"),
    )


class StorageCatalogue:
    """SQLite catalogue (WAL). Idempotent registration on (sha256, version)."""

    def __init__(self, database_path: Path) -> None:
        self.database_path = Path(database_path)
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        self._initialize()

    # -- plumbing ---------------------------------------------------------
    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.database_path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA busy_timeout=5000")
        conn.execute("PRAGMA synchronous=FULL")
        conn.execute("PRAGMA foreign_keys=ON")
        return conn

    def _initialize(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS catalogue_entries (
                    row_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    dataset_id TEXT NOT NULL,
                    dataset_name TEXT NOT NULL,
                    provider TEXT,
                    source TEXT,
                    tier TEXT NOT NULL,
                    processing_tier TEXT,
                    date_start TEXT,
                    date_end TEXT,
                    experiment_ref TEXT,
                    artifact_type TEXT NOT NULL,
                    sha256 TEXT NOT NULL,
                    size_bytes INTEGER NOT NULL DEFAULT 0,
                    provenance TEXT,
                    source_path TEXT,
                    version TEXT NOT NULL,
                    created_at TEXT,
                    registered_at TEXT NOT NULL,
                    last_accessed_at TEXT,
                    irreplaceable INTEGER NOT NULL DEFAULT 1,
                    UNIQUE (sha256, version)
                )
                """
            )
            # Additive S7 migration for rows created by older schemas.
            existing_cols = {
                r[1] for r in conn.execute("PRAGMA table_info(catalogue_entries)").fetchall()
            }
            if "last_accessed_at" not in existing_cols:
                conn.execute("ALTER TABLE catalogue_entries ADD COLUMN last_accessed_at TEXT")
            # Additive S8 migration: fail-closed default keeps pre-S8 rows
            # (and pre-S8 snapshots) irreplaceable.
            if "irreplaceable" not in existing_cols:
                conn.execute(
                    "ALTER TABLE catalogue_entries ADD COLUMN "
                    "irreplaceable INTEGER NOT NULL DEFAULT 1"
                )
            # S8 archive-events log: one row per verified (or attempted)
            # archival of one entry to one provider. Per-provider rows are
            # required because "archived" is per-provider — a single
            # archived_* column cannot express "on A but not yet on B".
            # Append-only in use; identical re-records are idempotent via
            # the UNIQUE constraint. The planner (S8) reads the latest
            # verified event per (entry, provider) and compares its
            # archived_sha256 against the entry's current sha256.
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS archive_events (
                    event_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    sha256 TEXT NOT NULL,
                    version TEXT NOT NULL,
                    provider TEXT NOT NULL,
                    archived_sha256 TEXT NOT NULL,
                    archive_key TEXT NOT NULL,
                    archived_at TEXT NOT NULL,
                    verified INTEGER NOT NULL DEFAULT 1,
                    UNIQUE (sha256, version, provider, archived_sha256, archive_key, verified)
                )
                """
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_arch_sha_version ON archive_events(sha256, version)"
            )
            # S11 integrity-drill ledger: one append-only row per entry
            # checked by one periodic verify-only drill run. Unlike
            # archive_events (which assert "this provider holds these
            # bytes"), these rows assert only "this drill observed this
            # outcome at this time" — a mismatch/missing row never
            # satisfies the S8 planner and never rewrites the original
            # verified archival. UNIQUE(drill_id, ...) makes re-recording
            # the same run's outcome idempotent.
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS integrity_drill_events (
                    event_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    drill_id TEXT NOT NULL,
                    sha256 TEXT NOT NULL,
                    version TEXT NOT NULL,
                    provider TEXT NOT NULL,
                    archive_key TEXT NOT NULL,
                    outcome TEXT NOT NULL,
                    expected_sha256 TEXT,
                    observed_sha256 TEXT,
                    detail TEXT NOT NULL DEFAULT '',
                    drilled_at TEXT NOT NULL,
                    UNIQUE (drill_id, sha256, version, provider, archive_key)
                )
                """
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_drill_id ON integrity_drill_events(drill_id)"
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS placement_decisions (
                    decision_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    plan_id TEXT NOT NULL,
                    sha256 TEXT NOT NULL,
                    version TEXT NOT NULL,
                    from_tier TEXT NOT NULL,
                    to_tier TEXT NOT NULL,
                    desired_tier TEXT NOT NULL,
                    action TEXT NOT NULL,
                    rule_id TEXT NOT NULL,
                    reason_codes TEXT NOT NULL,
                    evaluated_at TEXT NOT NULL,
                    applied INTEGER NOT NULL DEFAULT 0,
                    UNIQUE (plan_id, sha256, version)
                )
                """
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_place_sha_version "
                "ON placement_decisions(sha256, version)"
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS catalogue_tickers (
                    row_id INTEGER NOT NULL REFERENCES catalogue_entries(row_id) ON DELETE CASCADE,
                    ticker TEXT NOT NULL,
                    PRIMARY KEY (row_id, ticker)
                )
                """
            )
            for col in (
                "dataset_name",
                "provider",
                "tier",
                "processing_tier",
                "artifact_type",
                "experiment_ref",
                "date_start",
                "date_end",
                "sha256",
            ):
                conn.execute(
                    f"CREATE INDEX IF NOT EXISTS idx_cat_{col} ON catalogue_entries({col})"
                )

    # -- registration -----------------------------------------------------
    def register(self, entry: CatalogueEntry) -> tuple[CatalogueEntry, bool]:
        """Insert idempotently. Returns (stored entry, created?)."""
        stored = replace(entry, registered_at=entry.registered_at or _now_iso())
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            existing = conn.execute(
                "SELECT row_id FROM catalogue_entries WHERE sha256=? AND version=?",
                (stored.sha256, stored.version),
            ).fetchone()
            if existing is not None:
                row_id = int(existing["row_id"])
                created = False
            else:
                cur = conn.execute(
                    """INSERT INTO catalogue_entries
                       (dataset_id,dataset_name,provider,source,tier,processing_tier,
                        date_start,date_end,experiment_ref,artifact_type,sha256,size_bytes,
                        provenance,source_path,version,created_at,registered_at,last_accessed_at,
                        irreplaceable)
                       VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (
                        stored.dataset_id,
                        stored.dataset_name,
                        stored.provider,
                        stored.source,
                        stored.tier,
                        stored.processing_tier,
                        stored.date_start,
                        stored.date_end,
                        stored.experiment_ref,
                        stored.artifact_type,
                        stored.sha256,
                        stored.size_bytes,
                        stored.provenance,
                        stored.source_path,
                        stored.version,
                        stored.created_at,
                        stored.registered_at,
                        stored.last_accessed_at,
                        1 if stored.irreplaceable else 0,
                    ),
                )
                row_id = int(cur.lastrowid)
                conn.executemany(
                    "INSERT OR IGNORE INTO catalogue_tickers(row_id,ticker) VALUES (?,?)",
                    [(row_id, t) for t in stored.tickers],
                )
                created = True
        return self._get_by_row(row_id), created

    def register_path(
        self,
        path: Path,
        *,
        dataset_name: str | None = None,
        dataset_id: str | None = None,
        provider: str | None = None,
        source: str | None = None,
        tier: str = "warm",
        processing_tier: str | None = None,
        tickers: Iterable[str] = (),
        date_start: date | datetime | str | None = None,
        date_end: date | datetime | str | None = None,
        experiment_ref: str | None = None,
        artifact_type: str = "file",
        version: str = "v1",
        provenance: str | None = None,
        sha256: str | None = None,
        irreplaceable: bool = True,
    ) -> tuple[CatalogueEntry, bool]:
        """Register a real file, hashing it (streaming) unless ``sha256`` given."""
        path = Path(path)
        if path.is_symlink() or not path.is_file():
            raise CatalogueError(f"not a regular file: {path}")
        stat = path.stat()
        entry = CatalogueEntry(
            dataset_id=dataset_id or path.stem or path.name,
            dataset_name=dataset_name or path.stem or path.name,
            provider=provider,
            source=source,
            tier=tier,
            processing_tier=processing_tier,
            tickers=tuple(tickers),
            date_start=_iso(date_start),
            date_end=_iso(date_end),
            experiment_ref=experiment_ref,
            artifact_type=artifact_type,
            sha256=sha256 or _sha256_file(path),
            size_bytes=stat.st_size,
            provenance=provenance or str(path.resolve()),
            source_path=str(path.resolve()),
            version=version,
            created_at=datetime.fromtimestamp(stat.st_mtime, UTC).isoformat(),
            irreplaceable=irreplaceable,
        )
        return self.register(entry)

    def register_manifest(
        self,
        manifest_path: Path,
        *,
        lake_root: Path | None = None,
        **overrides: object,
    ) -> tuple[CatalogueEntry, bool]:
        """Register from an existing manifest (lake or compaction pattern)."""
        path = Path(manifest_path)
        if path.name.endswith(".tar.gz.manifest.json"):
            entry = entry_from_compaction_manifest(path)
        elif path.name.endswith(".manifest.json"):
            entry = entry_from_lake_manifest(path, lake_root or path.parent)
        else:
            raise CatalogueError(f"unrecognized manifest name: {path.name}")
        if overrides:
            entry = replace(entry, **overrides)  # type: ignore[arg-type]
        return self.register(entry)

    # -- query ------------------------------------------------------------
    def query(
        self,
        *,
        dataset_id: str | None = None,
        dataset_name: str | None = None,
        provider: str | None = None,
        source: str | None = None,
        ticker: str | None = None,
        date_start: date | datetime | str | None = None,
        date_end: date | datetime | str | None = None,
        checksum_prefix: str | None = None,
        sha256: str | None = None,
        artifact_type: str | None = None,
        tier: str | None = None,
        processing_tier: str | None = None,
        experiment_ref: str | None = None,
        version: str | None = None,
        limit: int | None = None,
    ) -> list[CatalogueEntry]:
        """Filter by any field combination. Date bounds use overlap semantics:
        an entry matches when its [date_start, date_end] intersects the query
        window (NULL bounds are open-ended)."""
        clauses: list[str] = []
        params: list[object] = []
        for column, value in (
            ("dataset_id", dataset_id),
            ("dataset_name", dataset_name),
            ("provider", provider),
            ("source", source),
            ("artifact_type", artifact_type),
            ("tier", tier),
            ("processing_tier", processing_tier),
            ("experiment_ref", experiment_ref),
            ("version", version),
        ):
            if value is not None:
                clauses.append(f"e.{column}=?")
                params.append(value)
        if sha256 is not None:
            clauses.append("e.sha256=?")
            params.append(sha256.lower())
        if checksum_prefix is not None:
            prefix = checksum_prefix.lower()
            if not prefix or any(c not in _HEX for c in prefix):
                raise ValueError("checksum_prefix must be non-empty hex")
            clauses.append("e.sha256 LIKE ?")
            params.append(prefix + "%")
        q_start, q_end = _iso(date_start), _iso(date_end)  # type: ignore[arg-type]
        if q_end is not None:
            clauses.append("(e.date_start IS NULL OR e.date_start<=?)")
            params.append(q_end)
        if q_start is not None:
            clauses.append("(e.date_end IS NULL OR e.date_end>=?)")
            params.append(q_start)
        join = ""
        if ticker is not None:
            join = "JOIN catalogue_tickers t ON t.row_id=e.row_id AND t.ticker=?"
            params.append(ticker.upper())
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = (
            f"SELECT e.* FROM catalogue_entries e {join} {where} ORDER BY e.registered_at, e.row_id"
        )
        if limit is not None:
            sql += " LIMIT ?"
            params.append(limit)
        with self._connect() as conn:
            rows = conn.execute(sql, params).fetchall()
            return [self._row_to_entry(conn, r) for r in rows]

    def count(self) -> int:
        with self._connect() as conn:
            return int(conn.execute("SELECT COUNT(*) FROM catalogue_entries").fetchone()[0])

    def _get_by_row(self, row_id: int) -> CatalogueEntry:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM catalogue_entries WHERE row_id=?", (row_id,)
            ).fetchone()
            if row is None:
                raise CatalogueError(f"catalogue row {row_id} vanished")
            return self._row_to_entry(conn, row)

    @staticmethod
    def _row_to_entry(conn: sqlite3.Connection, row: sqlite3.Row) -> CatalogueEntry:
        tickers = tuple(
            r[0]
            for r in conn.execute(
                "SELECT ticker FROM catalogue_tickers WHERE row_id=? ORDER BY ticker",
                (row["row_id"],),
            )
        )
        return CatalogueEntry(
            dataset_id=row["dataset_id"],
            dataset_name=row["dataset_name"],
            provider=row["provider"],
            source=row["source"],
            tier=row["tier"],
            processing_tier=row["processing_tier"],
            tickers=tickers,
            date_start=row["date_start"],
            date_end=row["date_end"],
            experiment_ref=row["experiment_ref"],
            artifact_type=row["artifact_type"],
            sha256=row["sha256"],
            size_bytes=int(row["size_bytes"]),
            provenance=row["provenance"],
            source_path=row["source_path"],
            version=row["version"],
            created_at=row["created_at"],
            registered_at=row["registered_at"],
            last_accessed_at=(
                row["last_accessed_at"] if "last_accessed_at" in row.keys() else None
            ),
            irreplaceable=bool(row["irreplaceable"])
            if "irreplaceable" in row.keys()
            else True,
        )

    # -- placement (S7) -----------------------------------------------------
    def record_access(
        self,
        sha256: str,
        version: str,
        accessed_at: date | datetime | str | None = None,
    ) -> bool:
        """Track a last-access hint for one entry. Returns False when the
        (sha256, version) row does not exist; never creates rows."""
        stamp = _iso(accessed_at) if accessed_at is not None else _now_iso()
        with self._connect() as conn:
            cur = conn.execute(
                "UPDATE catalogue_entries SET last_accessed_at=? WHERE sha256=? AND version=?",
                (stamp, sha256.lower(), version),
            )
            return cur.rowcount == 1

    def apply_placement_plan(self, plan: object) -> dict[str, int]:
        """Record a placement plan's decisions and apply tier moves.

        Metadata only: updates ``tier`` for ``move`` decisions whose row is
        still in the decision's from-tier, and appends one log row per
        decision. Idempotent per ``plan_id`` (UNIQUE constraint): re-applying
        the same plan logs nothing new and moves nothing. Decisions for
        unknown rows are skipped. No file is touched.
        """
        plan_id = str(plan.plan_id)  # type: ignore[attr-defined]
        evaluated_at = str(plan.generated_at)  # type: ignore[attr-defined]
        counts = {
            "decisions": 0,
            "logged": 0,
            "already_logged": 0,
            "updated": 0,
            "already_in_tier": 0,
            "stale": 0,
            "skipped_unknown": 0,
        }
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            for decision in plan.decisions:  # type: ignore[attr-defined]
                counts["decisions"] += 1
                row = conn.execute(
                    "SELECT row_id, tier FROM catalogue_entries WHERE sha256=? AND version=?",
                    (decision.sha256, decision.version),
                ).fetchone()
                if row is None:
                    counts["skipped_unknown"] += 1
                    continue
                current = str(row["tier"])
                will_move = (
                    decision.action == "move"
                    and current == decision.current_tier
                    and current != decision.effective_tier
                )
                cur = conn.execute(
                    """INSERT OR IGNORE INTO placement_decisions
                       (plan_id,sha256,version,from_tier,to_tier,desired_tier,action,
                        rule_id,reason_codes,evaluated_at,applied)
                       VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                    (
                        plan_id,
                        decision.sha256,
                        decision.version,
                        decision.current_tier,
                        decision.effective_tier,
                        decision.desired_tier,
                        decision.action,
                        decision.rule_id,
                        json.dumps(list(decision.reason_codes)),
                        evaluated_at,
                        1 if will_move else 0,
                    ),
                )
                if cur.rowcount == 0:
                    counts["already_logged"] += 1
                    continue
                counts["logged"] += 1
                if decision.action != "move":
                    continue
                if will_move:
                    conn.execute(
                        "UPDATE catalogue_entries SET tier=? WHERE row_id=?",
                        (decision.effective_tier, int(row["row_id"])),
                    )
                    counts["updated"] += 1
                elif current == decision.effective_tier:
                    counts["already_in_tier"] += 1
                else:
                    counts["stale"] += 1
        return counts

    def list_placement_decisions(
        self,
        *,
        begin: str | None = None,
        end: str | None = None,
        sha256: str | None = None,
        version: str | None = None,
        limit: int | None = None,
    ) -> list[dict[str, object]]:
        """Decision-log rows in evaluated order (reason codes as a list)."""
        clauses: list[str] = []
        params: list[object] = []
        if begin is not None:
            clauses.append("evaluated_at>=?")
            params.append(begin)
        if end is not None:
            clauses.append("evaluated_at<=?")
            params.append(end)
        if sha256 is not None:
            clauses.append("sha256=?")
            params.append(sha256.lower())
        if version is not None:
            clauses.append("version=?")
            params.append(version)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = (
            "SELECT plan_id,sha256,version,from_tier,to_tier,desired_tier,action,"
            f"rule_id,reason_codes,evaluated_at,applied FROM placement_decisions {where} "
            "ORDER BY evaluated_at, decision_id"
        )
        if limit is not None:
            sql += " LIMIT ?"
            params.append(limit)
        with self._connect() as conn:
            rows = conn.execute(sql, params).fetchall()
        return [
            {
                "plan_id": r["plan_id"],
                "sha256": r["sha256"],
                "version": r["version"],
                "from_tier": r["from_tier"],
                "to_tier": r["to_tier"],
                "desired_tier": r["desired_tier"],
                "action": r["action"],
                "rule_id": r["rule_id"],
                "reason_codes": json.loads(r["reason_codes"]),
                "evaluated_at": r["evaluated_at"],
                "applied": bool(r["applied"]),
            }
            for r in rows
        ]

    # -- archive events (S8) ------------------------------------------------
    def record_archive_event(
        self,
        sha256: str,
        version: str,
        *,
        provider: str,
        archived_sha256: str,
        archive_key: str,
        archived_at: date | datetime | str | None = None,
        verified: bool = True,
    ) -> bool:
        """Record one provider's archival of an entry. Returns ``(created?)``
        as a bool: False when the (sha256, version) row does not exist or
        an identical event was already recorded (idempotent). Never touches
        any file; S9 calls this only after a verified ``ArchiveBackend``
        transfer. ``verified=False`` rows are kept for audit but never
        satisfy the planner."""
        digest = archived_sha256.lower()
        if len(digest) != 64 or any(c not in _HEX for c in digest):
            raise ValueError("archived_sha256 must be a lowercase 64-hex SHA-256 digest")
        provider_name = provider.strip().lower()
        if not provider_name:
            raise ValueError("archive provider name cannot be blank")
        key_path = PurePosixPath(archive_key)
        if (
            not archive_key.strip()
            or "\\" in archive_key
            or key_path.is_absolute()
            or ".." in key_path.parts
            or any(not part or part == "." for part in key_path.parts)
        ):
            raise ValueError("archive_key must be a safe relative POSIX path")
        stamp = _iso(archived_at) if archived_at is not None else _now_iso()  # type: ignore[arg-type]
        with self._connect() as conn:
            known = conn.execute(
                "SELECT 1 FROM catalogue_entries WHERE sha256=? AND version=?",
                (sha256.lower(), version),
            ).fetchone()
            if known is None:
                return False
            cur = conn.execute(
                """INSERT OR IGNORE INTO archive_events
                   (sha256,version,provider,archived_sha256,archive_key,archived_at,verified)
                   VALUES (?,?,?,?,?,?,?)""",
                (
                    sha256.lower(),
                    version,
                    provider_name,
                    digest,
                    archive_key.strip(),
                    stamp,
                    1 if verified else 0,
                ),
            )
            return cur.rowcount == 1

    def list_archive_events(
        self,
        *,
        sha256: str | None = None,
        version: str | None = None,
        provider: str | None = None,
        verified_only: bool = False,
        limit: int | None = None,
    ) -> list[dict[str, object]]:
        """Archive-event rows in recorded order (verified as bool)."""
        clauses: list[str] = []
        params: list[object] = []
        if sha256 is not None:
            clauses.append("sha256=?")
            params.append(sha256.lower())
        if version is not None:
            clauses.append("version=?")
            params.append(version)
        if provider is not None:
            clauses.append("provider=?")
            params.append(provider.strip().lower())
        if verified_only:
            clauses.append("verified=1")
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = (
            "SELECT sha256,version,provider,archived_sha256,archive_key,"
            f"archived_at,verified FROM archive_events {where} ORDER BY event_id"
        )
        if limit is not None:
            sql += " LIMIT ?"
            params.append(limit)
        with self._connect() as conn:
            rows = conn.execute(sql, params).fetchall()
        return [
            {
                "sha256": r["sha256"],
                "version": r["version"],
                "provider": r["provider"],
                "archived_sha256": r["archived_sha256"],
                "archive_key": r["archive_key"],
                "archived_at": r["archived_at"],
                "verified": bool(r["verified"]),
            }
            for r in rows
        ]

    # -- integrity drills (S11) ---------------------------------------------
    def record_integrity_drill_event(
        self,
        *,
        drill_id: str,
        sha256: str,
        version: str,
        outcome: str,
        provider: str,
        archive_key: str,
        expected_sha256: str | None = None,
        observed_sha256: str | None = None,
        detail: str = "",
        drilled_at: date | datetime | str | None = None,
    ) -> bool:
        """Append one S11 drill outcome. Returns True when a new row was
        created, False when the same (drill, entry, provider, key) outcome
        was already recorded. Rows are audit evidence only: they never
        create/retract ``archive_events`` and never touch any file or
        backend. The entry need not exist in the catalogue — a lake
        manifest whose hash is absent from the catalogue is exactly the
        mismatch this ledger must be able to name."""
        drill = drill_id.strip() if isinstance(drill_id, str) else ""
        if not drill:
            raise ValueError("drill_id cannot be blank")
        digest = sha256.lower() if isinstance(sha256, str) else ""
        if len(digest) != 64 or any(c not in _HEX for c in digest):
            raise ValueError("sha256 must be a lowercase 64-hex SHA-256 digest")
        if not isinstance(version, str) or not version.strip():
            raise ValueError("version cannot be blank")
        if outcome not in DRILL_OUTCOMES:
            raise ValueError(f"outcome must be one of {DRILL_OUTCOMES}")
        provider_name = provider.strip().lower() if isinstance(provider, str) else ""
        if not provider_name:
            raise ValueError("drill provider name cannot be blank")
        key_path = archive_key.strip() if isinstance(archive_key, str) else ""
        if not key_path or "\\" in key_path:
            raise ValueError("archive_key must be a non-blank path without backslashes")

        def _digest_or_none(value: str | None, field: str) -> str | None:
            if value is None:
                return None
            lowered = value.lower()
            if len(lowered) != 64 or any(c not in _HEX for c in lowered):
                raise ValueError(f"{field} must be a lowercase 64-hex SHA-256 digest")
            return lowered

        expected = _digest_or_none(expected_sha256, "expected_sha256")
        observed = _digest_or_none(observed_sha256, "observed_sha256")
        stamp = _iso(drilled_at) if drilled_at is not None else _now_iso()  # type: ignore[arg-type]
        with self._connect() as conn:
            cur = conn.execute(
                """INSERT OR IGNORE INTO integrity_drill_events
                   (drill_id,sha256,version,provider,archive_key,outcome,
                    expected_sha256,observed_sha256,detail,drilled_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?)""",
                (
                    drill,
                    digest,
                    version.strip(),
                    provider_name,
                    key_path,
                    outcome,
                    expected,
                    observed,
                    detail or "",
                    stamp,
                ),
            )
            return cur.rowcount == 1

    def list_integrity_drill_events(
        self,
        *,
        drill_id: str | None = None,
        sha256: str | None = None,
        provider: str | None = None,
        outcome: str | None = None,
        limit: int | None = None,
    ) -> list[dict[str, object]]:
        """Drill-event rows in recorded order (oldest first)."""
        clauses: list[str] = []
        params: list[object] = []
        if drill_id is not None:
            clauses.append("drill_id=?")
            params.append(drill_id.strip())
        if sha256 is not None:
            clauses.append("sha256=?")
            params.append(sha256.lower())
        if provider is not None:
            clauses.append("provider=?")
            params.append(provider.strip().lower())
        if outcome is not None:
            clauses.append("outcome=?")
            params.append(outcome)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = (
            "SELECT drill_id,sha256,version,provider,archive_key,outcome,"
            f"expected_sha256,observed_sha256,detail,drilled_at "
            f"FROM integrity_drill_events {where} ORDER BY event_id"
        )
        if limit is not None:
            sql += " LIMIT ?"
            params.append(limit)
        with self._connect() as conn:
            rows = conn.execute(sql, params).fetchall()
        return [
            {
                "drill_id": r["drill_id"],
                "sha256": r["sha256"],
                "version": r["version"],
                "provider": r["provider"],
                "archive_key": r["archive_key"],
                "outcome": r["outcome"],
                "expected_sha256": r["expected_sha256"],
                "observed_sha256": r["observed_sha256"],
                "detail": r["detail"],
                "drilled_at": r["drilled_at"],
            }
            for r in rows
        ]

    # -- snapshot export/import -------------------------------------------
    def export_snapshot(self, destination: Path) -> dict[str, object]:
        """Write a canonical JSON snapshot + its SHA-256. Exclusive-create.

        S4: the write is truly exclusive-create (``xb`` + fsync, see
        ``_write_immutable_bytes``) — if ``destination`` already exists
        this raises ``CatalogueError`` and leaves the existing snapshot
        untouched, instead of replacing it via a temp file.
        """
        destination = Path(destination)
        entries = [e.to_dict() for e in self.query()]
        digest = hashlib.sha256(_canonical(entries)).hexdigest()
        snapshot: dict[str, object] = {
            "schema": SNAPSHOT_SCHEMA,
            "exported_at": _now_iso(),
            "count": len(entries),
            "snapshot_sha256": digest,
            "entries": entries,
        }
        _write_immutable_bytes(destination, _canonical(snapshot))
        return snapshot

    def import_snapshot(
        self,
        source: Path | None = None,
        *,
        entries: Sequence[dict[str, object]] | None = None,
        expected_sha256: str | None = None,
    ) -> dict[str, int]:
        """Verify a snapshot's SHA-256, then idempotently register its rows.

        Reads the snapshot at ``source`` unless ``entries`` is given (then
        ``expected_sha256`` is required and verified against them).
        """
        payload: dict[str, object] = {}
        if entries is None:
            if source is None:
                raise CatalogueError("import_snapshot needs a source path or entries")
            try:
                payload = json.loads(Path(source).read_text(encoding="utf-8"))
            except (OSError, ValueError) as exc:
                raise CatalogueError(f"unreadable catalogue snapshot {source}: {exc}") from exc
            if not isinstance(payload, dict):
                raise CatalogueError(
                    f"malformed catalogue snapshot {source}: expected JSON object, got {type(payload).__name__}"
                )
            if payload.get("schema") != SNAPSHOT_SCHEMA:
                raise CatalogueError(f"snapshot schema mismatch: {payload.get('schema')!r}")
            raw_entries = payload.get("entries")
            expected = payload.get("snapshot_sha256")
            if not isinstance(raw_entries, list) or not isinstance(expected, str):
                raise CatalogueError("snapshot missing entries/snapshot_sha256")
            entries = raw_entries
        else:
            if expected_sha256 is None:
                raise CatalogueError("entries import requires expected_sha256")
            expected = expected_sha256
        actual = hashlib.sha256(_canonical(list(entries))).hexdigest()
        if actual != expected:
            raise CatalogueError("catalogue snapshot sha256 mismatch; refusing import")
        if "count" in payload and payload["count"] != len(entries):
            raise CatalogueError("catalogue snapshot count mismatch; refusing import")
        created = existing = 0
        for index, raw in enumerate(entries):
            # Structure errors (missing required fields, wrong types) are
            # data errors, not programming errors: name them and refuse
            # as CatalogueError so CLI/drill callers fail cleanly instead
            # of leaking a TypeError traceback.
            if not isinstance(raw, dict):
                raise CatalogueError(
                    f"malformed catalogue snapshot entry {index}: "
                    f"expected JSON object, got {type(raw).__name__}"
                )
            missing = [f for f in ("dataset_id", "dataset_name", "sha256") if f not in raw]
            if missing:
                raise CatalogueError(
                    f"malformed catalogue snapshot entry {index}: "
                    f"missing required field(s) {missing} "
                    f"(sha256={raw.get('sha256')!r} version={raw.get('version')!r})"
                )
            try:
                _, was_created = self.register(CatalogueEntry.from_dict(dict(raw)))
            except CatalogueError:
                raise
            except (TypeError, ValueError) as exc:
                raise CatalogueError(
                    f"malformed catalogue snapshot entry {index}: {exc} "
                    f"(sha256={raw.get('sha256')!r} version={raw.get('version')!r})"
                ) from exc
            created += was_created
            existing += not was_created
        return {"created": created, "existing": existing, "total": len(entries)}

    # -- rebuild from scan --------------------------------------------------
    def rebuild_from_scan(
        self,
        root: Path,
        *,
        tier: str = "warm",
        provider: str | None = None,
        experiment_ref: str | None = None,
        hash_files: bool = True,
        max_files: int | None = None,
    ) -> RebuildReport:
        """Read-only scan of ``root``: register every lake/compaction manifest
        (hash-pinned from the manifest itself) and, with ``hash_files``,
        every other regular file (streaming SHA-256). Symlinks, the
        catalogue DB itself, and unreadable entries are skipped with a
        recorded reason. Nothing under ``root`` is written or moved."""
        root = Path(root).resolve()
        registered = already = manifest_n = file_n = 0
        skipped: list[dict[str, object]] = []

        def note_skip(path: Path, reason: str) -> None:
            skipped.append({"path": str(path), "reason": reason})

        # Collect first, then process manifests before loose files so an
        # artifact pinned by its manifest is not double-counted as a file.
        candidates: list[Path] = []
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames.sort()
            candidates.extend(Path(dirpath) / n for n in sorted(filenames))
        manifests = [p for p in candidates if p.name.endswith(".manifest.json")]
        loose = [p for p in candidates if not p.name.endswith(".manifest.json")]
        covered: set[Path] = set()
        seen = 0

        def take_slot(path: Path) -> bool:
            nonlocal seen
            if path.resolve() == self.database_path.resolve():
                note_skip(path, "catalogue_db_itself")
                return False
            if path.name.endswith((".sqlite3", "-wal", "-shm")):
                note_skip(path, "sqlite_sidecar_or_db")
                return False
            if max_files is not None and seen >= max_files:
                note_skip(path, "max_files_cap")
                return False
            seen += 1
            return True

        for path in manifests:
            if not take_slot(path):
                continue
            try:
                if path.is_symlink():
                    note_skip(path, "symlink")
                    continue
                entry = self._entry_for_manifest(path)
                _, created = self.register(entry)
                manifest_n += 1
                if entry.source_path:
                    covered.add(Path(entry.source_path).resolve())
            except (CatalogueError, OSError, ValueError) as exc:
                note_skip(path, f"error: {exc}")
                continue
            if created:
                registered += 1
            else:
                already += 1

        for path in loose:
            if path.resolve() in covered:
                note_skip(path, "covered_by_manifest")
                continue
            if not take_slot(path):
                continue
            try:
                if path.is_symlink():
                    note_skip(path, "symlink")
                    continue
                if not hash_files:
                    note_skip(path, "hash_files_disabled")
                    continue
                _, created = self.register_path(
                    path, tier=tier, provider=provider, experiment_ref=experiment_ref
                )
                file_n += 1
            except (CatalogueError, OSError, ValueError) as exc:
                note_skip(path, f"error: {exc}")
                continue
            if created:
                registered += 1
            else:
                already += 1
        return RebuildReport(
            root=str(root),
            registered=registered,
            already_present=already,
            manifest_entries=manifest_n,
            file_entries=file_n,
            skipped=tuple(skipped),
        )

    def _entry_for_manifest(self, manifest_path: Path) -> CatalogueEntry:
        if manifest_path.name.endswith(".tar.gz.manifest.json"):
            return entry_from_compaction_manifest(manifest_path)
        # Lake manifest: uri is relative to the lake root; walk ancestors
        # (manifest lives at <root>/<tier>/<dataset>/date=<d>/<hash>.manifest.json)
        payload = json.loads(manifest_path.read_text(encoding="utf-8"))
        uri = str(payload.get("uri") or "")
        for ancestor in manifest_path.parents:
            if uri and (ancestor / uri).is_file():
                return entry_from_lake_manifest(manifest_path, ancestor)
        # Layout <root>/<tier>/<dataset>/date=<d>/<hash>.manifest.json.
        lake_root = (
            manifest_path.parents[3] if len(manifest_path.parents) > 3 else manifest_path.parent
        )
        return entry_from_lake_manifest(manifest_path, lake_root)


@dataclass(frozen=True, slots=True)
class SnapshotDrillReport:
    """S4 snapshot-then-rebuild-verify drill outcome. ``verdict`` is
    ``PASS`` only when every covered check matched; any mismatch (or a
    refused/tampered snapshot) is a named diff and ``FAIL``."""

    verdict: str
    mode: str
    snapshot_path: str
    rebuilt_db_path: str
    snapshot_sha256: str | None = None
    snapshot_file_sha256: str | None = None
    source_count: int | None = None
    rebuilt_count: int | None = None
    source_ticker_rows: int | None = None
    rebuilt_ticker_rows: int | None = None
    import_outcome: dict[str, int] | None = None
    spot_checks: tuple[dict[str, object], ...] = field(default_factory=tuple)
    diffs: tuple[str, ...] = field(default_factory=tuple)
    coverage: dict[str, str] = field(default_factory=dict)
    uncovered: dict[str, int] = field(default_factory=dict)

    def to_dict(self) -> dict[str, object]:
        return {
            "verdict": self.verdict,
            "mode": self.mode,
            "snapshot_path": self.snapshot_path,
            "rebuilt_db_path": self.rebuilt_db_path,
            "snapshot_sha256": self.snapshot_sha256,
            "snapshot_file_sha256": self.snapshot_file_sha256,
            "source_count": self.source_count,
            "rebuilt_count": self.rebuilt_count,
            "source_ticker_rows": self.source_ticker_rows,
            "rebuilt_ticker_rows": self.rebuilt_ticker_rows,
            "import_outcome": self.import_outcome,
            "spot_checks": list(self.spot_checks),
            "diffs": list(self.diffs),
            "coverage": dict(self.coverage),
            "uncovered": dict(self.uncovered),
        }


_SNAPSHOT_COVERAGE = {
    "catalogue_entries": "compared",
    "catalogue_tickers": "compared via entry tickers (child rows rebuilt by import)",
    "placement_decisions": "not_in_snapshot_schema_v1_not_rebuilt",
    "archive_events": "not_in_snapshot_schema_v1_not_rebuilt",
}


def run_snapshot_drill(
    source: StorageCatalogue | Path,
    snapshot_path: Path,
    rebuilt_db_path: Path,
) -> SnapshotDrillReport:
    """Export (or verify) a snapshot, rebuild into a fresh DB, compare.

    Mirror of ``OwnerStateBackupStore.verify/restore`` for the catalogue:
    the source is only read (callers should pass a *copy* of a real DB),
    the rebuilt DB must be a fresh path (an existing file is refused,
    never wiped), and the snapshot write is exclusive-create. If
    ``snapshot_path`` already exists the drill verifies that snapshot
    instead of exporting (mode ``verify_existing_snapshot``); otherwise
    it exports a fresh immutable snapshot first (mode
    ``export_then_rebuild``).

    Verified: row counts, per-entry ``(sha256, version)`` field equality
    (tickers included, as child rows), and query spot-checks (by sha256,
    checksum prefix, dataset name, ticker). NOT covered: snapshot schema
    v1 carries entries only, so ``placement_decisions`` and
    ``archive_events`` are not rebuilt — their source counts are reported
    under ``uncovered`` so a PASS is never read as full-DB equality.
    Any mismatch, tamper, or refusal yields ``FAIL`` with named diffs.
    """
    snapshot_path = Path(snapshot_path)
    rebuilt_db_path = Path(rebuilt_db_path)
    diffs: list[str] = []
    spot_checks: list[dict[str, object]] = []
    mode = "verify_existing_snapshot" if snapshot_path.exists() else "export_then_rebuild"
    state: dict[str, object] = {
        "snapshot_sha256": None,
        "snapshot_file_sha256": None,
        "source_count": None,
        "rebuilt_count": None,
        "source_ticker_rows": None,
        "rebuilt_ticker_rows": None,
        "import_outcome": None,
        "uncovered": {"placement_decisions": 0, "archive_events": 0},
    }

    def report() -> SnapshotDrillReport:
        return SnapshotDrillReport(
            verdict="FAIL" if diffs else "PASS",
            mode=mode,
            snapshot_path=str(snapshot_path),
            rebuilt_db_path=str(rebuilt_db_path),
            snapshot_sha256=state["snapshot_sha256"],  # type: ignore[arg-type]
            snapshot_file_sha256=state["snapshot_file_sha256"],  # type: ignore[arg-type]
            source_count=state["source_count"],  # type: ignore[arg-type]
            rebuilt_count=state["rebuilt_count"],  # type: ignore[arg-type]
            source_ticker_rows=state["source_ticker_rows"],  # type: ignore[arg-type]
            rebuilt_ticker_rows=state["rebuilt_ticker_rows"],  # type: ignore[arg-type]
            import_outcome=state["import_outcome"],  # type: ignore[arg-type]
            spot_checks=tuple(spot_checks),
            diffs=tuple(diffs),
            coverage=dict(_SNAPSHOT_COVERAGE),
            uncovered=dict(state["uncovered"]),  # type: ignore[arg-type]
        )

    # The rebuilt DB is a fresh target; refusing to reuse a path also
    # protects the source/snapshot from being clobbered by the drill.
    try:
        source_db = source.database_path.resolve()
    except AttributeError:
        source_db = Path(source).resolve()
    if rebuilt_db_path.exists():
        diffs.append(
            f"rebuilt_db_already_exists: {rebuilt_db_path} (drill never wipes; pick a fresh path)"
        )
        return report()
    if rebuilt_db_path.resolve() in (source_db, snapshot_path.resolve()):
        diffs.append(f"rebuilt_db_collides_with_input: {rebuilt_db_path}")
        return report()

    if isinstance(source, StorageCatalogue):
        catalogue = source
    else:
        if not Path(source).is_file():
            diffs.append(f"source_db_missing: {source}")
            return report()
        catalogue = StorageCatalogue(Path(source))

    source_entries = catalogue.query()
    state["source_count"] = len(source_entries)
    state["source_ticker_rows"] = sum(len(e.tickers) for e in source_entries)
    state["uncovered"] = {
        "placement_decisions": len(catalogue.list_placement_decisions()),
        "archive_events": len(catalogue.list_archive_events()),
    }

    if mode == "export_then_rebuild":
        try:
            catalogue.export_snapshot(snapshot_path)
        except CatalogueError as exc:
            diffs.append(f"snapshot_export_refused: {exc}")
            return report()

    # Verify the snapshot payload itself before trusting the rebuild:
    # schema, internal hash over entries, and the count field.
    try:
        raw = snapshot_path.read_bytes()
        payload = json.loads(raw.decode("utf-8"))
    except (OSError, ValueError) as exc:
        diffs.append(f"snapshot_unreadable: {snapshot_path}: {exc}")
        return report()
    state["snapshot_file_sha256"] = hashlib.sha256(raw).hexdigest()
    if not isinstance(payload, dict) or payload.get("schema") != SNAPSHOT_SCHEMA:
        diffs.append(
            f"snapshot_schema_mismatch: {payload.get('schema') if isinstance(payload, dict) else type(payload).__name__}"
        )
        return report()
    raw_entries = payload.get("entries")
    expected = payload.get("snapshot_sha256")
    state["snapshot_sha256"] = expected if isinstance(expected, str) else None
    if not isinstance(raw_entries, list) or not isinstance(expected, str):
        diffs.append("snapshot_missing_entries_or_sha256")
        return report()
    actual = hashlib.sha256(_canonical(raw_entries)).hexdigest()
    if actual != expected:
        diffs.append(
            f"snapshot_sha256_mismatch: payload={expected} computed={actual} (tampered or corrupt snapshot)"
        )
        return report()
    if payload.get("count") != len(raw_entries):
        diffs.append(
            f"snapshot_count_mismatch: payload={payload.get('count')!r} entries={len(raw_entries)}"
        )
        return report()

    rebuilt = StorageCatalogue(rebuilt_db_path)
    try:
        state["import_outcome"] = rebuilt.import_snapshot(snapshot_path)
    except (CatalogueError, ValueError) as exc:
        diffs.append(f"snapshot_import_refused: {exc}")
        state["rebuilt_count"] = rebuilt.count()
        state["rebuilt_ticker_rows"] = sum(len(e.tickers) for e in rebuilt.query())
        return report()

    rebuilt_entries = rebuilt.query()
    state["rebuilt_count"] = len(rebuilt_entries)
    state["rebuilt_ticker_rows"] = sum(len(e.tickers) for e in rebuilt_entries)
    if len(source_entries) != len(rebuilt_entries):
        diffs.append(
            f"row_count_mismatch: source={len(source_entries)} rebuilt={len(rebuilt_entries)}"
        )

    def keyed(entries: list[CatalogueEntry]) -> dict[tuple[str, str], CatalogueEntry]:
        return {(e.sha256, e.version): e for e in entries}

    source_by_key, rebuilt_by_key = keyed(source_entries), keyed(rebuilt_entries)
    for sha, version in sorted(set(source_by_key) - set(rebuilt_by_key)):
        diffs.append(f"missing_in_rebuilt: sha256={sha} version={version}")
    for sha, version in sorted(set(rebuilt_by_key) - set(source_by_key)):
        diffs.append(f"extra_in_rebuilt: sha256={sha} version={version}")
    for sha, version in sorted(set(source_by_key) & set(rebuilt_by_key)):
        want = source_by_key[(sha, version)].to_dict()
        got = rebuilt_by_key[(sha, version)].to_dict()
        for field_name in sorted(set(want) | set(got)):
            if want.get(field_name) != got.get(field_name):
                diffs.append(
                    f"entry_mismatch: sha256={sha[:16]} version={version} field={field_name} "
                    f"source={want.get(field_name)!r} rebuilt={got.get(field_name)!r}"
                )

    # Query spot-checks: deterministic probes against both catalogues.
    ordered = sorted(source_entries, key=lambda e: (e.sha256, e.version))
    probes: list[tuple[str, dict[str, object]]] = []
    if ordered:
        first = ordered[0]
        probes.append(("by_sha256", {"sha256": first.sha256}))
        probes.append(("by_checksum_prefix", {"checksum_prefix": first.sha256[:8]}))
        probes.append(("by_dataset_name", {"dataset_name": first.dataset_name}))
        ticker_entry = next((e for e in ordered if e.tickers), None)
        if ticker_entry is not None:
            probes.append(("by_ticker", {"ticker": ticker_entry.tickers[0]}))
    for name, kwargs in probes:
        want_keys = {(e.sha256, e.version) for e in catalogue.query(**kwargs)}  # type: ignore[arg-type]
        got_keys = {(e.sha256, e.version) for e in rebuilt.query(**kwargs)}  # type: ignore[arg-type]
        ok = want_keys == got_keys
        spot_checks.append(
            {
                "name": name,
                "query": {k: str(v) for k, v in kwargs.items()},
                "source_count": len(want_keys),
                "rebuilt_count": len(got_keys),
                "ok": ok,
            }
        )
        if not ok:
            diffs.append(
                f"spot_check_mismatch: {name} source={sorted(want_keys)} rebuilt={sorted(got_keys)}"
            )
    return report()


def default_catalogue_path(state_root: Path | None = None) -> Path:
    """$ADVISORAI_STATE_DIR/catalogue.sqlite3, else <repo>/var/advisorai/…

    ``state_root`` overrides both (tests/evidence pass an explicit tmp path).
    """
    if state_root is not None:
        return Path(state_root) / "catalogue.sqlite3"
    env = os.environ.get("ADVISORAI_STATE_DIR")
    if env:
        return Path(env) / "catalogue.sqlite3"
    # src/advisorai/lake/catalogue.py -> repo root is parents[3]
    return Path(__file__).resolve().parents[3] / "var" / "advisorai" / "catalogue.sqlite3"


__all__ = [
    "DRILL_OUTCOMES",
    "PLACEMENT_TIERS",
    "SCHEMA",
    "SNAPSHOT_SCHEMA",
    "CatalogueEntry",
    "CatalogueError",
    "RebuildReport",
    "SnapshotDrillReport",
    "StorageCatalogue",
    "run_snapshot_drill",
    "default_catalogue_path",
    "entry_from_compaction_manifest",
    "entry_from_lake_manifest",
]
