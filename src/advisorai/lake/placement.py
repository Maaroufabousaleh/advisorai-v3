"""Storage placement tiers HOT/WARM/COLD (slice S7): policy + dry-run plan.

Pure decision engine over ``CatalogueEntry`` rows (S3). It assigns a
*desired* placement tier per entry, gates every change through hysteresis
and a minimum dwell time in the current tier (no flapping on re-plan),
applies S1 pressure shedding and per-tier budget demotion, and emits a
dry-run move plan. Nothing here moves, copies, or deletes a file: applying
a plan only updates catalogue metadata (``tier`` column plus an append-only
``placement_decisions`` log, see ``StorageCatalogue.apply_placement_plan``).
S8 (archival planner) / S9 (transfer queue) consume the plan's moves later.

Steering-tier definitions mapped onto catalogue fields:

- HOT:   active datasets / current state / features / models — hard-hot
  artifact types (ledger/current-state), recently accessed gold features
  and model artifacts.
- WARM:  recent history, computed features, recent experiments, and the
  bounded retrieval cache (large but recently used) — silver/gold or
  experiment entries inside the warm window, default tier.
- COLD:  old immutable and provider snapshots, completed experiments,
  completed artifacts / docs, large reproducibility payloads — hard-cold
  artifact types (spool archives, backups, documents), large provider
  snapshots, and anything idle beyond ``cold_after_days``.

Recency reference, in order: an explicit access hint (or the catalogue's
``last_accessed_at`` when tracked), else ``registered_at``, else
``created_at``, else the entry's date range. No usable timestamp ⇒ the
entry keeps its current tier (fail-closed ``unknown_recency_keep``).

Per-tier budgets are derived from the S1 category caps by an explicit
partition of the 100 GiB total (``configs/storage.yaml`` ``placement:``
block): HOT = spool + ledgers (actively written / current state must stay
local), WARM = lake + artifacts (closed partitions and computed
artifacts), COLD = backups + evidence (retained copies and docs expected
offline; an over-budget COLD is reported, never demoted further).
``PlacementConfig.for_categories`` performs exactly this derivation when a
config carries no explicit ``tier_budgets``.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time
from enum import StrEnum
from pathlib import Path

from advisorai.lake.catalogue import PLACEMENT_TIERS, CatalogueEntry
from advisorai.resources.storage_budget import GIB, PressureLevel, parse_size

PLAN_SCHEMA = "advisorai.storage-placement-plan.v1"

_TIER_RANK = {tier: i for i, tier in enumerate(PLACEMENT_TIERS)}  # hot0 warm1 cold2

DEFAULT_HOT_ARTIFACT_TYPES = frozenset(
    {"ledger", "ledgers", "current-state", "state", "active-dataset", "active"}
)
DEFAULT_COLD_ARTIFACT_TYPES = frozenset(
    {
        "spool-archive",
        "archive-bundle",
        "backup",
        "document",
        "evidence",
        "evidence-doc",
        "snapshot-archive",
    }
)
# Steering: features/models belong in HOT while recent.
_HOT_RECENT_ARTIFACT_TYPES = frozenset({"feature", "features", "model", "models"})
_DOC_SUFFIXES = (".md", ".rst", ".pdf", ".txt")


def _parse_dt(value: object) -> datetime | None:
    """Parse an ISO date/datetime to aware UTC; None when unusable."""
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


def _canonical(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()


class PlacementAction(StrEnum):
    KEEP = "keep"
    MOVE = "move"
    BLOCKED_HYSTERESIS = "blocked_hysteresis"
    BLOCKED_MIN_AGE = "blocked_min_age"


@dataclass(frozen=True, slots=True)
class PlacementConfig:
    """Thresholds/rule sets for the placement policy (configs/storage.yaml)."""

    hot_within_days: float = 7.0
    warm_within_days: float = 30.0
    cold_after_days: float = 90.0
    hysteresis_days: float = 3.0
    min_age_in_tier_hours: float = 48.0
    large_bytes: int = 1 * GIB
    tier_budget_bytes: Mapping[str, int] = field(default_factory=dict)
    hot_artifact_types: frozenset[str] = DEFAULT_HOT_ARTIFACT_TYPES
    cold_artifact_types: frozenset[str] = DEFAULT_COLD_ARTIFACT_TYPES

    def __post_init__(self) -> None:
        if not (0 < self.hot_within_days <= self.warm_within_days < self.cold_after_days):
            raise ValueError("require 0 < hot_within_days <= warm_within_days < cold_after_days")
        if self.hysteresis_days < 0:
            raise ValueError("hysteresis_days cannot be negative")
        if self.min_age_in_tier_hours < 0:
            raise ValueError("min_age_in_tier_hours cannot be negative")
        if self.large_bytes <= 0:
            raise ValueError("large_bytes must be positive")
        budgets = dict(self.tier_budget_bytes)
        for tier, cap in budgets.items():
            if tier not in PLACEMENT_TIERS:
                raise ValueError(f"unknown placement tier: {tier!r}")
            if isinstance(cap, bool) or cap <= 0:
                raise ValueError(f"tier budget for {tier!r} must be positive")
        object.__setattr__(self, "tier_budget_bytes", budgets)
        object.__setattr__(
            self, "hot_artifact_types", frozenset(t.lower() for t in self.hot_artifact_types)
        )
        object.__setattr__(
            self, "cold_artifact_types", frozenset(t.lower() for t in self.cold_artifact_types)
        )

    @classmethod
    def for_categories(cls, category_bytes: Mapping[str, int], **kw: object) -> PlacementConfig:
        """Derive tier budgets from S1 caps: hot=spool+ledgers,
        warm=lake+artifacts, cold=backups+evidence (sums to the S1 total
        when all six categories are present). Missing categories count 0
        and are omitted when the derived budget would be 0."""
        derived = {
            "hot": int(category_bytes.get("spool", 0)) + int(category_bytes.get("ledgers", 0)),
            "warm": int(category_bytes.get("lake", 0)) + int(category_bytes.get("artifacts", 0)),
            "cold": int(category_bytes.get("backups", 0))
            + int(category_bytes.get("evidence", 0)),
        }
        budgets = {k: v for k, v in derived.items() if v > 0}
        return cls(tier_budget_bytes=budgets, **kw)  # type: ignore[arg-type]

    # -- config loading ----------------------------------------------------
    @classmethod
    def from_mapping(
        cls, payload: Mapping[str, object], *, category_bytes: Mapping[str, int] | None = None
    ) -> PlacementConfig:
        document: Mapping[str, object] = payload
        placement = payload.get("placement")
        if isinstance(placement, Mapping):
            document = placement
        allowed = {
            "hot_within_days",
            "warm_within_days",
            "cold_after_days",
            "hysteresis_days",
            "min_age_in_tier_hours",
            "large_bytes",
            "tier_budgets",
            "tier_budget_bytes",
            "hot_artifact_types",
            "cold_artifact_types",
        }
        unknown = set(document) - allowed
        if unknown:
            raise ValueError(f"unknown placement keys: {sorted(unknown)}")
        kwargs: dict[str, object] = {}
        for key in (
            "hot_within_days",
            "warm_within_days",
            "cold_after_days",
            "hysteresis_days",
            "min_age_in_tier_hours",
        ):
            if key in document:
                kwargs[key] = float(document[key])  # type: ignore[arg-type]
        if "large_bytes" in document:
            kwargs["large_bytes"] = parse_size(document["large_bytes"])  # type: ignore[arg-type]
        raw_budgets = document.get("tier_budgets", document.get("tier_budget_bytes"))
        if raw_budgets is not None:
            if not isinstance(raw_budgets, Mapping):
                raise ValueError("tier_budgets must be a mapping of tier to size")
            kwargs["tier_budget_bytes"] = {
                str(k): parse_size(v)  # type: ignore[arg-type]
                for k, v in raw_budgets.items()
            }
        for key in ("hot_artifact_types", "cold_artifact_types"):
            if key in document:
                raw = document[key]
                if not isinstance(raw, Sequence) or isinstance(raw, str):
                    raise ValueError(f"{key} must be a list of artifact types")
                kwargs[key] = frozenset(str(v).lower() for v in raw)
        config = cls(**kwargs)  # type: ignore[arg-type]
        if not config.tier_budget_bytes and category_bytes is not None:
            config = cls.for_categories(
                category_bytes,
                hot_within_days=config.hot_within_days,
                warm_within_days=config.warm_within_days,
                cold_after_days=config.cold_after_days,
                hysteresis_days=config.hysteresis_days,
                min_age_in_tier_hours=config.min_age_in_tier_hours,
                large_bytes=config.large_bytes,
                hot_artifact_types=config.hot_artifact_types,
                cold_artifact_types=config.cold_artifact_types,
            )
        return config

    @classmethod
    def from_yaml(cls, path: Path, *, category_bytes: Mapping[str, int] | None = None) -> PlacementConfig:
        import yaml

        payload = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
        if not isinstance(payload, Mapping):
            raise ValueError(f"placement config {path} is not a mapping")
        if category_bytes is None and isinstance(payload.get("storage"), Mapping):
            storage = payload["storage"]
            raw_categories = storage.get("categories", storage.get("category_bytes"))
            if isinstance(raw_categories, Mapping):
                category_bytes = {
                    str(k): parse_size(v) for k, v in raw_categories.items()  # type: ignore[arg-type]
                }
        return cls.from_mapping(payload, category_bytes=category_bytes)


@dataclass(frozen=True, slots=True)
class PlacementDecision:
    """One entry's decided placement. ``effective_tier`` is where the entry
    lands if the plan is applied (desired, unless hysteresis/min-age block)."""

    sha256: str
    version: str
    dataset_id: str
    dataset_name: str
    artifact_type: str
    provider: str | None
    source: str | None
    source_path: str | None
    size_bytes: int
    current_tier: str
    desired_tier: str
    effective_tier: str
    action: str  # PlacementAction value
    rule_id: str
    reason_codes: tuple[str, ...]
    idle_days: float | None  # days since last access hint / registration
    hardening: bool = False  # hard type rule forced this tier (never shed)

    def to_dict(self) -> dict[str, object]:
        return {
            "sha256": self.sha256,
            "version": self.version,
            "dataset_id": self.dataset_id,
            "dataset_name": self.dataset_name,
            "artifact_type": self.artifact_type,
            "provider": self.provider,
            "source": self.source,
            "source_path": self.source_path,
            "size_bytes": self.size_bytes,
            "current_tier": self.current_tier,
            "desired_tier": self.desired_tier,
            "effective_tier": self.effective_tier,
            "action": self.action,
            "rule_id": self.rule_id,
            "reason_codes": list(self.reason_codes),
            "idle_days": self.idle_days,
        }


@dataclass(frozen=True, slots=True)
class TierBudgetReport:
    tier: str
    budget_bytes: int | None
    current_bytes: int
    projected_bytes: int
    over_budget_bytes: int

    def to_dict(self) -> dict[str, object]:
        return {
            "tier": self.tier,
            "budget_bytes": self.budget_bytes,
            "current_bytes": self.current_bytes,
            "projected_bytes": self.projected_bytes,
            "over_budget_bytes": self.over_budget_bytes,
            "within_budget": self.over_budget_bytes == 0,
        }


@dataclass(frozen=True, slots=True)
class PlacementPlan:
    """Dry-run output. ``dry_run`` is always True: constructing/applying a
    plan records catalogue metadata only and never moves a file."""

    plan_id: str
    generated_at: str
    pressure_level: str
    decisions: tuple[PlacementDecision, ...]
    tier_reports: tuple[TierBudgetReport, ...]
    entry_count: int
    total_bytes: int
    dry_run: bool = True
    schema: str = PLAN_SCHEMA

    @property
    def moves(self) -> tuple[PlacementDecision, ...]:
        return tuple(d for d in self.decisions if d.action == PlacementAction.MOVE.value)

    def to_dict(self) -> dict[str, object]:
        return {
            "schema": self.schema,
            "plan_id": self.plan_id,
            "generated_at": self.generated_at,
            "dry_run": self.dry_run,
            "moves_files": False,
            "pressure_level": self.pressure_level,
            "entry_count": self.entry_count,
            "total_bytes": self.total_bytes,
            "move_count": len(self.moves),
            "keep_count": sum(d.action == PlacementAction.KEEP.value for d in self.decisions),
            "blocked_count": sum(
                d.action.startswith("blocked") for d in self.decisions
            ),
            "tier_reports": [r.to_dict() for r in self.tier_reports],
            "decisions": [d.to_dict() for d in self.decisions],
            "moves": [d.to_dict() for d in self.moves],
        }


# -- per-entry base rule -----------------------------------------------------

def _recency_ref(
    entry: CatalogueEntry, access_hints: Mapping[tuple[str, str], object]
) -> tuple[datetime | None, str | None]:
    """(reference instant, which field supplied it). Hints win, then the
    tracked ``last_accessed_at``, then registered/created/date bounds."""
    hint = access_hints.get((entry.sha256, entry.version))
    if hint is not None:
        parsed = _parse_dt(hint)
        if parsed is not None:
            return parsed, "access_hint"
    for value, label in (
        (entry.last_accessed_at, "last_accessed_at"),
        (entry.registered_at, "registered_at"),
        (entry.created_at, "created_at"),
        (entry.date_end, "date_end"),
        (entry.date_start, "date_start"),
    ):
        parsed = _parse_dt(value)
        if parsed is not None:
            return parsed, label
    return None, None


@dataclass(slots=True)
class _Candidate:
    entry: CatalogueEntry
    desired: str
    rule_id: str
    reasons: list[str]
    idle_days: float | None
    hardening: bool = False


def _base_rule(entry: CatalogueEntry, config: PlacementConfig, idle_days: float | None) -> _Candidate:
    """First matching rule wins; precedence is the order below."""
    atype = entry.artifact_type.lower()
    name = entry.dataset_name.lower()
    is_doc = atype in {"document", "doc", "docs"} or name.endswith(_DOC_SUFFIXES)

    def cand(tier: str, rule: str, reasons: list[str], hardening: bool = False) -> _Candidate:
        return _Candidate(entry, tier, rule, reasons, idle_days, hardening)

    # 1. Hard-COLD artifact types / docs (steering: completed artifacts, docs).
    if atype in config.cold_artifact_types or is_doc:
        return cand("cold", "hard_cold_artifact_type", ["artifact_type_cold", "hard_rule"], True)
    # 2. Hard-HOT artifact types (steering: current state / active datasets).
    if atype in config.hot_artifact_types:
        return cand("hot", "hard_hot_artifact_type", ["artifact_type_hot", "hard_rule"], True)
    if idle_days is None:
        return cand(entry.tier, "unknown_recency_keep", ["unknown_recency_keep"])
    large = entry.size_bytes >= config.large_bytes
    # 3. Large provider snapshots: reproducibility payloads go cold once idle
    #    past the warm window; while recent they sit in the warm cache.
    if entry.provider and "snapshot" in atype:
        if idle_days > config.warm_within_days:
            return cand("cold", "provider_snapshot_cold", ["provider_snapshot", "idle_exceeds_warm"])
        return cand("warm", "provider_snapshot_warm", ["provider_snapshot", "recent_history"])
    # 4. Completed experiments go cold past the warm window.
    if entry.experiment_ref and ("experiment" in atype or idle_days > config.warm_within_days):
        if idle_days > config.warm_within_days:
            return cand("cold", "completed_experiment_cold", ["completed_experiment", "idle_exceeds_warm"])
        return cand("warm", "recent_experiment_warm", ["recent_experiment"])
    # 5. Bounded retrieval cache: large but recently used stays warm, not hot.
    if large and idle_days <= config.warm_within_days:
        return cand("warm", "large_recent_warm_cache", ["large_recent_retrieval_cache"])
    # 6. Recent features/models/gold are hot (steering HOT).
    if idle_days <= config.hot_within_days and (
        atype in _HOT_RECENT_ARTIFACT_TYPES or entry.processing_tier == "gold"
    ):
        return cand("hot", "recent_feature_model_hot", ["recent_feature_or_model"])
    # 7. Anything idle past the cold threshold is cold.
    if idle_days > config.cold_after_days:
        return cand("cold", "idle_cold", ["idle_exceeds_cold_threshold"])
    # 8. Default: warm (recent history / computed features / recent runs).
    reasons = ["default_warm"]
    if entry.processing_tier in {"silver", "gold"}:
        reasons.append("computed_feature")
    elif idle_days <= config.warm_within_days:
        reasons.append("recent_history")
    return cand("warm", "default_warm", reasons)


def _boundary(config: PlacementConfig, hotter_tier: str) -> float:
    """Idle-days boundary between ``hotter_tier`` and the next colder tier:
    hot|warm at ``hot_within_days``, warm|cold at ``cold_after_days``."""
    return config.hot_within_days if hotter_tier == "hot" else config.cold_after_days


def plan_placement(
    entries: Sequence[CatalogueEntry],
    config: PlacementConfig,
    *,
    now: datetime | date | str,
    pressure_level: PressureLevel | str = PressureLevel.OK,
    access_hints: Mapping[tuple[str, str], object] | None = None,
    tier_since: Mapping[tuple[str, str], object] | None = None,
    plan_id: str | None = None,
) -> PlacementPlan:
    """Pure planner: no I/O, no catalogue access, no file moves.

    ``tier_since`` maps ``(sha256, version)`` to when the entry entered its
    current tier (falls back to the recency reference, then allows the move
    with a ``tier_since_unknown`` reason). ``access_hints`` maps the same
    key to a last-accessed instant overriding ``registered_at``.
    """
    now_dt = _parse_dt(now)
    if now_dt is None:
        raise ValueError(f"unparseable planning instant: {now!r}")
    hints: Mapping[tuple[str, str], object] = access_hints or {}
    since_map: Mapping[tuple[str, str], object] = tier_since or {}
    level = pressure_level if isinstance(pressure_level, PressureLevel) else PressureLevel(str(pressure_level).lower())
    shedding = level.rank >= PressureLevel.CRITICAL.rank

    candidates: list[_Candidate] = []
    for entry in entries:
        ref, _label = _recency_ref(entry, hints)
        idle = None if ref is None else max(0.0, (now_dt - ref).total_seconds() / 86400.0)
        cand = _base_rule(entry, config, idle)
        # Pressure shedding (S1): under critical/exceeded pressure, entries
        # sitting just inside a boundary shed one tier colder (hot entries
        # within hysteresis of the hot|warm boundary, default-warm entries
        # within hysteresis of warm|cold). Hard-hot (ledgers/current state)
        # is never shed; recent-experiment/snapshot/cache keeps are exempt.
        # Demotions only, never promotions.
        if shedding and not cand.hardening and idle is not None:
            if cand.desired == "hot" and idle > max(0.0, config.hot_within_days - config.hysteresis_days):
                cand.desired = "warm"
                cand.rule_id = "pressure_shed_hot"
                cand.reasons = [*cand.reasons, "pressure_shed"]
            elif (
                cand.desired == "warm"
                and cand.rule_id == "default_warm"
                and idle > config.cold_after_days - config.hysteresis_days
            ):
                cand.desired = "cold"
                cand.rule_id = "pressure_shed_warm"
                cand.reasons = [*cand.reasons, "pressure_shed"]
        candidates.append(cand)

    # Budget demotion: while a tier's desired bytes exceed its budget, demote
    # the idlest non-hard candidate one tier down (deterministic: idle desc,
    # then size desc, then sha256). Cold cannot demote; overage is reported.
    budgets = dict(config.tier_budget_bytes)
    for tier in ("hot", "warm"):
        budget = budgets.get(tier)
        if budget is None:
            continue
        while True:
            total = sum(c.entry.size_bytes for c in candidates if c.desired == tier)
            if total <= budget:
                break
            pool = [c for c in candidates if c.desired == tier and not c.hardening]
            if not pool:
                break
            pool.sort(key=lambda c: (-(c.idle_days or 0.0), -c.entry.size_bytes, c.entry.sha256))
            victim = pool[0]
            victim.desired = "warm" if tier == "hot" else "cold"
            victim.rule_id = f"budget_{tier}_demotion"
            victim.reasons = [*victim.reasons, f"budget_{tier}_over_budget"]

    decisions: list[PlacementDecision] = []
    for cand in candidates:
        entry = cand.entry
        current, desired = entry.tier, cand.desired
        reasons = list(cand.reasons)
        action = PlacementAction.KEEP.value
        effective = current
        if desired != current:
            key = (entry.sha256, entry.version)
            since = _parse_dt(since_map.get(key)) if key in since_map else None
            if since is None:
                since, _ = _recency_ref(entry, hints)
            dwell_hours = (
                None if since is None else max(0.0, (now_dt - since).total_seconds() / 3600.0)
            )
            if dwell_hours is not None and dwell_hours < config.min_age_in_tier_hours:
                action = PlacementAction.BLOCKED_MIN_AGE.value
                reasons.append("blocked_min_age_in_tier")
            else:
                if since is None:
                    reasons.append("tier_since_unknown")
                forced = cand.hardening or cand.rule_id.startswith(("budget_", "pressure_"))
                if not forced and cand.idle_days is not None:
                    demoting = _TIER_RANK[desired] > _TIER_RANK[current]
                    crossed = [
                        _boundary(config, PLACEMENT_TIERS[r])
                        for r in range(min(_TIER_RANK[current], _TIER_RANK[desired]), max(_TIER_RANK[current], _TIER_RANK[desired]))
                    ]
                    if demoting:
                        # Must be past the farthest crossed boundary + band.
                        required = max(crossed) + config.hysteresis_days
                        if cand.idle_days < required:
                            action = PlacementAction.BLOCKED_HYSTERESIS.value
                            reasons.append("blocked_hysteresis_band")
                    else:  # promotion: recency inside the nearest boundary - band
                        boundary = min(crossed) - config.hysteresis_days
                        if cand.idle_days > max(0.0, boundary):
                            action = PlacementAction.BLOCKED_HYSTERESIS.value
                            reasons.append("blocked_hysteresis_band")
                if action == PlacementAction.KEEP.value:
                    action = PlacementAction.MOVE.value
                    effective = desired
                    reasons.append(f"move_{current}_to_{desired}")
                else:
                    effective = current
        decisions.append(
            PlacementDecision(
                sha256=entry.sha256,
                version=entry.version,
                dataset_id=entry.dataset_id,
                dataset_name=entry.dataset_name,
                artifact_type=entry.artifact_type,
                provider=entry.provider,
                source=entry.source,
                source_path=entry.source_path,
                size_bytes=entry.size_bytes,
                current_tier=current,
                desired_tier=desired,
                effective_tier=effective,
                action=action,
                rule_id=cand.rule_id,
                reason_codes=tuple(dict.fromkeys(reasons)),
                idle_days=None if cand.idle_days is None else round(cand.idle_days, 6),
                hardening=cand.hardening,
            )
        )

    decisions.sort(key=lambda d: (d.sha256, d.version))
    current_bytes = {t: 0 for t in PLACEMENT_TIERS}
    projected_bytes = {t: 0 for t in PLACEMENT_TIERS}
    for d in decisions:
        current_bytes[d.current_tier] += d.size_bytes
        projected_bytes[d.effective_tier] += d.size_bytes
    reports = tuple(
        TierBudgetReport(
            tier=tier,
            budget_bytes=budgets.get(tier),
            current_bytes=current_bytes[tier],
            projected_bytes=projected_bytes[tier],
            over_budget_bytes=max(
                0, projected_bytes[tier] - budgets[tier]
            )
            if tier in budgets
            else 0,
        )
        for tier in PLACEMENT_TIERS
    )
    total = sum(d.size_bytes for d in decisions)
    resolved_plan_id = plan_id or hashlib.sha256(
        _canonical(
            {
                "generated_at": now_dt.isoformat(),
                "pressure": level.value,
                "decisions": [
                    [d.sha256, d.version, d.current_tier, d.desired_tier, d.action] for d in decisions
                ],
            }
        )
    ).hexdigest()[:16]
    return PlacementPlan(
        plan_id=resolved_plan_id,
        generated_at=now_dt.isoformat(),
        pressure_level=level.value,
        decisions=tuple(decisions),
        tier_reports=reports,
        entry_count=len(decisions),
        total_bytes=total,
    )


def plan_for_catalogue(
    catalogue: object,
    config: PlacementConfig,
    *,
    now: datetime | date | str,
    pressure_level: PressureLevel | str = PressureLevel.OK,
    access_hints: Mapping[tuple[str, str], object] | None = None,
    plan_id: str | None = None,
) -> PlacementPlan:
    """Plan over every catalogue row; tier dwell derives from the decision
    log (latest recorded move into the current tier, else registered_at).
    Read-only: only ``query``/decision listing are called on the catalogue."""
    entries = catalogue.query()  # type: ignore[attr-defined]
    now_dt = _parse_dt(now)
    if now_dt is None:
        raise ValueError(f"unparseable planning instant: {now!r}")
    tier_since: dict[tuple[str, str], object] = {}
    for entry in entries:
        if entry.registered_at:
            tier_since[(entry.sha256, entry.version)] = entry.registered_at
    for record in catalogue.list_placement_decisions(begin=None, end=None):  # type: ignore[attr-defined]
        if record.get("action") == "move" and record.get("applied", True):
            tier_since[(str(record["sha256"]), str(record["version"]))] = record["evaluated_at"]
    return plan_placement(
        entries,
        config,
        now=now_dt,
        pressure_level=pressure_level,
        access_hints=access_hints,
        tier_since=tier_since,
        plan_id=plan_id,
    )


__all__ = [
    "PLAN_SCHEMA",
    "PlacementAction",
    "PlacementConfig",
    "PlacementDecision",
    "PlacementPlan",
    "TierBudgetReport",
    "plan_for_catalogue",
    "plan_placement",
]
