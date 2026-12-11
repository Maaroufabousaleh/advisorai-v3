"""Typed evidence council and mission routing."""

from .council import EvidenceCouncil, RoleResult, run_adaptive_waves
from .fusion import DecisionBundle, EvidenceGateResult, EvidenceGraph
from .router import MissionRequest, MissionRouter, RoutedMission, WorkCandidate, WorkScheduler

try:  # optional 'runtimes' extra; council core must import without it
    from .pydantic_council import (
        PYDANTIC_AI_AVAILABLE,
        PacketSource,
        PydanticCouncilResult,
        SpecialistOutput,
        SpecialistSpec,
        run_pydantic_council,
    )
except Exception:  # pragma: no cover
    PYDANTIC_AI_AVAILABLE = False

__all__ = [
    "DecisionBundle",
    "EvidenceCouncil",
    "EvidenceGateResult",
    "EvidenceGraph",
    "MissionRequest",
    "MissionRouter",
    "RoutedMission",
    "WorkCandidate",
    "WorkScheduler",
    "RoleResult",
    "run_adaptive_waves",
    "PYDANTIC_AI_AVAILABLE",
    "PacketSource",
    "PydanticCouncilResult",
    "SpecialistOutput",
    "SpecialistSpec",
    "run_pydantic_council",
]
