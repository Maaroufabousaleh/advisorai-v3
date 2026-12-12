"""Model lifecycle management (v2): catalogue snapshots, diffs, quarantine.

Weekly, config-driven observation layer over the *existing* gateway free
route config — no new scheduler framework and, in v1, **no hot-swap of
production routes**.  This module:

* normalizes an OpenAI-compatible ``GET /models`` catalogue payload (the
  same payload :mod:`advisorai.gateway.free_route` verifies zero prices
  against) into :class:`ModelCatalogueEntry` records, reusing the
  free-route helpers for pricing parsing and dated-snapshot normalization
  (``meta/muse-ember-1.1-20261208:free`` folds to
  ``meta/muse-ember-1.1:free`` so router snapshot churn is not phantom
  add/remove);
* stores dated JSONL snapshots under ``artifacts/model-catalogue/``
  (gitignored; only the small committed summary in ``configs/models/``
  is tracked);
* diffs consecutive snapshots — added/removed, price/context/capability
  changes, revision churn, and **free→paid flips**, including the
  pricing-unverifiable case (a previously-free model whose current
  pricing cannot be proven at all);
* emits a quarantine *overlay* JSON for tracked free routes that flipped
  or became unverifiable/removed.  The overlay is consumed manually (or
  by free-route config after owner review); v1 never rewrites production
  route configuration — ``hot_swap`` is always ``False``;
* aggregates a qual-matrix style results JSON (see
  ``docs/plans/free-model-qual-matrix-2026-12-11.md`` /
  ``scripts/run_free_model_qual_matrix.py``) into a per-task scorecard;
* renders the weekly markdown report (providers checked, new/deprecated,
  flips, candidates, promotions — none in v1 — owner decisions pending).
* screens newly-free models *per task profile* (v2): extraction /
  short-reasoning models are no longer rejected by the universal 32K
  context bar — that bar now applies only to the explicit
  ``long-context`` profile (the migrated default for existing callers);
* runs a bounded, $0-verified qualification runner (:func:`qualify_candidate`)
  against versioned task fixtures, producing a scorecard, a candidate
  report and a promote/reject/more-data proposal.  Qualification never
  reassigns a role: promotion stays a reviewed config change whose
  rollback diff is printed in the proposal.  Its ``--shadow`` mode
  records candidate outputs alongside incumbent responses as evidence
  only — candidate output is never served.

Live fetching stays behind the caller: pass a ``transport`` (e.g. the
bound ``OpenAICompatibleGatewayAdapter.get_models_catalogue`` method,
which resolves its API key by name in-process) or a pre-fetched payload.
Nothing here performs network I/O itself, and tests never touch the
network.  ``scripts/run_model_lifecycle.py --live`` is the env-gated
live entry point.
"""

from __future__ import annotations

import json
import os
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Any

from .free_route import (
    _DATED_SNAPSHOT_RE,
    DEFAULT_FREE_FALLBACK_MODELS,
    FREE_ROUTER_MODEL,
    _catalogue_entries,
    _normalized_model_id,
    _pricing_number,
)

SNAPSHOT_SCHEMA = "advisorai.model-lifecycle.snapshot.v1"
OVERLAY_SCHEMA = "advisorai.model-lifecycle.quarantine-overlay.v1"
SCORECARD_SCHEMA = "advisorai.model-lifecycle.scorecard.v1"
SUMMARY_SCHEMA = "advisorai.model-lifecycle.catalogue-summary.v1"

#: Default snapshot artefacts directory (gitignored, see ``.gitignore``).
DEFAULT_SNAPSHOT_DIR = Path("artifacts/model-catalogue")
#: Committed summary location (the one tracked lifecycle artefact).
DEFAULT_SUMMARY_PATH = Path("configs/models/model-catalogue-summary.json")

#: Tracked free routes quarantine-checked by default: the configured
#: free-first fallback chain plus the explicit router alias.  Callers may
#: override (config-driven); ``scripts/run_model_lifecycle.py`` accepts
#: repeated ``--tracked`` flags.
DEFAULT_TRACKED_FREE_MODELS: tuple[str, ...] = (
    *DEFAULT_FREE_FALLBACK_MODELS,
    FREE_ROUTER_MODEL,
)


class VerifiedSource(StrEnum):
    """How an entry's facts were established."""

    LIVE = "live"
    OWNER_REPORTED = "owner-reported"
    DOCS = "docs"


class OperationalState(StrEnum):
    """Lifecycle state of a model id (quarantine lives in the overlay)."""

    ACTIVE = "active"
    QUARANTINED = "quarantined"
    DEPRECATED = "deprecated"
    UNKNOWN = "unknown"


class PrivacyClass(StrEnum):
    """Privacy handling class; unknown fails closed (never ``public``)."""

    PUBLIC = "public"
    RESTRICTED = "restricted"
    UNKNOWN = "unknown"


# ---------------------------------------------------------------------------
# Catalogue entries
# ---------------------------------------------------------------------------


def _iso(value: datetime | str) -> str:
    if isinstance(value, datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=UTC)
        return value.astimezone(UTC).isoformat()
    return value


def _revision_of(model_id: str) -> str | None:
    """The ``YYYYMMDD`` dated-snapshot revision of an id, if well-formed."""

    match = _DATED_SNAPSHOT_RE.match(model_id)
    if match is None:
        return None
    try:
        datetime.strptime(match["date"], "%Y%m%d")
    except ValueError:
        return None
    return match["date"]


@dataclass(frozen=True, slots=True)
class ModelCatalogueEntry:
    """One normalized catalogue model.

    ``model_id`` is the catalogue id as reported; ``revision`` is the
    dated ``YYYYMMDD`` part when the id is a dated snapshot (``None`` for
    undated ids) and :attr:`normalized_id` folds dated snapshots to their
    undated base, mirroring free-route breaker accounting.  Pricing is
    per-token USD as reported (OpenRouter strings parsed to float);
    ``None`` means absent/unparseable — distinct from a proven zero.
    Capability tri-states are ``None`` when the catalogue does not say
    (e.g. no ``supported_parameters``), never silently ``False``.
    """

    provider: str
    model_id: str
    pricing_prompt: float | None = None
    pricing_completion: float | None = None
    pricing_request: float | None = None
    #: (field, value-or-None) for every other pricing field, sorted.
    additional_pricing: tuple[tuple[str, float | None], ...] = ()
    context_length: int | None = None
    supports_structured_outputs: bool | None = None
    supports_tools: bool | None = None
    supports_streaming: bool | None = None
    output_modalities: tuple[str, ...] = ()
    privacy_class: PrivacyClass = PrivacyClass.UNKNOWN
    verified_source: VerifiedSource = VerifiedSource.LIVE
    verified_at: str = ""
    operational_state: OperationalState = OperationalState.ACTIVE

    @property
    def revision(self) -> str | None:
        return _revision_of(self.model_id)

    @property
    def resolved_model(self) -> str:
        """The concrete catalogue id this entry resolved to."""

        return self.model_id

    @property
    def normalized_id(self) -> str:
        return _normalized_model_id(self.model_id)

    @property
    def key(self) -> tuple[str, str]:
        """Diff/quarantine identity: (provider, normalized id)."""

        return (self.provider, self.normalized_id)

    @property
    def pricing_verifiable(self) -> bool:
        """Prompt/completion pricing parsed to finite non-negative numbers."""

        return self.pricing_prompt is not None and self.pricing_completion is not None

    @property
    def aux_all_zero(self) -> bool:
        """Every other present pricing field is exactly zero (parseable)."""

        return all(value == 0 for _field, value in self.additional_pricing)

    @property
    def is_verified_free(self) -> bool:
        """True only when every pricing field proves zero cost.

        Mirrors ``free_route.is_verified_free`` exactly.
        """

        return (
            self.pricing_verifiable
            and self.pricing_prompt == 0
            and self.pricing_completion == 0
            and (self.pricing_request is None or self.pricing_request == 0)
            and self.aux_all_zero
        )

    def pricing_dict(self) -> dict[str, float | None]:
        result: dict[str, float | None] = {
            "prompt": self.pricing_prompt,
            "completion": self.pricing_completion,
            "request": self.pricing_request,
        }
        for field, value in self.additional_pricing:
            result[field] = value
        return result

    def to_dict(self) -> dict[str, Any]:
        return {
            "provider": self.provider,
            "model_id": self.model_id,
            "normalized_id": self.normalized_id,
            "revision": self.revision,
            "resolved_model": self.resolved_model,
            "pricing_prompt": self.pricing_prompt,
            "pricing_completion": self.pricing_completion,
            "pricing_request": self.pricing_request,
            "additional_pricing": dict(self.additional_pricing),
            "pricing_verifiable": self.pricing_verifiable,
            "is_verified_free": self.is_verified_free,
            "context_length": self.context_length,
            "supports_structured_outputs": self.supports_structured_outputs,
            "supports_tools": self.supports_tools,
            "supports_streaming": self.supports_streaming,
            "output_modalities": list(self.output_modalities),
            "privacy_class": self.privacy_class.value,
            "verified_source": self.verified_source.value,
            "verified_at": self.verified_at,
            "operational_state": self.operational_state.value,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> ModelCatalogueEntry:
        aux = data.get("additional_pricing")
        additional: tuple[tuple[str, float | None], ...] = ()
        if isinstance(aux, Mapping):
            additional = tuple(sorted((str(k), _pricing_number(v)) for k, v in aux.items()))
        modalities = data.get("output_modalities")
        return cls(
            provider=str(data.get("provider") or ""),
            model_id=str(data.get("model_id") or ""),
            pricing_prompt=_pricing_number(data.get("pricing_prompt")),
            pricing_completion=_pricing_number(data.get("pricing_completion")),
            pricing_request=_pricing_number(data.get("pricing_request")),
            additional_pricing=additional,
            context_length=(
                int(data["context_length"])
                if isinstance(data.get("context_length"), (int, float))
                and not isinstance(data.get("context_length"), bool)
                else None
            ),
            supports_structured_outputs=_as_tri_state(data.get("supports_structured_outputs")),
            supports_tools=_as_tri_state(data.get("supports_tools")),
            supports_streaming=_as_tri_state(data.get("supports_streaming")),
            output_modalities=tuple(str(m) for m in modalities)
            if isinstance(modalities, list)
            else (),
            privacy_class=_enum_or(PrivacyClass, data.get("privacy_class"), PrivacyClass.UNKNOWN),
            verified_source=_enum_or(
                VerifiedSource, data.get("verified_source"), VerifiedSource.LIVE
            ),
            verified_at=str(data.get("verified_at") or ""),
            operational_state=_enum_or(
                OperationalState, data.get("operational_state"), OperationalState.UNKNOWN
            ),
        )


def _as_tri_state(value: object) -> bool | None:
    return value if isinstance(value, bool) else None


def _enum_or(enum: type[Any], value: object, default: Any) -> Any:
    try:
        return enum(str(value))
    except (TypeError, ValueError):
        return default


def _int_or_none(value: object) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, str) and value.strip().isdigit():
        return int(value.strip())
    return None


def _entry_from_raw(
    model_id: str,
    raw: Mapping[str, object],
    *,
    provider: str,
    verified_at: str,
    verified_source: VerifiedSource,
    privacy_class: PrivacyClass,
) -> ModelCatalogueEntry:
    pricing = raw.get("pricing")
    prompt = completion = request = None
    additional: tuple[tuple[str, float | None], ...] = ()
    if isinstance(pricing, Mapping):
        prompt = _pricing_number(pricing.get("prompt"))
        completion = _pricing_number(pricing.get("completion"))
        request = _pricing_number(pricing.get("request"))
        additional = tuple(
            sorted(
                (str(key), _pricing_number(value))
                for key, value in pricing.items()
                if key not in {"prompt", "completion", "request"}
            )
        )
    supported = raw.get("supported_parameters")
    params: frozenset[str] | None = (
        frozenset(str(item) for item in supported if isinstance(item, str))
        if isinstance(supported, list)
        else None
    )

    def capability(name: str) -> bool | None:
        return None if params is None else name in params

    context = _int_or_none(raw.get("context_length"))
    if context is None:
        top_provider = raw.get("top_provider")
        if isinstance(top_provider, Mapping):
            context = _int_or_none(top_provider.get("context_length"))
    architecture = raw.get("architecture")
    modalities: tuple[str, ...] = ()
    if isinstance(architecture, Mapping):
        raw_modalities = architecture.get("output_modalities")
        if isinstance(raw_modalities, list):
            modalities = tuple(str(m) for m in raw_modalities if isinstance(m, str))
    return ModelCatalogueEntry(
        provider=provider,
        model_id=model_id,
        pricing_prompt=prompt,
        pricing_completion=completion,
        pricing_request=request,
        additional_pricing=additional,
        context_length=context,
        supports_structured_outputs=capability("structured_outputs"),
        supports_tools=capability("tools"),
        supports_streaming=capability("streaming"),
        output_modalities=modalities,
        privacy_class=privacy_class,
        verified_source=verified_source,
        verified_at=verified_at,
    )


def _dedup_by_normalized(
    entries: Sequence[ModelCatalogueEntry],
) -> tuple[ModelCatalogueEntry, ...]:
    """One entry per (provider, normalized id).

    Undated ids win over dated snapshots of the same base; among dated
    snapshots the latest revision wins (then id, deterministically).
    """

    best: dict[tuple[str, str], ModelCatalogueEntry] = {}
    for entry in entries:
        current = best.get(entry.key)
        if current is None or _preferred_over(entry, current):
            best[entry.key] = entry
    return tuple(best[key] for key in sorted(best))


def _preferred_over(candidate: ModelCatalogueEntry, current: ModelCatalogueEntry) -> bool:
    cand_rev, curr_rev = candidate.revision, current.revision
    if (cand_rev is None) != (curr_rev is None):
        return cand_rev is None
    if cand_rev != curr_rev:
        return (cand_rev or "") > (curr_rev or "")
    return candidate.model_id < current.model_id


def normalize_catalogue(
    payload: object,
    *,
    provider: str = "openrouter",
    verified_at: datetime | str | None = None,
    verified_source: VerifiedSource = VerifiedSource.LIVE,
    privacy_class: PrivacyClass = PrivacyClass.UNKNOWN,
) -> tuple[ModelCatalogueEntry, ...]:
    """Normalize a ``GET /models`` payload into deduped catalogue entries.

    Accepts the OpenAI-compatible ``{"data": [...]}`` shape (and the
    mapping/list shapes ``free_route`` accepts).  Entries whose pricing
    cannot be verified are kept with ``pricing_* = None`` so flips to
    "unverifiable" remain visible instead of silently vanishing.
    """

    stamp = _iso(verified_at if verified_at is not None else datetime.now(UTC))
    entries = [
        _entry_from_raw(
            model_id,
            raw,
            provider=provider,
            verified_at=stamp,
            verified_source=verified_source,
            privacy_class=privacy_class,
        )
        for model_id, raw in _catalogue_entries(payload)
        if model_id
    ]
    return _dedup_by_normalized(entries)


#: Transport callable returning a decoded ``GET /models`` payload mapping
#: (e.g. ``OpenAICompatibleGatewayAdapter.get_models_catalogue``).
CatalogueTransport = Callable[[], Mapping[str, object]]


def _transport_callable(transport: object) -> CatalogueTransport:
    if callable(transport):
        return transport  # type: ignore[return-value]
    getter = getattr(transport, "get_models_catalogue", None)
    if callable(getter):
        return getter
    raise TypeError("transport must be callable or expose get_models_catalogue()")


def fetch_openrouter_catalogue(
    transport: CatalogueTransport | object,
    *,
    provider: str = "openrouter",
    verified_at: datetime | str | None = None,
) -> tuple[ModelCatalogueEntry, ...]:
    """Fetch via the existing transport (``GET /models``, by-name key).

    ``transport`` is a zero-argument callable returning the decoded
    payload, or an adapter exposing ``get_models_catalogue()`` — the
    credential never passes through this module.
    """

    payload = _transport_callable(transport)()
    return normalize_catalogue(payload, provider=provider, verified_at=verified_at)


# ---------------------------------------------------------------------------
# Snapshots (JSONL store)
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class CatalogueSnapshot:
    """One dated catalogue observation."""

    taken_at: str
    provider: str
    verified_source: VerifiedSource
    entries: tuple[ModelCatalogueEntry, ...]

    @property
    def taken_date(self) -> str:
        return self.taken_at[:10]

    @property
    def free_entries(self) -> tuple[ModelCatalogueEntry, ...]:
        return tuple(e for e in self.entries if e.is_verified_free)

    def by_normalized(self) -> dict[tuple[str, str], ModelCatalogueEntry]:
        return {entry.key: entry for entry in self.entries}

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema": SNAPSHOT_SCHEMA,
            "taken_at": self.taken_at,
            "provider": self.provider,
            "verified_source": self.verified_source.value,
            "entry_count": len(self.entries),
            "free_count": len(self.free_entries),
        }


def make_snapshot(
    entries: Sequence[ModelCatalogueEntry],
    *,
    provider: str = "openrouter",
    taken_at: datetime | str | None = None,
    verified_source: VerifiedSource = VerifiedSource.LIVE,
) -> CatalogueSnapshot:
    return CatalogueSnapshot(
        taken_at=_iso(taken_at if taken_at is not None else datetime.now(UTC)),
        provider=provider,
        verified_source=verified_source,
        entries=_dedup_by_normalized(entries),
    )


def snapshot_path(snapshot_dir: str | Path, taken_at: str) -> Path:
    return Path(snapshot_dir) / f"{taken_at[:10]}.jsonl"


def write_snapshot(snapshot: CatalogueSnapshot, snapshot_dir: str | Path) -> Path:
    """Write the dated JSONL snapshot (header line + one entry per line)."""

    path = snapshot_path(snapshot_dir, snapshot.taken_at)
    lines = [json.dumps(snapshot.to_dict(), sort_keys=True, separators=(",", ":"))]
    lines.extend(
        json.dumps(entry.to_dict(), sort_keys=True, separators=(",", ":"), default=str)
        for entry in snapshot.entries
    )
    _atomic_write(path, "\n".join(lines) + "\n")
    return path


def load_snapshot(path: str | Path) -> CatalogueSnapshot:
    lines = Path(path).read_text(encoding="utf-8").splitlines()
    lines = [line for line in lines if line.strip()]
    if not lines:
        raise ValueError(f"empty snapshot file: {path}")
    header = json.loads(lines[0])
    if not isinstance(header, Mapping) or header.get("schema") != SNAPSHOT_SCHEMA:
        raise ValueError(f"not a model-lifecycle snapshot: {path}")
    entries = []
    for line in lines[1:]:
        decoded = json.loads(line)
        if isinstance(decoded, Mapping):
            entries.append(ModelCatalogueEntry.from_dict(decoded))
    return CatalogueSnapshot(
        taken_at=str(header.get("taken_at") or ""),
        provider=str(header.get("provider") or "openrouter"),
        verified_source=_enum_or(
            VerifiedSource, header.get("verified_source"), VerifiedSource.LIVE
        ),
        entries=_dedup_by_normalized(entries),
    )


def list_snapshot_paths(snapshot_dir: str | Path) -> list[Path]:
    directory = Path(snapshot_dir)
    if not directory.is_dir():
        return []
    return sorted(
        p for p in directory.glob("*.jsonl") if _revision_of(p.stem) is None and len(p.stem) == 10
    )


def load_latest_snapshot(
    snapshot_dir: str | Path, *, before_date: str | None = None
) -> CatalogueSnapshot | None:
    """Latest snapshot in the store, optionally strictly before a date."""

    paths = list_snapshot_paths(snapshot_dir)
    if before_date is not None:
        paths = [p for p in paths if p.stem < before_date]
    if not paths:
        return None
    return load_snapshot(paths[-1])


def _atomic_write(path: Path, content: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(content, encoding="utf-8")
    os.replace(tmp, path)
    return path


# ---------------------------------------------------------------------------
# Diffing / flip detection
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class PriceChange:
    model_id: str
    field: str
    previous: float | None
    current: float | None


@dataclass(frozen=True, slots=True)
class ContextChange:
    model_id: str
    previous: int | None
    current: int | None


@dataclass(frozen=True, slots=True)
class CapabilityChange:
    model_id: str
    field: str
    previous: bool | None
    current: bool | None


@dataclass(frozen=True, slots=True)
class RevisionChange:
    """Same normalized id, different concrete (dated snapshot) id."""

    normalized_id: str
    previous_model_id: str
    current_model_id: str


@dataclass(frozen=True, slots=True)
class FreeToPaidFlip:
    """A previously verified-free model that no longer verifies free."""

    normalized_id: str
    provider: str
    kind: str  # "free_to_paid" | "pricing_unverifiable"
    previous: ModelCatalogueEntry
    current: ModelCatalogueEntry


@dataclass(frozen=True, slots=True)
class CatalogueDiff:
    added: tuple[ModelCatalogueEntry, ...] = ()
    removed: tuple[ModelCatalogueEntry, ...] = ()
    price_changes: tuple[PriceChange, ...] = ()
    context_changes: tuple[ContextChange, ...] = ()
    capability_changes: tuple[CapabilityChange, ...] = ()
    revision_changes: tuple[RevisionChange, ...] = ()
    flips: tuple[FreeToPaidFlip, ...] = ()

    @property
    def has_changes(self) -> bool:
        return bool(
            self.added
            or self.removed
            or self.price_changes
            or self.context_changes
            or self.capability_changes
            or self.flips
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "added": [e.normalized_id for e in self.added],
            "removed": [e.normalized_id for e in self.removed],
            "price_changes": [
                {
                    "model_id": c.model_id,
                    "field": c.field,
                    "previous": c.previous,
                    "current": c.current,
                }
                for c in self.price_changes
            ],
            "context_changes": [
                {"model_id": c.model_id, "previous": c.previous, "current": c.current}
                for c in self.context_changes
            ],
            "capability_changes": [
                {
                    "model_id": c.model_id,
                    "field": c.field,
                    "previous": c.previous,
                    "current": c.current,
                }
                for c in self.capability_changes
            ],
            "revision_changes": [
                {
                    "normalized_id": r.normalized_id,
                    "previous_model_id": r.previous_model_id,
                    "current_model_id": r.current_model_id,
                }
                for r in self.revision_changes
            ],
            "flips": [
                {
                    "normalized_id": f.normalized_id,
                    "provider": f.provider,
                    "kind": f.kind,
                    "previous_pricing": f.previous.pricing_dict(),
                    "current_pricing": f.current.pricing_dict(),
                }
                for f in self.flips
            ],
        }


def diff_entries(
    previous: Sequence[ModelCatalogueEntry],
    current: Sequence[ModelCatalogueEntry],
) -> CatalogueDiff:
    """Diff two entry sets keyed by normalized id (dated churn folded)."""

    prev = {e.key: e for e in _dedup_by_normalized(previous)}
    curr = {e.key: e for e in _dedup_by_normalized(current)}
    added = tuple(curr[key] for key in sorted(curr.keys() - prev.keys()))
    removed = tuple(prev[key] for key in sorted(prev.keys() - curr.keys()))
    price_changes: list[PriceChange] = []
    context_changes: list[ContextChange] = []
    capability_changes: list[CapabilityChange] = []
    revision_changes: list[RevisionChange] = []
    flips: list[FreeToPaidFlip] = []
    for key in sorted(prev.keys() & curr.keys()):
        old, new = prev[key], curr[key]
        if old.model_id != new.model_id:
            revision_changes.append(RevisionChange(new.normalized_id, old.model_id, new.model_id))
        for field, old_value, new_value in (
            ("prompt", old.pricing_prompt, new.pricing_prompt),
            ("completion", old.pricing_completion, new.pricing_completion),
            ("request", old.pricing_request, new.pricing_request),
        ):
            if old_value != new_value:
                price_changes.append(PriceChange(new.normalized_id, field, old_value, new_value))
        old_aux, new_aux = dict(old.additional_pricing), dict(new.additional_pricing)
        for field in sorted(set(old_aux) | set(new_aux)):
            if old_aux.get(field) != new_aux.get(field):
                price_changes.append(
                    PriceChange(new.normalized_id, field, old_aux.get(field), new_aux.get(field))
                )
        if old.context_length != new.context_length:
            context_changes.append(
                ContextChange(new.normalized_id, old.context_length, new.context_length)
            )
        for field, old_value, new_value in (
            (
                "structured_outputs",
                old.supports_structured_outputs,
                new.supports_structured_outputs,
            ),
            ("tools", old.supports_tools, new.supports_tools),
            ("streaming", old.supports_streaming, new.supports_streaming),
        ):
            if old_value is not None and new_value is not None and old_value != new_value:
                capability_changes.append(
                    CapabilityChange(new.normalized_id, field, old_value, new_value)
                )
        if old.is_verified_free and not new.is_verified_free:
            kind = "free_to_paid" if new.pricing_verifiable else "pricing_unverifiable"
            flips.append(FreeToPaidFlip(new.normalized_id, new.provider, kind, old, new))
    return CatalogueDiff(
        added=added,
        removed=removed,
        price_changes=tuple(price_changes),
        context_changes=tuple(context_changes),
        capability_changes=tuple(capability_changes),
        revision_changes=tuple(revision_changes),
        flips=tuple(flips),
    )


def diff_snapshots(previous: CatalogueSnapshot | None, current: CatalogueSnapshot) -> CatalogueDiff:
    """Diff two snapshots; no previous snapshot means everything is added."""

    if previous is None:
        return CatalogueDiff(added=current.entries)
    return diff_entries(previous.entries, current.entries)


# ---------------------------------------------------------------------------
# Quarantine overlay (emitted only — never hot-swapped in v1)
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class QuarantineDecision:
    normalized_id: str
    provider: str
    reason: str  # free_to_paid | pricing_unverifiable | removed_from_catalogue
    previous: ModelCatalogueEntry
    current: ModelCatalogueEntry | None

    def to_dict(self) -> dict[str, Any]:
        return {
            "provider": self.provider,
            "model_id": self.normalized_id,
            "reason": self.reason,
            "previous_pricing": self.previous.pricing_dict(),
            "previous_verified_free": self.previous.is_verified_free,
            "current_pricing": self.current.pricing_dict() if self.current else None,
            "current_model_id": self.current.model_id if self.current else None,
            "action": "quarantined_pending_owner_review",
        }


def quarantine_decisions(
    diff: CatalogueDiff,
    *,
    tracked_models: Sequence[str] = DEFAULT_TRACKED_FREE_MODELS,
) -> tuple[QuarantineDecision, ...]:
    """Tracked previously-free routes that flipped, went unverifiable,
    or left the catalogue.  Untracked/paid models never quarantine here.
    """

    tracked = {_normalized_model_id(m) for m in tracked_models}
    decisions: list[QuarantineDecision] = []
    for flip in diff.flips:
        if flip.normalized_id in tracked:
            decisions.append(
                QuarantineDecision(
                    flip.normalized_id, flip.provider, flip.kind, flip.previous, flip.current
                )
            )
    for entry in diff.removed:
        if entry.normalized_id in tracked and entry.is_verified_free:
            decisions.append(
                QuarantineDecision(
                    entry.normalized_id,
                    entry.provider,
                    "removed_from_catalogue",
                    entry,
                    None,
                )
            )
    return tuple(sorted(decisions, key=lambda d: (d.provider, d.normalized_id)))


def build_quarantine_overlay(
    diff: CatalogueDiff,
    *,
    generated_at: datetime | str | None = None,
    tracked_models: Sequence[str] = DEFAULT_TRACKED_FREE_MODELS,
    previous_taken_at: str | None = None,
    current_taken_at: str | None = None,
) -> dict[str, Any]:
    """Overlay JSON a human applies to free-route config after review."""

    decisions = quarantine_decisions(diff, tracked_models=tracked_models)
    return {
        "schema": OVERLAY_SCHEMA,
        "generated_at": _iso(generated_at if generated_at is not None else datetime.now(UTC)),
        "hot_swap": False,
        "apply_mode": "manual_review_required",
        "previous_snapshot_at": previous_taken_at,
        "current_snapshot_at": current_taken_at,
        "tracked_models": sorted({_normalized_model_id(m) for m in tracked_models}),
        "quarantined_routes": [d.to_dict() for d in decisions],
        "summary": {
            "quarantined_count": len(decisions),
            "free_to_paid_count": sum(1 for d in decisions if d.reason == "free_to_paid"),
            "pricing_unverifiable_count": sum(
                1 for d in decisions if d.reason == "pricing_unverifiable"
            ),
            "removed_from_catalogue_count": sum(
                1 for d in decisions if d.reason == "removed_from_catalogue"
            ),
        },
    }


def write_quarantine_overlay(overlay: Mapping[str, Any], path: str | Path) -> Path:
    return _atomic_write(Path(path), json.dumps(overlay, sort_keys=True, indent=2) + "\n")


def apply_quarantine_overlay(
    entries: Sequence[ModelCatalogueEntry], overlay: Mapping[str, Any]
) -> tuple[ModelCatalogueEntry, ...]:
    """Return copies with quarantined routes marked (pure; no mutation)."""

    quarantined = {
        (str(r.get("provider")), _normalized_model_id(str(r.get("model_id"))))
        for r in overlay.get("quarantined_routes") or []
        if isinstance(r, Mapping) and r.get("model_id")
    }
    return tuple(
        replace(entry, operational_state=OperationalState.QUARANTINED)
        if entry.key in quarantined
        else entry
        for entry in entries
    )


# ---------------------------------------------------------------------------
# Scorecard (qual-matrix style results)
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ScorecardRow:
    model_id: str
    task_id: str
    attempts: int
    successes: int
    mean_latency_ms: float | None
    mean_cost_per_call_usd: float | None
    total_cost_usd: float

    @property
    def success_rate(self) -> float | None:
        return self.successes / self.attempts if self.attempts else None

    def to_dict(self) -> dict[str, Any]:
        return {
            "model_id": self.model_id,
            "task_id": self.task_id,
            "attempts": self.attempts,
            "successes": self.successes,
            "success_rate": self.success_rate,
            "mean_latency_ms": self.mean_latency_ms,
            "mean_cost_per_call_usd": self.mean_cost_per_call_usd,
            "total_cost_usd": self.total_cost_usd,
        }


@dataclass(frozen=True, slots=True)
class Scorecard:
    rows: tuple[ScorecardRow, ...]
    source_schema: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema": SCORECARD_SCHEMA,
            "source_schema": self.source_schema,
            "rows": [row.to_dict() for row in self.rows],
        }

    def for_model(self, model_id: str) -> tuple[ScorecardRow, ...]:
        normalized = _normalized_model_id(model_id)
        return tuple(r for r in self.rows if r.model_id == normalized)


def _scorecard_calls(payload: object) -> tuple[list[Mapping[str, Any]], str | None]:
    if isinstance(payload, list):
        return [c for c in payload if isinstance(c, Mapping)], None
    if isinstance(payload, Mapping):
        for key in ("calls", "results", "rows"):
            raw = payload.get(key)
            if isinstance(raw, list):
                return [c for c in raw if isinstance(c, Mapping)], (
                    str(payload["schema"]) if payload.get("schema") else None
                )
    return [], None


def _call_success(call: Mapping[str, Any]) -> bool:
    score = call.get("score")
    if isinstance(score, Mapping) and isinstance(score.get("passed"), bool):
        if score["passed"]:
            return True
    if call.get("status") == "passed":
        return True
    return call.get("success") is True or call.get("passed") is True


def _call_cost(call: Mapping[str, Any]) -> float | None:
    for key in ("billed_cost_usd", "estimated_cost_usd", "cost_usd", "cost_per_call_usd"):
        value = _pricing_number(call.get(key))
        if value is not None:
            return value
    return None


def build_scorecard(payload: object) -> Scorecard:
    """Aggregate qual-matrix/generic call rows per (model, task).

    Model identity is the normalized requested model (dated resolved
    snapshots fold to base); every recorded call — including errors/429s
    — counts as an attempt, successes require an explicit pass signal.
    Latency/cost means cover calls that reported them.
    """

    calls, source_schema = _scorecard_calls(payload)
    grouped: dict[tuple[str, str], dict[str, Any]] = {}
    for call in calls:
        raw_model = (
            call.get("requested_model") or call.get("model_id") or call.get("model") or "unknown"
        )
        task = str(call.get("task") or call.get("task_id") or "unknown")
        key = (_normalized_model_id(str(raw_model)), task)
        bucket = grouped.setdefault(
            key, {"attempts": 0, "successes": 0, "latencies": [], "costs": [], "total": 0.0}
        )
        bucket["attempts"] += 1
        if _call_success(call):
            bucket["successes"] += 1
        latency = call.get("latency_ms")
        if isinstance(latency, (int, float)) and not isinstance(latency, bool):
            bucket["latencies"].append(float(latency))
        cost = _call_cost(call)
        if cost is not None:
            bucket["costs"].append(cost)
            bucket["total"] += cost
    rows = []
    for (model_id, task_id), bucket in sorted(grouped.items()):
        latencies: list[float] = bucket["latencies"]
        costs: list[float] = bucket["costs"]
        rows.append(
            ScorecardRow(
                model_id=model_id,
                task_id=task_id,
                attempts=bucket["attempts"],
                successes=bucket["successes"],
                mean_latency_ms=(sum(latencies) / len(latencies)) if latencies else None,
                mean_cost_per_call_usd=(sum(costs) / len(costs)) if costs else None,
                total_cost_usd=bucket["total"],
            )
        )
    return Scorecard(rows=tuple(rows), source_schema=source_schema)


def load_scorecard_input(path: str | Path) -> Scorecard:
    return build_scorecard(json.loads(Path(path).read_text(encoding="utf-8")))


def write_scorecard(scorecard: Scorecard, path: str | Path) -> Path:
    return _atomic_write(
        Path(path), json.dumps(scorecard.to_dict(), sort_keys=True, indent=2) + "\n"
    )


# ---------------------------------------------------------------------------
# Committed summary + weekly report
# ---------------------------------------------------------------------------


def build_catalogue_summary(
    snapshot: CatalogueSnapshot | None,
    diff: CatalogueDiff | None = None,
    *,
    generated_at: datetime | str | None = None,
) -> dict[str, Any]:
    """Small tracked summary (``configs/models/model-catalogue-summary.json``)."""

    generated = _iso(generated_at if generated_at is not None else datetime.now(UTC))
    if snapshot is None:
        return {
            "schema": SUMMARY_SCHEMA,
            "generated_at": generated,
            "status": "awaiting_first_snapshot",
            "provider": "openrouter",
            "entry_count": 0,
            "verified_free": [],
            "flips": [],
            "note": "Run scripts/run_model_lifecycle.py (live or --catalogue-file) to populate.",
        }
    return {
        "schema": SUMMARY_SCHEMA,
        "generated_at": generated,
        "status": "ok",
        "provider": snapshot.provider,
        "snapshot_at": snapshot.taken_at,
        "entry_count": len(snapshot.entries),
        "verified_free_count": len(snapshot.free_entries),
        "verified_free": sorted(e.normalized_id for e in snapshot.free_entries),
        "flips": diff.to_dict()["flips"] if diff else [],
        "added_count": len(diff.added) if diff else 0,
        "removed_count": len(diff.removed) if diff else 0,
    }


def write_catalogue_summary(summary: Mapping[str, Any], path: str | Path) -> Path:
    return _atomic_write(Path(path), json.dumps(summary, sort_keys=True, indent=2) + "\n")


def promotion_candidates(
    diff: CatalogueDiff,
    *,
    tracked_models: Sequence[str] = DEFAULT_TRACKED_FREE_MODELS,
) -> tuple[ModelCatalogueEntry, ...]:
    """Newly added verified-free models not already tracked (owner review)."""

    tracked = {_normalized_model_id(m) for m in tracked_models}
    return tuple(e for e in diff.added if e.is_verified_free and e.normalized_id not in tracked)


#: Minimum proven context for a newly-free model to be a screening
#: CANDIDATE under the historical (v1) universal rule.  Retained as the
#: ``long-context`` profile floor; v2 screening is per-task (below).
CANDIDATE_MIN_CONTEXT_LENGTH = 32_768


class TaskCategory(StrEnum):
    """Task categories with distinct capability floors for screening."""

    EXTRACTION = "extraction"
    SHORT_REASONING = "short-reasoning"
    CODING = "coding"
    LONG_CONTEXT = "long-context"
    TYPED_DECISION = "typed-decision"


@dataclass(frozen=True, slots=True)
class TaskCapabilityProfile:
    """Capability floor for one task category (screening + qualification)."""

    category: TaskCategory
    min_context_length: int
    requires_tools: bool = False
    requires_structured_outputs: bool = False
    description: str = ""

    @property
    def key(self) -> str:
        return self.category.value

    def criteria(self) -> tuple[str, ...]:
        criteria = ["verified_free", f"context_length>={self.min_context_length}"]
        if self.requires_tools:
            criteria.append("supports_tools")
        if self.requires_structured_outputs:
            criteria.append("supports_structured_outputs")
        criteria.append("not_already_tracked")
        return tuple(criteria)

    def to_dict(self) -> dict[str, Any]:
        return {
            "task_profile": self.key,
            "category": self.key,
            "min_context_length": self.min_context_length,
            "requires_tools": self.requires_tools,
            "requires_structured_outputs": self.requires_structured_outputs,
            "description": self.description,
        }


#: Per-task capability profiles.  Unknown/None capabilities fail closed
#: wherever a profile requires them (catalogue silence is not support).
TASK_PROFILES: dict[str, TaskCapabilityProfile] = {
    TaskCategory.EXTRACTION.value: TaskCapabilityProfile(
        category=TaskCategory.EXTRACTION,
        min_context_length=4_096,
        description="extraction / classification over short inputs",
    ),
    TaskCategory.SHORT_REASONING.value: TaskCapabilityProfile(
        category=TaskCategory.SHORT_REASONING,
        min_context_length=8_192,
        description="short multi-step reasoning, no long inputs",
    ),
    TaskCategory.CODING.value: TaskCapabilityProfile(
        category=TaskCategory.CODING,
        min_context_length=16_384,
        requires_tools=True,
        description="code generation/editing with tool use",
    ),
    TaskCategory.LONG_CONTEXT.value: TaskCapabilityProfile(
        category=TaskCategory.LONG_CONTEXT,
        min_context_length=CANDIDATE_MIN_CONTEXT_LENGTH,
        description="long-document / long-context work (former universal bar)",
    ),
    TaskCategory.TYPED_DECISION.value: TaskCapabilityProfile(
        category=TaskCategory.TYPED_DECISION,
        min_context_length=8_192,
        requires_structured_outputs=True,
        description="typed/structured-output decisions",
    ),
}

#: Existing v1 callers migrate to this explicit profile (the old 32K bar).
DEFAULT_TASK_PROFILE = TaskCategory.LONG_CONTEXT

#: Published criteria for the default (long-context) profile, kept for
#: backwards compatibility with v1 reports/tests.
CANDIDATE_SCREENING_CRITERIA: tuple[str, ...] = TASK_PROFILES[
    DEFAULT_TASK_PROFILE.value
].criteria()


def resolve_task_profile(
    profile: TaskCategory | TaskCapabilityProfile | str | None,
) -> TaskCapabilityProfile:
    """Resolve a category / profile / name to its capability profile."""

    if profile is None:
        return TASK_PROFILES[DEFAULT_TASK_PROFILE.value]
    if isinstance(profile, TaskCapabilityProfile):
        return profile
    key = profile.value if isinstance(profile, TaskCategory) else str(profile).strip().lower()
    # Friendly aliases for the extraction/classification category.
    key = {"extraction/classification": "extraction", "extraction-classification": "extraction"}.get(
        key, key
    )
    try:
        return TASK_PROFILES[key]
    except KeyError:
        raise ValueError(
            f"unknown task profile {profile!r}; expected one of {sorted(TASK_PROFILES)}"
        ) from None


#: Short alias used by callers.
TaskProfile = TaskCategory


@dataclass(frozen=True, slots=True)
class CandidateScreening:
    """Screening verdict for one newly appearing verified-free model."""

    model_id: str
    normalized_id: str
    is_candidate: bool
    failed_criteria: tuple[str, ...] = ()
    context_length: int | None = None
    supports_structured_outputs: bool | None = None
    supports_tools: bool | None = None
    task_profile: str = DEFAULT_TASK_PROFILE.value

    def to_dict(self) -> dict[str, Any]:
        return {
            "model_id": self.model_id,
            "normalized_id": self.normalized_id,
            "candidate": self.is_candidate,
            "task_profile": self.task_profile,
            "failed_criteria": list(self.failed_criteria),
            "context_length": self.context_length,
            "supports_structured_outputs": self.supports_structured_outputs,
            "supports_tools": self.supports_tools,
        }


def screen_candidates(
    diff: CatalogueDiff,
    *,
    tracked_models: Sequence[str] = DEFAULT_TRACKED_FREE_MODELS,
    profile: TaskCategory | TaskCapabilityProfile | str | None = None,
    min_context_length: int | None = None,
) -> tuple[CandidateScreening, ...]:
    """Screen newly added verified-free models against a task profile.

    Universe is ``diff.added`` entries that prove verified-free; paid
    additions are not screened.  ``profile`` defaults to the explicit
    long-context profile (the migrated v1 32K bar); pass e.g.
    ``profile="extraction"`` to admit short-context models for
    extraction/classification work.  ``min_context_length`` overrides
    the profile floor when given (v1 compatibility).  A CANDIDATE
    passes every criterion of the resolved profile; failures are
    named, never hidden.  List-only: no benchmarking, no inference
    calls, no spend, no promotion (owner-gated).
    """

    resolved = resolve_task_profile(profile)
    floor = resolved.min_context_length if min_context_length is None else min_context_length
    tracked = {_normalized_model_id(m) for m in tracked_models}
    verdicts: list[CandidateScreening] = []
    for entry in diff.added:
        if not entry.is_verified_free:
            continue
        failed: list[str] = []
        if entry.context_length is None or entry.context_length < floor:
            failed.append(f"context_length>={floor}")
        if resolved.requires_tools and entry.supports_tools is not True:
            failed.append("supports_tools")
        if resolved.requires_structured_outputs and entry.supports_structured_outputs is not True:
            failed.append("supports_structured_outputs")
        if entry.normalized_id in tracked:
            failed.append("not_already_tracked")
        verdicts.append(
            CandidateScreening(
                model_id=entry.model_id,
                normalized_id=entry.normalized_id,
                is_candidate=not failed,
                failed_criteria=tuple(failed),
                context_length=entry.context_length,
                supports_structured_outputs=entry.supports_structured_outputs,
                supports_tools=entry.supports_tools,
                task_profile=resolved.key,
            )
        )
    return tuple(sorted(verdicts, key=lambda v: v.model_id))


def render_weekly_report(
    *,
    snapshot: CatalogueSnapshot,
    diff: CatalogueDiff,
    overlay: Mapping[str, Any] | None = None,
    scorecard: Scorecard | None = None,
    tracked_models: Sequence[str] = DEFAULT_TRACKED_FREE_MODELS,
    task_profile: TaskCategory | TaskCapabilityProfile | str | None = None,
    generated_at: datetime | str | None = None,
) -> str:
    """Weekly markdown report; promotions are explicitly none in v1/v2."""

    resolved_profile = resolve_task_profile(task_profile)

    generated = _iso(generated_at if generated_at is not None else datetime.now(UTC))
    quarantined = list((overlay or {}).get("quarantined_routes") or [])
    candidates = promotion_candidates(diff, tracked_models=tracked_models)
    pending: list[str] = [
        f"Quarantined route `{r.get('model_id')}` ({r.get('reason')}) — approve removal "
        "from free-route config or restore after re-verification."
        for r in quarantined
        if isinstance(r, Mapping)
    ]
    pending.append(
        f"Review {len(candidates)} promotion candidate(s) below; v1 applies no "
        "promotions automatically."
        if candidates
        else "No promotion candidates this week; v1 applies no promotions automatically."
    )
    lines = [
        f"# Model lifecycle weekly report — {generated[:10]}",
        "",
        f"- Generated: `{generated}`",
        f"- Providers checked: `{snapshot.provider}` (source: `{snapshot.verified_source.value}`)",
        f"- Snapshot at: `{snapshot.taken_at}` — {len(snapshot.entries)} entries, "
        f"{len(snapshot.free_entries)} verified-free",
        f"- Tracked free routes: {', '.join(sorted({_normalized_model_id(m) for m in tracked_models}))}",
        "- Promotions applied: **none in v1** (report/overlay only; no hot-swap)",
        "",
        "## New models",
        "",
    ]
    lines += [f"- `{e.model_id}` (free: {e.is_verified_free})" for e in diff.added] or ["- none"]
    lines += ["", "## Deprecated / removed", ""]
    lines += [f"- `{e.model_id}`" for e in diff.removed] or ["- none"]
    lines += ["", "## Free→paid flips & pricing changes", ""]
    if diff.flips:
        lines.append("| Model | Kind | Was (prompt/completion) | Now (prompt/completion) |")
        lines.append("|---|---|---|---|")
        for flip in diff.flips:
            lines.append(
                f"| `{flip.normalized_id}` | {flip.kind} | "
                f"{flip.previous.pricing_prompt}/{flip.previous.pricing_completion} | "
                f"{flip.current.pricing_prompt}/{flip.current.pricing_completion} |"
            )
    else:
        lines.append("- No flips.")
    if diff.price_changes:
        lines.append("")
        lines.append("Price changes (non-flip):")
        lines += [
            f"- `{c.model_id}` {c.field}: {c.previous} → {c.current}" for c in diff.price_changes
        ]
    if diff.context_changes:
        lines.append("")
        lines.append("Context changes:")
        lines += [f"- `{c.model_id}`: {c.previous} → {c.current}" for c in diff.context_changes]
    revision_note = (
        f"\nRevision churn folded by normalized id: "
        f"{len(diff.revision_changes)} dated-snapshot rotation(s).\n"
        if diff.revision_changes
        else ""
    )
    lines += [
        "",
        "## Quarantine overlay",
        revision_note.rstrip() if revision_note else "- No routes quarantined.",
    ]
    if quarantined:
        lines.append("")
        lines += [
            f"- `{r.get('model_id')}` — {r.get('reason')} (pending owner review)"
            for r in quarantined
            if isinstance(r, Mapping)
        ]
    lines += ["", "## Promotion candidates (owner review; none applied)", ""]
    lines += [
        f"- `{e.model_id}` context={e.context_length} "
        f"structured={e.supports_structured_outputs} tools={e.supports_tools}"
        for e in candidates
    ] or ["- none"]
    screening = screen_candidates(
        diff, tracked_models=tracked_models, profile=resolved_profile
    )
    lines += ["", "## Candidate screening (new free models; no auto-benchmark in v1/v2)", ""]
    lines.append(
        "Criteria (all must pass), task_profile="
        f"{resolved_profile.key}: verified-free (proven $0), "
        + ", ".join(resolved_profile.criteria())
        + ". Screening is list-only: no benchmarking, inference calls, or spend."
    )
    lines.append("")
    if screening:
        for verdict in screening:
            if verdict.is_candidate:
                lines.append(
                    f"- CANDIDATE `{verdict.model_id}` context={verdict.context_length} "
                    f"structured={verdict.supports_structured_outputs} "
                    f"tools={verdict.supports_tools}"
                )
            else:
                lines.append(
                    f"- screened out `{verdict.model_id}`: "
                    f"failed {', '.join(verdict.failed_criteria)}"
                )
    else:
        lines.append("- No new verified-free models this period.")
    if scorecard is not None and scorecard.rows:
        lines += ["", "## Scorecard (per-task)", ""]
        lines.append("| Model | Task | Success | Mean latency ms | Mean cost/call USD |")
        lines.append("|---|---|---|---|---|")
        for row in scorecard.rows:
            rate = f"{row.success_rate:.0%}" if row.success_rate is not None else "—"
            latency = f"{row.mean_latency_ms:.0f}" if row.mean_latency_ms is not None else "—"
            cost = (
                f"{row.mean_cost_per_call_usd:.6f}"
                if row.mean_cost_per_call_usd is not None
                else "—"
            )
            lines.append(
                f"| `{row.model_id}` | {row.task_id} | {row.successes}/{row.attempts} ({rate}) "
                f"| {latency} | {cost} |"
            )
    lines += ["", "## Owner decisions pending", ""]
    lines += [f"- {item}" for item in pending]
    lines.append("")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Orchestration (one lifecycle pass; writes artefacts only)
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class LifecycleRunResult:
    snapshot: CatalogueSnapshot
    diff: CatalogueDiff
    overlay: dict[str, Any]
    scorecard: Scorecard | None
    report_markdown: str
    paths: dict[str, Path]
    candidates: tuple[CandidateScreening, ...] = ()


def run_lifecycle(
    *,
    catalogue_payload: object = None,
    transport: CatalogueTransport | object | None = None,
    scorecard_payload: object = None,
    snapshot_dir: str | Path = DEFAULT_SNAPSHOT_DIR,
    overlay_path: str | Path | None = None,
    scorecard_path: str | Path | None = None,
    report_path: str | Path | None = None,
    summary_path: str | Path | None = DEFAULT_SUMMARY_PATH,
    tracked_models: Sequence[str] = DEFAULT_TRACKED_FREE_MODELS,
    task_profile: TaskCategory | TaskCapabilityProfile | str | None = None,
    provider: str = "openrouter",
    verified_source: VerifiedSource = VerifiedSource.LIVE,
    privacy_class: PrivacyClass = PrivacyClass.UNKNOWN,
    now: datetime | str | None = None,
) -> LifecycleRunResult:
    """One pass: observe → snapshot → diff → overlay/report/scorecard.

    Exactly one of ``catalogue_payload``/``transport`` supplies the
    current catalogue.  The previous snapshot is the latest stored one
    before this pass.  Writes artefacts under ``snapshot_dir`` (plus the
    optional committed ``summary_path``); production route config is
    never modified.
    """

    if (catalogue_payload is None) == (transport is None):
        raise ValueError("exactly one of catalogue_payload or transport is required")
    taken_at = now if now is not None else datetime.now(UTC)
    taken_iso = _iso(taken_at)
    if transport is not None:
        entries = fetch_openrouter_catalogue(transport, provider=provider, verified_at=taken_iso)
    else:
        entries = normalize_catalogue(
            catalogue_payload,
            provider=provider,
            verified_at=taken_iso,
            verified_source=verified_source,
            privacy_class=privacy_class,
        )
    snapshot = make_snapshot(
        entries, provider=provider, taken_at=taken_iso, verified_source=verified_source
    )
    previous = load_latest_snapshot(snapshot_dir, before_date=taken_iso[:10])
    if previous is None and list_snapshot_paths(snapshot_dir):
        # Same-day rerun: diff against the existing same-date snapshot
        # file (about to be overwritten) rather than treating all as new.
        previous = load_latest_snapshot(snapshot_dir)
        if previous is not None and previous.taken_at >= taken_iso:
            previous = None
    diff = diff_snapshots(previous, snapshot)
    overlay = build_quarantine_overlay(
        diff,
        generated_at=taken_iso,
        tracked_models=tracked_models,
        previous_taken_at=previous.taken_at if previous else None,
        current_taken_at=snapshot.taken_at,
    )
    scorecard = build_scorecard(scorecard_payload) if scorecard_payload is not None else None
    report = render_weekly_report(
        snapshot=snapshot,
        diff=diff,
        overlay=overlay,
        scorecard=scorecard,
        tracked_models=tracked_models,
        task_profile=task_profile,
        generated_at=taken_iso,
    )
    paths: dict[str, Path] = {"snapshot": write_snapshot(snapshot, snapshot_dir)}
    base = Path(snapshot_dir)
    paths["quarantine_overlay"] = write_quarantine_overlay(
        overlay, overlay_path or base / "quarantine-overlay.json"
    )
    if scorecard is not None:
        paths["scorecard"] = write_scorecard(scorecard, scorecard_path or base / "scorecard.json")
    paths["report"] = _atomic_write(report_path or base / f"report-{taken_iso[:10]}.md", report)
    if summary_path is not None:
        paths["summary"] = write_catalogue_summary(
            build_catalogue_summary(snapshot, diff, generated_at=taken_iso), summary_path
        )
    return LifecycleRunResult(
        snapshot=snapshot,
        diff=diff,
        overlay=overlay,
        scorecard=scorecard,
        report_markdown=report,
        paths=paths,
        candidates=screen_candidates(
            diff, tracked_models=tracked_models, profile=task_profile
        ),
    )


# ---------------------------------------------------------------------------
# Bounded qualification runner (v2): $0-verified, no auto-promotion
# ---------------------------------------------------------------------------

QUALIFICATION_REPORT_SCHEMA = "advisorai.model-lifecycle.qualification-report.v1"
QUALIFICATION_FIXTURE_SET_VERSION = "qual-fixtures.v1"
DEFAULT_QUALIFICATION_BUDGET = 6
QUALIFICATION_HARD_CAP = 12

#: Transport for qualification: a ``GatewayRequest`` in, a response out.
#: Accepts real ``GatewayResponse`` objects, plain mappings with
#: ``content``/``billed_cost_usd``/``latency_ms`` (fake transports in
#: tests), or objects exposing those attributes.  Live callers pass a
#: verified-free gateway ``complete`` method; this module does no I/O.
QualificationTransport = Callable[[object], object]


@dataclass(frozen=True, slots=True)
class QualificationFixture:
    """One versioned task fixture with deterministic checks."""

    fixture_id: str
    task_profile: str
    prompt: str
    required_substrings: tuple[str, ...] = ()
    expected_json_keys: tuple[str, ...] = ()
    max_latency_ms: int | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "fixture_id": self.fixture_id,
            "task_profile": self.task_profile,
            "prompt": self.prompt,
            "required_substrings": list(self.required_substrings),
            "expected_json_keys": list(self.expected_json_keys),
            "max_latency_ms": self.max_latency_ms,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> QualificationFixture:
        profile = resolve_task_profile(
            str(data.get("task_profile") or data.get("category") or "long-context")
        )
        def _strs(key: str) -> tuple[str, ...]:
            raw = data.get(key) or ()
            return tuple(str(v) for v in raw) if isinstance(raw, (list, tuple)) else ()
        latency = data.get("max_latency_ms")
        return cls(
            fixture_id=str(data.get("fixture_id") or data.get("id") or ""),
            task_profile=profile.key,
            prompt=str(data.get("prompt") or ""),
            required_substrings=_strs("required_substrings"),
            expected_json_keys=_strs("expected_json_keys"),
            max_latency_ms=int(latency) if isinstance(latency, (int, float)) and not isinstance(latency, bool) else None,
        )


def _fx(fixture_id: str, profile: str, prompt: str, *required: str, json_keys: tuple[str, ...] = ()) -> QualificationFixture:
    return QualificationFixture(
        fixture_id=fixture_id,
        task_profile=profile,
        prompt=prompt,
        required_substrings=required,
        expected_json_keys=json_keys,
        max_latency_ms=60_000,
    )


#: Versioned default fixtures (deterministic checks only).  A custom
#: versioned set may be supplied via :func:`load_qualification_fixtures`.
DEFAULT_QUALIFICATION_FIXTURES: tuple[QualificationFixture, ...] = (
    _fx("extraction-sentiment", "extraction", "Classify the sentiment. Reply with the single token SENTIMENT-POSITIVE if positive. Text: great result", "SENTIMENT-POSITIVE"),
    _fx("extraction-city", "extraction", "Name the city. Reply with the single token CITY-PARIS if the text is about Paris. Text: Paris in spring", "CITY-PARIS"),
    _fx("extraction-json", "extraction", 'Reply with a JSON object with keys "label" and "confidence" classifying: good news', '"label"', json_keys=("label", "confidence")),
    _fx("extraction-intent", "extraction", "Classify intent. Reply with the single token INTENT-REFUND for a refund request. Text: I want my money back", "INTENT-REFUND"),
    _fx("short-reasoning-arithmetic", "short-reasoning", "What is 17 + 25? Reply with the single token ANSWER-42", "ANSWER-42"),
    _fx("short-reasoning-sequence", "short-reasoning", "Next number in 2, 4, 6? Reply with the single token ANSWER-8", "ANSWER-8"),
    _fx("short-reasoning-logic", "short-reasoning", "All roses are flowers; this is a rose. Reply with the token LOGIC-ALL-PRESENT", "LOGIC-ALL-PRESENT"),
    _fx("short-reasoning-compare", "short-reasoning", "Which is larger, red=3 or blue=5? Reply with the token LARGER-BLUE", "LARGER-BLUE"),
    _fx("coding-add", "coding", "Write a Python function add(a, b). Include the line 'def add(a, b):'", "def add(a, b):"),
    _fx("coding-sum", "coding", "Write Python code summing a list variable named total. Include 'return total'", "return total"),
    _fx("coding-test", "coding", "Write a Python assert testing add(2, 3) == 5. Include exactly 'assert add(2, 3) == 5'", "assert add(2, 3) == 5"),
    _fx("coding-loop", "coding", "Write a Python for loop over items. Include 'for item in items:'", "for item in items:"),
    _fx("long-context-needle", "long-context", "In the long document the needle token is NEEDLE-LONG-7. Reply with that token.", "NEEDLE-LONG-7"),
    _fx("long-summary", "long-context", "Summarize the long document in one line containing SUMMARY-DOC-1.", "SUMMARY-DOC-1"),
    _fx("long-qa", "long-context", "Answer from the long document with the token ANSWER-LONG-2.", "ANSWER-LONG-2"),
    _fx("long-cite", "long-context", "Cite the passage with the token CITE-PAGE-9.", "CITE-PAGE-9"),
    _fx("typed-decision-json", "typed-decision", 'Reply with a JSON object with keys "decision" and "reason" for approving a small docs change.', '"decision"', json_keys=("decision", "reason")),
    _fx("typed-risk-json", "typed-decision", 'Reply with a JSON object with keys "risk" and "action" assessing a typo fix.', '"risk"', json_keys=("risk", "action")),
    _fx("typed-verdict-json", "typed-decision", 'Reply with a JSON object with keys "verdict" and "confidence" judging a claim true.', '"verdict"', json_keys=("verdict", "confidence")),
    _fx("typed-priority-json", "typed-decision", 'Reply with a JSON object with keys "priority" and "owner" triaging a minor bug.', '"priority"', json_keys=("priority", "owner")),
)


def load_qualification_fixture_set(path: str | Path) -> tuple[str, tuple[QualificationFixture, ...]]:
    """Load a versioned fixture-set JSON: ``{version, fixtures: [...]}``."""

    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(payload, Mapping):
        raise ValueError("qualification fixture set must be a JSON object with version+fixtures")
    version = str(payload.get("version") or payload.get("fixture_set_version") or "")
    if not version.strip():
        raise ValueError("qualification fixture set requires a non-empty version")
    raw = payload.get("fixtures")
    if not isinstance(raw, list) or not raw:
        raise ValueError("qualification fixture set requires a non-empty fixtures list")
    fixtures = tuple(QualificationFixture.from_dict(f) for f in raw if isinstance(f, Mapping))
    if not fixtures or any(not f.fixture_id or not f.prompt for f in fixtures):
        raise ValueError("every qualification fixture needs fixture_id and prompt")
    return version, fixtures


def load_qualification_fixtures(path: str | Path) -> tuple[QualificationFixture, ...]:
    """Load versioned fixtures (version validated; see fixture-set loader)."""

    return load_qualification_fixture_set(path)[1]


@dataclass(frozen=True, slots=True)
class QualificationCallResult:
    """Deterministic result of one qualification call."""

    fixture_id: str
    model_id: str
    content: str = ""
    passed: bool = False
    checks: tuple[tuple[str, bool], ...] = ()
    latency_ms: int | None = None
    cost_usd: float | None = None
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "fixture_id": self.fixture_id,
            "model_id": self.model_id,
            "content": self.content,
            "passed": self.passed,
            "checks": {k: v for k, v in self.checks},
            "latency_ms": self.latency_ms,
            "cost_usd": self.cost_usd,
            "error": self.error,
        }


@dataclass(frozen=True, slots=True)
class QualificationReport:
    """Candidate report + proposal; never an applied promotion."""

    candidate_model_id: str
    task_profile: str
    incumbent_model_id: str | None = None
    mode: str = "qualification"
    fixture_set_version: str = QUALIFICATION_FIXTURE_SET_VERSION
    budget: int = DEFAULT_QUALIFICATION_BUDGET
    calls_made: int = 0
    aborted: bool = False
    abort_reason: str | None = None
    proposal: str = "more-data"
    status: str = "completed"
    call_results: tuple[QualificationCallResult, ...] = ()
    shadow_records: tuple[dict[str, Any], ...] = ()
    incumbent_baseline: dict[str, Any] | None = None
    candidate_summary: dict[str, Any] | None = None
    generated_at: str = ""
    paths: tuple[tuple[str, str], ...] = ()

    @property
    def auto_promotion(self) -> bool:
        return False

    @property
    def served_candidate_output(self) -> bool:
        return False

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema": QUALIFICATION_REPORT_SCHEMA,
            "candidate_model_id": self.candidate_model_id,
            "incumbent_model_id": self.incumbent_model_id,
            "task_profile": self.task_profile,
            "mode": self.mode,
            "fixture_set_version": self.fixture_set_version,
            "budget": self.budget,
            "calls_made": self.calls_made,
            "aborted": self.aborted,
            "abort_reason": self.abort_reason,
            "proposal": self.proposal,
            "status": self.status,
            "auto_promotion": self.auto_promotion,
            "served_candidate_output": self.served_candidate_output,
            "candidate_summary": self.candidate_summary,
            "incumbent_baseline": self.incumbent_baseline,
            "call_results": [c.to_dict() for c in self.call_results],
            "shadow_records": list(self.shadow_records),
            "generated_at": self.generated_at,
            "paths": {k: v for k, v in self.paths},
        }


def _response_fields(response: object) -> tuple[str, float | None, int | None]:
    """Extract (content, cost_usd, latency_ms) from any transport response."""

    def _get(obj: object, key: str) -> object:
        if isinstance(obj, Mapping):
            return obj.get(key)
        return getattr(obj, key, None)
    content_obj = _get(response, "content")
    if content_obj is None:
        content_obj = _get(response, "text")
    if not content_obj:
        typed = _get(response, "typed_payload")
        if typed is not None:
            content_obj = json.dumps(typed, sort_keys=True)
    content = str(content_obj or "")
    cost: float | None = None
    for key in ("billed_cost_usd", "estimated_cost_usd", "cost_usd", "cost_per_call_usd"):
        value = _pricing_number(_get(response, key))
        if value is not None:
            cost = value
            break
    latency_raw = _get(response, "latency_ms")
    latency = int(latency_raw) if isinstance(latency_raw, (int, float)) and not isinstance(latency_raw, bool) else None
    return content, cost, latency


def _check_fixture(fixture: QualificationFixture, content: str, latency_ms: int | None) -> tuple[tuple[str, bool], ...]:
    checks: list[tuple[str, bool]] = []
    for needle in fixture.required_substrings:
        checks.append((f"contains:{needle}", needle in content))
    if fixture.expected_json_keys:
        ok = False
        try:
            parsed = json.loads(content)
            ok = isinstance(parsed, Mapping) and all(k in parsed for k in fixture.expected_json_keys)
        except (ValueError, TypeError):
            ok = False
        checks.append(("schema_json_keys", ok))
    if fixture.max_latency_ms is not None:
        checks.append(("latency_within_budget", latency_ms is not None and latency_ms <= fixture.max_latency_ms))
    return tuple(checks)


def _build_qualification_request(model_id: str, fixture: QualificationFixture, profile: TaskCapabilityProfile) -> object:
    from advisorai.ports import GatewayInvocationMode, GatewayMessage, GatewayRequest, GatewayRoute

    structured = profile.requires_structured_outputs or bool(fixture.expected_json_keys)
    route = GatewayRoute(
        provider=model_id,
        model=model_id,
        gateway="openrouter",
        schema_mode="typed_json" if structured else "text",
    )
    return GatewayRequest(
        route=route,
        messages=(GatewayMessage(role="user", content=fixture.prompt),),
        prompt_version=f"qualification-{QUALIFICATION_FIXTURE_SET_VERSION}",
        invocation_mode=GatewayInvocationMode.STRUCTURED_OUTPUT if structured else GatewayInvocationMode.TEXT,
        task_kind=f"model-qualification-{profile.key}",
    )


def _baseline_summary(baseline: object, incumbent_model_id: str | None) -> dict[str, Any] | None:
    if baseline is None:
        return None
    if isinstance(baseline, Scorecard):
        scorecard = baseline
    elif isinstance(baseline, (str, Path)):
        scorecard = load_scorecard_input(baseline)
    else:
        scorecard = build_scorecard(baseline)
    rows = scorecard.for_model(incumbent_model_id) if incumbent_model_id else scorecard.rows
    if not rows:
        rows = scorecard.rows
    attempts = sum(r.attempts for r in rows)
    successes = sum(r.successes for r in rows)
    latencies = [r.mean_latency_ms for r in rows if r.mean_latency_ms is not None]
    return {
        "model_id": incumbent_model_id,
        "attempts": attempts,
        "successes": successes,
        "success_rate": (successes / attempts) if attempts else None,
        "mean_latency_ms": (sum(latencies) / len(latencies)) if latencies else None,
        "rows": [r.to_dict() for r in rows],
    }


def _proposal_for(*, aborted: bool, attempts: int, pass_rate: float | None, baseline_rate: float | None) -> str:
    if aborted:
        return "reject"
    if attempts < 3 or pass_rate is None:
        return "more-data"
    if pass_rate < 0.5:
        return "reject"
    if baseline_rate is not None and pass_rate < baseline_rate - 0.25:
        return "reject"
    if pass_rate >= 0.75 and (baseline_rate is None or pass_rate >= baseline_rate - 0.05):
        return "promote"
    return "more-data"


def rollback_diff_text(candidate_model_id: str, incumbent_model_id: str | None, task_profile: str) -> str:
    """Promote + rollback config diffs as text (applied by nobody automatically)."""

    if incumbent_model_id:
        return (
            "```diff\n"
            f"# promote (reviewed config change only; task_profile={task_profile})\n"
            f"- incumbent_model: {incumbent_model_id}\n"
            f"+ candidate_model: {candidate_model_id}\n"
            "# rollback (revert the promote change above)\n"
            f"- candidate_model: {candidate_model_id}\n"
            f"+ incumbent_model: {incumbent_model_id}\n"
            "```"
        )
    return (
        "```diff\n"
        f"# promote (reviewed config change only; task_profile={task_profile})\n"
        f"+ candidate_model: {candidate_model_id}\n"
        "# rollback (remove the candidate assignment)\n"
        f"- candidate_model: {candidate_model_id}\n"
        "```"
    )


def render_qualification_proposal(report: QualificationReport) -> str:
    """Proposal doc: scorecard vs incumbent, recommendation, rollback diff."""

    summary = report.candidate_summary or {}
    baseline = report.incumbent_baseline or {}
    lines = [
        f"# Qualification proposal — `{report.candidate_model_id}` ({report.task_profile})",
        "",
        f"- Mode: `{report.mode}` (shadow = evidence only; candidate output never served)",
        f"- Fixture set: `{report.fixture_set_version}`; budget: {report.budget} call(s), made: {report.calls_made}",
        f"- Status: `{report.status}`" + (f" (abort: {report.abort_reason})" if report.abort_reason else ""),
        "- $0-verified: every completed call reported cost USD 0 (priced/unverified aborts)",
        f"- Proposal: **{report.proposal}** — NOT applied. No auto role reassignment;",
        "  promotion requires a reviewed config change by the owner.",
        f"- Auto-promotion: `{report.auto_promotion}`; candidate output served: `{report.served_candidate_output}`",
        "",
        "## Scorecard vs incumbent baseline",
        "",
        "| Model | Attempts | Passed | Pass rate | Mean latency ms |",
        "|---|---|---|---|---|",
        f"| `{report.candidate_model_id}` (candidate) | {summary.get('attempts', 0)} | {summary.get('successes', 0)} | {summary.get('success_rate')} | {summary.get('mean_latency_ms')} |",
        f"| `{report.incumbent_model_id}` (incumbent baseline) | {baseline.get('attempts', '—')} | {baseline.get('successes', '—')} | {baseline.get('success_rate')} | {baseline.get('mean_latency_ms')} |",
        "",
        "Incumbent baseline source: " + ("none supplied" if not baseline else "supplied scorecard file/object"),
        "",
        "## Promote / rollback config diff (reviewed change only)",
        "",
        rollback_diff_text(report.candidate_model_id, report.incumbent_model_id, report.task_profile),
        "",
        "## Call results",
        "",
    ]
    for call in report.call_results:
        lines.append(
            f"- `{call.fixture_id}` passed={call.passed} latency_ms={call.latency_ms} "
            f"cost_usd={call.cost_usd}" + (f" error={call.error}" if call.error else "")
        )
    if not report.call_results:
        lines.append("- none")
    if report.shadow_records:
        lines += ["", "## Shadow records (evidence only; not served)", ""]
        for record in report.shadow_records:
            lines.append(
                f"- `{record.get('fixture_id')}` incumbent_passed={record.get('incumbent_passed')} "
                f"candidate_passed={record.get('candidate_passed')}"
            )
    lines.append("")
    return "\n".join(lines)


def write_qualification_report(report: QualificationReport, path: str | Path) -> Path:
    return _atomic_write(Path(path), json.dumps(report.to_dict(), sort_keys=True, indent=2) + "\n")


def write_qualification_proposal(report: QualificationReport, path: str | Path) -> Path:
    return _atomic_write(Path(path), render_qualification_proposal(report))


def qualify_candidate(
    *,
    candidate_model_id: str,
    transport: QualificationTransport,
    profile: TaskCategory | TaskCapabilityProfile | str | None = None,
    incumbent_model_id: str | None = None,
    incumbent_transport: QualificationTransport | None = None,
    incumbent_baseline: object = None,
    fixtures: Sequence[QualificationFixture] | None = None,
    fixture_set_version: str = QUALIFICATION_FIXTURE_SET_VERSION,
    budget: int = DEFAULT_QUALIFICATION_BUDGET,
    shadow: bool = False,
    candidate_entry: ModelCatalogueEntry | None = None,
    output_dir: str | Path | None = None,
    report_path: str | Path | None = None,
    proposal_path: str | Path | None = None,
    now: datetime | str | None = None,
) -> QualificationReport:
    """Run at most ``budget`` $0-verified calls (hard cap 12) on fixtures.

    A priced (cost > 0) or cost-unverified response aborts the run
    immediately — no further calls are made.  Deterministic checks per
    call: required substrings, JSON schema keys when the fixture/ profile
    requires them, and latency budget.  ``shadow=True`` additionally
    calls ``incumbent_transport`` per fixture and records pairs as
    evidence only.  This function makes no role/config change and
    serves no candidate output: ``proposal`` is promote/reject/more-data
    for owner review, with the rollback diff in the proposal doc.
    """

    if not str(candidate_model_id).strip():
        raise ValueError("candidate_model_id is required")
    if not isinstance(budget, int) or isinstance(budget, bool) or budget < 1:
        raise ValueError("budget must be a positive integer")
    if budget > QUALIFICATION_HARD_CAP:
        raise ValueError(f"budget {budget} exceeds hard cap {QUALIFICATION_HARD_CAP}")
    if shadow and (incumbent_transport is None or not incumbent_model_id):
        raise ValueError("shadow mode requires incumbent_model_id and incumbent_transport")
    resolved = resolve_task_profile(profile)
    pool = tuple(fixtures) if fixtures is not None else DEFAULT_QUALIFICATION_FIXTURES
    selected = [f for f in pool if f.task_profile == resolved.key]
    if not selected:
        raise ValueError(f"no qualification fixtures for task profile {resolved.key!r}")
    generated_at = _iso(now if now is not None else datetime.now(UTC))
    baseline = _baseline_summary(incumbent_baseline, incumbent_model_id)
    results: list[QualificationCallResult] = []
    shadow_records: list[dict[str, Any]] = []
    aborted = False
    abort_reason: str | None = None
    if candidate_entry is not None and not candidate_entry.is_verified_free:
        aborted, abort_reason = True, "candidate_not_verified_free"
    calls_made = 0
    for index in range(budget):
        if aborted:
            break
        fixture = selected[index % len(selected)]
        incumbent_result: QualificationCallResult | None = None
        if shadow:
            assert incumbent_transport is not None and incumbent_model_id
            calls_made += 1
            incumbent_result, priced_reason = _run_one(
                fixture, incumbent_model_id, incumbent_transport, resolved
            )
            if priced_reason:
                aborted, abort_reason = True, priced_reason
                break
        calls_made += 1
        candidate_result, priced_reason = _run_one(fixture, candidate_model_id, transport, resolved)
        results.append(candidate_result)
        if shadow and incumbent_result is not None:
            shadow_records.append(
                {
                    "fixture_id": fixture.fixture_id,
                    "candidate_model_id": candidate_model_id,
                    "incumbent_model_id": incumbent_model_id,
                    "candidate_content": candidate_result.content,
                    "incumbent_content": incumbent_result.content,
                    "candidate_passed": candidate_result.passed,
                    "incumbent_passed": incumbent_result.passed,
                    "served_candidate_output": False,
                }
            )
        if priced_reason:
            aborted, abort_reason = True, priced_reason
            break
    attempts = len(results)
    successes = sum(1 for r in results if r.passed)
    latencies = [float(r.latency_ms) for r in results if r.latency_ms is not None]
    summary = {
        "attempts": attempts,
        "successes": successes,
        "success_rate": (successes / attempts) if attempts else None,
        "mean_latency_ms": (sum(latencies) / len(latencies)) if latencies else None,
        "total_cost_usd": sum(float(r.cost_usd) for r in results if r.cost_usd is not None),
    }
    baseline_rate = baseline.get("success_rate") if baseline else None
    proposal = _proposal_for(
        aborted=aborted,
        attempts=attempts,
        pass_rate=summary["success_rate"],
        baseline_rate=float(baseline_rate) if isinstance(baseline_rate, (int, float)) else None,
    )
    report = QualificationReport(
        candidate_model_id=candidate_model_id,
        incumbent_model_id=incumbent_model_id,
        task_profile=resolved.key,
        mode="shadow" if shadow else "qualification",
        fixture_set_version=fixture_set_version,
        budget=budget,
        calls_made=calls_made,
        aborted=aborted,
        abort_reason=abort_reason,
        proposal=proposal,
        status="aborted" if aborted else "completed",
        call_results=tuple(results),
        shadow_records=tuple(shadow_records),
        incumbent_baseline=baseline,
        candidate_summary=summary,
        generated_at=generated_at,
    )
    paths: dict[str, str] = {}
    if output_dir is not None or report_path is not None or proposal_path is not None:
        base = Path(output_dir) if output_dir is not None else Path(".")
        rp = Path(report_path) if report_path is not None else base / "qualification-report.json"
        pp = Path(proposal_path) if proposal_path is not None else base / "qualification-proposal.md"
        paths["report"] = str(write_qualification_report(report, rp))
        paths["proposal"] = str(write_qualification_proposal(report, pp))
        report = replace(report, paths=tuple(sorted(paths.items())))
    return report


def _run_one(
    fixture: QualificationFixture,
    model_id: str,
    transport: QualificationTransport,
    profile: TaskCapabilityProfile,
) -> tuple[QualificationCallResult, str | None]:
    """One call; returns (result, abort_reason) — priced/unverified aborts."""

    try:
        response = transport(_build_qualification_request(model_id, fixture, profile))
    except Exception as exc:  # transport failure: recorded, not priced
        return (
            QualificationCallResult(
                fixture_id=fixture.fixture_id, model_id=model_id,
                passed=False, checks=(("transport_ok", False),), error=type(exc).__name__,
            ),
            None,
        )
    content, cost, latency = _response_fields(response)
    if cost is None:
        checks = _check_fixture(fixture, content, latency) + (("zero_cost_verified", False),)
        return (
            QualificationCallResult(fixture_id=fixture.fixture_id, model_id=model_id, content=content, passed=False, checks=checks, latency_ms=latency, cost_usd=None, error="cost_unverified"),
            "cost_unverified",
        )
    if cost > 0:
        checks = _check_fixture(fixture, content, latency) + (("zero_cost_verified", False),)
        return (
            QualificationCallResult(fixture_id=fixture.fixture_id, model_id=model_id, content=content, passed=False, checks=checks, latency_ms=latency, cost_usd=cost, error="priced_response"),
            "priced_response_abort",
        )
    checks = _check_fixture(fixture, content, latency) + (("zero_cost_verified", True),)
    return (
        QualificationCallResult(fixture_id=fixture.fixture_id, model_id=model_id, content=content, passed=all(ok for _, ok in checks), checks=checks, latency_ms=latency, cost_usd=cost),
        None,
    )

__all__ = [
    "CatalogueDiff",
    "CatalogueSnapshot",
    "CANDIDATE_MIN_CONTEXT_LENGTH",
    "CANDIDATE_SCREENING_CRITERIA",
    "DEFAULT_TASK_PROFILE",
    "DEFAULT_QUALIFICATION_BUDGET",
    "DEFAULT_QUALIFICATION_FIXTURES",
    "QUALIFICATION_FIXTURE_SET_VERSION",
    "QUALIFICATION_HARD_CAP",
    "QUALIFICATION_REPORT_SCHEMA",
    "TASK_PROFILES",
    "TaskCapabilityProfile",
    "TaskCategory",
    "TaskProfile",
    "QualificationCallResult",
    "QualificationFixture",
    "QualificationReport",
    "QualificationTransport",
    "CandidateScreening",
    "CatalogueTransport",
    "CapabilityChange",
    "ContextChange",
    "DEFAULT_SNAPSHOT_DIR",
    "DEFAULT_SUMMARY_PATH",
    "DEFAULT_TRACKED_FREE_MODELS",
    "FreeToPaidFlip",
    "LifecycleRunResult",
    "ModelCatalogueEntry",
    "OperationalState",
    "OVERLAY_SCHEMA",
    "PriceChange",
    "PrivacyClass",
    "QuarantineDecision",
    "RevisionChange",
    "SNAPSHOT_SCHEMA",
    "SCORECARD_SCHEMA",
    "SUMMARY_SCHEMA",
    "Scorecard",
    "ScorecardRow",
    "VerifiedSource",
    "apply_quarantine_overlay",
    "build_scorecard",
    "load_qualification_fixture_set",
    "load_qualification_fixtures",
    "qualify_candidate",
    "render_qualification_proposal",
    "resolve_task_profile",
    "rollback_diff_text",
    "write_qualification_proposal",
    "write_qualification_report",
    "build_quarantine_overlay",
    "diff_entries",
    "diff_snapshots",
    "fetch_openrouter_catalogue",
    "list_snapshot_paths",
    "load_latest_snapshot",
    "load_scorecard_input",
    "load_snapshot",
    "make_snapshot",
    "normalize_catalogue",
    "promotion_candidates",
    "quarantine_decisions",
    "render_weekly_report",
    "run_lifecycle",
    "snapshot_path",
    "screen_candidates",
    "write_catalogue_summary",
    "write_quarantine_overlay",
    "write_scorecard",
    "write_snapshot",
]
