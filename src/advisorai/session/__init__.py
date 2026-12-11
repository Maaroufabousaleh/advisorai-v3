"""Owner-operated session lifecycle: start, checkpoint, stop, and recovery."""

from .clock import RealSessionClock, SessionClock, VirtualSessionClock
from .records import (
    DataGapRecord,
    DataGapResolutionRecord,
    PITSnapshotVerification,
    RecoveryMode,
    RecoveryRecord,
    RuntimeLeaseRecord,
    SessionCheckpoint,
    SessionEndRecord,
    SessionOutcome,
    SessionStartRecord,
    SourceWatermarkRecord,
)
from .supervisor import (
    SessionCheckpointHash,
    SessionRecoveryChecks,
    SessionStopChecks,
    SessionSupervisor,
    SessionZeroStateError,
    WorkerRegistry,
)

__all__ = [
    "DataGapRecord",
    "RealSessionClock",
    "SessionClock",
    "VirtualSessionClock",
    "DataGapResolutionRecord",
    "PITSnapshotVerification",
    "RecoveryMode",
    "RecoveryRecord",
    "RuntimeLeaseRecord",
    "SessionCheckpoint",
    "SessionCheckpointHash",
    "SessionEndRecord",
    "SessionOutcome",
    "SessionRecoveryChecks",
    "SessionStartRecord",
    "SourceWatermarkRecord",
    "SessionStopChecks",
    "SessionSupervisor",
    "SessionZeroStateError",
    "WorkerRegistry",
]
