"""Research validity gates, challenger lifecycle, and Research Brain."""

from .cards import (
    ArtifactStatus,
    CandidateFactorArtifact,
    ExperimentArtifact,
    HypothesisCard,
    ImplementationDisposition,
    ImplementationRecord,
    ImplementationRelationship,
    PaperCard,
    PromotionDecision,
    ResearchLicenseEvidenceSource,
    ResearchMetadataProvider,
    ResearchSourceFamily,
    ResearchSourceUse,
    ValidationReport,
)
from .factors import (
    ALLOWED_OPS,
    FactorDslError,
    FactorEvaluation,
)
from .factors import (
    canonical_hash as factor_hash,
)
from .factors import (
    duplicates as factor_duplicates,
)
from .factors import (
    evaluate as evaluate_factor,
)
from .factors import (
    parse as parse_factor,
)
from .factors import (
    structural_fingerprint as factor_fingerprint,
)
from .github_release import (
    GitHubReleaseAsset,
    GitHubReleaseContentVerifier,
    GitHubReleaseVerificationError,
    PinnedGitHubRelease,
    VerifiedGitHubAsset,
    VerifiedGitHubRelease,
    VerifiedGitHubReleaseContent,
    build_github_release_clients,
)
from .hermes_builder import (
    HermesBuilderResult,
    HermesCandidate,
    MethodPacket,
    run_hermes_builder,
)
from .jobs import JobState, ResearchCoordinator, ResearchJob, ResearchRole
from .local_embeddings import LocalEmbeddingProvider, ModelUnavailableError
from .registry import ResearchRegistry
from .retrieval import ResearchRetrieval, RetrievalHit, librarian_search
from .scout import ResearchMetadataScout, ResearchScoutRun
from .source_policy import ResearchSourceAssessment, ResearchSourcePolicy
from .strategy import StrategyValidation, validate_strategy
from .validity import (
    MultipleTestingAudit,
    PurgedWalkForward,
    RegimeSplit,
    SensitivityResult,
    evaluate_regime,
    evaluate_sensitivity,
)

__all__ = [
    "ArtifactStatus",
    "CandidateFactorArtifact",
    "ExperimentArtifact",
    "HypothesisCard",
    "ImplementationDisposition",
    "ImplementationRecord",
    "ImplementationRelationship",
    "MultipleTestingAudit",
    "PaperCard",
    "PromotionDecision",
    "PurgedWalkForward",
    "RegimeSplit",
    "SensitivityResult",
    "ValidationReport",
    "evaluate_regime",
    "evaluate_sensitivity",
    "StrategyValidation",
    "validate_strategy",
    "ALLOWED_OPS",
    "FactorDslError",
    "FactorEvaluation",
    "JobState",
    "ResearchCoordinator",
    "ResearchJob",
    "ResearchRegistry",
    "ResearchSourceAssessment",
    "ResearchLicenseEvidenceSource",
    "ResearchMetadataProvider",
    "ResearchMetadataScout",
    "ResearchSourceFamily",
    "ResearchSourcePolicy",
    "ResearchSourceUse",
    "ResearchScoutRun",
    "ResearchRetrieval",
    "RetrievalHit",
    "librarian_search",
    "LocalEmbeddingProvider",
    "ModelUnavailableError",
    "ResearchRole",
    "evaluate_factor",
    "factor_duplicates",
    "GitHubReleaseAsset",
    "GitHubReleaseContentVerifier",
    "GitHubReleaseVerificationError",
    "PinnedGitHubRelease",
    "VerifiedGitHubAsset",
    "VerifiedGitHubRelease",
    "VerifiedGitHubReleaseContent",
    "build_github_release_clients",
    "factor_fingerprint",
    "factor_hash",
    "parse_factor",
    "HermesBuilderResult",
    "HermesCandidate",
    "MethodPacket",
    "run_hermes_builder",
]
