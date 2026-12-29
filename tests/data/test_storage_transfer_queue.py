"""S9 durable transfer queue tests (synthetic sources + local FS only).

No real transfer ever runs: remote-provider tests use a fake rclone
runner, everything else uses the controlled local-filesystem backend in
tmp dirs. Failure injection covers backend failure mid-job (backoff ->
success), verify corruption (not marked verified -> dead-letter),
kill/cancel-resume (no duplicate verified puts), and unqualified-provider
refusal (plus explicit override).
"""

from __future__ import annotations

import hashlib
import threading
from collections import Counter
from pathlib import Path

import pytest

from advisorai.archive import LocalFilesystemBackend, RcloneArchiveConfig
from advisorai.config import CredentialResolver
from advisorai.lake import TransferQueue
from advisorai.lake.archival import (
    ArchivalConfig,
    TransferJob,
    TransferJobItem,
    archive_key_for_sha256,
    plan_archival_for_catalogue,
)
from advisorai.lake.catalogue import CatalogueEntry, StorageCatalogue
from advisorai.lake.transfer_queue import (
    TransferQueueConfig,
    TransferQueueError,
    build_rclone_backends,
)
from advisorai.ports import ArchiveObject

REPO_ROOT = Path(__file__).resolve().parents[2]


def _sha(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


class _CountingBackend:
    """Wraps a real backend, counting puts per key."""

    def __init__(self, inner) -> None:
        self._inner = inner
        self.name = inner.name
        self.put_counts: Counter[str] = Counter()

    def put(self, key, payload):
        self.put_counts[key] += 1
        return self._inner.put(key, payload)

    def get(self, key):
        return self._inner.get(key)

    def verify(self, obj):
        return self._inner.verify(obj)


class _FlakyBackend(_CountingBackend):
    """Fails put for chosen keys a fixed number of times, then delegates."""

    def __init__(self, inner, *, fail_times) -> None:
        super().__init__(inner)
        self._fail_times = dict(fail_times)

    def put(self, key, payload):
        self.put_counts[key] += 1
        if self._fail_times.get(key, 0) > 0:
            self._fail_times[key] -= 1
            raise RuntimeError("injected put failure")
        return self._inner.put(key, payload)


class _CorruptGetBackend(_CountingBackend):
    """Re-read returns corrupted bytes (verify() lies True) N times per key."""

    def __init__(self, inner, *, corrupt_times) -> None:
        super().__init__(inner)
        self._corrupt_times = dict(corrupt_times)

    def get(self, key):
        if self._corrupt_times.get(key, 0) > 0:
            self._corrupt_times[key] -= 1
            return self._inner.get(key) + b"-corrupted"
        return self._inner.get(key)

    def verify(self, obj):  # lies: queue must still catch it via re-hash
        return True


class _World:
    """Catalogue + source files + entries for one synthetic dataset set."""

    def __init__(self, tmp_path: Path, names: tuple[str, ...]) -> None:
        self.tmp = tmp_path
        self.catalogue = StorageCatalogue(tmp_path / "catalogue.sqlite3")
        self.sources = tmp_path / "sources"
        self.sources.mkdir(exist_ok=True)
        self.entries: list[CatalogueEntry] = []
        self.payloads: dict[str, bytes] = {}
        for name in names:
            payload = f"payload-{name}".encode()
            path = self.sources / f"{name}.bin"
            path.write_bytes(payload)
            entry = CatalogueEntry(
                dataset_id=name,
                dataset_name=name,
                sha256=_sha(payload),
                tier="cold",
                size_bytes=len(payload),
                source_path=str(path),
                irreplaceable=False,
            )
            self.catalogue.register(entry)
            self.entries.append(entry)
            self.payloads[name] = payload

    def job(self, provider: str, names: tuple[str, ...] | None = None) -> TransferJob:
        items = tuple(
            TransferJobItem(
                sha256=e.sha256,
                version=e.version,
                dataset_id=e.dataset_id,
                dataset_name=e.dataset_name,
                tier=e.tier,
                size_bytes=e.size_bytes,
                source_path=e.source_path,
                archive_key=archive_key_for_sha256(e.sha256),
            )
            for e in self.entries
            if names is None or e.dataset_id in names
        )
        return TransferJob(
            job_id=f"job-{provider}",
            provider=provider,
            entries=items,
            total_bytes=sum(i.size_bytes for i in items),
        )

    def queue(
        self,
        backends,
        *,
        qualified=("local_a",),
        delays: list[float] | None = None,
        **config_kw,
    ) -> TransferQueue:
        cfg = TransferQueueConfig(
            base_delay_seconds=config_kw.pop("base_delay_seconds", 0.0),
            qualified_providers=tuple(qualified),
            **config_kw,
        )
        return TransferQueue(
            self.tmp / "queue.sqlite3",
            catalogue=self.catalogue,
            backends=backends,
            config=cfg,
            sleeper=(delays.append if delays is not None else (lambda _d: None)),
            jitter=lambda cap: 0.0,
        )

    def events(self, *, provider: str = "local_a") -> list[dict]:
        return self.catalogue.list_archive_events(provider=provider, verified_only=True)


def _local(tmp_path: Path, name: str = "local_a") -> LocalFilesystemBackend:
    return LocalFilesystemBackend(tmp_path / f"archive-{name}", name=name)


# -- happy path / local backend --------------------------------------------


def test_local_backend_put_get_verify_and_key_safety(tmp_path):
    backend = _local(tmp_path)
    payload = b"hello-archive"
    obj = backend.put(archive_key_for_sha256(_sha(payload)), payload)
    assert obj.content_hash == _sha(payload)
    assert obj.encrypted is False
    assert backend.get(obj.key) == payload
    assert backend.verify(obj) is True
    # Idempotent re-put (the resume path) rewrites identical bytes.
    backend.put(obj.key, payload)
    assert backend.get(obj.key) == payload
    tampered = ArchiveObject(
        key=obj.key, content_hash=_sha(b"other"), size_bytes=len(payload), encrypted=False
    )
    assert backend.verify(tampered) is False
    with pytest.raises(ValueError, match="traversal"):
        backend.put("../escape", b"x")


def test_happy_path_executes_s8_job_and_records_verified_events(tmp_path):
    world = _World(tmp_path, ("a", "b", "c"))
    backend = _CountingBackend(_local(tmp_path))
    queue = world.queue({"local_a": backend})
    plan = plan_archival_for_catalogue(
        world.catalogue,
        ArchivalConfig(providers=("local_a",), max_entries_per_job=100),
        providers=("local_a",),
    )
    assert plan.jobs, "replaceable entries must plan to the single provider"
    (job_id,) = queue.enqueue_plan(plan)
    result = queue.run_job(job_id)
    assert result["status"] == "done"
    assert result["done_count"] == 3
    events = world.events()
    assert {e["sha256"] for e in events} == {e.sha256 for e in world.entries}
    assert all(e["verified"] for e in events)
    local = backend._inner
    for entry in world.entries:
        key = archive_key_for_sha256(entry.sha256)
        assert local.get(key) == world.payloads[entry.dataset_id]
    # Re-running a done job makes no further puts.
    queue.run_job(job_id)
    assert all(count == 1 for count in backend.put_counts.values())


def test_verified_skip_comes_from_catalogue_events(tmp_path):
    """Fresh queue DB + same catalogue: resume skips via archive_events."""
    world = _World(tmp_path, ("a", "b"))
    backend = _CountingBackend(_local(tmp_path))
    queue = world.queue({"local_a": backend})
    job_id = queue.enqueue(world.job("local_a"))
    assert queue.run_job(job_id)["status"] == "done"
    assert all(count == 1 for count in backend.put_counts.values())

    fresh = TransferQueue(
        tmp_path / "queue2.sqlite3",
        catalogue=world.catalogue,
        backends={"local_a": backend},
        config=TransferQueueConfig(qualified_providers=("local_a",)),
        sleeper=lambda _d: None,
        jitter=lambda cap: 0.0,
    )
    fresh_id = fresh.enqueue(world.job("local_a"))
    result = fresh.run_job(fresh_id)
    assert result["status"] == "done"
    assert all(count == 1 for count in backend.put_counts.values()), "no duplicate puts"
    assert any("skip: already verified" in line["message"] for line in result["log"])


# -- retry / backoff ----------------------------------------------------------


def test_backend_failure_mid_job_backoff_then_success(tmp_path):
    world = _World(tmp_path, ("a", "b", "c"))
    key_b = archive_key_for_sha256(world.entries[1].sha256)
    backend = _FlakyBackend(_local(tmp_path), fail_times={key_b: 2})
    delays: list[float] = []
    queue = world.queue(
        {"local_a": backend}, delays=delays, base_delay_seconds=1.0, max_attempts=3
    )
    job_id = queue.enqueue(world.job("local_a"))
    result = queue.run_job(job_id)
    assert result["status"] == "done"
    assert result["done_count"] == 3
    assert backend.put_counts[key_b] == 3  # 2 injected failures + success
    # Exponential backoff steps (zero jitter injected): 1s, 2s.
    assert delays == [1.0, 2.0]
    entry_b = next(e for e in result["entries"] if e["sha256"] == world.entries[1].sha256)
    assert entry_b["attempts"] == 3
    assert len(world.events()) == 3


def test_verify_corruption_retries_then_succeeds_without_false_event(tmp_path):
    world = _World(tmp_path, ("a",))
    key = archive_key_for_sha256(world.entries[0].sha256)
    backend = _CorruptGetBackend(_local(tmp_path), corrupt_times={key: 1})
    queue = world.queue({"local_a": backend}, max_attempts=3)
    job_id = queue.enqueue(world.job("local_a"))
    result = queue.run_job(job_id)
    assert result["status"] == "done"
    assert backend.put_counts[key] == 2
    # Despite verify() lying True, the re-hash caught corruption on attempt 1:
    # exactly one verified event exists (from the successful attempt).
    assert len(world.events()) == 1


def test_persistent_verify_corruption_dead_letters_and_never_marks_verified(tmp_path):
    world = _World(tmp_path, ("bad", "good"))
    key_bad = archive_key_for_sha256(world.entries[0].sha256)
    backend = _CorruptGetBackend(_local(tmp_path), corrupt_times={key_bad: 99})
    queue = world.queue({"local_a": backend}, max_attempts=3)
    job_id = queue.enqueue(world.job("local_a"))
    result = queue.run_job(job_id)
    assert result["status"] == "dead_letter"
    by_id = {e["sha256"]: e for e in result["entries"]}
    assert by_id[world.entries[0].sha256]["status"] == "dead_letter"
    assert by_id[world.entries[0].sha256]["attempts"] == 3
    assert by_id[world.entries[1].sha256]["status"] == "done"
    assert backend.put_counts[key_bad] == 3  # bounded attempts
    verified_shas = {e["sha256"] for e in world.events()}
    assert world.entries[0].sha256 not in verified_shas
    assert world.entries[1].sha256 in verified_shas
    # Dead-lettered entries are not retried by a later run.
    queue.run_job(job_id)
    assert backend.put_counts[key_bad] == 3


def test_source_hash_mismatch_refuses_put_and_dead_letter(tmp_path):
    world = _World(tmp_path, ("a",))
    Path(world.entries[0].source_path).write_bytes(b"tampered")
    backend = _CountingBackend(_local(tmp_path))
    queue = world.queue({"local_a": backend}, max_attempts=2)
    job_id = queue.enqueue(world.job("local_a"))
    result = queue.run_job(job_id)
    assert result["status"] == "dead_letter"
    assert backend.put_counts == Counter()  # never put mismatched content
    assert world.events() == []


# -- cancel / kill resume -------------------------------------------------------


def test_cooperative_cancel_between_entries_then_resume_no_duplicate_puts(tmp_path):
    world = _World(tmp_path, ("a", "b", "c"))
    inner = _local(tmp_path)
    cancel = threading.Event()

    class CancellingBackend(_CountingBackend):
        def put(self, key, payload):
            obj = super().put(key, payload)
            cancel.set()  # operator cancels while entry 1 is in flight
            return obj

    backend = CancellingBackend(inner)
    queue = world.queue({"local_a": backend})
    job_id = queue.enqueue(world.job("local_a"))
    result = queue.run_job(job_id, cancel_event=cancel)
    assert result["status"] == "cancelled"
    key_a = archive_key_for_sha256(world.entries[0].sha256)
    assert backend.put_counts[key_a] == 1  # entry in flight finished + verified
    assert len(world.events()) == 1

    # Restart: new queue instance over the same DBs resumes the job.
    resumed_backend = _CountingBackend(inner)
    queue2 = world.queue({"local_a": resumed_backend})
    cancel.clear()
    result2 = queue2.run_job(job_id, cancel_event=cancel)
    assert result2["status"] == "done"
    assert resumed_backend.put_counts[key_a] == 0  # verified entry skipped
    assert len(world.events()) == 3


def test_kill_mid_job_then_restart_resumes_without_duplicate_verified_puts(tmp_path):
    world = _World(tmp_path, ("a", "b", "c"))
    inner = _local(tmp_path)
    key_b = archive_key_for_sha256(world.entries[1].sha256)
    key_a = archive_key_for_sha256(world.entries[0].sha256)

    class KillerBackend(_CountingBackend):
        armed = True

        def put(self, key, payload):
            if key == key_b and self.armed:
                self.armed = False
                raise KeyboardInterrupt  # simulated kill during entry 2
            return super().put(key, payload)

    backend = KillerBackend(inner)
    queue = world.queue({"local_a": backend})
    job_id = queue.enqueue(world.job("local_a"))
    with pytest.raises(KeyboardInterrupt):
        queue.run_job(job_id)
    assert {e["sha256"] for e in world.events()} == {world.entries[0].sha256}

    queue2 = world.queue({"local_a": backend})
    result = queue2.run_job(job_id)
    assert result["status"] == "done"
    assert backend.put_counts[key_a] == 1  # never re-put the verified entry
    assert backend.put_counts[key_b] == 1  # killed attempt never reached the backend
    assert len(world.events()) == 3


def test_request_cancel_persisted_before_run(tmp_path):
    world = _World(tmp_path, ("a",))
    backend = _CountingBackend(_local(tmp_path))
    queue = world.queue({"local_a": backend})
    job_id = queue.enqueue(world.job("local_a"))
    queue.request_cancel(job_id)
    result = queue.run_job(job_id)
    assert result["status"] == "cancelled"
    assert backend.put_counts == Counter()
    # The cancel request is consumed by the run that honored it, so the
    # next explicit run resumes and completes.
    assert queue.run_job(job_id)["status"] == "done"


# -- qualification gate -----------------------------------------------------------


def _fake_rclone_backends(tmp_path):
    store: dict[str, bytes] = {}
    calls: list[list[str]] = []

    class Result:
        returncode = 0

    def runner(args, **kwargs):
        calls.append(args)
        if args[2].startswith("/tmp/"):
            store[args[3]] = Path(args[2]).read_bytes()
        else:
            Path(args[3]).write_bytes(store[args[2]])
        return Result()

    resolver = CredentialResolver.from_mapping(
        {
            "RCLONE_CONFIG": str(tmp_path / "rclone.conf"),
            "RCLONE_CONFIG_PASS": "config-secret",
            "RCLONE_REMOTE_A": "raw-a:",
            "RCLONE_CRYPT_REMOTE_A": "crypt-a:",
            "RCLONE_REMOTE_B": "raw-b:",
            "RCLONE_CRYPT_REMOTE_B": "crypt-b:",
        }
    )
    config = RcloneArchiveConfig.from_resolver(resolver)
    return build_rclone_backends(config, runner=runner), calls


def test_unqualified_rclone_provider_refused_by_default(tmp_path):
    world = _World(tmp_path, ("a",))
    backends, calls = _fake_rclone_backends(tmp_path)
    queue = world.queue(backends, qualified=())  # nothing qualified (COLD NOT QUALIFIED)
    job_id = queue.enqueue(world.job("provider_a"))
    result = queue.run_job(job_id)
    assert result["status"] == "blocked_unqualified"
    assert result["done_count"] == 0
    assert calls == [], "refused job must not invoke the backend at all"
    assert world.events(provider="provider_a") == []
    messages = [line["message"] for line in result["log"]]
    assert any("REFUSED" in m and "NOT QUALIFIED" in m for m in messages)
    # run_pending must not implicitly pick a blocked job up either.
    assert queue.run_pending() == []
    assert calls == []


def test_unqualified_override_runs_and_records_loud_warning(tmp_path):
    world = _World(tmp_path, ("a",))
    backends, calls = _fake_rclone_backends(tmp_path)
    queue = world.queue(backends, qualified=())
    job_id = queue.enqueue(world.job("provider_a"))
    result = queue.run_job(job_id, allow_unqualified_override=True)
    assert result["status"] == "done"
    assert calls, "override run must actually transfer via the fake runner"
    messages = [line["message"] for line in result["log"]]
    assert any("OVERRIDE" in m and "UNQUALIFIED" in m for m in messages)
    assert len(world.events(provider="provider_a")) == 1


def test_unqualified_local_provider_also_refused(tmp_path):
    world = _World(tmp_path, ("a",))
    backend = _CountingBackend(_local(tmp_path))
    queue = world.queue({"local_a": backend}, qualified=())
    job_id = queue.enqueue(world.job("local_a"))
    result = queue.run_job(job_id)
    assert result["status"] == "blocked_unqualified"
    assert backend.put_counts == Counter()


# -- config / enqueue validation -----------------------------------------------------


def test_real_storage_yaml_queue_block_is_fail_closed():
    cfg = TransferQueueConfig.from_yaml(REPO_ROOT / "configs" / "storage.yaml")
    assert cfg.max_attempts == 3
    assert cfg.qualified_providers == ()
    assert cfg.allow_unqualified_override is False


def test_queue_config_and_enqueue_validation(tmp_path):
    with pytest.raises(TransferQueueError):
        TransferQueueConfig(max_attempts=0)
    with pytest.raises(TransferQueueError):
        TransferQueueConfig(qualified_providers=("a", "A"))
    world = _World(tmp_path, ("a",))
    queue = world.queue({"local_a": _local(tmp_path)})
    with pytest.raises(TransferQueueError):
        queue.get_job("nope")
    bad = world.job("local_a")
    mismatched = TransferJob(
        job_id="bad-key",
        provider="local_a",
        entries=(
            TransferJobItem(
                sha256=bad.entries[0].sha256,
                version=bad.entries[0].version,
                dataset_id="a",
                dataset_name="a",
                tier="cold",
                size_bytes=1,
                source_path=bad.entries[0].source_path,
                archive_key="entries/00/deadbeef",
            ),
        ),
        total_bytes=1,
    )
    with pytest.raises(TransferQueueError, match="content key"):
        queue.enqueue(mismatched)


def test_run_pending_serial_oldest_first(tmp_path):
    world = _World(tmp_path, ("a", "b"))
    backend = _CountingBackend(_local(tmp_path))
    queue = world.queue({"local_a": backend})
    first = queue.enqueue(world.job("local_a", names=("a",)))
    # Distinct job ids: enqueue() is idempotent per job_id, so build second directly.
    second_job = world.job("local_a", names=("b",))
    second = queue.enqueue(
        TransferJob(
            job_id="job-second",
            provider=second_job.provider,
            entries=second_job.entries,
            total_bytes=second_job.total_bytes,
        )
    )
    results = queue.run_pending(limit=1)
    assert [r["job_id"] for r in results] == [first]
    results = queue.run_pending()
    assert [r["job_id"] for r in results] == [second]
    assert len(world.events()) == 2
