"""S10 bounded retrieval cache tests (synthetic payloads + local FS only).

Covers: miss->verify->admit, hit with no backend call, catalogue
last_accessed_at update, verify-on-fetch refusal, corrupt-cache
evict+refetch-once (success and fail-closed), LRU eviction order,
pin protection (incl. nested refcounts), all-pinned/oversized overage
reporting, size-mismatch refusal, backend-failure wrapping, and the
S9 qualification gate (refusal, override, shared TransferQueueConfig,
real storage.yaml fail-closed defaults). No real transfer ever runs.
"""

from __future__ import annotations

import hashlib
from collections import Counter
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from advisorai.archive import LocalFilesystemBackend
from advisorai.lake import RetrievalCache
from advisorai.lake.archival import archive_key_for_sha256
from advisorai.lake.catalogue import CatalogueEntry, StorageCatalogue
from advisorai.lake.retrieval_cache import (
    RetrievalCacheConfig,
    RetrievalCacheError,
    RetrievalIntegrityError,
    UnqualifiedProviderError,
)
from advisorai.lake.transfer_queue import TransferQueueConfig
from advisorai.resources.storage_budget import GIB

REPO_ROOT = Path(__file__).resolve().parents[2]
PROVIDER = "local_a"


def _sha(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


class _CountingBackend:
    """Wraps a real backend, counting gets per key."""

    def __init__(self, inner) -> None:
        self._inner = inner
        self.name = inner.name
        self.get_counts: Counter[str] = Counter()

    def put(self, key, payload):
        return self._inner.put(key, payload)

    def get(self, key):
        self.get_counts[key] += 1
        return self._inner.get(key)

    def verify(self, obj):
        return self._inner.verify(obj)

    def total_gets(self) -> int:
        return sum(self.get_counts.values())


class _CorruptGetBackend(_CountingBackend):
    """get returns corrupted bytes for chosen keys N times, then delegates."""

    def __init__(self, inner, *, corrupt_times) -> None:
        super().__init__(inner)
        self._corrupt_times = dict(corrupt_times)

    def get(self, key):
        self.get_counts[key] += 1
        if self._corrupt_times.get(key, 0) > 0:
            self._corrupt_times[key] -= 1
            data = bytearray(self._inner.get(key))
            data[0] ^= 0xFF  # same length: exercises the SHA check, not size
            return bytes(data)
        return self._inner.get(key)


class _World:
    """Catalogue + seeded local archive + cache over synthetic payloads."""

    def __init__(
        self,
        tmp_path: Path,
        specs: dict[str, bytes],
        *,
        max_bytes: int = 250,
        qualified: tuple[str, ...] = (PROVIDER,),
        backend_wrapper=None,
        clock=None,
        size_override: dict[str, int] | None = None,
    ) -> None:
        self.tmp = tmp_path
        self.catalogue = StorageCatalogue(tmp_path / "catalogue.sqlite3")
        self.backend_inner = LocalFilesystemBackend(tmp_path / "archive", name=PROVIDER)
        self.backend = backend_wrapper or _CountingBackend(self.backend_inner)
        self.payloads: dict[str, bytes] = {}
        self.entries: dict[str, CatalogueEntry] = {}
        for name, payload in specs.items():
            entry = CatalogueEntry(
                dataset_id=name,
                dataset_name=name,
                sha256=_sha(payload),
                tier="cold",
                size_bytes=(size_override or {}).get(name, len(payload)),
                irreplaceable=False,
            )
            self.catalogue.register(entry)
            self.backend_inner.put(archive_key_for_sha256(entry.sha256), payload)
            self.payloads[name] = payload
            self.entries[name] = entry
        self.cache = RetrievalCache(
            tmp_path / "cache",
            self.catalogue,
            {PROVIDER: self.backend},
            config=RetrievalCacheConfig(
                max_bytes=max_bytes, qualified_providers=qualified
            ),
            clock=clock,
        )

    def get(self, name: str, **kwargs):
        return self.cache.get(self.entries[name].sha256, PROVIDER, **kwargs)

    def sha(self, name: str) -> str:
        return self.entries[name].sha256

    def accessed_at(self, name: str) -> str | None:
        rows = self.catalogue.query(sha256=self.sha(name))
        return rows[0].last_accessed_at if rows else None


def _world(tmp_path, specs=None, **kw) -> _World:
    return _World(tmp_path, specs or {"a": b"A" * 100}, **kw)


# -- miss / hit / catalogue access -------------------------------------------


def test_miss_verifies_admits_then_hit_makes_no_backend_call(tmp_path):
    world = _world(tmp_path)
    first = world.get("a")
    assert first.cache_hit is False
    assert first.refetched is False
    assert first.path.read_bytes() == b"A" * 100
    assert world.backend.total_gets() == 1

    second = world.get("a")
    assert second.cache_hit is True
    assert world.backend.total_gets() == 1  # hit path: no backend call
    assert world.cache.cached_sha256s() == (world.sha("a"),)


def test_catalogue_last_accessed_updated_on_hit(tmp_path):
    base = datetime(2026, 12, 29, 12, 0, tzinfo=UTC)
    ticks = iter(base + timedelta(hours=i) for i in range(10))
    world = _world(tmp_path, clock=lambda: next(ticks))
    assert world.accessed_at("a") is None
    world.get("a")  # miss also records the access
    after_miss = world.accessed_at("a")
    assert after_miss == base.isoformat()
    world.get("a")  # hit
    assert world.accessed_at("a") == (base + timedelta(hours=1)).isoformat()


def test_unknown_catalogue_entry_refused_without_backend_call(tmp_path):
    world = _world(tmp_path)
    with pytest.raises(RetrievalCacheError, match="no catalogue entry"):
        world.cache.get("0" * 64, PROVIDER)
    assert world.backend.total_gets() == 0
    with pytest.raises(RetrievalCacheError, match="64-hex"):
        world.cache.get("not-a-digest", PROVIDER)


# -- verify-on-fetch ----------------------------------------------------------


def test_corrupt_fetch_fails_closed_and_caches_nothing(tmp_path):
    inner = LocalFilesystemBackend(tmp_path / "archive", name=PROVIDER)
    payload = b"A" * 100
    key = archive_key_for_sha256(_sha(payload))
    backend = _CorruptGetBackend(inner, corrupt_times={key: 99})
    world = _World(tmp_path, {"a": payload}, backend_wrapper=backend)
    with pytest.raises(RetrievalIntegrityError, match="does not match catalogue"):
        world.get("a")
    assert world.cache.stats()["entry_count"] == 0
    assert not (tmp_path / "cache" / f"{world.sha('a')}.cache").exists()


def test_catalogue_size_mismatch_refuses_fetch(tmp_path):
    world = _world(tmp_path, size_override={"a": 999})
    with pytest.raises(RetrievalIntegrityError, match="catalogue records 999"):
        world.get("a")
    assert world.cache.stats()["entry_count"] == 0


def test_backend_failure_wrapped_and_nothing_cached(tmp_path):
    world = _world(tmp_path)
    ghost = CatalogueEntry(
        dataset_id="ghost",
        dataset_name="ghost",
        sha256=_sha(b"ghost-payload"),
        tier="cold",
        size_bytes=len(b"ghost-payload"),
        irreplaceable=False,
    )
    world.catalogue.register(ghost)  # catalogued but never put in the backend
    with pytest.raises(RetrievalCacheError, match="backend get failed"):
        world.cache.get(ghost.sha256, PROVIDER)
    assert world.cache.stats()["entry_count"] == 0


# -- corrupt cached copy -------------------------------------------------------


def test_corrupt_cache_detected_on_read_evicts_and_refetches_once(tmp_path):
    world = _world(tmp_path)
    result = world.get("a")
    result.path.write_bytes(b"tampered-bytes")
    second = world.get("a")
    assert second.cache_hit is False
    assert second.refetched is True
    assert second.path.read_bytes() == b"A" * 100
    assert world.backend.total_gets() == 2


def test_corrupt_cache_and_corrupt_refetch_fails_closed(tmp_path):
    inner = LocalFilesystemBackend(tmp_path / "archive", name=PROVIDER)
    payload = b"A" * 100

    class _Switchable(_CountingBackend):
        corrupt = False

        def get(self, k):
            self.get_counts[k] += 1
            data = self._inner.get(k)
            return data + b"-corrupt" if self.corrupt else data

    backend = _Switchable(inner)
    world = _World(tmp_path, {"a": payload}, backend_wrapper=backend)
    result = world.get("a")
    result.path.write_bytes(b"tampered")
    backend.corrupt = True
    with pytest.raises(RetrievalIntegrityError):
        world.get("a")
    # Evicted on detection; the bad refetch was neither cached nor served.
    assert world.cache.stats()["entry_count"] == 0
    assert not result.path.exists()


# -- LRU eviction ---------------------------------------------------------------


def test_lru_eviction_order_uses_recency(tmp_path):
    world = _world(tmp_path, {"a": b"A" * 100, "b": b"B" * 100, "c": b"C" * 100})
    world.get("a")
    world.get("b")
    world.get("a")  # hit: a becomes most-recently-used
    result = world.get("c")  # cap 250: admits c, evicts LRU (b), keeps a
    assert result.evicted_sha256s == (world.sha("b"),)
    assert world.cache.cached_sha256s() == (world.sha("a"), world.sha("c"))
    stats = world.cache.stats()
    assert stats["cached_bytes"] == 200
    assert stats["overage_bytes"] == 0
    # b was evicted, so it refetches (and now evicts a, the LRU entry).
    again = world.get("b")
    assert again.cache_hit is False
    assert again.evicted_sha256s == (world.sha("a"),)


# -- pin protection ---------------------------------------------------------------


def test_eviction_never_removes_pinned_entry(tmp_path):
    world = _world(tmp_path, {"a": b"A" * 100, "b": b"B" * 100, "c": b"C" * 100, "d": b"D" * 100})
    pinned = world.cache.pin(world.sha("a"), PROVIDER)
    try:
        assert pinned.read_bytes() == b"A" * 100
        world.get("b")
        result = world.get("c")  # a is pinned: b (LRU unpinned) goes instead
        assert result.evicted_sha256s == (world.sha("b"),)
        assert world.sha("a") in world.cache.cached_sha256s()
        assert pinned.path.read_bytes() == b"A" * 100  # in-use copy intact
        assert world.cache.pin_count(world.sha("a")) == 1
    finally:
        pinned.release()
    # Released: a is now the LRU unpinned entry and the next admission evicts it.
    result = world.get("d")
    assert world.sha("a") in result.evicted_sha256s
    assert world.sha("a") not in world.cache.cached_sha256s()


def test_nested_pins_refcount_until_last_release(tmp_path):
    world = _world(tmp_path, {"a": b"A" * 100, "b": b"B" * 100, "c": b"C" * 100})
    with world.cache.pin(world.sha("a"), PROVIDER) as outer:
        with world.cache.pin(world.sha("a"), PROVIDER):
            assert world.cache.pin_count(world.sha("a")) == 2
            world.get("b")
            world.get("c")  # must evict b, not the doubly-pinned a
            assert world.sha("a") in world.cache.cached_sha256s()
            assert outer.read_bytes() == b"A" * 100
        assert world.cache.pin_count(world.sha("a")) == 1
        assert world.sha("a") in world.cache.cached_sha256s()
    assert world.cache.pin_count(world.sha("a")) == 0


def test_corrupt_pinned_entry_fails_closed_without_evicting(tmp_path):
    world = _world(tmp_path)
    with world.cache.pin(world.sha("a"), PROVIDER) as pinned:
        pinned.path.write_bytes(b"tampered")
        with pytest.raises(RetrievalIntegrityError, match="while pinned"):
            world.get("a")
        assert world.sha("a") in world.cache.cached_sha256s()  # still present for the reader


# -- overage reporting --------------------------------------------------------------


def test_all_pinned_over_cap_serves_anyway_and_reports_overage(tmp_path):
    world = _world(
        tmp_path, {"a": b"A" * 100, "b": b"B" * 100}, max_bytes=150
    )
    with world.cache.pin(world.sha("a"), PROVIDER):
        result = world.get("b")  # a pinned + b just admitted: nothing evictable
        assert result.cache_hit is False
        assert result.path.read_bytes() == b"B" * 100  # served anyway
        assert result.overage_bytes == 50  # 200 cached - 150 cap
        assert result.evicted_sha256s == ()
        stats = world.cache.stats()
        assert stats["overage_bytes"] == 50
        assert set(world.cache.cached_sha256s()) == {world.sha("a"), world.sha("b")}
    # Last pin released -> overage trimmed (a is LRU, evicted).
    assert world.cache.stats()["overage_bytes"] == 0
    assert world.cache.cached_sha256s() == (world.sha("b"),)


def test_single_entry_larger_than_cap_served_and_reported(tmp_path):
    world = _world(tmp_path, {"a": b"A" * 100}, max_bytes=40)
    result = world.get("a")
    assert result.path.read_bytes() == b"A" * 100
    assert result.overage_bytes == 60
    assert world.cache.stats()["overage_bytes"] == 60


# -- qualification gate (S9 semantics) -------------------------------------------------


def test_unqualified_provider_refused_before_any_backend_call(tmp_path):
    world = _world(tmp_path, qualified=())
    with pytest.raises(UnqualifiedProviderError, match="not qualified"):
        world.get("a")
    assert world.backend.total_gets() == 0
    assert world.cache.stats()["entry_count"] == 0


def test_unqualified_unknown_provider_also_refused_as_unqualified(tmp_path):
    world = _world(tmp_path, qualified=())
    with pytest.raises(UnqualifiedProviderError):
        world.cache.get(world.sha("a"), "no_such_provider")
    assert world.backend.total_gets() == 0


def test_explicit_override_allows_and_is_recorded_on_result(tmp_path):
    world = _world(tmp_path, qualified=())
    result = world.get("a", allow_unqualified_override=True)
    assert result.unqualified_override_used is True
    assert result.path.read_bytes() == b"A" * 100
    assert world.backend.total_gets() == 1


def test_qualified_provider_needs_no_override(tmp_path):
    world = _world(tmp_path, qualified=(PROVIDER,))
    result = world.get("a")
    assert result.unqualified_override_used is False


def test_shared_s9_transfer_config_governs_qualification(tmp_path):
    """A TransferQueueConfig passed as `qualification` shares S9's gate."""
    world = _world(tmp_path, qualified=())
    world.cache = RetrievalCache(
        tmp_path / "cache2",
        world.catalogue,
        {PROVIDER: world.backend},
        config=RetrievalCacheConfig(max_bytes=250),
        qualification=TransferQueueConfig(qualified_providers=(PROVIDER,)),
    )
    result = world.get("a")  # qualified via the S9 config, cache config says none
    assert result.unqualified_override_used is False

    refused = _world(tmp_path / "second", qualified=())
    refused.cache = RetrievalCache(
        tmp_path / "second" / "cache",
        refused.catalogue,
        {PROVIDER: refused.backend},
        config=RetrievalCacheConfig(max_bytes=250, qualified_providers=(PROVIDER,)),
        qualification=TransferQueueConfig(qualified_providers=()),
    )
    with pytest.raises(UnqualifiedProviderError):
        refused.get("a")  # S9 config (empty) wins over the cache config's list
    assert refused.backend.total_gets() == 0


def test_unknown_provider_with_qualified_name_but_no_backend(tmp_path):
    world = _world(tmp_path, qualified=("ghost_provider",))
    with pytest.raises(RetrievalCacheError, match="no ArchiveBackend registered"):
        world.cache.get(world.sha("a"), "ghost_provider")


# -- config --------------------------------------------------------------------------------


def test_real_storage_yaml_defaults_fail_closed():
    cfg = RetrievalCacheConfig.from_yaml(REPO_ROOT / "configs" / "storage.yaml")
    assert cfg.qualified_providers == ()
    assert cfg.allow_unqualified_override is False
    assert cfg.max_bytes == 10 * GIB


def test_config_validation():
    with pytest.raises(RetrievalCacheError):
        RetrievalCacheConfig(max_bytes=0)
    with pytest.raises(RetrievalCacheError):
        RetrievalCacheConfig(qualified_providers=("a", "A"))
    with pytest.raises(RetrievalCacheError, match="unknown retrieval_cache keys"):
        RetrievalCacheConfig.from_mapping({"retrieval_cache": {"bogus": 1}})
    cfg = RetrievalCacheConfig.from_mapping(
        {"retrieval_cache": {"max_bytes": "512MiB", "qualified_providers": ["Local_A"]}}
    )
    assert cfg.max_bytes == 512 * 1024 * 1024
    assert cfg.qualified_providers == ("local_a",)
