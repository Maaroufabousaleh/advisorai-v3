"""Storage budget policy (slice S1) and pressure levels.

Pure policy: given a usage snapshot it decides whether one more write of a
declared size in a declared category may proceed. No deletions, no eviction,
no movement — enforcement (when enabled) refuses *new* writes only.

Decision recorded here and in docs/evidence/storage-s01-2026-12-29.md: the
inventory (S1 row) specifies fail-closed refusal but is silent on whether
refusal is on by default. On the current host the state volume has ~14 GiB
free, so shipping enforcement on would refuse ordinary lake writes
immediately. Therefore pressure *levels are always computed* and reported
(``evaluate``/``admit``), while actual refusal requires the explicit
``enforcement_enabled`` flag (default ``False``). Unknown categories are the
one exception: they are refused regardless of the flag, because admitting
bytes into an unbudgeted category would silently void the budget.
"""

from __future__ import annotations

import math
import re
import shutil
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path

GIB = 1024**3

STORAGE_CATEGORIES: tuple[str, ...] = (
    "lake",
    "spool",
    "artifacts",
    "ledgers",
    "backups",
    "evidence",
)

DEFAULT_CATEGORY_BYTES: dict[str, int] = {
    "lake": 25 * GIB,
    "spool": 30 * GIB,
    "artifacts": 15 * GIB,
    "ledgers": 2 * GIB,
    "backups": 10 * GIB,
    "evidence": 18 * GIB,
}

_SIZE_RE = re.compile(r"^\s*(\d+(?:\.\d+)?)\s*([A-Za-z]{0,3})\s*$")
_SIZE_UNITS = {
    "": 1,
    "B": 1,
    "KIB": 1024,
    "KB": 1000,
    "MIB": 1024**2,
    "MB": 1000**2,
    "GIB": 1024**3,
    "GB": 1000**3,
    "TIB": 1024**4,
    "TB": 1000**4,
}


def parse_size(value: int | float | str) -> int:
    """Parse a byte size: int bytes, or e.g. ``100GiB``/``512MiB``/``2GB``."""
    if isinstance(value, bool):
        raise ValueError("size must not be a boolean")
    if isinstance(value, int):
        if value < 0:
            raise ValueError("size must not be negative")
        return value
    if isinstance(value, float):
        if not math.isfinite(value) or value < 0:
            raise ValueError("size must be finite and non-negative")
        return int(round(value))
    if isinstance(value, str):
        match = _SIZE_RE.match(value)
        if match is None:
            raise ValueError(f"malformed size: {value!r}")
        unit = match.group(2).upper()
        if unit not in _SIZE_UNITS:
            raise ValueError(f"unknown size unit in {value!r}")
        return int(round(float(match.group(1)) * _SIZE_UNITS[unit]))
    raise TypeError(f"unsupported size type: {type(value).__name__}")


class PressureLevel(StrEnum):
    OK = "ok"
    WARNING = "warning"
    CRITICAL = "critical"
    EXCEEDED = "exceeded"

    @property
    def rank(self) -> int:
        return _LEVEL_RANK[self]

    def raised_to(self, other: PressureLevel) -> PressureLevel:
        return self if self.rank >= other.rank else other


_LEVEL_RANK = {
    PressureLevel.OK: 0,
    PressureLevel.WARNING: 1,
    PressureLevel.CRITICAL: 2,
    PressureLevel.EXCEEDED: 3,
}


@dataclass(frozen=True, slots=True)
class StorageUsage:
    """Measured bytes per category plus the containing volume's free space."""

    category_bytes: Mapping[str, int] = field(default_factory=dict)
    disk_total_bytes: int | None = None
    disk_free_bytes: int | None = None

    @property
    def total_bytes(self) -> int:
        return sum(self.category_bytes.values())


@dataclass(frozen=True, slots=True)
class StoragePressureReport:
    level: PressureLevel
    total_bytes: int
    total_fraction: float | None
    category_fractions: Mapping[str, float]
    reserve_breached: bool
    reasons: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class AdmissionDecision:
    category: str
    incoming_bytes: int
    allowed: bool
    would_refuse: bool
    enforcement_applied: bool
    level: PressureLevel
    reasons: tuple[str, ...]
    projected_category_bytes: int
    projected_total_bytes: int
    projected_free_bytes: int | None


class StorageBudgetExceeded(RuntimeError):
    """Raised by ``check`` when enforcement is on and admission refuses."""

    def __init__(self, decision: AdmissionDecision) -> None:
        self.decision = decision
        super().__init__(
            f"storage budget refusal for category {decision.category!r}: "
            + ", ".join(decision.reasons)
        )


@dataclass(frozen=True)
class StorageBudgetConfig:
    total_bytes: int = 100 * GIB
    category_bytes: Mapping[str, int] = field(
        default_factory=lambda: dict(DEFAULT_CATEGORY_BYTES)
    )
    reserve_bytes: int = 10 * GIB
    warn_fraction: float = 0.80
    critical_fraction: float = 0.95
    enforcement_enabled: bool = False

    def __post_init__(self) -> None:
        if isinstance(self.total_bytes, bool) or self.total_bytes <= 0:
            raise ValueError("total_bytes must be positive")
        if isinstance(self.reserve_bytes, bool) or self.reserve_bytes < 0:
            raise ValueError("reserve_bytes must be non-negative")
        if self.reserve_bytes >= self.total_bytes:
            raise ValueError("reserve_bytes must be smaller than total_bytes")
        if not (0 < self.warn_fraction < self.critical_fraction <= 1.0):
            raise ValueError("require 0 < warn_fraction < critical_fraction <= 1")
        categories = dict(self.category_bytes)
        if not categories:
            raise ValueError("at least one storage category is required")
        for name, cap in categories.items():
            if name not in STORAGE_CATEGORIES:
                raise ValueError(f"unknown storage category: {name!r}")
            if isinstance(cap, bool) or cap <= 0:
                raise ValueError(f"category cap for {name!r} must be positive")
        object.__setattr__(self, "category_bytes", categories)

    # -- config loading ----------------------------------------------------
    @classmethod
    def from_mapping(cls, payload: Mapping[str, object]) -> StorageBudgetConfig:
        document: Mapping[str, object] = payload
        storage = payload.get("storage")
        if isinstance(storage, Mapping):
            document = storage
        allowed_keys = {
            "total_bytes",
            "total",
            "reserve_bytes",
            "reserve",
            "categories",
            "category_bytes",
            "warn_fraction",
            "critical_fraction",
            "enforcement_enabled",
            "enforcement",
        }
        unknown = set(document) - allowed_keys
        if unknown:
            raise ValueError(f"unknown storage budget keys: {sorted(unknown)}")
        kwargs: dict[str, object] = {}
        if "total_bytes" in document or "total" in document:
            kwargs["total_bytes"] = parse_size(
                document.get("total_bytes", document.get("total"))  # type: ignore[arg-type]
            )
        if "reserve_bytes" in document or "reserve" in document:
            kwargs["reserve_bytes"] = parse_size(
                document.get("reserve_bytes", document.get("reserve"))  # type: ignore[arg-type]
            )
        raw_categories = document.get("category_bytes", document.get("categories"))
        if raw_categories is not None:
            if not isinstance(raw_categories, Mapping):
                raise ValueError("categories must be a mapping of name to size")
            kwargs["category_bytes"] = {
                str(name): parse_size(value)  # type: ignore[arg-type]
                for name, value in raw_categories.items()
            }
        for key in ("warn_fraction", "critical_fraction"):
            if key in document:
                kwargs[key] = float(document[key])  # type: ignore[arg-type]
        enforcement = document.get("enforcement", document.get("enforcement_enabled"))
        if isinstance(enforcement, Mapping):
            if set(enforcement) - {"enabled"}:
                raise ValueError("enforcement mapping may only set 'enabled'")
            kwargs["enforcement_enabled"] = bool(enforcement.get("enabled", False))
        elif enforcement is not None:
            kwargs["enforcement_enabled"] = bool(enforcement)
        return cls(**kwargs)  # type: ignore[arg-type]

    @classmethod
    def from_yaml(cls, path: Path) -> StorageBudgetConfig:
        import yaml

        payload = yaml.safe_load(path.read_text(encoding="utf-8"))
        if not isinstance(payload, Mapping):
            raise ValueError(f"storage config {path} is not a mapping")
        return cls.from_mapping(payload)

    # -- pressure ----------------------------------------------------------
    def evaluate(self, usage: StorageUsage) -> StoragePressureReport:
        fractions: dict[str, float] = {}
        level = PressureLevel.OK
        reasons: list[str] = []
        for category, cap in self.category_bytes.items():
            used = usage.category_bytes.get(category, 0)
            fraction = used / cap
            fractions[category] = fraction
            if used >= cap:
                level = level.raised_to(PressureLevel.EXCEEDED)
                reasons.append(f"category_over_budget:{category}")
            elif fraction >= self.critical_fraction:
                level = level.raised_to(PressureLevel.CRITICAL)
                reasons.append(f"category_near_budget:{category}")
            elif fraction >= self.warn_fraction:
                level = level.raised_to(PressureLevel.WARNING)
                reasons.append(f"category_elevated:{category}")
        total_fraction: float | None = None
        if self.total_bytes > 0:
            total_fraction = usage.total_bytes / self.total_bytes
            if usage.total_bytes >= self.total_bytes:
                level = level.raised_to(PressureLevel.EXCEEDED)
                reasons.append("total_over_budget")
            elif total_fraction >= self.critical_fraction:
                level = level.raised_to(PressureLevel.CRITICAL)
            elif total_fraction >= self.warn_fraction:
                level = level.raised_to(PressureLevel.WARNING)
        reserve_breached = (
            usage.disk_free_bytes is not None
            and usage.disk_free_bytes < self.reserve_bytes
        )
        if usage.disk_free_bytes is not None and self.reserve_bytes > 0:
            free = usage.disk_free_bytes
            if reserve_breached:
                level = level.raised_to(PressureLevel.EXCEEDED)
                reasons.append("reserve_breached")
            elif free < self.reserve_bytes * 1.5:
                level = level.raised_to(PressureLevel.CRITICAL)
                reasons.append("reserve_low")
            elif free < self.reserve_bytes * 2:
                level = level.raised_to(PressureLevel.WARNING)
                reasons.append("reserve_elevated")
        return StoragePressureReport(
            level=level,
            total_bytes=usage.total_bytes,
            total_fraction=total_fraction,
            category_fractions=fractions,
            reserve_breached=reserve_breached,
            reasons=tuple(reasons),
        )

    # -- admission ---------------------------------------------------------
    def admit(
        self, category: str, incoming_bytes: int, usage: StorageUsage
    ) -> AdmissionDecision:
        if isinstance(incoming_bytes, bool) or incoming_bytes < 0:
            raise ValueError("incoming_bytes must be a non-negative int")
        reasons: list[str] = []
        unknown = category not in self.category_bytes
        current = usage.category_bytes.get(category, 0)
        projected_category = current + incoming_bytes
        projected_total = usage.total_bytes + incoming_bytes
        projected_free = (
            usage.disk_free_bytes - incoming_bytes
            if usage.disk_free_bytes is not None
            else None
        )
        if unknown:
            reasons.append(f"unknown_category:{category}")
        else:
            if projected_category >= self.category_bytes[category]:
                reasons.append(f"category_over_budget:{category}")
            if projected_total >= self.total_bytes:
                reasons.append("total_over_budget")
            if projected_free is not None and projected_free < self.reserve_bytes:
                reasons.append("reserve_breached")
        projected_categories = dict(usage.category_bytes)
        projected_categories[category] = projected_category
        report = self.evaluate(
            StorageUsage(
                category_bytes=projected_categories,
                disk_total_bytes=usage.disk_total_bytes,
                disk_free_bytes=projected_free,
            )
        )
        would_refuse = bool(reasons)
        if unknown:
            # Fail-closed regardless of the enforcement flag (see module doc).
            allowed = False
            enforcement_applied = True
        elif would_refuse and self.enforcement_enabled:
            allowed = False
            enforcement_applied = True
        else:
            allowed = True
            enforcement_applied = False
        return AdmissionDecision(
            category=category,
            incoming_bytes=incoming_bytes,
            allowed=allowed,
            would_refuse=would_refuse,
            enforcement_applied=enforcement_applied,
            level=report.level,
            reasons=tuple(dict.fromkeys([*reasons, *report.reasons])),
            projected_category_bytes=projected_category,
            projected_total_bytes=projected_total,
            projected_free_bytes=projected_free,
        )

    def check(
        self, category: str, incoming_bytes: int, usage: StorageUsage
    ) -> AdmissionDecision:
        decision = self.admit(category, incoming_bytes, usage)
        if not decision.allowed:
            raise StorageBudgetExceeded(decision)
        return decision


DiskUsageFn = Callable[[Path], object]


def usage_from_disk(
    path: Path,
    category_bytes: Mapping[str, int],
    *,
    disk_usage_fn: DiskUsageFn | None = None,
) -> StorageUsage:
    """Build a usage snapshot; ``disk_usage_fn`` is injectable for fake volumes."""
    probe = disk_usage_fn or shutil.disk_usage
    result = probe(Path(path))
    total = getattr(result, "total", None)
    free = getattr(result, "free", None)
    if total is None or free is None:  # tuple-shaped (total, used, free)
        total, _used, free = result  # type: ignore[misc]
    return StorageUsage(
        category_bytes=dict(category_bytes),
        disk_total_bytes=int(total),
        disk_free_bytes=int(free),
    )
