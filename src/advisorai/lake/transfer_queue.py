"""Durable archival transfer queue (slice S9): S8 jobs -> ArchiveBackend.

The queue consumes ``TransferJob`` manifests from the S8 archival planner
and executes them serially (concurrency 1, by design) against an explicit
``{provider_name: ArchiveBackend}`` mapping. Per entry it reads the source
payload, checks its SHA-256 against the catalogue hash *before* any
upload, ``put``\\ s it under the content-derived archive key, then verifies
post-upload integrity by re-reading the object through the backend and
re-hashing it against the catalogue SHA-256 (a backend whose ``verify``
lies still fails). Only after that verification does the queue record a
*verified* ``archive_events`` row in the catalogue — the row the S8
planner treats as "archived on this provider".

Durability/resume: queue-local SQLite tables (``transfer_jobs`` /
``transfer_entries`` / ``transfer_log``, additive, WAL + FULL sync like
the catalogue) persist per-job/per-entry status, attempt counts, errors,
and log lines (including qualification refusals and overrides). A restart
mid-job resumes unfinished entries; entries already verified — in the
queue table or in the catalogue's archive events — are skipped with no
duplicate ``put``. An entry interrupted mid-upload is simply re-put under
the same content-addressed key (idempotent: same key, same hash).

Retry: a failed entry (backend error, verify mismatch, source hash
mismatch, catalogue recording failure) is retried with exponential
backoff plus jitter — ``min(max_delay, base * 2**(attempt-1))`` plus a
jitter term capped at 25% of that step, the ``free_route`` shape — up to
``max_attempts`` total attempts persisted across restarts, then the entry
(and a job containing it) dead-letters. ``BaseException``\\ s (kill/cancel
signals) propagate immediately, leaving the in-flight entry unfinished
for the next run.

Cooperative cancellation: a per-run ``threading.Event`` and/or the
persisted ``request_cancel`` flag stop the run between entries (and
between attempts); unfinished entries stay queued and the job is
resumable by a later explicit run.

Qualification gate (COLD stays NOT QUALIFIED): the queue refuses to run
a job whose provider is not in ``qualified_providers`` — recorded as
``blocked_unqualified`` with a warning log line and zero backend calls —
unless the operator passes an explicit override
(``allow_unqualified_override=True`` on the config or the run call), in
which case a loud ``OVERRIDE`` warning is persisted to the job log before
any transfer. There is no implicit qualification for any backend,
local or remote; wiring for the real rclone providers is
:func:`build_rclone_backends`, deliberately unqualified by default until
the S13 fresh passing root exists. No real transfer runs in this slice's
tests or evidence (synthetic + local filesystem only).
"""

from __future__ import annotations

import hashlib
import random
import sqlite3
import subprocess
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING

from advisorai.lake.archival import TransferJob, archive_key_for_sha256

if TYPE_CHECKING:
    from advisorai.archive.rclone import RcloneArchiveConfig, RcloneCryptBackend
    from advisorai.lake.catalogue import StorageCatalogue
    from advisorai.ports import ArchiveBackend

QUEUE_SCHEMA = "advisorai.storage-transfer-queue.v1"

JOB_QUEUED = "queued"
JOB_RUNNING = "running"
JOB_DONE = "done"
JOB_DEAD_LETTER = "dead_letter"
JOB_CANCELLED = "cancelled"
JOB_BLOCKED_UNQUALIFIED = "blocked_unqualified"
JOB_FAILED = "failed"

ENTRY_QUEUED = "queued"
ENTRY_UPLOADING = "uploading"
ENTRY_VERIFYING = "verifying"
ENTRY_DONE = "done"
ENTRY_FAILED = "failed"
ENTRY_DEAD_LETTER = "dead_letter"

_HEX = set("0123456789abcdef")


class TransferQueueError(RuntimeError):
    """Queue misuse/config failure (unknown job, busy queue, bad input)."""


class _EntryFailure(RuntimeError):
    """One entry attempt failed in a retryable, recordable way."""


def _provider_name(name: object) -> str:
    raw = name if isinstance(name, str) else getattr(name, "name", None)
    if not isinstance(raw, str) or not raw.strip():
        raise TransferQueueError("archive provider must be a non-blank name or named backend")
    return raw.strip().lower()


def _now_iso(clock: Callable[[], datetime]) -> str:
    return clock().astimezone(UTC).isoformat()


def _parse_dt(value: object) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None or dt.utcoffset() is None:
        dt = dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


@dataclass(frozen=True, slots=True)
class TransferQueueConfig:
    """Retry/qualification policy (``transfer_queue:`` block of storage.yaml)."""

    max_attempts: int = 3
    base_delay_seconds: float = 1.0
    max_delay_seconds: float = 60.0
    qualified_providers: tuple[str, ...] = ()
    allow_unqualified_override: bool = False

    def __post_init__(self) -> None:
        if isinstance(self.max_attempts, bool) or self.max_attempts < 1:
            raise TransferQueueError("max_attempts must be at least 1")
        for field_name in ("base_delay_seconds", "max_delay_seconds"):
            value = getattr(self, field_name)
            if isinstance(value, bool) or not isinstance(value, (int, float)) or value < 0:
                raise TransferQueueError(f"{field_name} must be a non-negative number")
            object.__setattr__(self, field_name, float(value))
        names = tuple(_provider_name(p) for p in self.qualified_providers)
        if len(set(names)) != len(names):
            raise TransferQueueError("qualified provider names must be distinct")
        object.__setattr__(self, "qualified_providers", names)
        object.__setattr__(self, "allow_unqualified_override", bool(self.allow_unqualified_override))

    def is_qualified(self, provider: str) -> bool:
        return provider.strip().lower() in self.qualified_providers

    @classmethod
    def from_mapping(cls, payload: Mapping[str, object]) -> TransferQueueConfig:
        document: Mapping[str, object] = payload
        block = payload.get("transfer_queue")
        if isinstance(block, Mapping):
            document = block
        allowed = {
            "max_attempts",
            "base_delay_seconds",
            "max_delay_seconds",
            "qualified_providers",
            "allow_unqualified_override",
        }
        unknown = set(document) - allowed
        if unknown:
            raise TransferQueueError(f"unknown transfer_queue keys: {sorted(unknown)}")
        kwargs: dict[str, object] = {}
        if "max_attempts" in document:
            kwargs["max_attempts"] = int(document["max_attempts"])  # type: ignore[arg-type]
        for key in ("base_delay_seconds", "max_delay_seconds"):
            if key in document:
                kwargs[key] = float(document[key])  # type: ignore[arg-type]
        if "qualified_providers" in document:
            raw = document["qualified_providers"]
            if not isinstance(raw, Sequence) or isinstance(raw, str):
                raise TransferQueueError("qualified_providers must be a list of provider names")
            kwargs["qualified_providers"] = tuple(str(v) for v in raw)
        if "allow_unqualified_override" in document:
            kwargs["allow_unqualified_override"] = bool(document["allow_unqualified_override"])
        return cls(**kwargs)  # type: ignore[arg-type]

    @classmethod
    def from_yaml(cls, path: Path) -> TransferQueueConfig:
        import yaml

        payload = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
        if not isinstance(payload, Mapping):
            raise TransferQueueError(f"transfer queue config {path} is not a mapping")
        return cls.from_mapping(payload)

    def backoff_delay(
        self, *, attempts_used: int, jitter: Callable[[float], float]
    ) -> float:
        """Exponential step plus jitter, free_route shape (jitter ≤ 25%)."""
        step = min(
            self.max_delay_seconds,
            self.base_delay_seconds * (2 ** max(0, attempts_used - 1)),
        )
        return step + max(0.0, float(jitter(step * 0.25)))


def build_rclone_backends(
    config: RcloneArchiveConfig,
    *,
    runner=subprocess.run,
    timeout_seconds: float | None = None,
) -> dict[str, RcloneCryptBackend]:
    """Explicit provider-config wiring for the real rclone-crypt backend.

    Returns one ``RcloneCryptBackend`` per configured provider pair. This
    wiring grants no qualification: the returned providers stay refused by
    the queue until listed in ``qualified_providers`` or run under the
    explicit override (COLD NOT QUALIFIED until S13).
    """
    return {
        provider.name: config.backend(
            provider.name, runner=runner, timeout_seconds=timeout_seconds
        )
        for provider in config.providers
    }


class TransferQueue:
    """Serial durable executor for S8 ``TransferJob`` manifests."""

    def __init__(
        self,
        database_path: Path,
        *,
        catalogue: StorageCatalogue | None = None,
        backends: Mapping[str, ArchiveBackend] | None = None,
        config: TransferQueueConfig | None = None,
        sleeper: Callable[[float], None] = time.sleep,
        clock: Callable[[], datetime] | None = None,
        jitter: Callable[[float], float] | None = None,
        rng: random.Random | None = None,
    ) -> None:
        self.database_path = Path(database_path)
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        self.catalogue = catalogue
        self.config = config or TransferQueueConfig()
        self._sleeper = sleeper
        self._clock = clock or (lambda: datetime.now(UTC))
        _rng = rng or random.Random()
        self._jitter = jitter or (lambda cap: _rng.uniform(0.0, cap))
        self._lock = threading.Lock()
        self.backends: dict[str, ArchiveBackend] = {}
        for key, backend in (backends or {}).items():
            name = _provider_name(key)
            if _provider_name(getattr(backend, "name", None)) != name:
                raise TransferQueueError(
                    f"backend registered as {name!r} reports a different name"
                )
            if name in self.backends:
                raise TransferQueueError(f"duplicate archive backend for provider {name!r}")
            self.backends[name] = backend
        self._initialize()

    # -- storage plumbing ---------------------------------------------------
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
                CREATE TABLE IF NOT EXISTS transfer_jobs (
                    job_id TEXT PRIMARY KEY,
                    provider TEXT NOT NULL,
                    status TEXT NOT NULL,
                    total_bytes INTEGER NOT NULL DEFAULT 0,
                    oversize_singleton INTEGER NOT NULL DEFAULT 0,
                    entry_count INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    started_at TEXT,
                    finished_at TEXT,
                    cancel_requested INTEGER NOT NULL DEFAULT 0,
                    last_error TEXT
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS transfer_entries (
                    job_id TEXT NOT NULL REFERENCES transfer_jobs(job_id),
                    seq INTEGER NOT NULL,
                    sha256 TEXT NOT NULL,
                    version TEXT NOT NULL,
                    archive_key TEXT NOT NULL,
                    source_path TEXT,
                    size_bytes INTEGER NOT NULL DEFAULT 0,
                    status TEXT NOT NULL,
                    attempts INTEGER NOT NULL DEFAULT 0,
                    last_error TEXT,
                    next_attempt_at TEXT,
                    verified_at TEXT,
                    PRIMARY KEY (job_id, seq),
                    UNIQUE (job_id, sha256, version)
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS transfer_log (
                    log_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    job_id TEXT NOT NULL REFERENCES transfer_jobs(job_id),
                    sha256 TEXT,
                    version TEXT,
                    level TEXT NOT NULL,
                    message TEXT NOT NULL,
                    created_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_xfer_log_job ON transfer_log(job_id, log_id)"
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_xfer_entries_job "
                "ON transfer_entries(job_id, seq)"
            )

    def _log(
        self,
        conn: sqlite3.Connection,
        job_id: str,
        level: str,
        message: str,
        *,
        sha256: str | None = None,
        version: str | None = None,
    ) -> None:
        conn.execute(
            "INSERT INTO transfer_log (job_id, sha256, version, level, message, created_at)"
            " VALUES (?,?,?,?,?,?)",
            (job_id, sha256, version, level, message, _now_iso(self._clock)),
        )

    # -- enqueue --------------------------------------------------------------
    def enqueue(self, job: TransferJob) -> str:
        """Persist a job idempotently (same job_id re-enqueue is a no-op)."""
        provider = _provider_name(job.provider)
        if not job.entries:
            raise TransferQueueError("transfer job must contain at least one entry")
        seen: set[tuple[str, str]] = set()
        for item in job.entries:
            digest = item.sha256.lower()
            if len(digest) != 64 or any(c not in _HEX for c in digest):
                raise TransferQueueError("transfer entry sha256 must be 64-hex")
            expected = archive_key_for_sha256(digest)
            if item.archive_key != expected:
                raise TransferQueueError(
                    f"archive key {item.archive_key!r} does not match content key {expected!r}"
                )
            identity = (digest, item.version)
            if identity in seen:
                raise TransferQueueError(f"duplicate transfer entry in job: {identity}")
            seen.add(identity)
        stamp = _now_iso(self._clock)
        with self._connect() as conn:
            existing = conn.execute(
                "SELECT job_id FROM transfer_jobs WHERE job_id=?", (job.job_id,)
            ).fetchone()
            if existing is not None:
                return job.job_id
            conn.execute(
                "INSERT INTO transfer_jobs (job_id, provider, status, total_bytes,"
                " oversize_singleton, entry_count, created_at, updated_at)"
                " VALUES (?,?,?,?,?,?,?,?)",
                (
                    job.job_id,
                    provider,
                    JOB_QUEUED,
                    int(job.total_bytes),
                    1 if job.oversize_singleton else 0,
                    len(job.entries),
                    stamp,
                    stamp,
                ),
            )
            for seq, item in enumerate(job.entries):
                conn.execute(
                    "INSERT INTO transfer_entries (job_id, seq, sha256, version,"
                    " archive_key, source_path, size_bytes, status)"
                    " VALUES (?,?,?,?,?,?,?,?)",
                    (
                        job.job_id,
                        seq,
                        item.sha256.lower(),
                        item.version,
                        item.archive_key,
                        item.source_path,
                        int(item.size_bytes),
                        ENTRY_QUEUED,
                    ),
                )
            self._log(conn, job.job_id, "INFO", f"enqueued {len(job.entries)} entries for {provider}")
        return job.job_id

    def enqueue_plan(self, plan: object) -> tuple[str, ...]:
        """Enqueue every job of an S8 ``ArchivalPlan`` (serial, in plan order)."""
        jobs = getattr(plan, "jobs", None)
        if jobs is None:
            raise TransferQueueError("plan object carries no transfer jobs")
        return tuple(self.enqueue(job) for job in jobs)

    # -- status -----------------------------------------------------------------
    def get_job(self, job_id: str) -> dict[str, object]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM transfer_jobs WHERE job_id=?", (job_id,)
            ).fetchone()
            if row is None:
                raise TransferQueueError(f"unknown transfer job: {job_id}")
            entries = [
                dict(r)
                for r in conn.execute(
                    "SELECT seq, sha256, version, archive_key, source_path, size_bytes,"
                    " status, attempts, last_error, next_attempt_at, verified_at"
                    " FROM transfer_entries WHERE job_id=? ORDER BY seq",
                    (job_id,),
                ).fetchall()
            ]
            log = [
                {
                    "level": r["level"],
                    "message": r["message"],
                    "sha256": r["sha256"],
                    "version": r["version"],
                    "created_at": r["created_at"],
                }
                for r in conn.execute(
                    "SELECT * FROM transfer_log WHERE job_id=? ORDER BY log_id", (job_id,)
                ).fetchall()
            ]
        result: dict[str, object] = {
            "schema": QUEUE_SCHEMA,
            "job_id": row["job_id"],
            "provider": row["provider"],
            "status": row["status"],
            "total_bytes": row["total_bytes"],
            "oversize_singleton": bool(row["oversize_singleton"]),
            "entry_count": row["entry_count"],
            "done_count": sum(1 for e in entries if e["status"] == ENTRY_DONE),
            "dead_letter_count": sum(
                1 for e in entries if e["status"] == ENTRY_DEAD_LETTER
            ),
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
            "started_at": row["started_at"],
            "finished_at": row["finished_at"],
            "cancel_requested": bool(row["cancel_requested"]),
            "last_error": row["last_error"],
            "entries": entries,
            "log": log,
        }
        return result

    def list_jobs(self, *, status: str | None = None) -> list[dict[str, object]]:
        with self._connect() as conn:
            if status is None:
                rows = conn.execute(
                    "SELECT job_id FROM transfer_jobs ORDER BY created_at, job_id"
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT job_id FROM transfer_jobs WHERE status=? ORDER BY created_at, job_id",
                    (status,),
                ).fetchall()
        return [self.get_job(r["job_id"]) for r in rows]

    def request_cancel(self, job_id: str) -> None:
        """Persist a cooperative-cancel request honored between entries."""
        stamp = _now_iso(self._clock)
        with self._connect() as conn:
            cur = conn.execute(
                "UPDATE transfer_jobs SET cancel_requested=1, updated_at=? WHERE job_id=?",
                (stamp, job_id),
            )
            if cur.rowcount == 0:
                raise TransferQueueError(f"unknown transfer job: {job_id}")
            self._log(conn, job_id, "WARNING", "cancellation requested by operator")

    # -- execution ---------------------------------------------------------------
    def run_job(
        self,
        job_id: str,
        *,
        cancel_event: threading.Event | None = None,
        allow_unqualified_override: bool | None = None,
    ) -> dict[str, object]:
        """Execute/resume one job serially. Returns the persisted job record."""
        if not self._lock.acquire(blocking=False):
            raise TransferQueueError("transfer queue already running (concurrency 1)")
        try:
            return self._run_job_locked(
                job_id, cancel_event=cancel_event, override=allow_unqualified_override
            )
        finally:
            self._lock.release()

    def run_pending(
        self,
        *,
        limit: int | None = None,
        cancel_event: threading.Event | None = None,
        allow_unqualified_override: bool | None = None,
    ) -> list[dict[str, object]]:
        """Run queued/cancelled jobs oldest-first (serial), honoring backoff due times.

        Blocked-unqualified jobs are *not* picked up here: they need an
        explicit ``run_job`` (with the override, if intended) so the loud
        warning path is never taken implicitly by a background sweep.
        """
        if limit is not None and limit < 0:
            raise TransferQueueError("limit must be non-negative")
        if not self._lock.acquire(blocking=False):
            raise TransferQueueError("transfer queue already running (concurrency 1)")
        try:
            with self._connect() as conn:
                rows = conn.execute(
                    "SELECT job_id FROM transfer_jobs WHERE status IN (?,?)"
                    " ORDER BY created_at, job_id",
                    (JOB_QUEUED, JOB_CANCELLED),
                ).fetchall()
            results: list[dict[str, object]] = []
            for row in rows:
                if limit is not None and len(results) >= limit:
                    break
                if cancel_event is not None and cancel_event.is_set():
                    break
                if not self._job_due(row["job_id"]):
                    continue
                results.append(
                    self._run_job_locked(
                        row["job_id"], cancel_event=cancel_event, override=allow_unqualified_override
                    )
                )
            return results
        finally:
            self._lock.release()

    def _job_due(self, job_id: str) -> bool:
        now = self._clock().astimezone(UTC)
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT next_attempt_at FROM transfer_entries"
                " WHERE job_id=? AND status NOT IN (?,?)",
                (job_id, ENTRY_DONE, ENTRY_DEAD_LETTER),
            ).fetchall()
        for row in rows:
            due = _parse_dt(row["next_attempt_at"])
            if due is not None and due > now:
                return False
        return True

    def _already_verified(self, provider: str, sha256: str, version: str, key: str) -> bool:
        if self.catalogue is None:
            return False
        events = self.catalogue.list_archive_events(
            sha256=sha256, version=version, provider=provider, verified_only=True
        )
        return any(
            e.get("archived_sha256") == sha256 and e.get("archive_key") == key
            for e in events
        )

    def _cancelled(self, conn: sqlite3.Connection, job_id: str, event: threading.Event | None) -> bool:
        if event is not None and event.is_set():
            return True
        row = conn.execute(
            "SELECT cancel_requested FROM transfer_jobs WHERE job_id=?", (job_id,)
        ).fetchone()
        return bool(row and row["cancel_requested"])

    def _set_job(
        self,
        conn: sqlite3.Connection,
        job_id: str,
        status: str,
        *,
        started: bool = False,
        finished: bool = False,
        last_error: str | None = None,
        clear_cancel: bool = False,
    ) -> None:
        stamp = _now_iso(self._clock)
        conn.execute(
            "UPDATE transfer_jobs SET status=?, updated_at=?"
            + (", started_at=?" if started else "")
            + (", finished_at=?" if finished else "")
            + (", cancel_requested=0" if clear_cancel else "")
            + (", last_error=?" if last_error is not None else "")
            + " WHERE job_id=?",
            tuple(
                [status, stamp]
                + ([stamp] if started else [])
                + ([stamp] if finished else [])
                + ([last_error] if last_error is not None else [])
                + [job_id]
            ),
        )

    def _run_job_locked(
        self,
        job_id: str,
        *,
        cancel_event: threading.Event | None,
        override: bool | None,
    ) -> dict[str, object]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM transfer_jobs WHERE job_id=?", (job_id,)
            ).fetchone()
            if row is None:
                raise TransferQueueError(f"unknown transfer job: {job_id}")
            provider = row["provider"]
            entries = conn.execute(
                "SELECT * FROM transfer_entries WHERE job_id=? ORDER BY seq", (job_id,)
            ).fetchall()

        # Qualification gate first: refuse (or loudly override) before any
        # backend is even looked up, let alone invoked.
        allow_override = self.config.allow_unqualified_override if override is None else override
        if not self.config.is_qualified(provider):
            with self._connect() as conn:
                if not allow_override:
                    self._set_job(conn, job_id, JOB_BLOCKED_UNQUALIFIED)
                    self._log(
                        conn,
                        job_id,
                        "WARNING",
                        f"REFUSED: provider {provider!r} is not qualified for archival"
                        " (COLD NOT QUALIFIED); no transfer attempted. Qualify the"
                        " provider or pass allow_unqualified_override=True explicitly.",
                    )
                else:
                    self._log(
                        conn,
                        job_id,
                        "WARNING",
                        f"OVERRIDE: running job against UNQUALIFIED provider {provider!r}"
                        " under explicit operator override (COLD NOT QUALIFIED);"
                        " this run is recorded and must not be cited as qualification evidence.",
                    )
                    self._set_job(conn, job_id, JOB_RUNNING, started=True, clear_cancel=False)
            if not allow_override:
                return self.get_job(job_id)

        backend = self.backends.get(provider)
        if backend is None:
            message = f"no ArchiveBackend registered for provider {provider!r}"
            with self._connect() as conn:
                self._set_job(conn, job_id, JOB_FAILED, finished=True, last_error=message)
                self._log(conn, job_id, "ERROR", message)
            raise TransferQueueError(message)

        cancelled = False
        with self._connect() as conn:
            self._set_job(conn, job_id, JOB_RUNNING, started=True)

        for entry in entries:
            if entry["status"] == ENTRY_DONE:
                continue
            sha256 = entry["sha256"]
            version = entry["version"]
            key = entry["archive_key"]
            with self._connect() as conn:
                if self._cancelled(conn, job_id, cancel_event):
                    cancelled = True
                    self._set_job(conn, job_id, JOB_CANCELLED, clear_cancel=True)
                    self._log(conn, job_id, "WARNING", "run cancelled cooperatively; job resumable")
                    break
            if entry["status"] == ENTRY_DEAD_LETTER:
                continue
            # Resume-skip via catalogue events (source of truth), no duplicate put.
            if self._already_verified(provider, sha256, version, key):
                stamp = _now_iso(self._clock)
                with self._connect() as conn:
                    conn.execute(
                        "UPDATE transfer_entries SET status=?, verified_at=?,"
                        " next_attempt_at=NULL WHERE job_id=? AND seq=?",
                        (ENTRY_DONE, stamp, job_id, entry["seq"]),
                    )
                    self._log(
                        conn, job_id, "INFO",
                        "skip: already verified in catalogue archive events (no duplicate put)",
                        sha256=sha256, version=version,
                    )
                continue

            attempts = int(entry["attempts"])
            while attempts < self.config.max_attempts:
                with self._connect() as conn:
                    if self._cancelled(conn, job_id, cancel_event):
                        cancelled = True
                        self._set_job(conn, job_id, JOB_CANCELLED, clear_cancel=True)
                        self._log(
                            conn, job_id, "WARNING",
                            "run cancelled cooperatively; job resumable",
                            sha256=sha256, version=version,
                        )
                        break
                attempts += 1
                with self._connect() as conn:
                    conn.execute(
                        "UPDATE transfer_entries SET status=?, attempts=? WHERE job_id=? AND seq=?",
                        (ENTRY_UPLOADING, attempts, job_id, entry["seq"]),
                    )
                try:
                    self._put_and_verify(backend, provider, entry)
                except Exception as exc:  # per-entry failure -> backoff/dead-letter
                    # BaseExceptions (kill signals) are not caught: they
                    # propagate with the attempt persisted, resumable.
                    message = f"{type(exc).__name__}: {exc}"[:500]
                    if attempts >= self.config.max_attempts:
                        with self._connect() as conn:
                            conn.execute(
                                "UPDATE transfer_entries SET status=?, last_error=?,"
                                " next_attempt_at=NULL WHERE job_id=? AND seq=?",
                                (ENTRY_DEAD_LETTER, message, job_id, entry["seq"]),
                            )
                            self._log(
                                conn, job_id, "ERROR",
                                f"dead-letter after {attempts} attempts: {message}",
                                sha256=sha256, version=version,
                            )
                        break
                    delay = self.config.backoff_delay(
                        attempts_used=attempts, jitter=self._jitter
                    )
                    next_at = (self._clock().astimezone(UTC) + timedelta(seconds=delay)).isoformat()
                    with self._connect() as conn:
                        conn.execute(
                            "UPDATE transfer_entries SET status=?, last_error=?,"
                            " next_attempt_at=? WHERE job_id=? AND seq=?",
                            (ENTRY_FAILED, message, next_at, job_id, entry["seq"]),
                        )
                        self._log(
                            conn, job_id, "WARNING",
                            f"attempt {attempts} failed ({message}); retry in {delay:.3f}s",
                            sha256=sha256, version=version,
                        )
                    if delay > 0:
                        self._sleeper(delay)
                    continue
                stamp = _now_iso(self._clock)
                with self._connect() as conn:
                    conn.execute(
                        "UPDATE transfer_entries SET status=?, verified_at=?,"
                        " last_error=NULL, next_attempt_at=NULL WHERE job_id=? AND seq=?",
                        (ENTRY_DONE, stamp, job_id, entry["seq"]),
                    )
                    self._log(
                        conn, job_id, "INFO", f"verified after {attempts} attempt(s)",
                        sha256=sha256, version=version,
                    )
                break
            if cancelled:
                break

        if not cancelled:
            job = self.get_job(job_id)
            statuses = {e["status"] for e in job["entries"]}  # type: ignore[attr-defined]
            with self._connect() as conn:
                if statuses <= {ENTRY_DONE}:
                    self._set_job(conn, job_id, JOB_DONE, finished=True)
                elif ENTRY_DEAD_LETTER in statuses and statuses <= {
                    ENTRY_DONE, ENTRY_DEAD_LETTER
                }:
                    self._set_job(
                        conn, job_id, JOB_DEAD_LETTER, finished=True,
                        last_error="one or more entries dead-lettered",
                    )
                else:
                    self._set_job(conn, job_id, JOB_QUEUED, finished=True)
        return self.get_job(job_id)

    def _put_and_verify(self, backend: ArchiveBackend, provider: str, entry: sqlite3.Row) -> None:
        """One attempt: hash-check source, put, re-read + re-hash, record event."""
        sha256 = entry["sha256"]
        version = entry["version"]
        key = entry["archive_key"]
        source_path = entry["source_path"]
        if not source_path:
            raise _EntryFailure("missing source_path")
        try:
            payload = Path(source_path).read_bytes()
        except OSError as exc:
            raise _EntryFailure(f"source unreadable: {exc}") from exc
        if hashlib.sha256(payload).hexdigest() != sha256:
            raise _EntryFailure("source SHA-256 does not match catalogue sha256; refusing put")
        obj = backend.put(key, payload)
        with self._connect() as conn:
            conn.execute(
                "UPDATE transfer_entries SET status=? WHERE job_id=? AND seq=?",
                (ENTRY_VERIFYING, entry["job_id"], entry["seq"]),
            )
        if obj.key != key or obj.content_hash != sha256 or obj.size_bytes != len(payload):
            raise _EntryFailure("backend put returned a mismatched ArchiveObject")
        try:
            verified = backend.verify(obj)
        except Exception as exc:
            raise _EntryFailure(f"backend verify raised: {exc}") from exc
        if not verified:
            raise _EntryFailure("backend verify returned False")
        try:
            fetched = backend.get(key)
        except Exception as exc:
            raise _EntryFailure(f"post-upload re-read failed: {exc}") from exc
        if hashlib.sha256(fetched).hexdigest() != sha256:
            raise _EntryFailure("post-upload re-hash mismatch vs catalogue sha256")
        if self.catalogue is not None:
            created = self.catalogue.record_archive_event(
                sha256,
                version,
                provider=provider,
                archived_sha256=sha256,
                archive_key=key,
                verified=True,
            )
            if not created and not self._already_verified(provider, sha256, version, key):
                raise _EntryFailure(
                    "catalogue refused verified archive event (entry unknown to catalogue)"
                )


__all__ = [
    "ENTRY_DEAD_LETTER",
    "ENTRY_DONE",
    "ENTRY_FAILED",
    "ENTRY_QUEUED",
    "ENTRY_UPLOADING",
    "ENTRY_VERIFYING",
    "JOB_BLOCKED_UNQUALIFIED",
    "JOB_CANCELLED",
    "JOB_DEAD_LETTER",
    "JOB_DONE",
    "JOB_FAILED",
    "JOB_QUEUED",
    "JOB_RUNNING",
    "QUEUE_SCHEMA",
    "TransferQueue",
    "TransferQueueConfig",
    "TransferQueueError",
    "build_rclone_backends",
]
