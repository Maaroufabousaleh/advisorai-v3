"""Bounded retrieval cache (slice S10): cold ``get`` -> warm local cache.

On-demand retrieval of archived entries into a size-bounded local warm
cache. The cache sits above the existing ``ArchiveBackend`` port (S9):
it fetches with ``backend.get`` under the content-derived key
(``entries/<2-hex>/<sha256>``, :func:`archive_key_for_sha256`), verifies
the payload's SHA-256 (and catalogue size, when known) against the S3
catalogue entry *before* the bytes are cached or served, and admits the
verified copy into a local cache directory capped by ``max_bytes``
(``retrieval_cache:`` block of ``configs/storage.yaml``). The catalogue
remains the identity/truth source; the cache is a rebuildable local
copy, never a second store of record, and it works with any backend —
``LocalFilesystemBackend`` for tests/drills or the rclone-crypt backend
(unchanged) in production.

Hit/miss/integrity semantics:

* **Hit** — the cached file is re-hashed on every read. A match serves
  with no backend call, bumps LRU recency, and updates the catalogue's
  ``last_accessed_at`` (the S7 recency input) via
  :meth:`StorageCatalogue.record_access`.
* **Corrupt hit** — a cached copy whose re-hash (or size) no longer
  matches the catalogue is evicted and refetched *once* from the
  backend; if the refetched bytes still fail verification the read
  fails closed (nothing cached, nothing served).
* **Miss** — fetch, verify, admit. A payload that fails verification is
  never cached or served.

Eviction is LRU over admitted bytes with reader protection: a reader
holds a refcounted pin (:meth:`RetrievalCache.pin`, a context manager),
and eviction *never* removes a pinned entry — it skips pinned entries
and evicts the least-recently-used unpinned ones. If the cache is still
over cap after every evictable entry has gone (all remaining entries
pinned, or a single entry larger than the cap), the verified payload is
served anyway and the excess is reported as ``overage_bytes`` on the
result and in :meth:`RetrievalCache.stats` — in-use data is never
evicted to satisfy the budget, and admission is never refused for a
verified read. The just-admitted entry is exempt from its own
admission pass (it is most-recently-used by construction).

Qualification gate (mirrors S9): a provider not in
``qualified_providers`` is refused before any backend lookup or call —
COLD stays NOT QUALIFIED until the S13 fresh passing root exists. The
only way through is an explicit operator override
(``allow_unqualified_override`` on the config or per call), which is
recorded on the result (``unqualified_override_used``), logged loudly,
and must not be cited as qualification evidence. The qualification
policy may be supplied by an S9 ``TransferQueueConfig`` instance
(``qualification=``), which satisfies the same ``is_qualified`` /
``allow_unqualified_override`` surface, so retrieval and transfer share
one qualification decision.
"""

from __future__ import annotations

import hashlib
import logging
import os
import tempfile
import threading
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING

from advisorai.lake.archival import archive_key_for_sha256
from advisorai.resources.storage_budget import GIB, parse_size

if TYPE_CHECKING:
    from advisorai.lake.catalogue import CatalogueEntry, StorageCatalogue
    from advisorai.ports import ArchiveBackend

logger = logging.getLogger(__name__)

CACHE_SCHEMA = "advisorai.storage-retrieval-cache.v1"
CHUNK_BYTES = 1024 * 1024
_HEX = set("0123456789abcdef")


class RetrievalCacheError(RuntimeError):
    """Cache misuse/config failure (unknown entry/provider, bad input)."""


class UnqualifiedProviderError(RetrievalCacheError):
    """Provider is not qualified for retrieval (S9 gate; see module doc)."""


class RetrievalIntegrityError(RetrievalCacheError):
    """Fetched/cached bytes failed SHA-256 (or size) verification; fail-closed."""


def _provider_name(name: object) -> str:
    raw = name if isinstance(name, str) else getattr(name, "name", None)
    if not isinstance(raw, str) or not raw.strip():
        raise RetrievalCacheError("retrieval provider must be a non-blank name or named backend")
    return raw.strip().lower()


def _sha256_bytes(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(CHUNK_BYTES), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _fsync_dir(path: Path) -> None:
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


@dataclass(frozen=True, slots=True)
class RetrievalCacheConfig:
    """Cache bound + qualification policy (``retrieval_cache:`` block)."""

    max_bytes: int = 10 * GIB
    qualified_providers: tuple[str, ...] = ()
    allow_unqualified_override: bool = False

    def __post_init__(self) -> None:
        if isinstance(self.max_bytes, bool) or not isinstance(self.max_bytes, int):
            raise RetrievalCacheError("max_bytes must be an integer byte count")
        if self.max_bytes <= 0:
            raise RetrievalCacheError("max_bytes must be positive")
        names = tuple(_provider_name(p) for p in self.qualified_providers)
        if len(set(names)) != len(names):
            raise RetrievalCacheError("qualified provider names must be distinct")
        object.__setattr__(self, "qualified_providers", names)
        object.__setattr__(self, "allow_unqualified_override", bool(self.allow_unqualified_override))

    def is_qualified(self, provider: str) -> bool:
        return provider.strip().lower() in self.qualified_providers

    @classmethod
    def from_mapping(cls, payload: Mapping[str, object]) -> RetrievalCacheConfig:
        document: Mapping[str, object] = payload
        block = payload.get("retrieval_cache")
        if isinstance(block, Mapping):
            document = block
        allowed = {"max_bytes", "qualified_providers", "allow_unqualified_override"}
        unknown = set(document) - allowed
        if unknown:
            raise RetrievalCacheError(f"unknown retrieval_cache keys: {sorted(unknown)}")
        kwargs: dict[str, object] = {}
        if "max_bytes" in document:
            kwargs["max_bytes"] = parse_size(document["max_bytes"])  # type: ignore[arg-type]
        if "qualified_providers" in document:
            raw = document["qualified_providers"]
            if not isinstance(raw, Sequence) or isinstance(raw, str):
                raise RetrievalCacheError("qualified_providers must be a list of provider names")
            kwargs["qualified_providers"] = tuple(str(v) for v in raw)
        if "allow_unqualified_override" in document:
            kwargs["allow_unqualified_override"] = bool(document["allow_unqualified_override"])
        return cls(**kwargs)  # type: ignore[arg-type]

    @classmethod
    def from_yaml(cls, path: Path) -> RetrievalCacheConfig:
        import yaml

        payload = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
        if not isinstance(payload, Mapping):
            raise RetrievalCacheError(f"retrieval cache config {path} is not a mapping")
        return cls.from_mapping(payload)


@dataclass(frozen=True, slots=True)
class RetrievalResult:
    """One served retrieval: identity, cache disposition, and overage."""

    sha256: str
    version: str
    provider: str
    key: str
    path: Path
    size_bytes: int
    cache_hit: bool
    refetched: bool = False
    overage_bytes: int = 0
    evicted_sha256s: tuple[str, ...] = ()
    unqualified_override_used: bool = False
    accessed_at: str = ""


@dataclass(slots=True)
class _CachedRecord:
    sha256: str
    version: str
    provider: str
    key: str
    path: Path
    size_bytes: int
    last_access_seq: int
    pin_count: int = 0


class PinnedEntry:
    """Refcounted reader pin on one cached entry.

    Returned by :meth:`RetrievalCache.pin` already acquired (the entry
    is retrieved/verified first, then pinned). Use as a context manager
    or call :meth:`release` explicitly; release is idempotent and, once
    the last pin drops, the entry becomes evictable again and the cache
    trims any overage. ``path`` stays valid and ``read_bytes()`` re-reads
    the verified cached copy for the pin's lifetime.
    """

    def __init__(self, cache: RetrievalCache, result: RetrievalResult) -> None:
        self._cache = cache
        self.result = result
        self.sha256 = result.sha256
        self.version = result.version
        self.path = result.path
        self._released = False

    def read_bytes(self) -> bytes:
        if self._released:
            raise RetrievalCacheError(f"pinned entry {self.sha256} already released")
        return self.path.read_bytes()

    def release(self) -> None:
        if self._released:
            return
        self._released = True
        self._cache._release_pin(self.sha256)

    def __enter__(self) -> PinnedEntry:
        return self

    def __exit__(self, *exc: object) -> None:
        self.release()


class RetrievalCache:
    """Bounded warm cache over ``ArchiveBackend.get`` (serial, thread-safe).

    ``backends`` maps provider names to backends explicitly — there is
    no implicit/default provider. ``qualification`` defaults to
    ``config``; pass an S9 ``TransferQueueConfig`` to share the S9
    qualification decision with the transfer queue.
    """

    def __init__(
        self,
        root: Path,
        catalogue: StorageCatalogue,
        backends: Mapping[str, ArchiveBackend],
        *,
        config: RetrievalCacheConfig | None = None,
        qualification: object | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.catalogue = catalogue
        self.config = config or RetrievalCacheConfig()
        self._qualification = qualification if qualification is not None else self.config
        self._clock = clock or (lambda: datetime.now(UTC))
        self.backends: dict[str, ArchiveBackend] = {}
        for name, backend in backends.items():
            key = _provider_name(name)
            if key in self.backends:
                raise RetrievalCacheError(f"duplicate retrieval backend for provider {key!r}")
            self.backends[key] = backend
        self._entries: dict[str, _CachedRecord] = {}
        self._seq = 0
        self._lock = threading.RLock()

    # -- qualification ------------------------------------------------------

    def _is_qualified(self, provider: str) -> bool:
        fn = getattr(self._qualification, "is_qualified", None)
        return bool(fn(provider)) if callable(fn) else False

    def _override_allowed(self) -> bool:
        return bool(getattr(self._qualification, "allow_unqualified_override", False))

    def _require_provider(
        self, provider: str, override: bool | None
    ) -> tuple[str, ArchiveBackend, bool]:
        """S9 gate: qualification before backend lookup or any backend call."""
        name = _provider_name(provider)
        if self._is_qualified(name):
            backend = self.backends.get(name)
            if backend is None:
                raise RetrievalCacheError(f"no ArchiveBackend registered for provider {name!r}")
            return name, backend, False
        allow = self._override_allowed() if override is None else bool(override)
        if not allow:
            raise UnqualifiedProviderError(
                f"REFUSED: provider {name!r} is not qualified for retrieval "
                "(COLD NOT QUALIFIED until S13); qualify the provider or pass "
                "allow_unqualified_override=True explicitly"
            )
        backend = self.backends.get(name)
        if backend is None:
            raise RetrievalCacheError(f"no ArchiveBackend registered for provider {name!r}")
        logger.warning(
            "OVERRIDE: retrieval from UNQUALIFIED provider %r under explicit "
            "operator override (COLD NOT QUALIFIED)",
            name,
        )
        return name, backend, True

    # -- catalogue -----------------------------------------------------------

    def _catalogue_entry(self, sha256: str, version: str) -> CatalogueEntry:
        rows = self.catalogue.query(sha256=sha256, version=version)
        if not rows:
            raise RetrievalCacheError(
                f"no catalogue entry for sha256={sha256} version={version!r}; refusing retrieval"
            )
        return rows[0]

    def _record_access(self, sha256: str, version: str) -> str:
        stamp = self._clock().astimezone(UTC).isoformat()
        self.catalogue.record_access(sha256, version, accessed_at=stamp)
        return stamp

    # -- cache bookkeeping ---------------------------------------------------

    def _path_for(self, sha256: str) -> Path:
        return self.root / f"{sha256}.cache"

    def _total_bytes(self) -> int:
        return sum(r.size_bytes for r in self._entries.values())

    def _next_seq(self) -> int:
        self._seq += 1
        return self._seq

    def _evict_record(self, record: _CachedRecord) -> None:
        del self._entries[record.sha256]
        record.path.unlink(missing_ok=True)

    def _evict_to_cap(self, *, exempt_sha256: str | None = None) -> tuple[str, ...]:
        """Evict LRU unpinned entries until within cap (or nothing evictable).

        Pinned entries are never removed. The just-admitted entry is
        exempt from its own admission pass, so a still-over-cap cache
        (all pinned, or one oversized entry) is reported as overage by
        the caller rather than evicting in-use data.
        """
        evicted: list[str] = []
        while self._total_bytes() > self.config.max_bytes:
            candidates = [
                r
                for r in self._entries.values()
                if r.pin_count == 0 and r.sha256 != exempt_sha256
            ]
            if not candidates:
                break
            oldest = min(candidates, key=lambda r: r.last_access_seq)
            evicted.append(oldest.sha256)
            self._evict_record(oldest)
        return tuple(evicted)

    def _admit(
        self,
        entry: CatalogueEntry,
        provider: str,
        key: str,
        payload: bytes,
    ) -> _CachedRecord:
        """Write verified bytes atomically and index the record (no eviction)."""
        path = self._path_for(entry.sha256)
        fd, tmp_name = tempfile.mkstemp(dir=self.root, prefix=".tmp-", suffix=".partial")
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(payload)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp_name, path)
        except BaseException:
            Path(tmp_name).unlink(missing_ok=True)
            raise
        _fsync_dir(self.root)
        existing = self._entries.get(entry.sha256)
        record = _CachedRecord(
            sha256=entry.sha256,
            version=entry.version,
            provider=provider,
            key=key,
            path=path,
            size_bytes=len(payload),
            last_access_seq=self._next_seq(),
            pin_count=existing.pin_count if existing else 0,
        )
        self._entries[entry.sha256] = record
        return record

    # -- retrieval -------------------------------------------------------------

    def get(
        self,
        sha256: str,
        provider: str,
        *,
        version: str = "v1",
        allow_unqualified_override: bool | None = None,
    ) -> RetrievalResult:
        """Retrieve one archived entry into the cache and return its result.

        The catalogue entry for ``(sha256, version)`` is the identity:
        unknown entries are refused with no backend call.
        """
        digest = sha256.lower() if isinstance(sha256, str) else ""
        if len(digest) != 64 or any(c not in _HEX for c in digest):
            raise RetrievalCacheError("retrieval requires a 64-hex SHA-256 digest")
        if not isinstance(version, str) or not version.strip():
            raise RetrievalCacheError("retrieval version must be non-empty")
        with self._lock:
            return self._get_locked(digest, provider, version, allow_unqualified_override)

    def _get_locked(
        self, digest: str, provider: str, version: str, override: bool | None
    ) -> RetrievalResult:
        entry = self._catalogue_entry(digest, version)
        name, backend, override_used = self._require_provider(provider, override)
        key = archive_key_for_sha256(entry.sha256)

        record = self._entries.get(digest)
        if record is not None:
            if self._hit_intact(record, entry):
                record.last_access_seq = self._next_seq()
                record.version = entry.version
                accessed_at = self._record_access(entry.sha256, entry.version)
                return RetrievalResult(
                    sha256=entry.sha256,
                    version=entry.version,
                    provider=record.provider,
                    key=record.key,
                    path=record.path,
                    size_bytes=record.size_bytes,
                    cache_hit=True,
                    overage_bytes=max(0, self._total_bytes() - self.config.max_bytes),
                    unqualified_override_used=override_used,
                    accessed_at=accessed_at,
                )
            # Corrupt (or vanished) cached copy: evict and refetch once.
            if record.pin_count > 0:
                # Never evict/pull bytes out from under an active reader.
                raise RetrievalIntegrityError(
                    f"cached copy for {digest} failed verification while pinned; "
                    "refusing to evict in-use entry"
                )
            self._evict_record(record)
            return self._fetch_admit(entry, name, backend, key, refetched=True, override_used=override_used)
        return self._fetch_admit(entry, name, backend, key, refetched=False, override_used=override_used)

    def _hit_intact(self, record: _CachedRecord, entry: CatalogueEntry) -> bool:
        """Re-hash the cached copy; a hit is served only if it verifies."""
        if not record.path.is_file():
            return False
        if entry.size_bytes > 0 and record.path.stat().st_size != entry.size_bytes:
            return False
        return _sha256_file(record.path) == entry.sha256

    def _fetch_admit(
        self,
        entry: CatalogueEntry,
        provider: str,
        backend: ArchiveBackend,
        key: str,
        *,
        refetched: bool,
        override_used: bool,
    ) -> RetrievalResult:
        try:
            payload = backend.get(key)
        except RetrievalCacheError:
            raise
        except Exception as exc:
            raise RetrievalCacheError(
                f"backend get failed for provider {provider!r} key {key!r}: {type(exc).__name__}"
            ) from exc
        if not isinstance(payload, (bytes, bytearray, memoryview)):
            raise RetrievalIntegrityError(
                f"backend for provider {provider!r} returned non-bytes for key {key!r}"
            )
        data = bytes(payload)
        if entry.size_bytes > 0 and len(data) != entry.size_bytes:
            raise RetrievalIntegrityError(
                f"fetched payload for {entry.sha256} is {len(data)} bytes, "
                f"catalogue records {entry.size_bytes}; refusing to serve"
            )
        if _sha256_bytes(data) != entry.sha256:
            raise RetrievalIntegrityError(
                f"fetched payload SHA-256 does not match catalogue entry {entry.sha256} "
                f"(provider {provider!r}); refusing to cache or serve"
            )
        record = self._admit(entry, provider, key, data)
        evicted = self._evict_to_cap(exempt_sha256=record.sha256)
        accessed_at = self._record_access(entry.sha256, entry.version)
        return RetrievalResult(
            sha256=entry.sha256,
            version=entry.version,
            provider=provider,
            key=key,
            path=record.path,
            size_bytes=record.size_bytes,
            cache_hit=False,
            refetched=refetched,
            overage_bytes=max(0, self._total_bytes() - self.config.max_bytes),
            evicted_sha256s=evicted,
            unqualified_override_used=override_used,
            accessed_at=accessed_at,
        )

    # -- pinning -----------------------------------------------------------------

    def pin(
        self,
        sha256: str,
        provider: str,
        *,
        version: str = "v1",
        allow_unqualified_override: bool | None = None,
    ) -> PinnedEntry:
        """Retrieve (or hit) an entry and pin it against eviction.

        The pin is acquired before this returns, so eviction triggered
        by concurrent/overlapping retrievals skips the entry until the
        returned handle is released (context-manager exit or
        :meth:`PinnedEntry.release`). Nested pins refcount.
        """
        result = self.get(
            sha256, provider, version=version, allow_unqualified_override=allow_unqualified_override
        )
        with self._lock:
            record = self._entries.get(result.sha256)
            if record is None:  # pragma: no cover - get just admitted it
                raise RetrievalCacheError(f"cached entry {result.sha256} vanished before pin")
            record.pin_count += 1
        return PinnedEntry(self, result)

    def _release_pin(self, sha256: str) -> None:
        with self._lock:
            record = self._entries.get(sha256)
            if record is None or record.pin_count == 0:
                return
            record.pin_count -= 1
            if record.pin_count == 0:
                # Newly evictable: trim any overage the pin was holding open.
                self._evict_to_cap()

    def pin_count(self, sha256: str) -> int:
        with self._lock:
            record = self._entries.get(sha256.lower())
            return record.pin_count if record else 0

    # -- inspection ---------------------------------------------------------------

    def cached_sha256s(self) -> tuple[str, ...]:
        """Cached digests, least-recently-used first."""
        with self._lock:
            ordered = sorted(self._entries.values(), key=lambda r: r.last_access_seq)
            return tuple(r.sha256 for r in ordered)

    def stats(self) -> dict[str, object]:
        """Point-in-time cache accounting, including any overage."""
        with self._lock:
            total = self._total_bytes()
            ordered = sorted(self._entries.values(), key=lambda r: r.last_access_seq)
            return {
                "schema": CACHE_SCHEMA,
                "max_bytes": self.config.max_bytes,
                "cached_bytes": total,
                "overage_bytes": max(0, total - self.config.max_bytes),
                "entry_count": len(ordered),
                "pinned": {r.sha256: r.pin_count for r in ordered if r.pin_count > 0},
                "entries": [
                    {
                        "sha256": r.sha256,
                        "version": r.version,
                        "provider": r.provider,
                        "key": r.key,
                        "size_bytes": r.size_bytes,
                        "pin_count": r.pin_count,
                    }
                    for r in ordered
                ],
            }


__all__ = [
    "CACHE_SCHEMA",
    "PinnedEntry",
    "RetrievalCache",
    "RetrievalCacheConfig",
    "RetrievalCacheError",
    "RetrievalIntegrityError",
    "RetrievalResult",
    "UnqualifiedProviderError",
]
