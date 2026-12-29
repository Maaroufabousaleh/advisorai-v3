"""Periodic verify-only integrity drills (slice S11).

Extends the qualification drill set with the missing *periodic* check:
objects archived long ago (S9 verified ``archive_events``) are re-read
through their backend and re-hashed against the catalogue, and lake
manifests are re-verified against the S3 catalogue rows (manifest
``content_hash``/``schema_version`` identity) plus artifact presence
and size. (Lake ``content_hash`` hashes the canonical rows, not the
Parquet file bytes, so byte re-hashing is not a valid lake check.)
This runner is strictly verify-only against backends:
it calls ``backend.get`` and nothing else — no ``put``, no ``verify``
shortcut (a backend whose ``verify`` lies still fails the re-hash).

Sampling: the archived population (latest verified event per
``(sha256, version, provider)``) is canonicalised by
``(provider, sha256, version, archive_key)`` and sampled with
``random.Random(seed)`` — same population + same seed always selects
the same set, and the sampled keys are recorded in the report (and,
per entry, as ``integrity_drill_events`` rows in the catalogue).
``sample_size=None`` drills the whole population. Lake manifests are
always checked exhaustively (they are the catalogue's source of truth,
and a partial lake check would silently skip the rows most likely to
have drifted); pass ``lake_root=None`` to skip that section. The
reverse direction is also checked: catalogue ``lake-parquet`` rows
with no manifest under ``lake_root`` are named mismatches.

Qualification gate mirrors S9/S10: a provider not in
``qualified_providers`` is refused before any backend call unless the
operator passes the explicit ``allow_unqualified_override`` (recorded
loudly in the report). There is no implicit qualification for any
backend, local or remote — COLD stays NOT QUALIFIED until S13. A
``dry_run`` computes the population/sample (and the lake manifest
list) without any backend call and without recording events.

Outcomes per entry: ``ok`` / ``mismatch`` (bytes or hashes disagree) /
``missing`` (object or artifact absent) / ``error`` (backend raised,
no backend wired, non-bytes payload, unreadable manifest). Every
non-``ok`` outcome names the entry (sha256 prefix, provider, key) in
the report ``diffs`` and the catalogue ledger row. ``verdict`` is
``PASS`` only when at least one entry was actually checked and every
checked entry is ``ok``.
"""

from __future__ import annotations

import hashlib
import json
import random
import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING

from advisorai.lake.catalogue import CatalogueError, entry_from_lake_manifest

if TYPE_CHECKING:
    from advisorai.lake.catalogue import StorageCatalogue
    from advisorai.ports import ArchiveBackend

LAKE_PROVIDER = "lake"


class IntegrityDrillError(RuntimeError):
    """Drill misuse/config failure (bad seed/sample, unqualified provider…)."""


def _provider_name(name: object) -> str:
    raw = name if isinstance(name, str) else getattr(name, "name", None)
    if not isinstance(raw, str) or not raw.strip():
        raise IntegrityDrillError("archive provider must be a non-blank name or named backend")
    return raw.strip().lower()


@dataclass(frozen=True, slots=True)
class IntegrityDrillConfig:
    """Qualification policy (mirrors the S9/S10 storage.yaml blocks)."""

    qualified_providers: tuple[str, ...] = ()
    allow_unqualified_override: bool = False

    def __post_init__(self) -> None:
        names = tuple(_provider_name(p) for p in self.qualified_providers)
        if len(set(names)) != len(names):
            raise IntegrityDrillError("qualified provider names must be distinct")
        object.__setattr__(self, "qualified_providers", names)
        object.__setattr__(
            self, "allow_unqualified_override", bool(self.allow_unqualified_override)
        )

    def is_qualified(self, provider: str) -> bool:
        return provider.strip().lower() in self.qualified_providers


@dataclass(frozen=True, slots=True)
class IntegrityDrillReport:
    """One drill run's outcome. ``verdict`` is PASS/FAIL/DRY_RUN."""

    drill_id: str
    verdict: str
    seed: int
    dry_run: bool = False
    sample_size: int | None = None
    population_count: int = 0
    sampled_count: int = 0
    sampled_keys: tuple[dict[str, object], ...] = field(default_factory=tuple)
    lake_root: str | None = None
    lake_manifest_count: int = 0
    lake_checked_count: int = 0
    results: tuple[dict[str, object], ...] = field(default_factory=tuple)
    diffs: tuple[str, ...] = field(default_factory=tuple)
    outcome_counts: dict[str, int] = field(default_factory=dict)
    recorded_events: int = 0
    backend_gets: int = 0
    override_used: bool = False
    coverage: dict[str, str] = field(default_factory=dict)

    def to_dict(self) -> dict[str, object]:
        return {
            "drill_id": self.drill_id,
            "verdict": self.verdict,
            "dry_run": self.dry_run,
            "seed": self.seed,
            "sample_size": self.sample_size,
            "population_count": self.population_count,
            "sampled_count": self.sampled_count,
            "sampled_keys": list(self.sampled_keys),
            "lake_root": self.lake_root,
            "lake_manifest_count": self.lake_manifest_count,
            "lake_checked_count": self.lake_checked_count,
            "results": list(self.results),
            "diffs": list(self.diffs),
            "outcome_counts": dict(self.outcome_counts),
            "recorded_events": self.recorded_events,
            # The runner never calls backend.put; asserted by tests with
            # a counting backend. Recorded here so reports are honest
            # about the verify-only contract.
            "backend_puts": 0,
            "backend_gets": self.backend_gets,
            "override_used": self.override_used,
            "coverage": dict(self.coverage),
        }


_COVERAGE = {
    "archived_objects": "sampled (seeded) or all; backend.get + sha256 vs catalogue",
    "lake_manifests": "all manifests under lake_root vs catalogue rows (hash identity, artifact presence+size)",
    "backends": "get-only; put/verify never called",
}


def run_integrity_drill(
    catalogue: StorageCatalogue,
    backends: Mapping[str, ArchiveBackend] | None = None,
    *,
    lake_root: Path | None = None,
    seed: int = 0,
    sample_size: int | None = None,
    providers: tuple[str, ...] | None = None,
    config: IntegrityDrillConfig | None = None,
    drill_id: str | None = None,
    clock: Callable[[], datetime] | None = None,
    dry_run: bool = False,
) -> IntegrityDrillReport:
    """Run one verify-only drill. See module docstring for semantics.

    Raises :class:`IntegrityDrillError` for operator/config errors
    (bad seed or sample size, duplicate/misnamed backends, unqualified
    provider without override) — in those cases no backend is called
    and no drill event is recorded. Per-entry integrity failures are
    outcomes in the report, never exceptions.
    """
    if isinstance(seed, bool) or not isinstance(seed, int):
        raise IntegrityDrillError("seed must be an integer")
    if sample_size is not None and (
        isinstance(sample_size, bool) or not isinstance(sample_size, int) or sample_size < 1
    ):
        raise IntegrityDrillError("sample_size must be a positive integer or None (all)")
    cfg = config or IntegrityDrillConfig()
    now = clock or (lambda: datetime.now(UTC))
    stamp = now().astimezone(UTC)
    drill = (
        drill_id or ""
    ).strip() or f"integrity-{seed}-{stamp:%Y%m%dT%H%M%S}-{uuid.uuid4().hex[:8]}"
    if not drill:
        raise IntegrityDrillError("drill_id cannot be blank")

    wired: dict[str, ArchiveBackend] = {}
    for key, backend in (backends or {}).items():
        name = _provider_name(key)
        if _provider_name(getattr(backend, "name", None)) != name:
            raise IntegrityDrillError(f"backend registered as {name!r} reports a different name")
        if name in wired:
            raise IntegrityDrillError(f"duplicate archive backend for provider {name!r}")
        wired[name] = backend

    provider_filter = None
    if providers is not None:
        provider_filter = {_provider_name(p) for p in providers}

    # Population: latest verified archive event per (sha256, version,
    # provider), canonicalised so sampling is population-order stable.
    latest: dict[tuple[str, str, str], dict[str, object]] = {}
    for event in catalogue.list_archive_events(verified_only=True):
        latest[(str(event["sha256"]), str(event["version"]), str(event["provider"]))] = event
    population = [
        {
            "sha256": str(e["sha256"]),
            "version": str(e["version"]),
            "provider": str(e["provider"]),
            "archive_key": str(e["archive_key"]),
            "archived_sha256": str(e["archived_sha256"]),
        }
        for e in latest.values()
        if provider_filter is None or str(e["provider"]) in provider_filter
    ]
    population.sort(key=lambda e: (e["provider"], e["sha256"], e["version"], e["archive_key"]))

    if sample_size is None or sample_size >= len(population):
        sampled = list(population)
    else:
        sampled = random.Random(seed).sample(population, sample_size)

    # Qualification gate: before any backend call or ledger write.
    override_used = False
    if sampled and not dry_run:
        unqualified = sorted({e["provider"] for e in sampled} - set(cfg.qualified_providers))
        if unqualified:
            if not cfg.allow_unqualified_override:
                raise IntegrityDrillError(
                    f"unqualified archive provider(s) {unqualified}: COLD NOT QUALIFIED; "
                    "list them in qualified_providers or pass the explicit override"
                )
            override_used = True

    results: list[dict[str, object]] = []
    diffs: list[str] = []
    recorded = 0
    gets = 0
    checked_at = stamp.isoformat()

    def record(result: dict[str, object]) -> None:
        nonlocal recorded
        if dry_run:
            return
        try:
            created = catalogue.record_integrity_drill_event(
                drill_id=drill,
                sha256=str(result["sha256"]),
                version=str(result["version"]),
                outcome=str(result["outcome"]),
                provider=str(result["provider"]),
                archive_key=str(result["archive_key"]),
                expected_sha256=result["expected_sha256"],  # type: ignore[arg-type]
                observed_sha256=result["observed_sha256"],  # type: ignore[arg-type]
                detail=str(result["detail"]),
                drilled_at=checked_at,
            )
        except (CatalogueError, OSError, ValueError) as exc:
            diffs.append(
                f"drill_event_record_failed: sha256={str(result['sha256'])[:16]} "
                f"provider={result['provider']} ({exc})"
            )
            return
        if created:
            recorded += 1
        else:
            diffs.append(
                f"drill_event_duplicate: drill_id={drill} sha256={str(result['sha256'])[:16]} "
                f"provider={result['provider']} key={result['archive_key']}"
            )

    def finish(result: dict[str, object]) -> None:
        results.append(result)
        if result["outcome"] != "ok":
            diffs.append(
                f"{result['outcome']}: sha256={str(result['sha256'])[:16]} "
                f"provider={result['provider']} key={result['archive_key']} "
                f"expected={result['expected_sha256']} observed={result['observed_sha256']} "
                f"({result['detail']})"
            )
        record(result)

    # -- archived objects (get-only) --------------------------------------
    for item in sampled:
        sha, version = item["sha256"], item["version"]
        provider, key = item["provider"], item["archive_key"]
        base: dict[str, object] = {
            "section": "archive",
            "sha256": sha,
            "version": version,
            "provider": provider,
            "archive_key": key,
            "expected_sha256": sha,
            "observed_sha256": None,
            "outcome": "error",
            "detail": "",
        }
        if dry_run:
            continue
        rows = catalogue.query(sha256=sha, version=version)
        if not rows:
            finish({**base, "detail": "catalogue_entry_missing_for_archive_event"})
            continue
        if item["archived_sha256"] != sha:
            finish(
                {
                    **base,
                    "detail": (
                        f"archive_event_hash_mismatch: event archived_sha256="
                        f"{item['archived_sha256']} catalogue sha256={sha}"
                    ),
                }
            )
            continue
        backend = wired.get(provider)
        if backend is None:
            finish({**base, "detail": f"no_backend_for_provider:{provider}"})
            continue
        gets += 1
        try:
            payload = backend.get(key)
        except (FileNotFoundError, KeyError):
            finish(
                {**base, "outcome": "missing", "detail": f"backend object absent: {provider}/{key}"}
            )
            continue
        except Exception as exc:  # backend-defined errors surface as outcomes
            finish({**base, "detail": f"backend get failed ({type(exc).__name__})"})
            continue
        if not isinstance(payload, (bytes, bytearray)):
            finish({**base, "detail": f"backend returned non-bytes ({type(payload).__name__})"})
            continue
        observed = hashlib.sha256(bytes(payload)).hexdigest()
        entry = rows[0]
        if observed != sha:
            finish(
                {
                    **base,
                    "observed_sha256": observed,
                    "outcome": "mismatch",
                    "detail": f"object sha256 mismatch for {entry.dataset_id}",
                }
            )
        elif entry.size_bytes and len(payload) != entry.size_bytes:
            finish(
                {
                    **base,
                    "observed_sha256": observed,
                    "outcome": "mismatch",
                    "detail": f"object size mismatch: got {len(payload)} catalogue {entry.size_bytes}",
                }
            )
        else:
            finish(
                {**base, "observed_sha256": observed, "outcome": "ok", "detail": "sha256 verified"}
            )

    # -- lake manifests vs catalogue + artifact bytes ----------------------
    lake_manifest_count = 0
    lake_checked = 0
    scanned_keys: set[tuple[str, str]] = set()
    if lake_root is not None:
        root = Path(lake_root)
        manifests = sorted(root.rglob("*.manifest.json")) if root.is_dir() else []
        lake_manifest_count = len(manifests)
        if not root.is_dir():
            diffs.append(f"lake_root_missing: {root}")
        for manifest_path in manifests:
            try:
                rel_key = manifest_path.relative_to(root).as_posix()
            except ValueError:
                rel_key = manifest_path.name
            if manifest_path.is_symlink():
                diffs.append(
                    f"error: provider={LAKE_PROVIDER} key={rel_key} (symlink manifest skipped)"
                )
                continue
            try:
                payload = json.loads(manifest_path.read_text(encoding="utf-8"))
                uri = str(payload["uri"])
                entry = entry_from_lake_manifest(manifest_path, root)
            except (OSError, ValueError, KeyError, CatalogueError) as exc:
                diffs.append(
                    f"mismatch: provider={LAKE_PROVIDER} key={rel_key} "
                    f"unreadable lake manifest ({type(exc).__name__}: {exc})"
                )
                continue
            scanned_keys.add((entry.sha256, entry.version))
            base = {
                "section": "lake",
                "sha256": entry.sha256,
                "version": entry.version,
                "provider": LAKE_PROVIDER,
                "archive_key": rel_key,
                "expected_sha256": entry.sha256,
                "observed_sha256": None,
                "outcome": "error",
                "detail": "",
            }
            if dry_run:
                continue
            lake_checked += 1
            rows = catalogue.query(sha256=entry.sha256, version=entry.version)
            if not rows:
                finish({**base, "outcome": "mismatch", "detail": "lake manifest not in catalogue"})
                continue
            artifact = root / uri
            if not artifact.is_file():
                finish({**base, "outcome": "missing", "detail": f"lake artifact absent: {uri}"})
                continue
            actual_size = artifact.stat().st_size
            if rows[0].size_bytes and actual_size != rows[0].size_bytes:
                finish(
                    {
                        **base,
                        "outcome": "mismatch",
                        "detail": (
                            f"lake artifact size mismatch vs catalogue: "
                            f"{uri} actual={actual_size} catalogue={rows[0].size_bytes}"
                        ),
                    }
                )
            else:
                finish(
                    {
                        **base,
                        "observed_sha256": entry.sha256,
                        "outcome": "ok",
                        "detail": "manifest hash matches catalogue; artifact present",
                    }
                )
        # Reverse direction: catalogue lake rows with no manifest on disk.
        if not dry_run:
            for row in catalogue.query(artifact_type="lake-parquet"):
                if (row.sha256, row.version) in scanned_keys:
                    continue
                finish(
                    {
                        "section": "lake",
                        "sha256": row.sha256,
                        "version": row.version,
                        "provider": LAKE_PROVIDER,
                        "archive_key": row.source_path or row.provenance or row.dataset_id,
                        "expected_sha256": row.sha256,
                        "observed_sha256": None,
                        "outcome": "mismatch",
                        "detail": "catalogue lake entry without manifest under lake_root",
                    }
                )
                lake_checked += 1

    if dry_run:
        verdict = "DRY_RUN"
    elif diffs:
        verdict = "FAIL"
    elif sampled or lake_checked:
        verdict = "PASS"
    else:
        verdict = "FAIL"
        diffs.append("nothing_to_verify: no archived entries sampled and no lake manifests checked")

    outcome_counts: dict[str, int] = {}
    for r in results:
        outcome_counts[str(r["outcome"])] = outcome_counts.get(str(r["outcome"]), 0) + 1

    return IntegrityDrillReport(
        drill_id=drill,
        verdict=verdict,
        seed=seed,
        dry_run=dry_run,
        sample_size=sample_size,
        population_count=len(population),
        sampled_count=len(sampled),
        sampled_keys=tuple(dict(e) for e in sampled),
        lake_root=str(lake_root) if lake_root is not None else None,
        lake_manifest_count=lake_manifest_count,
        lake_checked_count=0 if dry_run else lake_checked,
        results=tuple(results),
        diffs=tuple(diffs),
        outcome_counts=outcome_counts,
        recorded_events=recorded,
        backend_gets=gets,
        override_used=override_used,
        coverage=dict(_COVERAGE),
    )


__all__ = [
    "LAKE_PROVIDER",
    "IntegrityDrillConfig",
    "IntegrityDrillError",
    "IntegrityDrillReport",
    "run_integrity_drill",
]
