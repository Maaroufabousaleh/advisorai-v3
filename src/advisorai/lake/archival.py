"""Incremental archival planner (slice S8): catalogue -> transfer jobs.

Pure/dry-run planner: given catalogue entries (S3), their placement tiers
(S7), per-provider archive events recorded in the catalogue (S8 schema
extension), and the *names* of qualified ``ArchiveBackend`` providers, it
computes the incremental set of entries that still need archival and groups
them into bounded transfer jobs consumable by the S9 transfer queue.
Nothing here reads entry payloads, invokes a backend, moves a file, or
writes the catalogue: providers are only inspected for their ``name``
attribute (plain strings are accepted too), and ``put``/``get``/``verify``
are never called. There is no implicit default provider — with no qualified
provider, eligible entries come back ``blocked`` rather than silently
single-copied.

Delta semantics (per entry, per provider): an entry counts as archived on
a provider only when a *verified* archive event for that provider records
the entry's *current* sha256 under the content-derived archive key
(``entries/<2-hex>/<sha256>``). A verified event with a different
archived sha256 is the changed-since-archive case and re-queues; an
unverified event, or one under an unexpected key, never satisfies.

Two-provider rule: entries are irreplaceable by default (catalogue
fail-closed default, see ``CatalogueEntry.irreplaceable``). An
irreplaceable entry is planned to *every* qualified provider, requires at
least ``required_providers_irreplaceable`` (default 2) qualified providers,
and when fewer are available it is emitted as a flagged ``blocked``
decision with **no job at all** — the planner never silently emits a
single-provider job for an irreplaceable entry. Replaceable entries need
one copy (the first qualified provider).

Tier eligibility and order come from ``ArchivalConfig.eligible_tiers``
(default cold, then warm: coldest first, so the entries most worth
preserving off-host go first). HOT entries are skipped, not queued.

Batch caps: a job is one provider's whole-payload ``copyto`` batch, so its
byte cap bounds the payload held in memory/temp by that boundary (the
archive profile's RAM ceiling is 6.5 GiB; 1 GiB leaves wide margin and
matches the placement ``large_bytes`` threshold already in
``configs/storage.yaml``) and its entry cap bounds per-object overhead and
manifest size. A single entry larger than the byte cap becomes a flagged
singleton job — splitting one file's payload is S9's concern, not a silent
drop here.

Resumability/idempotence: job ids and the plan's manifest hash are
content-derived (canonical JSON over decisions+jobs, excluding
``generated_at``), so re-planning an unchanged catalogue+events yields the
identical manifest at any instant. S9 records a verified archive event per
completed job item; the next plan then only queues what is still missing.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, time
from pathlib import Path

from advisorai.lake.catalogue import PLACEMENT_TIERS, CatalogueEntry
from advisorai.resources.storage_budget import GIB, parse_size

PLAN_SCHEMA = "advisorai.storage-archival-plan.v1"

ACTION_QUEUE = "queue"
ACTION_UP_TO_DATE = "up_to_date"
ACTION_SKIP_INELIGIBLE = "skip_ineligible_tier"
ACTION_BLOCKED = "blocked"

_HEX = set("0123456789abcdef")


class ArchivalError(ValueError):
    """Planner input/config failure (fail-closed; never emits a partial plan)."""


def _canonical(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()


def _parse_dt(value: object) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        dt = value
    elif isinstance(value, date):
        dt = datetime.combine(value, time.min, tzinfo=UTC)
    elif isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        try:
            dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError:
            try:
                dt = datetime.combine(date.fromisoformat(text[:10]), time.min, tzinfo=UTC)
            except ValueError:
                return None
    else:
        return None
    if dt.tzinfo is None or dt.utcoffset() is None:
        dt = dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def archive_key_for_sha256(sha256: str) -> str:
    """Content-derived archive object key for one entry's payload."""
    digest = sha256.lower()
    if len(digest) != 64 or any(c not in _HEX for c in digest):
        raise ArchivalError("archive key requires a 64-hex SHA-256 digest")
    return f"entries/{digest[:2]}/{digest}"


def _provider_name(item: object) -> str:
    """Provider identity from a name or an ArchiveBackend-like object.

    Only the ``name`` attribute is read — the planner never calls a
    backend method."""
    raw = item if isinstance(item, str) else getattr(item, "name", None)
    if not isinstance(raw, str) or not raw.strip():
        raise ArchivalError("archive provider must be a non-blank name or named backend")
    return raw.strip().lower()


@dataclass(frozen=True, slots=True)
class ArchivalConfig:
    """Planner caps/eligibility (``archival:`` block of configs/storage.yaml)."""

    eligible_tiers: tuple[str, ...] = ("cold", "warm")
    max_job_bytes: int = 1 * GIB
    max_entries_per_job: int = 100
    required_providers_irreplaceable: int = 2
    providers: tuple[str, ...] = ("provider_a", "provider_b")

    def __post_init__(self) -> None:
        tiers = tuple(str(t).lower() for t in self.eligible_tiers)
        if not tiers:
            raise ArchivalError("eligible_tiers must be non-empty")
        if len(set(tiers)) != len(tiers):
            raise ArchivalError("eligible_tiers must not repeat a tier")
        unknown = [t for t in tiers if t not in PLACEMENT_TIERS]
        if unknown:
            raise ArchivalError(f"unknown eligible tiers: {unknown}")
        object.__setattr__(self, "eligible_tiers", tiers)
        if isinstance(self.max_job_bytes, bool) or self.max_job_bytes <= 0:
            raise ArchivalError("max_job_bytes must be positive")
        if isinstance(self.max_entries_per_job, bool) or self.max_entries_per_job <= 0:
            raise ArchivalError("max_entries_per_job must be positive")
        if (
            isinstance(self.required_providers_irreplaceable, bool)
            or self.required_providers_irreplaceable < 2
        ):
            # The two-provider requirement is the floor, not a tunable
            # down to one: weakening it in config would silently
            # single-copy irreplaceable entries.
            raise ArchivalError("required_providers_irreplaceable must be at least 2")
        names = tuple(_provider_name(p) for p in self.providers)
        if len(set(names)) != len(names):
            raise ArchivalError("archival provider names must be distinct")
        object.__setattr__(self, "providers", names)

    @classmethod
    def from_mapping(cls, payload: Mapping[str, object]) -> ArchivalConfig:
        document: Mapping[str, object] = payload
        archival = payload.get("archival")
        if isinstance(archival, Mapping):
            document = archival
        allowed = {
            "eligible_tiers",
            "max_job_bytes",
            "max_entries_per_job",
            "required_providers_irreplaceable",
            "providers",
        }
        unknown = set(document) - allowed
        if unknown:
            raise ArchivalError(f"unknown archival keys: {sorted(unknown)}")
        kwargs: dict[str, object] = {}
        if "eligible_tiers" in document:
            raw = document["eligible_tiers"]
            if not isinstance(raw, Sequence) or isinstance(raw, str):
                raise ArchivalError("eligible_tiers must be a list of tiers")
            kwargs["eligible_tiers"] = tuple(str(v) for v in raw)
        if "max_job_bytes" in document:
            kwargs["max_job_bytes"] = parse_size(document["max_job_bytes"])  # type: ignore[arg-type]
        if "max_entries_per_job" in document:
            kwargs["max_entries_per_job"] = int(document["max_entries_per_job"])  # type: ignore[arg-type]
        if "required_providers_irreplaceable" in document:
            kwargs["required_providers_irreplaceable"] = int(  # type: ignore[arg-type]
                document["required_providers_irreplaceable"]
            )
        if "providers" in document:
            raw = document["providers"]
            if not isinstance(raw, Sequence) or isinstance(raw, str):
                raise ArchivalError("providers must be a list of provider names")
            kwargs["providers"] = tuple(str(v) for v in raw)
        return cls(**kwargs)  # type: ignore[arg-type]

    @classmethod
    def from_yaml(cls, path: Path) -> ArchivalConfig:
        import yaml

        payload = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
        if not isinstance(payload, Mapping):
            raise ArchivalError(f"archival config {path} is not a mapping")
        return cls.from_mapping(payload)


@dataclass(frozen=True, slots=True)
class EntryPlan:
    """Delta decision for one catalogue entry."""

    sha256: str
    version: str
    dataset_id: str
    dataset_name: str
    tier: str
    artifact_type: str
    irreplaceable: bool
    size_bytes: int
    source_path: str | None
    archive_key: str
    action: str
    reason_codes: tuple[str, ...]
    providers_already_archived: tuple[str, ...]
    providers_needed: tuple[str, ...]
    flagged: bool = False

    def to_dict(self) -> dict[str, object]:
        return {
            "sha256": self.sha256,
            "version": self.version,
            "dataset_id": self.dataset_id,
            "dataset_name": self.dataset_name,
            "tier": self.tier,
            "artifact_type": self.artifact_type,
            "irreplaceable": self.irreplaceable,
            "size_bytes": self.size_bytes,
            "source_path": self.source_path,
            "archive_key": self.archive_key,
            "action": self.action,
            "reason_codes": list(self.reason_codes),
            "providers_already_archived": list(self.providers_already_archived),
            "providers_needed": list(self.providers_needed),
            "flagged": self.flagged,
        }


@dataclass(frozen=True, slots=True)
class TransferJobItem:
    sha256: str
    version: str
    dataset_id: str
    dataset_name: str
    tier: str
    size_bytes: int
    source_path: str | None
    archive_key: str

    def to_dict(self) -> dict[str, object]:
        return {
            "sha256": self.sha256,
            "version": self.version,
            "dataset_id": self.dataset_id,
            "dataset_name": self.dataset_name,
            "tier": self.tier,
            "size_bytes": self.size_bytes,
            "source_path": self.source_path,
            "archive_key": self.archive_key,
        }


@dataclass(frozen=True, slots=True)
class TransferJob:
    """One provider's bounded batch; consumed by the S9 queue as-is."""

    job_id: str
    provider: str
    entries: tuple[TransferJobItem, ...]
    total_bytes: int
    oversize_singleton: bool = False

    def to_dict(self) -> dict[str, object]:
        return {
            "job_id": self.job_id,
            "provider": self.provider,
            "entry_count": len(self.entries),
            "total_bytes": self.total_bytes,
            "oversize_singleton": self.oversize_singleton,
            "entries": [e.to_dict() for e in self.entries],
        }


@dataclass(frozen=True, slots=True)
class ArchivalPlan:
    """Dry-run output. ``dry_run`` is always True and no transfer is
    executed or implied: S9 turns jobs into transfers later."""

    plan_id: str
    manifest_sha256: str
    generated_at: str
    providers: tuple[str, ...]
    eligible_tiers: tuple[str, ...]
    max_job_bytes: int
    max_entries_per_job: int
    required_providers_irreplaceable: int
    entries: tuple[EntryPlan, ...]
    jobs: tuple[TransferJob, ...]
    dry_run: bool = True
    schema: str = PLAN_SCHEMA

    @property
    def queued_entries(self) -> tuple[EntryPlan, ...]:
        return tuple(e for e in self.entries if e.action == ACTION_QUEUE)

    @property
    def blocked_entries(self) -> tuple[EntryPlan, ...]:
        return tuple(e for e in self.entries if e.action == ACTION_BLOCKED)

    @property
    def flagged_entries(self) -> tuple[EntryPlan, ...]:
        return tuple(e for e in self.entries if e.flagged)

    def to_dict(self) -> dict[str, object]:
        transfer_bytes = sum(j.total_bytes for j in self.jobs)
        return {
            "schema": self.schema,
            "plan_id": self.plan_id,
            "manifest_sha256": self.manifest_sha256,
            "generated_at": self.generated_at,
            "dry_run": self.dry_run,
            "transfers_executed": False,
            "moves_files": False,
            "providers": list(self.providers),
            "eligible_tiers": list(self.eligible_tiers),
            "max_job_bytes": self.max_job_bytes,
            "max_entries_per_job": self.max_entries_per_job,
            "required_providers_irreplaceable": self.required_providers_irreplaceable,
            "entry_count": len(self.entries),
            "queued_entry_count": len(self.queued_entries),
            "up_to_date_count": sum(e.action == ACTION_UP_TO_DATE for e in self.entries),
            "blocked_count": len(self.blocked_entries),
            "flagged_count": len(self.flagged_entries),
            "ineligible_count": sum(
                e.action == ACTION_SKIP_INELIGIBLE for e in self.entries
            ),
            "job_count": len(self.jobs),
            "source_bytes": sum(e.size_bytes for e in self.queued_entries),
            "transfer_bytes": transfer_bytes,
            "jobs": [j.to_dict() for j in self.jobs],
            "entries": [e.to_dict() for e in self.entries],
            "flagged_entries": [e.to_dict() for e in self.flagged_entries],
        }


def _verified_flag(value: object) -> bool:
    if isinstance(value, str):
        return value.strip().lower() in {"true", "1", "yes"}
    return bool(value)


def _event_index(
    events: Sequence[Mapping[str, object]],
) -> dict[tuple[str, str, str], list[dict[str, object]]]:
    """(sha256, version, provider) -> normalized event rows. Malformed
    rows raise (fail-closed) instead of being silently ignored."""
    index: dict[tuple[str, str, str], list[dict[str, object]]] = {}
    for raw in events:
        try:
            sha = str(raw["sha256"]).lower()
            version = str(raw["version"])
            provider = str(raw["provider"]).strip().lower()
            archived_sha = str(raw["archived_sha256"]).lower()
            key = str(raw["archive_key"]).strip()
        except (KeyError, TypeError) as exc:
            raise ArchivalError(f"archive event missing required keys: {exc}") from exc
        if not provider:
            raise ArchivalError("archive event provider cannot be blank")
        row = {
            "archived_sha256": archived_sha,
            "archive_key": key,
            "verified": _verified_flag(raw.get("verified", True)),
        }
        index.setdefault((sha, version, provider), []).append(row)
    return index


def _provider_state(
    entry: CatalogueEntry,
    provider: str,
    expected_key: str,
    index: Mapping[tuple[str, str, str], list[dict[str, object]]],
) -> tuple[bool, str | None]:
    """(satisfied?, miss reason) for one entry/provider pair."""
    rows = index.get((entry.sha256, entry.version, provider), [])
    if not rows:
        return False, "not_archived_on_provider"
    verified = [r for r in rows if r["verified"]]
    for row in verified:
        if row["archived_sha256"] == entry.sha256 and row["archive_key"] == expected_key:
            return True, None
    if not verified:
        return False, "archive_event_unverified"
    if any(r["archived_sha256"] == entry.sha256 for r in verified):
        return False, "archive_event_key_mismatch"
    return False, "changed_since_archive"


def _resolve_providers(
    providers: Sequence[object] | None, config: ArchivalConfig
) -> tuple[str, ...]:
    source: Sequence[object] = config.providers if providers is None else providers
    names = tuple(_provider_name(p) for p in source)
    if len(set(names)) != len(names):
        raise ArchivalError("qualified archive provider names must be distinct")
    return names


def plan_archival_transfers(
    entries: Sequence[CatalogueEntry],
    *,
    archive_events: Sequence[Mapping[str, object]] = (),
    config: ArchivalConfig | None = None,
    providers: Sequence[object] | None = None,
    now: datetime | date | str | None = None,
    plan_id: str | None = None,
) -> ArchivalPlan:
    """Compute the incremental transfer plan. Pure: reads only entry
    fields, event mappings, and provider names; mutates nothing."""
    cfg = config or ArchivalConfig()
    qualified = _resolve_providers(providers, cfg)
    now_dt = _parse_dt(now) or datetime.now(UTC)
    events = list(archive_events)
    index = _event_index(events)

    seen: set[tuple[str, str]] = set()
    for entry in entries:
        identity = (entry.sha256, entry.version)
        if identity in seen:
            raise ArchivalError(f"duplicate catalogue identity in plan input: {identity}")
        seen.add(identity)

    tier_order = {tier: i for i, tier in enumerate(cfg.eligible_tiers)}
    decisions: list[EntryPlan] = []
    # Queued (entry, target providers still missing) in job-fill order.
    queued: list[tuple[CatalogueEntry, tuple[str, ...], str]] = []
    for entry in entries:
        key = archive_key_for_sha256(entry.sha256)
        base: dict[str, object] = {
            "sha256": entry.sha256,
            "version": entry.version,
            "dataset_id": entry.dataset_id,
            "dataset_name": entry.dataset_name,
            "tier": entry.tier,
            "artifact_type": entry.artifact_type,
            "irreplaceable": bool(entry.irreplaceable),
            "size_bytes": int(entry.size_bytes),
            "source_path": entry.source_path,
            "archive_key": key,
        }
        if entry.tier not in tier_order:
            decisions.append(
                EntryPlan(
                    **base,  # type: ignore[arg-type]
                    action=ACTION_SKIP_INELIGIBLE,
                    reason_codes=("tier_not_eligible",),
                    providers_already_archived=(),
                    providers_needed=(),
                )
            )
            continue
        already: list[str] = []
        miss_reasons: dict[str, str] = {}
        for provider in qualified:
            satisfied, reason = _provider_state(entry, provider, key, index)
            if satisfied:
                already.append(provider)
            elif reason is not None:
                miss_reasons[provider] = reason
        targets = (
            qualified
            if entry.irreplaceable
            else qualified[:1]
        )
        required = cfg.required_providers_irreplaceable if entry.irreplaceable else 1
        needed = tuple(p for p in targets if p in miss_reasons)
        if not entry.source_path:
            decisions.append(
                EntryPlan(
                    **base,  # type: ignore[arg-type]
                    action=ACTION_BLOCKED,
                    reason_codes=("missing_source_path",),
                    providers_already_archived=tuple(already),
                    providers_needed=needed,
                    flagged=True,
                )
            )
            continue
        if len(targets) < required:
            reasons = ["insufficient_providers"]
            if entry.irreplaceable:
                reasons.append("irreplaceable_needs_two_providers")
            reasons.extend(sorted(set(miss_reasons.values())))
            decisions.append(
                EntryPlan(
                    **base,  # type: ignore[arg-type]
                    action=ACTION_BLOCKED,
                    reason_codes=tuple(reasons),
                    providers_already_archived=tuple(already),
                    providers_needed=needed,
                    flagged=True,
                )
            )
            continue
        if not needed:
            decisions.append(
                EntryPlan(
                    **base,  # type: ignore[arg-type]
                    action=ACTION_UP_TO_DATE,
                    reason_codes=("already_archived_current",),
                    providers_already_archived=tuple(already),
                    providers_needed=(),
                )
            )
            continue
        reasons_list = sorted({miss_reasons[p] for p in needed})
        oversize = entry.size_bytes > cfg.max_job_bytes
        if oversize:
            reasons_list.append("oversize_singleton")
        decisions.append(
            EntryPlan(
                **base,  # type: ignore[arg-type]
                action=ACTION_QUEUE,
                reason_codes=tuple(reasons_list),
                providers_already_archived=tuple(already),
                providers_needed=needed,
                flagged=oversize,
            )
        )
        queued.append((entry, needed, key))

    # Cold first (config order), then oldest registration, then identity —
    # fully deterministic regardless of input order.
    queued.sort(
        key=lambda item: (
            tier_order[item[0].tier],
            item[0].registered_at or item[0].created_at or "",
            item[0].sha256,
            item[0].version,
        )
    )

    jobs_by_provider: dict[str, list[TransferJob]] = {p: [] for p in qualified}
    per_provider: dict[str, list[TransferJobItem]] = {p: [] for p in qualified}
    per_provider_bytes: dict[str, int] = {p: 0 for p in qualified}

    def flush(provider: str) -> None:
        items = per_provider[provider]
        if not items:
            return
        total = per_provider_bytes[provider]
        job_id = hashlib.sha256(
            _canonical(
                {
                    "provider": provider,
                    "entries": [
                        [i.sha256, i.version, i.archive_key] for i in items
                    ],
                }
            )
        ).hexdigest()[:16]
        jobs_by_provider[provider].append(
            TransferJob(
                job_id=job_id,
                provider=provider,
                entries=tuple(items),
                total_bytes=total,
                oversize_singleton=len(items) == 1 and total > cfg.max_job_bytes,
            )
        )
        per_provider[provider] = []
        per_provider_bytes[provider] = 0

    for entry, needed, key in queued:
        item = TransferJobItem(
            sha256=entry.sha256,
            version=entry.version,
            dataset_id=entry.dataset_id,
            dataset_name=entry.dataset_name,
            tier=entry.tier,
            size_bytes=int(entry.size_bytes),
            source_path=entry.source_path,
            archive_key=key,
        )
        for provider in needed:
            current = per_provider[provider]
            if current and (
                per_provider_bytes[provider] + item.size_bytes > cfg.max_job_bytes
                or len(current) >= cfg.max_entries_per_job
            ):
                flush(provider)
                current = per_provider[provider]
            current.append(item)
            per_provider_bytes[provider] += item.size_bytes
            if len(current) >= cfg.max_entries_per_job:
                flush(provider)
    for provider in qualified:
        flush(provider)
    # Provider order as given, fill order within a provider (cold first).
    jobs = [job for provider in qualified for job in jobs_by_provider[provider]]

    # Decisions are emitted in deterministic identity order; jobs carry
    # their own fill order.
    decisions.sort(key=lambda d: (d.sha256, d.version))
    manifest_payload = {
        "schema": PLAN_SCHEMA,
        "eligible_tiers": list(cfg.eligible_tiers),
        "max_job_bytes": cfg.max_job_bytes,
        "max_entries_per_job": cfg.max_entries_per_job,
        "required_providers_irreplaceable": cfg.required_providers_irreplaceable,
        "providers": list(qualified),
        "entries": [d.to_dict() for d in decisions],
        "jobs": [j.to_dict() for j in jobs],
    }
    manifest_sha256 = hashlib.sha256(_canonical(manifest_payload)).hexdigest()
    return ArchivalPlan(
        plan_id=plan_id or manifest_sha256,
        manifest_sha256=manifest_sha256,
        generated_at=now_dt.isoformat(),
        providers=qualified,
        eligible_tiers=cfg.eligible_tiers,
        max_job_bytes=cfg.max_job_bytes,
        max_entries_per_job=cfg.max_entries_per_job,
        required_providers_irreplaceable=cfg.required_providers_irreplaceable,
        entries=tuple(decisions),
        jobs=tuple(jobs),
    )


def plan_archival_for_catalogue(
    catalogue: object,
    config: ArchivalConfig | None = None,
    *,
    providers: Sequence[object] | None = None,
    now: datetime | date | str | None = None,
    plan_id: str | None = None,
) -> ArchivalPlan:
    """Plan over every catalogue row + its archive events. Read-only:
    only ``query``/``list_archive_events`` are called on the catalogue."""
    entries = catalogue.query()  # type: ignore[attr-defined]
    events = catalogue.list_archive_events()  # type: ignore[attr-defined]
    return plan_archival_transfers(
        entries,
        archive_events=events,
        config=config,
        providers=providers,
        now=now,
        plan_id=plan_id,
    )


__all__ = [
    "ACTION_BLOCKED",
    "ACTION_QUEUE",
    "ACTION_SKIP_INELIGIBLE",
    "ACTION_UP_TO_DATE",
    "PLAN_SCHEMA",
    "ArchivalConfig",
    "ArchivalError",
    "ArchivalPlan",
    "EntryPlan",
    "TransferJob",
    "TransferJobItem",
    "archive_key_for_sha256",
    "plan_archival_for_catalogue",
    "plan_archival_transfers",
]
