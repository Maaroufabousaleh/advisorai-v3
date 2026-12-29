"""Immutable local data-lake primitives."""

from .archival import (
    ArchivalConfig,
    ArchivalPlan,
    TransferJob,
    plan_archival_for_catalogue,
    plan_archival_transfers,
)
from .catalogue import CatalogueEntry, StorageCatalogue, default_catalogue_path
from .corporate_actions import AdjustedBar, RawBar, pit_adjusted_series, simple_returns
from .integrity_drills import (
    IntegrityDrillConfig,
    IntegrityDrillError,
    IntegrityDrillReport,
    run_integrity_drill,
)
from .placement import PlacementConfig, PlacementPlan, plan_placement
from .point_in_time import PointInTimeViolation, SnapshotBuilder
from .query import LakeQuery
from .retention import (
    RetentionConfig,
    RetentionPlan,
    RetentionRule,
    plan_retention,
    plan_retention_for_catalogue,
)
from .retrieval_cache import (
    PinnedEntry,
    RetrievalCache,
    RetrievalCacheConfig,
    RetrievalCacheError,
    RetrievalIntegrityError,
    RetrievalResult,
    UnqualifiedProviderError,
)
from .storage import DataLake, DatasetManifest
from .transfer_queue import (
    TransferQueue,
    TransferQueueConfig,
    TransferQueueError,
    build_rclone_backends,
)

__all__ = [
    "AdjustedBar",
    "ArchivalConfig",
    "ArchivalPlan",
    "CatalogueEntry",
    "DataLake",
    "DatasetManifest",
    "IntegrityDrillConfig",
    "IntegrityDrillError",
    "IntegrityDrillReport",
    "LakeQuery",
    "PinnedEntry",
    "PlacementConfig",
    "PlacementPlan",
    "PointInTimeViolation",
    "RetrievalCache",
    "RetrievalCacheConfig",
    "RetrievalCacheError",
    "RetrievalIntegrityError",
    "RetrievalResult",
    "RetentionConfig",
    "RetentionPlan",
    "RetentionRule",
    "UnqualifiedProviderError",
    "RawBar",
    "SnapshotBuilder",
    "StorageCatalogue",
    "TransferJob",
    "TransferQueue",
    "TransferQueueConfig",
    "TransferQueueError",
    "default_catalogue_path",
    "pit_adjusted_series",
    "plan_archival_for_catalogue",
    "plan_archival_transfers",
    "plan_retention",
    "plan_retention_for_catalogue",
    "build_rclone_backends",
    "plan_placement",
    "run_integrity_drill",
    "simple_returns",
]
