"""Retention deletion planner (slice S14): sealed-only, fail-closed, dry-run.

Pure planner: given catalogue entries (S3), their verified archive events
(S8/S9), config-declared per-category retention rules, and caller-attested
sealed/pinned identity sets, it computes the set of entries that *would* be
deletions candidates and emits a deterministic plan. Nothing here reads
entry payloads, moves a file, or unlinks anything: this module contains no
deletion path at all. The executor is a deliberate follow-on that needs
owner authorization (steering: no destructive eviction without it); the
plan hard-codes ``executor_authorized=False`` and constructing a plan with
``executor_authorized=True`` raises, so no caller can launder authorization
through this slice.

Eligibility (all must hold; every failure is an exclusion with a reason
code, never a silent skip):

1. Known placement: the entry's category resolves (explicit hint, else the
   S0 ``classify_storage_category`` walker over ``source_path``) to a known
   S1 category and its tier is a known placement tier. Unknown placement
   excludes — on any doubt, keep.
2. An explicit retention rule exists for that category. Categories with no
   rule are refused (fail-closed allowlist); shipped defaults are
   ``retain_indefinitely`` for every category except ``spool``.
3. The entry is sealed/closed. The catalogue has no sealed column, so
   sealing is an explicit caller attestation (``sealed`` identities, e.g.
   from the compaction/lake-close path); unattested entries are excluded
   ``not_sealed``. Available attestations at plan time are the caller's
   responsibility — the S10 retrieval-cache pins are likewise transient,
   so ``pinned`` identities are snapshotted by the caller.
4. Not pinned/in-use, not missing its source path.
5. Archive proof: irreplaceable entries (the catalogue fail-closed
   default) require at least ``required_providers_irreplaceable`` (floor
   2, not tunable down) *distinct providers* with a verified archive event
   recording the entry's current sha256 under the content-derived archive
   key — the same satisfaction test as the S8 archival planner. A rule may
   additionally require one verified archive for replaceable entries
   (``require_verified_archive``); the irreplaceable floor overrides a
   rule that waives it. Unverified, wrong-key, or changed-since-archive
   events never count.
6. The category's age/size rule hits. Age is ``now`` minus the entry's
   reference instant (``registered_at``, else ``created_at``, else
   ``date_end``); an age rule hits only when the age is *strictly greater*
   than ``older_than_days`` (exactly at the threshold does not hit — the
   conservative side), and is unknowable (excluded ``unknown_age``) when
   no reference timestamp parses. A size rule hits at
   ``size_bytes >= min_size_bytes``. When both are declared both must hit.

Every planned candidate lists its path, sha256, byte size, the verified
archive proof events, and the rule hit(s). Each candidate also carries a
ledger-ready record (``ledger_record``) for the future executor: an
idempotency key derived from the plan manifest, and the
``hash_before_unlink_sha256`` the executor must re-verify against the live
file before unlinking, after which it appends the deletion event under
the same key family. That protocol is designed here; executing it is not
in this slice.

Determinism: the manifest hash covers canonical JSON over schema, config,
decisions, and candidate cores (excluding ``generated_at``); re-planning
the same inputs at the same instant yields the identical manifest
regardless of input order. Duplicate catalogue identities and malformed
archive events / identity sets raise rather than emitting a partial plan.
"""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time
from pathlib import Path

from advisorai.lake.archival import archive_key_for_sha256
from advisorai.lake.catalogue import PLACEMENT_TIERS, CatalogueEntry
from advisorai.resources.state_root import classify_storage_category
from advisorai.resources.storage_budget import STORAGE_CATEGORIES, parse_size

PLAN_SCHEMA = "advisorai.storage-retention-plan.v1"
LEDGER_RECORD_SCHEMA = "advisorai.storage-retention-ledger-record.v1"

ACTION_PLAN_DELETE = "plan_delete"
ACTION_EXCLUDE = "exclude"

EXECUTOR_GATE_REASON = (
    "no executor in S14 slice: destructive eviction requires explicit "
    "owner authorization before any unlink; this plan is dry-run only"
)

_HEX = set("0123456789abcdef")
_SECONDS_PER_DAY = 86_400


class RetentionError(ValueError):
    """Retention planner input/config failure (fail-closed; never emits a
    partial plan), or an attempt to authorize execution in this slice."""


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


def _is_sha256(value: object) -> bool:
    return isinstance(value, str) and len(value) == 64 and all(c in _HEX for c in value.lower())


def _identity_set(
    values: Iterable[object] | None,
    *,
    label: str,
) -> frozenset[tuple[str, str | None]]:
    """Normalize attested identities: a 64-hex sha256 string matches any
    version; a ``(sha256, version)`` pair matches exactly. Anything else
    raises — a silently dropped attestation could plan a live entry."""
    normalized: set[tuple[str, str | None]] = set()
    for raw in values or ():
        if isinstance(raw, str) and _is_sha256(raw):
            normalized.add((raw.lower(), None))
            continue
        if isinstance(raw, (tuple, list)) and len(raw) == 2:
            sha, version = raw
            if _is_sha256(sha) and isinstance(version, str) and version.strip():
                normalized.add((str(sha).lower(), version))
                continue
        raise RetentionError(f"malformed {label} identity: {raw!r}")
    return frozenset(normalized)


def _matches(identities: frozenset[tuple[str, str | None]], sha256: str, version: str) -> bool:
    return (sha256, version) in identities or (sha256, None) in identities


def _category_hint_index(
    hints: Mapping[object, object] | None,
) -> dict[tuple[str, str | None], str | None]:
    """Normalize category hints. A hint naming no known category resolves
    to None (unknown placement) instead of falling through to path
    derivation — an explicit caller statement wins over a guess."""
    if hints is None:
        return {}
    normalized: dict[tuple[str, str | None], str | None] = {}
    for raw_key, raw_value in hints.items():
        # Reuse the identity normalization (validates shape fail-closed).
        ((sha, version),) = tuple(_identity_set([raw_key], label="category hint"))
        if not isinstance(raw_value, str):
            raise RetentionError(f"category hint for {raw_key!r} must be a string")
        name = raw_value.strip().lower()
        normalized[(sha, version)] = name if name in STORAGE_CATEGORIES else None
    return normalized


def _resolve_category(
    entry: CatalogueEntry,
    hint_index: Mapping[tuple[str, str | None], str | None],
) -> str | None:
    sha = str(entry.sha256).lower()
    if (sha, entry.version) in hint_index:
        return hint_index[(sha, entry.version)]
    if (sha, None) in hint_index:
        return hint_index[(sha, None)]
    source_path = entry.source_path
    if not source_path or not str(source_path).strip():
        return None
    derived = classify_storage_category(Path(str(source_path)))
    return derived if derived in STORAGE_CATEGORIES else None


def _verified_flag(value: object) -> bool:
    if isinstance(value, str):
        return value.strip().lower() in {"true", "1", "yes"}
    return bool(value)


ArchiveProof = dict[str, object]


def _archive_proof_index(
    events: Sequence[Mapping[str, object]],
) -> dict[tuple[str, str, str], list[dict[str, object]]]:
    """(sha256, version, provider) -> normalized event rows. Malformed
    rows raise (fail-closed), mirroring the S8 archival planner."""
    index: dict[tuple[str, str, str], list[dict[str, object]]] = {}
    for raw in events:
        try:
            sha = str(raw["sha256"]).lower()
            version = str(raw["version"])
            provider = str(raw["provider"]).strip().lower()
            archived_sha = str(raw["archived_sha256"]).lower()
            key = str(raw["archive_key"]).strip()
        except (KeyError, TypeError) as exc:
            raise RetentionError(f"archive event missing required keys: {exc}") from exc
        if not provider:
            raise RetentionError("archive event provider cannot be blank")
        archived_at = raw.get("archived_at")
        row = {
            "archived_sha256": archived_sha,
            "archive_key": key,
            "verified": _verified_flag(raw.get("verified", True)),
            "archived_at": str(archived_at) if archived_at is not None else None,
        }
        index.setdefault((sha, version, provider), []).append(row)
    return index


def _verified_proof(
    entry: CatalogueEntry,
    expected_key: str,
    index: Mapping[tuple[str, str, str], list[dict[str, object]]],
) -> tuple[ArchiveProof, ...]:
    """Verified proof events for this entry: per provider, one row whose
    archived sha256 is the entry's current sha256 under the expected
    content-derived key. Distinct providers, sorted by provider."""
    proof: list[ArchiveProof] = []
    prefix = (entry.sha256, entry.version)
    for (sha, version, provider), rows in index.items():
        if (sha, version) != prefix:
            continue
        for row in rows:
            if (
                row["verified"]
                and row["archived_sha256"] == entry.sha256
                and row["archive_key"] == expected_key
            ):
                proof.append(
                    {
                        "provider": provider,
                        "archive_key": row["archive_key"],
                        "archived_sha256": row["archived_sha256"],
                        "archived_at": row["archived_at"],
                        "verified": True,
                    }
                )
                break
    proof.sort(key=lambda p: str(p["provider"]))
    return tuple(proof)


@dataclass(frozen=True, slots=True)
class RetentionRule:
    """One category's retention rule. Exactly one shape is valid: explicit
    ``retain_indefinitely``, or at least one age/size criterion (both must
    hit when both are declared)."""

    older_than_days: float | None = None
    min_size_bytes: int | None = None
    require_verified_archive: bool = True
    retain_indefinitely: bool = False

    def __post_init__(self) -> None:
        if not isinstance(self.retain_indefinitely, bool):
            raise RetentionError("retain_indefinitely must be a boolean")
        if not isinstance(self.require_verified_archive, bool):
            raise RetentionError("require_verified_archive must be a boolean")
        if self.older_than_days is not None:
            days = self.older_than_days
            if isinstance(days, bool) or not isinstance(days, (int, float)):
                raise RetentionError("older_than_days must be a number")
            if not math.isfinite(float(days)) or float(days) < 0:
                raise RetentionError("older_than_days must be finite and non-negative")
            object.__setattr__(self, "older_than_days", float(days))
        if self.min_size_bytes is not None:
            size = self.min_size_bytes
            if isinstance(size, bool) or not isinstance(size, int) or size < 0:
                raise RetentionError("min_size_bytes must be a non-negative integer")
        if self.retain_indefinitely and (
            self.older_than_days is not None or self.min_size_bytes is not None
        ):
            raise RetentionError("retain_indefinitely cannot combine with age/size criteria")
        if (
            not self.retain_indefinitely
            and self.older_than_days is None
            and self.min_size_bytes is None
        ):
            raise RetentionError(
                "retention rule needs older_than_days and/or min_size_bytes, "
                "or retain_indefinitely: true"
            )

    def to_dict(self) -> dict[str, object]:
        return {
            "older_than_days": self.older_than_days,
            "min_size_bytes": self.min_size_bytes,
            "require_verified_archive": self.require_verified_archive,
            "retain_indefinitely": self.retain_indefinitely,
        }

    @classmethod
    def from_mapping(cls, payload: Mapping[str, object]) -> RetentionRule:
        allowed = {
            "older_than_days",
            "min_size_bytes",
            "require_verified_archive",
            "retain_indefinitely",
        }
        unknown = set(payload) - allowed
        if unknown:
            raise RetentionError(f"unknown retention rule keys: {sorted(unknown)}")
        kwargs: dict[str, object] = {}
        if "older_than_days" in payload:
            raw = payload["older_than_days"]
            if isinstance(raw, bool) or not isinstance(raw, (int, float)):
                raise RetentionError("older_than_days must be a number")
            kwargs["older_than_days"] = float(raw)
        if "min_size_bytes" in payload:
            kwargs["min_size_bytes"] = parse_size(payload["min_size_bytes"])  # type: ignore[arg-type]
        if "require_verified_archive" in payload:
            kwargs["require_verified_archive"] = bool(payload["require_verified_archive"])
        if "retain_indefinitely" in payload:
            kwargs["retain_indefinitely"] = bool(payload["retain_indefinitely"])
        return cls(**kwargs)  # type: ignore[arg-type]


def _default_categories() -> dict[str, RetentionRule]:
    """Extremely conservative shipped defaults, mirroring
    ``configs/storage.yaml``: only sealed spool payloads older than 30d
    that carry verified archive proof may ever be planned; every other
    category retains indefinitely."""
    categories = {name: RetentionRule(retain_indefinitely=True) for name in STORAGE_CATEGORIES}
    categories["spool"] = RetentionRule(older_than_days=30.0, require_verified_archive=True)
    return categories


@dataclass(frozen=True, slots=True)
class RetentionConfig:
    """Per-category rules (``retention:`` block of configs/storage.yaml).
    A category absent from ``categories`` has no rule and is refused."""

    categories: Mapping[str, RetentionRule] = field(default_factory=_default_categories)
    required_providers_irreplaceable: int = 2

    def __post_init__(self) -> None:
        normalized: dict[str, RetentionRule] = {}
        for raw_name, rule in dict(self.categories).items():
            name = str(raw_name).strip().lower()
            if name not in STORAGE_CATEGORIES:
                raise RetentionError(f"unknown retention category: {raw_name!r}")
            if name in normalized:
                raise RetentionError(f"duplicate retention category: {name!r}")
            if not isinstance(rule, RetentionRule):
                raise RetentionError(f"retention rule for {name!r} must be a RetentionRule")
            normalized[name] = rule
        object.__setattr__(self, "categories", normalized)
        req = self.required_providers_irreplaceable
        if isinstance(req, bool) or not isinstance(req, int) or req < 2:
            # Floor, not a tunable down to one: weakening it in config
            # would let irreplaceable entries be planned on a single copy.
            raise RetentionError("required_providers_irreplaceable must be at least 2")

    def rule_for(self, category: str) -> RetentionRule | None:
        return self.categories.get(category)

    @classmethod
    def from_mapping(cls, payload: Mapping[str, object]) -> RetentionConfig:
        document: Mapping[str, object] = payload
        retention = payload.get("retention")
        if isinstance(retention, Mapping):
            document = retention
        allowed = {"categories", "required_providers_irreplaceable"}
        unknown = set(document) - allowed
        if unknown:
            raise RetentionError(f"unknown retention keys: {sorted(unknown)}")
        kwargs: dict[str, object] = {}
        if "categories" in document:
            raw = document["categories"]
            if not isinstance(raw, Mapping):
                raise RetentionError("retention categories must be a mapping")
            rules: dict[str, RetentionRule] = {}
            for name, rule_payload in raw.items():
                if not isinstance(rule_payload, Mapping):
                    raise RetentionError(f"retention rule for {name!r} must be a mapping")
                rules[str(name)] = RetentionRule.from_mapping(rule_payload)
            kwargs["categories"] = rules
        if "required_providers_irreplaceable" in document:
            kwargs["required_providers_irreplaceable"] = int(  # type: ignore[arg-type]
                document["required_providers_irreplaceable"]
            )
        return cls(**kwargs)  # type: ignore[arg-type]

    @classmethod
    def from_yaml(cls, path: Path) -> RetentionConfig:
        import yaml

        payload = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
        if not isinstance(payload, Mapping):
            raise RetentionError(f"retention config {path} is not a mapping")
        return cls.from_mapping(payload)


@dataclass(frozen=True, slots=True)
class RetentionDecision:
    """Eligibility decision for one catalogue entry (planned or excluded,
    with every exclusion reason that applies)."""

    sha256: str
    version: str
    dataset_id: str
    dataset_name: str
    category: str | None
    tier: str
    artifact_type: str
    irreplaceable: bool
    path: str | None
    size_bytes: int
    sealed: bool
    pinned: bool
    verified_archive_providers: tuple[str, ...]
    archive_proof: tuple[ArchiveProof, ...]
    required_verified_archives: int
    age_seconds: int | None
    action: str
    reason_codes: tuple[str, ...]
    rule_hits: tuple[str, ...]

    def to_dict(self) -> dict[str, object]:
        return {
            "sha256": self.sha256,
            "version": self.version,
            "dataset_id": self.dataset_id,
            "dataset_name": self.dataset_name,
            "category": self.category,
            "tier": self.tier,
            "artifact_type": self.artifact_type,
            "irreplaceable": self.irreplaceable,
            "path": self.path,
            "size_bytes": self.size_bytes,
            "sealed": self.sealed,
            "pinned": self.pinned,
            "verified_archive_providers": list(self.verified_archive_providers),
            "verified_archive_count": len(self.verified_archive_providers),
            "required_verified_archives": self.required_verified_archives,
            "archive_proof": [dict(p) for p in self.archive_proof],
            "age_seconds": self.age_seconds,
            "action": self.action,
            "reason_codes": list(self.reason_codes),
            "rule_hits": list(self.rule_hits),
        }


@dataclass(frozen=True, slots=True)
class DeletionCandidate:
    """One planned deletion: everything an executor needs to act safely
    later, and nothing it may skip re-checking."""

    sha256: str
    version: str
    dataset_id: str
    dataset_name: str
    category: str
    tier: str
    artifact_type: str
    irreplaceable: bool
    path: str
    size_bytes: int
    age_seconds: int | None
    rule_hits: tuple[str, ...]
    archive_proof: tuple[ArchiveProof, ...]
    verified_archive_providers: tuple[str, ...]
    plan_id: str
    manifest_sha256: str
    generated_at: str

    @property
    def bytes(self) -> int:
        return self.size_bytes

    @property
    def idempotency_key(self) -> str:
        return f"storage-retention:{self.plan_id}:{self.sha256}:{self.version}"

    def ledger_record(self) -> dict[str, object]:
        """Ledger-ready record for the future (authorized) executor.

        Protocol: re-hash ``path`` and require it to equal
        ``hash_before_unlink_sha256`` (and the byte size to still match)
        immediately before unlink; then append the deletion event under
        ``idempotency_key`` + ``:deleted``. This slice writes no ledger
        row and unlinks nothing."""
        return {
            "schema": LEDGER_RECORD_SCHEMA,
            "event_type": "storage.retention.plan_candidate",
            "idempotency_key": self.idempotency_key,
            "plan_id": self.plan_id,
            "manifest_sha256": self.manifest_sha256,
            "generated_at": self.generated_at,
            "path": self.path,
            "sha256": self.sha256,
            "version": self.version,
            "bytes": self.size_bytes,
            "dataset_id": self.dataset_id,
            "dataset_name": self.dataset_name,
            "category": self.category,
            "tier": self.tier,
            "artifact_type": self.artifact_type,
            "irreplaceable": self.irreplaceable,
            "age_seconds": self.age_seconds,
            "rule_hits": list(self.rule_hits),
            "verified_archive_providers": list(self.verified_archive_providers),
            "archive_proof": [dict(p) for p in self.archive_proof],
            "hash_before_unlink_sha256": self.sha256,
            "executor_authorized": False,
            "executor_protocol": (
                "re-hash path and require sha256 == hash_before_unlink_sha256 "
                "and bytes unchanged immediately before unlink; then append "
                "deletion event under idempotency_key + ':deleted'"
            ),
        }

    def to_dict(self) -> dict[str, object]:
        return {
            "path": self.path,
            "sha256": self.sha256,
            "version": self.version,
            "bytes": self.size_bytes,
            "dataset_id": self.dataset_id,
            "dataset_name": self.dataset_name,
            "category": self.category,
            "tier": self.tier,
            "artifact_type": self.artifact_type,
            "irreplaceable": self.irreplaceable,
            "age_seconds": self.age_seconds,
            "rule_hits": list(self.rule_hits),
            "verified_archive_providers": list(self.verified_archive_providers),
            "archive_proof": [dict(p) for p in self.archive_proof],
            "idempotency_key": self.idempotency_key,
            "hash_before_unlink_sha256": self.sha256,
            "ledger_record": self.ledger_record(),
        }


@dataclass(frozen=True, slots=True)
class RetentionPlan:
    """Dry-run output. ``dry_run`` is always True, no deletion is executed
    or implied, and ``executor_authorized`` can never be True in this
    slice: constructing a plan claiming otherwise raises."""

    plan_id: str
    manifest_sha256: str
    generated_at: str
    required_providers_irreplaceable: int
    categories: tuple[str, ...]
    entries: tuple[RetentionDecision, ...]
    candidates: tuple[DeletionCandidate, ...]
    dry_run: bool = True
    deletions_executed: bool = False
    executor_authorized: bool = False
    schema: str = PLAN_SCHEMA

    def __post_init__(self) -> None:
        if self.executor_authorized:
            raise RetentionError(
                "retention executor is not authorized in the S14 planner slice; "
                + EXECUTOR_GATE_REASON
            )
        if not self.dry_run:
            raise RetentionError("retention plans are always dry-run in this slice")
        if self.deletions_executed:
            raise RetentionError("the S14 planner executes no deletions")

    @property
    def planned_entries(self) -> tuple[RetentionDecision, ...]:
        return tuple(e for e in self.entries if e.action == ACTION_PLAN_DELETE)

    @property
    def excluded_entries(self) -> tuple[RetentionDecision, ...]:
        return tuple(e for e in self.entries if e.action == ACTION_EXCLUDE)

    def ledger_records(self) -> tuple[dict[str, object], ...]:
        """Ledger-ready candidate records (see DeletionCandidate)."""
        return tuple(c.ledger_record() for c in self.candidates)

    def to_dict(self) -> dict[str, object]:
        return {
            "schema": self.schema,
            "plan_id": self.plan_id,
            "manifest_sha256": self.manifest_sha256,
            "generated_at": self.generated_at,
            "dry_run": self.dry_run,
            "deletions_executed": False,
            "executor": {
                "authorized": False,
                "reason": EXECUTOR_GATE_REASON,
                "hash_before_unlink_required": True,
            },
            "required_providers_irreplaceable": self.required_providers_irreplaceable,
            "categories_with_rules": list(self.categories),
            "entry_count": len(self.entries),
            "planned_count": len(self.candidates),
            "excluded_count": len(self.excluded_entries),
            "planned_bytes": sum(c.size_bytes for c in self.candidates),
            "candidates": [c.to_dict() for c in self.candidates],
            "entries": [e.to_dict() for e in self.entries],
        }


def _age_reference(entry: CatalogueEntry) -> datetime | None:
    for value in (entry.registered_at, entry.created_at, entry.date_end):
        parsed = _parse_dt(value)
        if parsed is not None:
            return parsed
    return None


def plan_retention(
    entries: Sequence[CatalogueEntry],
    *,
    archive_events: Sequence[Mapping[str, object]] = (),
    config: RetentionConfig | None = None,
    sealed: Iterable[object] | None = None,
    pinned: Iterable[object] | None = None,
    categories: Mapping[object, object] | None = None,
    now: datetime | date | str | None = None,
    plan_id: str | None = None,
) -> RetentionPlan:
    """Compute the retention deletion plan. Pure: reads only entry fields,
    event mappings, and the attested identity sets; mutates nothing and
    touches no file."""
    cfg = config or RetentionConfig()
    now_dt = _parse_dt(now) or datetime.now(UTC)
    sealed_ids = _identity_set(sealed, label="sealed")
    pinned_ids = _identity_set(pinned, label="pinned")
    hint_index = _category_hint_index(categories)
    index = _archive_proof_index(list(archive_events))

    seen: set[tuple[str, str]] = set()
    for entry in entries:
        identity = (entry.sha256, entry.version)
        if identity in seen:
            raise RetentionError(f"duplicate catalogue identity in plan input: {identity}")
        seen.add(identity)

    decisions: list[RetentionDecision] = []
    planned: list[CatalogueEntry] = []
    # Working state per planned entry, kept beside the entry until the
    # manifest hash (and thus each candidate's ledger binding) exists.
    pending: dict[tuple[str, str], dict[str, object]] = {}

    for entry in entries:
        sha = entry.sha256
        version = entry.version
        category = _resolve_category(entry, hint_index)
        tier = str(entry.tier)
        is_sealed = _matches(sealed_ids, sha, version)
        is_pinned = _matches(pinned_ids, sha, version)
        proof = _verified_proof(entry, archive_key_for_sha256(sha), index)
        providers = tuple(str(p["provider"]) for p in proof)
        ref = _age_reference(entry)
        age_seconds = int((now_dt - ref).total_seconds()) if ref is not None else None

        rule = cfg.rule_for(category) if category is not None else None
        if entry.irreplaceable:
            required = cfg.required_providers_irreplaceable
        elif rule is not None and rule.require_verified_archive:
            required = 1
        else:
            required = 0

        exclusions: list[str] = []
        rule_hits: list[str] = []
        if category is None or tier not in PLACEMENT_TIERS:
            exclusions.append("unknown_placement")
        elif rule is None:
            exclusions.append("no_retention_rule")
        elif rule.retain_indefinitely:
            exclusions.append("retain_indefinitely")

        if not is_sealed:
            exclusions.append("not_sealed")
        if is_pinned:
            exclusions.append("pinned_in_use")
        if not entry.source_path or not str(entry.source_path).strip():
            exclusions.append("missing_source_path")

        if rule is not None and not rule.retain_indefinitely and category is not None:
            if len(providers) < required:
                if entry.irreplaceable:
                    exclusions.append("irreplaceable_insufficient_verified_archives")
                else:
                    exclusions.append("unarchived_required")
            if rule.older_than_days is not None:
                threshold = rule.older_than_days * _SECONDS_PER_DAY
                if age_seconds is None:
                    exclusions.append("unknown_age")
                elif age_seconds > threshold:
                    rule_hits.append(f"older_than_days:{rule.older_than_days:g}")
                else:
                    exclusions.append("age_not_exceeded")
            if rule.min_size_bytes is not None:
                if int(entry.size_bytes) >= rule.min_size_bytes:
                    rule_hits.append(f"min_size_bytes:{rule.min_size_bytes}")
                else:
                    exclusions.append("size_below_minimum")

        action = ACTION_PLAN_DELETE if not exclusions else ACTION_EXCLUDE
        reason_codes = tuple(exclusions) if exclusions else ("retention_rule_hit",)
        decisions.append(
            RetentionDecision(
                sha256=sha,
                version=version,
                dataset_id=entry.dataset_id,
                dataset_name=entry.dataset_name,
                category=category,
                tier=tier,
                artifact_type=entry.artifact_type,
                irreplaceable=bool(entry.irreplaceable),
                path=entry.source_path,
                size_bytes=int(entry.size_bytes),
                sealed=is_sealed,
                pinned=is_pinned,
                verified_archive_providers=providers,
                archive_proof=proof,
                required_verified_archives=required,
                age_seconds=age_seconds,
                action=action,
                reason_codes=reason_codes,
                rule_hits=tuple(rule_hits),
            )
        )
        if action == ACTION_PLAN_DELETE:
            planned.append(entry)
            pending[(sha, version)] = {
                "age_seconds": age_seconds,
                "rule_hits": tuple(rule_hits),
                "archive_proof": proof,
                "verified_archive_providers": providers,
                "category": category,
            }

    decisions.sort(key=lambda d: (d.sha256, d.version))

    # Oldest first (the entries retention most wants gone), then identity —
    # fully deterministic regardless of input order. Size-only rules may
    # have no age; those sort last within the deterministic order.
    def _planned_sort_key(entry: CatalogueEntry) -> tuple[int, str, str]:
        age = pending[(entry.sha256, entry.version)]["age_seconds"]
        # Oldest (largest age) first; age-less entries last. The final
        # identity components keep the order fully deterministic.
        return (
            (-int(age), entry.sha256, entry.version)
            if age is not None
            else (1, entry.sha256, entry.version)
        )

    planned.sort(key=_planned_sort_key)

    def candidate_core(entry: CatalogueEntry) -> dict[str, object]:
        state = pending[(entry.sha256, entry.version)]
        return {
            "sha256": entry.sha256,
            "version": entry.version,
            "dataset_id": entry.dataset_id,
            "dataset_name": entry.dataset_name,
            "category": state["category"],
            "tier": entry.tier,
            "artifact_type": entry.artifact_type,
            "irreplaceable": bool(entry.irreplaceable),
            "path": entry.source_path,
            "bytes": int(entry.size_bytes),
            "age_seconds": state["age_seconds"],
            "rule_hits": list(state["rule_hits"]),  # type: ignore[arg-type]
            "verified_archive_providers": list(state["verified_archive_providers"]),  # type: ignore[arg-type]
            "archive_proof": [dict(p) for p in state["archive_proof"]],  # type: ignore[arg-type]
        }

    manifest_payload = {
        "schema": PLAN_SCHEMA,
        "required_providers_irreplaceable": cfg.required_providers_irreplaceable,
        "categories": {name: cfg.categories[name].to_dict() for name in sorted(cfg.categories)},
        "entries": [d.to_dict() for d in decisions],
        "candidates": [candidate_core(e) for e in planned],
    }
    manifest_sha256 = hashlib.sha256(_canonical(manifest_payload)).hexdigest()
    resolved_plan_id = plan_id or manifest_sha256
    generated_at = now_dt.isoformat()

    candidates: list[DeletionCandidate] = []
    for entry in planned:
        state = pending[(entry.sha256, entry.version)]
        candidates.append(
            DeletionCandidate(
                sha256=entry.sha256,
                version=entry.version,
                dataset_id=entry.dataset_id,
                dataset_name=entry.dataset_name,
                category=str(state["category"]),
                tier=entry.tier,
                artifact_type=entry.artifact_type,
                irreplaceable=bool(entry.irreplaceable),
                path=str(entry.source_path),
                size_bytes=int(entry.size_bytes),
                age_seconds=state["age_seconds"],  # type: ignore[arg-type]
                rule_hits=tuple(state["rule_hits"]),  # type: ignore[arg-type]
                archive_proof=tuple(state["archive_proof"]),  # type: ignore[arg-type]
                verified_archive_providers=tuple(state["verified_archive_providers"]),  # type: ignore[arg-type]
                plan_id=resolved_plan_id,
                manifest_sha256=manifest_sha256,
                generated_at=generated_at,
            )
        )

    return RetentionPlan(
        plan_id=resolved_plan_id,
        manifest_sha256=manifest_sha256,
        generated_at=generated_at,
        required_providers_irreplaceable=cfg.required_providers_irreplaceable,
        categories=tuple(sorted(cfg.categories)),
        entries=tuple(decisions),
        candidates=tuple(candidates),
    )


def plan_retention_for_catalogue(
    catalogue: object,
    config: RetentionConfig | None = None,
    *,
    sealed: Iterable[object] | None = None,
    pinned: Iterable[object] | None = None,
    categories: Mapping[object, object] | None = None,
    now: datetime | date | str | None = None,
    plan_id: str | None = None,
) -> RetentionPlan:
    """Plan over every catalogue row + its archive events. Read-only:
    only ``query``/``list_archive_events`` are called on the catalogue.
    ``sealed``/``pinned`` attestations are the caller's (the catalogue
    stores neither); with none supplied every entry is excluded
    ``not_sealed`` — fail-closed, never assumed."""
    entries = catalogue.query()  # type: ignore[attr-defined]
    events = catalogue.list_archive_events()  # type: ignore[attr-defined]
    return plan_retention(
        entries,
        archive_events=events,
        config=config,
        sealed=sealed,
        pinned=pinned,
        categories=categories,
        now=now,
        plan_id=plan_id,
    )


__all__ = [
    "ACTION_EXCLUDE",
    "ACTION_PLAN_DELETE",
    "EXECUTOR_GATE_REASON",
    "LEDGER_RECORD_SCHEMA",
    "PLAN_SCHEMA",
    "DeletionCandidate",
    "RetentionConfig",
    "RetentionDecision",
    "RetentionError",
    "RetentionPlan",
    "RetentionRule",
    "plan_retention",
    "plan_retention_for_catalogue",
]
