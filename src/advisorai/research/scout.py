"""Bounded, read-only citation metadata Scout for reviewed paper sources."""

from __future__ import annotations

import hashlib
import io
import json
import re
import stat
import threading
import time
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass
from datetime import datetime
from html.parser import HTMLParser
from urllib.parse import quote, unquote, urlencode, urljoin, urlsplit
from uuid import UUID, uuid4

from advisorai.integrations.http import HttpClientConfig, SafeHttpClient

from .cards import (
    PaperCard,
    ResearchLicenseEvidenceSource,
    ResearchMetadataProvider,
    ResearchSourceFamily,
    ResearchSourceUse,
)
from .github_release import (
    GitHubReleaseAsset,
    fetch_github_asset_body,
    parse_github_release_assets,
    verify_asset_bytes,
)
from .jobs import JobState, ResearchCoordinator, ResearchJob, ResearchRole
from .registry import ResearchRegistry
from .source_policy import ResearchSourcePolicy

_MAX_METADATA_RESPONSE_BYTES = 512 * 1024
_MAX_SEC_METADATA_RESPONSE_BYTES = 4 * 1024 * 1024
_MAX_SOURCE_DOCUMENT_BYTES = 64 * 1024 * 1024
_MAX_SCOUT_JOB_CARD_BYTES = 64 * 1024
_METADATA_TIMEOUT_SECONDS = 15.0
_ATOM_NAMESPACE = "http://www.w3.org/2005/Atom"
_ARXIV_NAMESPACE = "http://arxiv.org/schemas/atom"
_ARXIV_VERSION_SUFFIX = re.compile(r"v[1-9]\d*$")
_OPENALEX_VERSIONS = frozenset({"publishedVersion", "acceptedVersion", "submittedVersion"})
_CROSSREF_CONTENT_VERSIONS = frozenset({"vor", "am"})
_GITHUB_RELEASE_TAG = re.compile(r"^[A-Za-z0-9._+-]{1,128}$")
_GITHUB_LICENSE_FILES = frozenset({"license", "license.txt", "license.md", "copying"})
_MAX_GITHUB_ARCHIVE_ENTRIES = 20_000
_MAX_GITHUB_LICENSE_BYTES = 512 * 1024
_DOI_PATH = re.compile(r"^/10\.\d{4,9}/[A-Za-z0-9._;()/:+-]+$")
_SEC_SOURCE_PATH = re.compile(
    r"^/Archives/edgar/data/(?P<cik>\d{1,10})/(?P<accession>\d{18})/"
    r"(?P<document>[A-Za-z0-9._-]+\.(?:htm|html|txt|pdf))$",
    re.IGNORECASE,
)
_SEC_HISTORY_NAME = re.compile(r"^CIK\d{10}-submissions-\d+\.json$")
_FRED_API_KEY = re.compile(r"^[a-z0-9]{32}$")
_EMAIL = re.compile(r"[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}", re.IGNORECASE)


@dataclass(frozen=True, slots=True)
class ResearchScoutRun:
    job: ResearchJob
    paper: PaperCard | None


@dataclass(frozen=True, slots=True)
class _SourceMetadata:
    provider: ResearchMetadataProvider
    title: str
    authors: tuple[str, ...]
    publication_date: str
    license_claim: str
    response_sha256: str
    response_size_bytes: int
    observed_at: datetime
    version_reference: str | None
    version_label: str | None
    license_evidence_source: ResearchLicenseEvidenceSource | None
    license_evidence_reference: str | None
    doi: str | None = None
    source_document_reference: str | None = None
    work_reference: str | None = None
    openalex_best_location: bool = False
    github_release_assets: tuple[GitHubReleaseAsset, ...] = ()


@dataclass(frozen=True, slots=True)
class _VerifiedArxivSource:
    license_claim: str
    license_evidence_sha256: str
    license_evidence_reference: str
    license_evidence_observed_at: datetime
    document_reference: str
    document_sha256: str
    document_size_bytes: int
    document_observed_at: datetime


@dataclass(frozen=True, slots=True)
class _VerifiedOpenAlexSource:
    license_claim: str
    license_evidence_sha256: str
    license_evidence_reference: str
    license_evidence_observed_at: datetime
    document_reference: str
    document_sha256: str
    document_size_bytes: int
    document_observed_at: datetime


@dataclass(frozen=True, slots=True)
class _VerifiedCrossrefSource:
    license_claim: str
    license_evidence_sha256: str
    license_evidence_reference: str
    license_evidence_observed_at: datetime
    document_reference: str
    document_sha256: str
    document_size_bytes: int
    document_observed_at: datetime


@dataclass(frozen=True, slots=True)
class _VerifiedGitHubRelease:
    license_claim: str
    license_evidence_sha256: str
    license_evidence_reference: str
    license_evidence_observed_at: datetime
    document_reference: str
    document_sha256: str
    document_size_bytes: int
    document_observed_at: datetime


class ResearchMetadataScout:
    """Fetch one citation record inside the coordinator's bounded job model.

    Metadata is size-capped, hashed, and reduced to typed fields. Explicit
    arXiv content-use jobs first verify the exact-version page and then hash a
    bounded PDF; neither response body is saved. The coordinator's durable job
    detail is sufficient to resume after a restart, and registry observation
    keys prevent duplicate records when a completed fetch is replayed after a
    process interruption.
    """

    _MIN_REQUEST_INTERVAL_SECONDS = {
        ResearchMetadataProvider.ARXIV_API: 3.0,
        ResearchMetadataProvider.OPENALEX_API: 1.0,
        ResearchMetadataProvider.CROSSREF_API: 1.0,
        ResearchMetadataProvider.GITHUB_RELEASE_API: 60.0,
        ResearchMetadataProvider.SEC_EDGAR_API: 0.2,
        ResearchMetadataProvider.FRED_API: 0.5,
    }

    def __init__(
        self,
        *,
        registry: ResearchRegistry,
        coordinator: ResearchCoordinator,
        clients: dict[ResearchMetadataProvider, SafeHttpClient] | None = None,
        source_clients: dict[str, SafeHttpClient] | None = None,
        sec_user_agent: str | None = None,
        fred_api_key: str | None = None,
        openalex_source_hosts: tuple[str, ...] = (),
        crossref_source_hosts: tuple[str, ...] = (),
    ) -> None:
        self.registry = registry
        self.coordinator = coordinator
        self.source_policy = ResearchSourcePolicy()
        if fred_api_key is not None and _FRED_API_KEY.fullmatch(fred_api_key) is None:
            raise ValueError("FRED API key must be 32 lowercase alphanumeric characters")
        self.fred_api_key = fred_api_key
        self.clients = self._build_clients(
            sec_user_agent=sec_user_agent,
            fred_api_key=fred_api_key,
        )
        if clients:
            self.clients.update(clients)
        if fred_api_key is not None and ResearchMetadataProvider.FRED_API in self.clients:
            self.clients[ResearchMetadataProvider.FRED_API].register_secret_value(
                "FRED_API_KEY", fred_api_key
            )
        self.openalex_source_hosts = _normalize_openalex_source_hosts(openalex_source_hosts)
        self.crossref_source_hosts = _normalize_crossref_source_hosts(crossref_source_hosts)
        self.source_clients = self._build_source_clients(
            openalex_source_hosts=self.openalex_source_hosts,
            crossref_source_hosts=self.crossref_source_hosts,
        )
        if source_clients:
            self.source_clients.update(source_clients)
        self._rate_lock = threading.Lock()
        self._next_request_at: dict[ResearchMetadataProvider, float] = {}

    def submit(
        self,
        paper: PaperCard,
        *,
        execution_budget_seconds: float = 60.0,
    ) -> ResearchJob:
        source_assessment = self.source_policy.assess(
            source_url=paper.source_url,
            license_claim=paper.license,
            requested_use=ResearchSourceUse.CITATION_ONLY,
        )
        if source_assessment.family is ResearchSourceFamily.FRED and self.fred_api_key is None:
            raise ValueError("FRED Scout requires an explicitly configured API key")
        if source_assessment.family is ResearchSourceFamily.SEC_EDGAR:
            sec_client = self.clients.get(ResearchMetadataProvider.SEC_EDGAR_API)
            if sec_client is None or not _valid_sec_user_agent(sec_client.config.user_agent):
                raise ValueError("SEC Scout requires a declared User-Agent with a contact email")
        if (
            paper.requested_use is ResearchSourceUse.CONTENT_USE
            and source_assessment.family
            not in {
                ResearchSourceFamily.ARXIV,
                ResearchSourceFamily.OPENALEX,
                ResearchSourceFamily.CROSSREF,
                ResearchSourceFamily.GITHUB_RELEASE,
            }
        ):
            raise ValueError(
                "content use is not enabled without a first-party source-version verifier"
            )
        if (
            paper.requested_use is ResearchSourceUse.CONTENT_USE
            and source_assessment.family is ResearchSourceFamily.OPENALEX
            and not self.openalex_source_hosts
        ):
            raise ValueError("OpenAlex content use requires a reviewed source-host allowlist")
        if (
            paper.requested_use is ResearchSourceUse.CONTENT_USE
            and source_assessment.family is ResearchSourceFamily.CROSSREF
            and not self.crossref_source_hosts
        ):
            raise ValueError("Crossref content use requires a reviewed source-host allowlist")
        if (
            paper.requested_use is ResearchSourceUse.CONTENT_USE
            and source_assessment.family is ResearchSourceFamily.ARXIV
            and _ARXIV_VERSION_SUFFIX.search(urlsplit(paper.source_url).path) is None
        ):
            raise ValueError("arXiv content use requires an explicitly versioned citation URL")
        if not 0 < execution_budget_seconds <= 60:
            raise ValueError("metadata Scout execution budget must be within 60 seconds")
        detail = paper.model_dump_json(round_trip=True)
        if len(detail.encode("utf-8")) > _MAX_SCOUT_JOB_CARD_BYTES:
            raise ValueError("metadata Scout card exceeds its durable job size limit")
        return self.coordinator.submit(
            ResearchRole.SCOUT,
            budget_units=1,
            execution_budget_seconds=execution_budget_seconds,
            detail=detail,
        )

    def run(self, job_id: UUID) -> ResearchScoutRun:
        job = next((item for item in self.coordinator.jobs() if item.job_id == job_id), None)
        if job is None:
            raise KeyError(f"unknown metadata Scout job {job_id}")
        if job.role is not ResearchRole.SCOUT:
            raise ValueError("metadata Scout can run only Scout-role jobs")
        if job.state is JobState.CANCELLED:
            return ResearchScoutRun(job=job, paper=None)
        try:
            checkpoint_or_detail = job.checkpoint_detail or job.detail
            paper = _paper_from_job_detail(checkpoint_or_detail)
        except Exception as exc:
            raise ValueError("durable Scout job does not contain a valid PaperCard") from exc

        stored: dict[str, PaperCard] = {}

        def worker(_running: ResearchJob, cancelled) -> str:
            if cancelled():
                return "cancelled_before_fetch"
            self.coordinator.checkpoint(
                job_id,
                detail=_checkpoint_payload(paper, stage="metadata_fetch_started"),
            )
            remaining = _running.execution_budget_seconds - _running.budget_consumed_seconds
            deadline = time.monotonic() + max(0.0, remaining)
            try:
                metadata = self._fetch_metadata(paper, cancelled=cancelled, deadline=deadline)
            except _RateBudgetExpired:
                if cancelled():
                    return "cancelled_before_fetch"
                raise
            if cancelled():
                return "cancelled_before_registry_write"
            self.coordinator.checkpoint(
                job_id,
                detail=_checkpoint_payload(
                    paper,
                    stage="metadata_fetched",
                    response_sha256=metadata.response_sha256,
                ),
            )
            if cancelled():
                return "cancelled_before_registry_write"
            verified_source = None
            if paper.requested_use is ResearchSourceUse.CONTENT_USE:
                try:
                    if metadata.provider is ResearchMetadataProvider.ARXIV_API:
                        verified_source = self._verify_arxiv_source(
                            paper,
                            metadata,
                            cancelled=cancelled,
                            deadline=deadline,
                        )
                    elif metadata.provider is ResearchMetadataProvider.OPENALEX_API:
                        verified_source = self._verify_openalex_source(
                            paper,
                            metadata,
                            cancelled=cancelled,
                            deadline=deadline,
                        )
                    elif metadata.provider is ResearchMetadataProvider.CROSSREF_API:
                        verified_source = self._verify_crossref_source(
                            paper,
                            metadata,
                            cancelled=cancelled,
                            deadline=deadline,
                        )
                    elif metadata.provider is ResearchMetadataProvider.GITHUB_RELEASE_API:
                        verified_source = self._verify_github_release(
                            paper,
                            metadata,
                            cancelled=cancelled,
                            deadline=deadline,
                        )
                    else:
                        raise ValueError("content-use verifier is unavailable for this provider")
                except _RateBudgetExpired:
                    if cancelled():
                        return "cancelled_before_source_verification"
                    raise
            if cancelled():
                return "cancelled_before_registry_write"
            candidate = self._enrich(paper, metadata, verified_source=verified_source)
            accepted = self.registry.store(candidate, record_type="paper")
            stored["paper"] = accepted
            return (
                f"paper_artifact_id={accepted.artifact_id};"
                f"source_metadata_sha256={metadata.response_sha256}"
            )

        completed = self.coordinator.run(job_id, worker)
        return ResearchScoutRun(job=completed, paper=stored.get("paper"))

    def execute(
        self,
        paper: PaperCard,
        *,
        execution_budget_seconds: float = 45.0,
    ) -> ResearchScoutRun:
        """Submit and run a single source card, retaining durable job state."""
        job = self.submit(paper, execution_budget_seconds=execution_budget_seconds)
        return self.run(job.job_id)

    def _fetch_metadata(self, paper: PaperCard, *, cancelled, deadline: float) -> _SourceMetadata:
        assessment = self.source_policy.assess(
            source_url=paper.source_url,
            license_claim=paper.license,
            requested_use=ResearchSourceUse.CITATION_ONLY,
        )
        provider, endpoint, headers = self._metadata_endpoint(
            paper.source_url,
            assessment.family,
            fred_api_key=self.fred_api_key,
        )
        client = self.clients.get(provider)
        if client is None:
            raise ValueError(f"metadata Scout has no reviewed client for {provider.value}")
        if provider is ResearchMetadataProvider.SEC_EDGAR_API:
            if not _valid_sec_user_agent(client.config.user_agent):
                raise ValueError("SEC Scout requires a declared User-Agent with a contact email")
            return self._fetch_sec_metadata(
                paper,
                client,
                endpoint,
                headers,
                cancelled=cancelled,
                deadline=deadline,
            )
        if provider is ResearchMetadataProvider.FRED_API and self.fred_api_key is None:
            raise ValueError("FRED Scout requires an explicitly configured API key")
        if not self._claim_request_slot(provider, cancelled=cancelled, deadline=deadline):
            raise _RateBudgetExpired("provider rate window exceeds the remaining Scout budget")
        response = client.get(
            endpoint,
            headers=headers,
            max_retries=0,
            timeout_seconds=_METADATA_TIMEOUT_SECONDS,
        )
        if len(response.body) > _MAX_METADATA_RESPONSE_BYTES:
            raise ValueError("metadata Scout response exceeds its configured size limit")
        if response.status_code != 200:
            raise ValueError("metadata Scout received an unexpected status")
        if _has_xml_declaration(response.body):
            raise ValueError("metadata Scout refuses XML document/entity declarations")
        try:
            parsed = self._parse_response(
                provider,
                response.body,
                content_use=paper.requested_use is ResearchSourceUse.CONTENT_USE,
                source_url=paper.source_url,
            )
        except (ET.ParseError, UnicodeDecodeError, json.JSONDecodeError, TypeError, ValueError):
            raise ValueError("metadata Scout response failed typed parsing") from None
        if provider is ResearchMetadataProvider.FRED_API:
            expected_reference = f"https://fred.stlouisfed.org{urlsplit(paper.source_url).path}"
            if parsed.get("version_reference") != expected_reference:
                raise ValueError("FRED response does not identify the cited series")
        doi = None
        source_document_reference = None
        work_reference = None
        openalex_best_location = False
        github_release_assets: tuple[GitHubReleaseAsset, ...] = ()
        if provider is ResearchMetadataProvider.GITHUB_RELEASE_API:
            raw_assets = parsed.get("github_release_assets")
            if isinstance(raw_assets, tuple):
                github_release_assets = raw_assets
        if provider in {
            ResearchMetadataProvider.OPENALEX_API,
            ResearchMetadataProvider.CROSSREF_API,
            ResearchMetadataProvider.GITHUB_RELEASE_API,
        }:
            if provider in {
                ResearchMetadataProvider.OPENALEX_API,
                ResearchMetadataProvider.CROSSREF_API,
            }:
                doi = _canonical_doi(parsed.get("doi"))
            raw_document_reference = _optional_text(
                parsed.get("source_document_reference"), maximum=2048
            )
            if raw_document_reference is not None:
                source_document_reference = _safe_https_reference(raw_document_reference)
            if provider is ResearchMetadataProvider.OPENALEX_API:
                raw_work_reference = _optional_text(parsed.get("work_reference"), maximum=2048)
                if raw_work_reference is not None:
                    work_reference = _safe_https_reference(raw_work_reference)
                openalex_best_location = parsed.get("best_oa_location") is True
        title = _required_text(parsed.get("title"), "title", maximum=2048)
        authors = _authors(parsed.get("authors"))
        publication_date = _optional_text(parsed.get("publication_date"), maximum=128)
        license_claim = _optional_text(parsed.get("license"), maximum=512) or "unknown"
        version_reference = _optional_text(parsed.get("version_reference"), maximum=2048)
        version_label = _optional_text(parsed.get("version_label"), maximum=128)
        if (
            provider
            in {
                ResearchMetadataProvider.OPENALEX_API,
                ResearchMetadataProvider.CROSSREF_API,
                ResearchMetadataProvider.GITHUB_RELEASE_API,
            }
            and version_reference is not None
        ):
            version_reference = _safe_https_reference(version_reference)
        if (
            provider is ResearchMetadataProvider.OPENALEX_API
            and paper.requested_use is ResearchSourceUse.CONTENT_USE
        ):
            expected_work = f"https://openalex.org{urlsplit(paper.source_url).path}"
            if (
                work_reference != expected_work
                or doi is None
                or not openalex_best_location
                or source_document_reference is None
                or version_reference is None
                or version_label not in _OPENALEX_VERSIONS
            ):
                raise ValueError(
                    "OpenAlex did not identify the cited work and one versioned OA location"
                )
        if (
            provider is ResearchMetadataProvider.CROSSREF_API
            and paper.requested_use is ResearchSourceUse.CONTENT_USE
        ):
            expected_doi = _canonical_doi(paper.source_url)
            if (
                doi is None
                or doi != expected_doi
                or source_document_reference is None
                or version_reference is None
                or version_label not in _CROSSREF_CONTENT_VERSIONS
                or license_claim not in {"CC0-1.0", "CC-BY-4.0"}
            ):
                raise ValueError(
                    "Crossref did not identify one licensed full-text version of the cited DOI"
                )
        if (
            provider is ResearchMetadataProvider.GITHUB_RELEASE_API
            and paper.requested_use is ResearchSourceUse.CONTENT_USE
            and (
                version_reference is None
                or source_document_reference is None
                or version_label is None
            )
        ):
            raise ValueError("GitHub did not identify one exact release and source archive")
        if version_reference is None and version_label is not None:
            version_reference = paper.source_url
        if provider is ResearchMetadataProvider.ARXIV_API and version_reference is not None:
            version_reference, version_label = _validate_arxiv_version(
                paper.source_url,
                version_reference,
            )
        evidence_source_value = parsed.get("license_evidence_source")
        evidence_reference = _optional_text(parsed.get("license_evidence_reference"), maximum=2048)
        if evidence_source_value is None and license_claim != "unknown":
            evidence_source_value = {
                ResearchMetadataProvider.ARXIV_API: ResearchLicenseEvidenceSource.ARXIV_METADATA,
                ResearchMetadataProvider.OPENALEX_API: (
                    ResearchLicenseEvidenceSource.OPENALEX_AGGREGATED_METADATA
                ),
                ResearchMetadataProvider.CROSSREF_API: (
                    ResearchLicenseEvidenceSource.CROSSREF_DEPOSIT_METADATA
                ),
            }.get(provider)
        if evidence_source_value is not None and evidence_reference is None:
            evidence_reference = endpoint
        evidence_source = (
            ResearchLicenseEvidenceSource(evidence_source_value)
            if evidence_source_value is not None and evidence_reference is not None
            else None
        )
        response_sha256 = hashlib.sha256(response.body).hexdigest()
        return _SourceMetadata(
            provider=provider,
            title=title,
            authors=authors,
            publication_date=publication_date or "unknown",
            license_claim=license_claim,
            response_sha256=response_sha256,
            response_size_bytes=len(response.body),
            observed_at=response.fetched_at,
            version_reference=version_reference,
            version_label=version_label,
            license_evidence_source=evidence_source,
            license_evidence_reference=evidence_reference if evidence_source is not None else None,
            doi=doi,
            source_document_reference=source_document_reference,
            work_reference=work_reference,
            openalex_best_location=openalex_best_location,
            github_release_assets=github_release_assets,
        )

    def _verify_arxiv_source(
        self,
        paper: PaperCard,
        metadata: _SourceMetadata,
        *,
        cancelled,
        deadline: float,
    ) -> _VerifiedArxivSource:
        if metadata.version_reference is None or metadata.version_label is None:
            raise ValueError("content use requires an exact arXiv version reference")
        page_client = self.source_clients.get("arxiv_version_page")
        document_client = self.source_clients.get("arxiv_document")
        if page_client is None or document_client is None:
            raise ValueError("metadata Scout has no reviewed arXiv source verifier")
        if cancelled() or not self._claim_request_slot(
            ResearchMetadataProvider.ARXIV_API,
            cancelled=cancelled,
            deadline=deadline,
        ):
            raise _RateBudgetExpired("arXiv verification exceeds the remaining Scout budget")
        page = page_client.get(
            metadata.version_reference,
            headers={"Accept": "text/html"},
            max_retries=0,
            timeout_seconds=_METADATA_TIMEOUT_SECONDS,
        )
        if page.status_code != 200 or not _header_value(page.headers, "content-type").startswith(
            "text/html"
        ):
            raise ValueError("arXiv version page returned an unexpected response")
        license_claim = _arxiv_license_claim(page.body, metadata.version_reference)
        self.source_policy.assess(
            source_url=paper.source_url,
            license_claim=license_claim,
            requested_use=ResearchSourceUse.CONTENT_USE,
        )
        if cancelled() or not self._claim_request_slot(
            ResearchMetadataProvider.ARXIV_API,
            cancelled=cancelled,
            deadline=deadline,
        ):
            raise _RateBudgetExpired("arXiv document hash exceeds the remaining Scout budget")
        document_url = _arxiv_document_url(metadata.version_reference)
        document = document_client.get(
            document_url,
            headers={"Accept": "application/pdf"},
            max_retries=0,
            timeout_seconds=_METADATA_TIMEOUT_SECONDS,
        )
        if (
            document.status_code != 200
            or not _header_value(document.headers, "content-type").startswith("application/pdf")
            or not document.body.startswith(b"%PDF-")
            or len(document.body) > _MAX_SOURCE_DOCUMENT_BYTES
        ):
            raise ValueError("arXiv exact-version document returned an unexpected response")
        return _VerifiedArxivSource(
            license_claim=license_claim,
            license_evidence_sha256=hashlib.sha256(page.body).hexdigest(),
            license_evidence_reference=metadata.version_reference,
            license_evidence_observed_at=page.fetched_at,
            document_reference=document_url,
            document_sha256=hashlib.sha256(document.body).hexdigest(),
            document_size_bytes=len(document.body),
            document_observed_at=document.fetched_at,
        )

    def _verify_openalex_source(
        self,
        paper: PaperCard,
        metadata: _SourceMetadata,
        *,
        cancelled,
        deadline: float,
    ) -> _VerifiedOpenAlexSource:
        if (
            metadata.version_reference is None
            or metadata.version_label is None
            or metadata.doi is None
            or metadata.source_document_reference is None
            or not metadata.openalex_best_location
        ):
            raise ValueError("OpenAlex content use requires one identified best OA location")
        page_host = _reviewed_source_reference_host(
            metadata.version_reference,
            allowed_hosts=self.openalex_source_hosts,
        )
        document_host = _reviewed_source_reference_host(
            metadata.source_document_reference,
            allowed_hosts=self.openalex_source_hosts,
        )
        page_client = self.source_clients.get(f"openalex_version_page:{page_host}")
        document_client = self.source_clients.get(f"openalex_document:{document_host}")
        if page_client is None or document_client is None:
            raise ValueError("OpenAlex source host has no reviewed page/document client")
        if cancelled() or not self._claim_request_slot(
            ResearchMetadataProvider.OPENALEX_API,
            cancelled=cancelled,
            deadline=deadline,
        ):
            raise _RateBudgetExpired("OpenAlex page exceeds the remaining Scout budget")
        page = page_client.get(
            metadata.version_reference,
            headers={"Accept": "text/html"},
            max_retries=0,
            timeout_seconds=_METADATA_TIMEOUT_SECONDS,
        )
        if page.status_code != 200 or not _header_value(page.headers, "content-type").startswith(
            "text/html"
        ):
            raise ValueError("OpenAlex source version page returned an unexpected response")
        license_claim = _first_party_license_claim(
            page.body,
            metadata.version_reference,
            expected_doi=metadata.doi,
            expected_document_reference=metadata.source_document_reference,
            allowed_hosts=self.openalex_source_hosts,
        )
        self.source_policy.assess(
            source_url=paper.source_url,
            license_claim=license_claim,
            requested_use=ResearchSourceUse.CONTENT_USE,
        )
        if cancelled() or not self._claim_request_slot(
            ResearchMetadataProvider.OPENALEX_API,
            cancelled=cancelled,
            deadline=deadline,
        ):
            raise _RateBudgetExpired("OpenAlex document hash exceeds the remaining Scout budget")
        document = document_client.get(
            metadata.source_document_reference,
            headers={"Accept": "application/pdf"},
            max_retries=0,
            timeout_seconds=_METADATA_TIMEOUT_SECONDS,
        )
        if (
            document.status_code != 200
            or not _header_value(document.headers, "content-type").startswith("application/pdf")
            or not document.body.startswith(b"%PDF-")
            or len(document.body) > _MAX_SOURCE_DOCUMENT_BYTES
        ):
            raise ValueError("OpenAlex exact-version document returned an unexpected response")
        return _VerifiedOpenAlexSource(
            license_claim=license_claim,
            license_evidence_sha256=hashlib.sha256(page.body).hexdigest(),
            license_evidence_reference=metadata.version_reference,
            license_evidence_observed_at=page.fetched_at,
            document_reference=metadata.source_document_reference,
            document_sha256=hashlib.sha256(document.body).hexdigest(),
            document_size_bytes=len(document.body),
            document_observed_at=document.fetched_at,
        )

    def _verify_crossref_source(
        self,
        paper: PaperCard,
        metadata: _SourceMetadata,
        *,
        cancelled,
        deadline: float,
    ) -> _VerifiedCrossrefSource:
        if (
            metadata.version_reference is None
            or metadata.version_label not in _CROSSREF_CONTENT_VERSIONS
            or metadata.doi is None
            or metadata.source_document_reference is None
            or metadata.doi != _canonical_doi(paper.source_url)
            or metadata.license_claim not in {"CC0-1.0", "CC-BY-4.0"}
        ):
            raise ValueError("Crossref content use requires one licensed exact-version PDF")
        page_host = _reviewed_source_reference_host(
            metadata.version_reference,
            allowed_hosts=self.crossref_source_hosts,
        )
        document_host = _reviewed_source_reference_host(
            metadata.source_document_reference,
            allowed_hosts=self.crossref_source_hosts,
        )
        if page_host == "doi.org" or page_host.endswith(".doi.org"):
            raise ValueError("Crossref landing page must be on a reviewed publisher host")
        if page_host == "crossref.org" or page_host.endswith(".crossref.org"):
            raise ValueError("Crossref landing page must be on a reviewed publisher host")
        page_client = self.source_clients.get(f"crossref_version_page:{page_host}")
        document_client = self.source_clients.get(f"crossref_document:{document_host}")
        if page_client is None or document_client is None:
            raise ValueError("Crossref source host has no reviewed page/document client")
        if cancelled() or not self._claim_request_slot(
            ResearchMetadataProvider.CROSSREF_API,
            cancelled=cancelled,
            deadline=deadline,
        ):
            raise _RateBudgetExpired("Crossref page exceeds the remaining Scout budget")
        page = page_client.get(
            metadata.version_reference,
            headers={"Accept": "text/html"},
            max_retries=0,
            timeout_seconds=_METADATA_TIMEOUT_SECONDS,
        )
        if page.status_code != 200 or not _header_value(page.headers, "content-type").startswith(
            "text/html"
        ):
            raise ValueError("Crossref source version page returned an unexpected response")
        license_claim = _first_party_license_claim(
            page.body,
            metadata.version_reference,
            expected_doi=metadata.doi,
            expected_document_reference=metadata.source_document_reference,
            allowed_hosts=self.crossref_source_hosts,
        )
        if license_claim != metadata.license_claim:
            raise ValueError("Crossref source page license does not match its selected version")
        if cancelled() or not self._claim_request_slot(
            ResearchMetadataProvider.CROSSREF_API,
            cancelled=cancelled,
            deadline=deadline,
        ):
            raise _RateBudgetExpired("Crossref document hash exceeds the remaining Scout budget")
        document = document_client.get(
            metadata.source_document_reference,
            headers={"Accept": "application/pdf"},
            max_retries=0,
            timeout_seconds=_METADATA_TIMEOUT_SECONDS,
        )
        if (
            document.status_code != 200
            or not _header_value(document.headers, "content-type").startswith("application/pdf")
            or not document.body.startswith(b"%PDF-")
            or len(document.body) > _MAX_SOURCE_DOCUMENT_BYTES
        ):
            raise ValueError("Crossref exact-version document returned an unexpected response")
        return _VerifiedCrossrefSource(
            license_claim=license_claim,
            license_evidence_sha256=hashlib.sha256(page.body).hexdigest(),
            license_evidence_reference=metadata.version_reference,
            license_evidence_observed_at=page.fetched_at,
            document_reference=metadata.source_document_reference,
            document_sha256=hashlib.sha256(document.body).hexdigest(),
            document_size_bytes=len(document.body),
            document_observed_at=document.fetched_at,
        )

    def _verify_github_release(
        self,
        paper: PaperCard,
        metadata: _SourceMetadata,
        *,
        cancelled,
        deadline: float,
    ) -> _VerifiedGitHubRelease:
        if (
            metadata.provider is not ResearchMetadataProvider.GITHUB_RELEASE_API
            or metadata.version_reference is None
            or metadata.version_label is None
            or metadata.source_document_reference is None
            or metadata.source_document_reference
            != _github_archive_reference(metadata.version_reference)
        ):
            raise ValueError("GitHub content use requires one exact release archive")
        client = self.source_clients.get("github_release_archive")
        if client is None:
            raise ValueError("GitHub source archive client is unavailable")
        if cancelled() or time.monotonic() >= deadline:
            raise _RateBudgetExpired("GitHub source archive exceeds the remaining Scout budget")
        archive = client.get(
            metadata.source_document_reference,
            headers={"Accept": "application/zip"},
            max_retries=0,
            timeout_seconds=_METADATA_TIMEOUT_SECONDS,
        )
        if (
            archive.status_code != 200
            or _header_value(archive.headers, "content-type").split(";", 1)[0]
            not in {"application/zip", "application/octet-stream"}
            or not archive.body.startswith(b"PK\x03\x04")
            or len(archive.body) > _MAX_SOURCE_DOCUMENT_BYTES
        ):
            raise ValueError("GitHub exact-release source archive returned an unexpected response")
        if cancelled() or time.monotonic() >= deadline:
            raise _RateBudgetExpired("GitHub source archive inspection exceeds the Scout budget")
        license_claim, license_file, license_sha256 = _github_archive_license(archive.body)
        self.source_policy.assess(
            source_url=paper.source_url,
            license_claim=license_claim,
            requested_use=ResearchSourceUse.CONTENT_USE,
        )
        license_reference = _github_license_reference(
            metadata.version_reference,
            license_file,
        )
        if metadata.github_release_assets:
            asset_client = self.source_clients.get("github_release_asset")
            if asset_client is None:
                raise ValueError("GitHub release asset client is unavailable")
            for asset in metadata.github_release_assets:
                if cancelled() or time.monotonic() >= deadline:
                    raise _RateBudgetExpired(
                        "GitHub release asset exceeds the remaining Scout budget"
                    )
                body, _observed = fetch_github_asset_body(
                    asset_client, asset, timeout_seconds=_METADATA_TIMEOUT_SECONDS
                )
                verify_asset_bytes(asset, body, max_asset_bytes=_MAX_SOURCE_DOCUMENT_BYTES)
        return _VerifiedGitHubRelease(
            license_claim=license_claim,
            license_evidence_sha256=license_sha256,
            license_evidence_reference=license_reference,
            license_evidence_observed_at=archive.fetched_at,
            document_reference=metadata.source_document_reference,
            document_sha256=hashlib.sha256(archive.body).hexdigest(),
            document_size_bytes=len(archive.body),
            document_observed_at=archive.fetched_at,
        )

    def _claim_request_slot(self, provider, *, cancelled, deadline: float) -> bool:
        interval = self._MIN_REQUEST_INTERVAL_SECONDS[provider]
        while True:
            if cancelled() or time.monotonic() >= deadline:
                return False
            with self._rate_lock:
                now = time.monotonic()
                next_at = self._next_request_at.get(provider, 0.0)
                wait_seconds = max(0.0, next_at - now)
                if wait_seconds == 0:
                    self._next_request_at[provider] = now + interval
                    return True
                if now + wait_seconds >= deadline:
                    return False
            time.sleep(min(wait_seconds, 0.1))

    def _fetch_sec_metadata(
        self,
        paper: PaperCard,
        client: SafeHttpClient,
        endpoint: str,
        headers: dict[str, str],
        *,
        cancelled,
        deadline: float,
    ) -> _SourceMetadata:
        match = _SEC_SOURCE_PATH.fullmatch(urlsplit(paper.source_url).path)
        if match is None:
            raise ValueError("SEC filing URL did not match the reviewed archive path")
        cik = str(int(match.group("cik")))
        accession_folder = match.group("accession")
        accession = f"{accession_folder[:10]}-{accession_folder[10:12]}-{accession_folder[12:]}"
        wanted_document = match.group("document").casefold()
        metadata_responses: list[bytes] = []
        matched_observed_at = None

        def fetch(url: str):
            if cancelled() or not self._claim_request_slot(
                ResearchMetadataProvider.SEC_EDGAR_API,
                cancelled=cancelled,
                deadline=deadline,
            ):
                raise _RateBudgetExpired("SEC metadata request exceeds the remaining Scout budget")
            response = client.get(
                url,
                headers=headers,
                max_retries=0,
                timeout_seconds=_METADATA_TIMEOUT_SECONDS,
            )
            if len(response.body) > _MAX_SEC_METADATA_RESPONSE_BYTES:
                raise ValueError("SEC metadata response exceeds its configured size limit")
            if (
                sum(map(len, metadata_responses)) + len(response.body)
                > _MAX_SEC_METADATA_RESPONSE_BYTES
            ):
                raise ValueError("SEC metadata evidence exceeds its configured size limit")
            if response.status_code != 200:
                raise ValueError("SEC metadata Scout received an unexpected status")
            if _has_xml_declaration(response.body):
                raise ValueError("SEC metadata Scout refuses XML document/entity declarations")
            metadata_responses.append(response.body)
            return response

        first = fetch(endpoint)
        matched = _sec_filing_record(first.body, cik, accession, wanted_document)
        if matched is not None:
            matched_observed_at = first.fetched_at
        if matched is None:
            filings = _json_object(first.body).get("filings")
            history = filings.get("files") if isinstance(filings, dict) else None
            if not isinstance(history, list):
                raise ValueError("SEC submissions response does not contain filing metadata")
            target_year = int(accession_folder[10:12])
            target_year += 1900 if target_year >= 80 else 2000
            candidates = []
            for item in history[:128]:
                if not isinstance(item, dict):
                    continue
                name = item.get("name")
                start, end = item.get("filingFrom"), item.get("filingTo")
                if (
                    isinstance(name, str)
                    and _SEC_HISTORY_NAME.fullmatch(name)
                    and isinstance(start, str)
                    and isinstance(end, str)
                    and start[:4].isdigit()
                    and end[:4].isdigit()
                    and int(start[:4]) <= target_year <= int(end[:4])
                ):
                    candidates.append(name)
            if not candidates:
                raise ValueError("SEC filing accession was not found in the submissions index")
            if len(candidates) > 3:
                raise ValueError("SEC submissions history is ambiguous for this accession")
            for name in candidates:
                historical = fetch(f"https://data.sec.gov/submissions/{name}")
                matched = _sec_filing_record(historical.body, cik, accession, wanted_document)
                if matched is not None:
                    matched_observed_at = historical.fetched_at
                    break
        if matched is None:
            raise ValueError("SEC submissions metadata did not verify the cited primary document")

        issuer = _optional_text(matched.get("issuer"), maximum=512) or "SEC registrant"
        form = _required_text(matched.get("form"), "filing form", maximum=64)
        filing_date = _required_text(matched.get("filing_date"), "filing date", maximum=32)
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", filing_date) is None:
            raise ValueError("SEC filing date was malformed")
        response_hash = hashlib.sha256(b"\0".join(metadata_responses)).hexdigest()
        total_size = sum(len(response_body) for response_body in metadata_responses)
        observed_at = matched_observed_at or first.fetched_at
        return _SourceMetadata(
            provider=ResearchMetadataProvider.SEC_EDGAR_API,
            title=f"{issuer} {form} filing",
            authors=(issuer,),
            publication_date=filing_date,
            license_claim="unknown",
            response_sha256=response_hash,
            response_size_bytes=total_size,
            observed_at=observed_at,
            version_reference=paper.source_url,
            version_label=accession,
            license_evidence_source=None,
            license_evidence_reference=None,
        )

    @staticmethod
    def _metadata_endpoint(
        source_url: str,
        family: ResearchSourceFamily,
        *,
        fred_api_key: str | None = None,
    ) -> tuple[ResearchMetadataProvider, str, dict[str, str]]:
        path = urlsplit(source_url).path
        if family is ResearchSourceFamily.ARXIV:
            identifier = "/".join(path.split("/")[2:])
            query = urlencode({"id_list": identifier, "max_results": "1"})
            return (
                ResearchMetadataProvider.ARXIV_API,
                f"https://export.arxiv.org/api/query?{query}",
                {"Accept": "application/atom+xml"},
            )
        if family is ResearchSourceFamily.OPENALEX:
            identifier = path.removeprefix("/")
            return (
                ResearchMetadataProvider.OPENALEX_API,
                f"https://api.openalex.org/works/{identifier}",
                {"Accept": "application/json"},
            )
        if family is ResearchSourceFamily.CROSSREF:
            doi = path.removeprefix("/")
            return (
                ResearchMetadataProvider.CROSSREF_API,
                f"https://api.crossref.org/works/{quote(doi, safe='')}",
                {"Accept": "application/vnd.crossref-api-message+json, application/json"},
            )
        if family is ResearchSourceFamily.GITHUB_RELEASE:
            _, owner, repository, _releases, *tail = path.split("/")
            release_path = "latest" if tail == ["latest"] else f"tags/{tail[1]}"
            return (
                ResearchMetadataProvider.GITHUB_RELEASE_API,
                f"https://api.github.com/repos/{owner}/{repository}/releases/{release_path}",
                {
                    "Accept": "application/vnd.github+json",
                    "X-GitHub-Api-Version": "2022-11-28",
                },
            )
        if family is ResearchSourceFamily.SEC_EDGAR:
            match = _SEC_SOURCE_PATH.fullmatch(path)
            if match is None:
                raise ValueError("SEC filing URL did not match the reviewed archive path")
            cik = str(int(match.group("cik"))).zfill(10)
            return (
                ResearchMetadataProvider.SEC_EDGAR_API,
                f"https://data.sec.gov/submissions/CIK{cik}.json",
                {"Accept": "application/json"},
            )
        if family is ResearchSourceFamily.FRED:
            if fred_api_key is None or _FRED_API_KEY.fullmatch(fred_api_key) is None:
                raise ValueError("FRED Scout requires an explicitly configured API key")
            series_id = path.removeprefix("/series/")
            query = urlencode(
                {
                    "series_id": series_id,
                    "api_key": fred_api_key,
                    "file_type": "json",
                }
            )
            return (
                ResearchMetadataProvider.FRED_API,
                f"https://api.stlouisfed.org/fred/series?{query}",
                {"Accept": "application/json"},
            )
        raise ValueError("metadata Scout does not support this reviewed citation family")

    @staticmethod
    def _parse_response(
        provider: ResearchMetadataProvider,
        body: bytes,
        *,
        content_use: bool = False,
        source_url: str | None = None,
    ) -> dict[str, object]:
        if provider is ResearchMetadataProvider.ARXIV_API:
            root = ET.fromstring(body)
            entries = root.findall(f"{{{_ATOM_NAMESPACE}}}entry")
            if len(entries) != 1:
                raise ValueError("arXiv metadata response must contain exactly one entry")
            entry = entries[0]
            authors = [
                author.findtext(f"{{{_ATOM_NAMESPACE}}}name", default="")
                for author in entry.findall(f"{{{_ATOM_NAMESPACE}}}author")[:64]
            ]
            license_value = entry.findtext(f"{{{_ARXIV_NAMESPACE}}}license", default="")
            return {
                "title": entry.findtext(f"{{{_ATOM_NAMESPACE}}}title"),
                "authors": authors,
                "publication_date": entry.findtext(f"{{{_ATOM_NAMESPACE}}}published"),
                "license": license_value,
                "version_reference": entry.findtext(f"{{{_ATOM_NAMESPACE}}}id"),
                "license_evidence_reference": license_value,
            }

        data = json.loads(body.decode("utf-8"))
        if not isinstance(data, dict):
            raise ValueError("metadata API response must be an object")
        if provider is ResearchMetadataProvider.OPENALEX_API:
            authorships = data.get("authorships")
            authors = []
            if isinstance(authorships, list):
                for authorship in authorships[:64]:
                    author = authorship.get("author") if isinstance(authorship, dict) else None
                    name = author.get("display_name") if isinstance(author, dict) else None
                    if isinstance(name, str):
                        authors.append(name)
            best_location = data.get("best_oa_location")
            location = best_location
            if not isinstance(location, dict):
                locations = data.get("locations")
                location = locations[0] if isinstance(locations, list) and locations else None
            license_value = location.get("license") if isinstance(location, dict) else None
            version_label = location.get("version") if isinstance(location, dict) else None
            return {
                "work_reference": data.get("id"),
                # The location DOI identifies this copy. The work DOI can refer
                # to another location/version, so it cannot substitute here.
                "doi": location.get("doi") if isinstance(location, dict) else None,
                "title": data.get("title"),
                "authors": authors,
                "publication_date": data.get("publication_date"),
                "license": license_value,
                "version_label": version_label,
                "version_reference": (
                    location.get("landing_page_url") if isinstance(location, dict) else None
                ),
                "source_document_reference": (
                    location.get("pdf_url") if isinstance(location, dict) else None
                ),
                "best_oa_location": (
                    isinstance(best_location, dict) and best_location.get("is_oa") is True
                ),
            }
        if provider is ResearchMetadataProvider.CROSSREF_API:
            message = data.get("message")
            if not isinstance(message, dict):
                raise ValueError("Crossref response has no message object")
            authors = []
            raw_authors = message.get("author")
            if isinstance(raw_authors, list):
                for author in raw_authors[:64]:
                    if not isinstance(author, dict):
                        continue
                    name = " ".join(
                        part for part in (author.get("given"), author.get("family")) if part
                    )
                    if name:
                        authors.append(name)
            licenses = message.get("license")
            license_value = None
            version_label = None
            license_entries = (
                [item for item in licenses if isinstance(item, dict)]
                if isinstance(licenses, list)
                else []
            )
            license_claims = {
                (item.get("URL"), item.get("content-version")) for item in license_entries
            }
            if len(license_claims) == 1:
                license_value, version_label = next(iter(license_claims))
            if not isinstance(version_label, str):
                resources = message.get("link")
                resource_versions = (
                    {
                        item.get("content-version")
                        for item in resources
                        if isinstance(item, dict) and isinstance(item.get("content-version"), str)
                    }
                    if isinstance(resources, list)
                    else set()
                )
                version_label = (
                    next(iter(resource_versions)) if len(resource_versions) == 1 else None
                )
            parsed = {
                "title": _first_string(message.get("title")),
                "authors": authors,
                "publication_date": _crossref_publication_date(message),
                "license": license_value,
                "version_label": version_label,
                "doi": message.get("DOI"),
            }
            if content_use:
                parsed.update(_crossref_content_location(message))
            return parsed
        if provider is ResearchMetadataProvider.GITHUB_RELEASE_API:
            author = data.get("author")
            authors = [author["login"]] if isinstance(author, dict) and author.get("login") else []
            parsed = {
                "title": data.get("name") or data.get("tag_name"),
                "authors": authors,
                "publication_date": data.get("published_at"),
                "license": None,
                "version_label": str(data.get("id") or data.get("tag_name"))
                if data.get("id") or data.get("tag_name")
                else None,
            }
            if content_use:
                if source_url is None:
                    raise ValueError("GitHub content verification requires its cited release URL")
                version_reference, version_label, document_reference = _github_release_references(
                    source_url, data
                )
                parsed.update(
                    version_reference=version_reference,
                    version_label=version_label,
                    source_document_reference=document_reference,
                    github_release_assets=parse_github_release_assets(
                        data.get("assets"),
                        owner=_github_release_source_parts(source_url)[0],
                        repository=_github_release_source_parts(source_url)[1],
                        tag=version_label,
                    ),
                )
            return parsed
        if provider is ResearchMetadataProvider.FRED_API:
            series = data.get("seriess")
            if not isinstance(series, list) or len(series) != 1 or not isinstance(series[0], dict):
                raise ValueError("FRED response must contain exactly one series")
            item = series[0]
            return {
                "title": item.get("title"),
                "authors": (),
                "publication_date": item.get("last_updated"),
                "license": None,
                "version_reference": (
                    f"https://fred.stlouisfed.org/series/{item.get('id')}"
                    if item.get("id")
                    else None
                ),
                "version_label": item.get("last_updated") or item.get("realtime_end"),
            }
        raise ValueError("metadata Scout provider parser is unavailable")

    @staticmethod
    def _enrich(
        paper: PaperCard,
        metadata: _SourceMetadata,
        *,
        verified_source: (
            _VerifiedArxivSource
            | _VerifiedOpenAlexSource
            | _VerifiedCrossrefSource
            | _VerifiedGitHubRelease
            | None
        ) = None,
    ) -> PaperCard:
        payload = paper.model_dump(mode="python")
        version_hash = None
        if metadata.version_reference and metadata.version_label:
            version_hash = hashlib.sha256(
                json.dumps(
                    {
                        "provider": metadata.provider.value,
                        "reference": metadata.version_reference,
                        "label": metadata.version_label,
                        "metadata_sha256": metadata.response_sha256,
                        "doi": metadata.doi,
                        "document_reference": (
                            metadata.source_document_reference
                            if (
                                metadata.provider
                                in {
                                    ResearchMetadataProvider.OPENALEX_API,
                                    ResearchMetadataProvider.CROSSREF_API,
                                    ResearchMetadataProvider.GITHUB_RELEASE_API,
                                }
                                and paper.requested_use is ResearchSourceUse.CONTENT_USE
                            )
                            else None
                        ),
                    },
                    sort_keys=True,
                    separators=(",", ":"),
                ).encode("utf-8")
            ).hexdigest()
        verified_license_source = None
        if isinstance(verified_source, _VerifiedArxivSource):
            verified_license_source = ResearchLicenseEvidenceSource.ARXIV_FIRST_PARTY_VERSION_PAGE
        elif isinstance(verified_source, _VerifiedOpenAlexSource):
            verified_license_source = (
                ResearchLicenseEvidenceSource.OPENALEX_FIRST_PARTY_VERSION_PAGE
            )
        elif isinstance(verified_source, _VerifiedCrossrefSource):
            verified_license_source = (
                ResearchLicenseEvidenceSource.CROSSREF_FIRST_PARTY_VERSION_PAGE
            )
        elif isinstance(verified_source, _VerifiedGitHubRelease):
            verified_license_source = (
                ResearchLicenseEvidenceSource.GITHUB_FIRST_PARTY_RELEASE_ARCHIVE
            )
        payload.update(
            artifact_id=uuid4(),
            created_at=metadata.observed_at,
            title=metadata.title,
            authors=metadata.authors,
            publication_date=metadata.publication_date,
            license=(verified_source.license_claim if verified_source else metadata.license_claim),
            source_family=None,
            permitted_use=None,
            source_policy_version=None,
            source_metadata_provider=metadata.provider,
            source_metadata_sha256=metadata.response_sha256,
            source_metadata_size_bytes=metadata.response_size_bytes,
            source_metadata_observed_at=metadata.observed_at,
            source_version_reference=metadata.version_reference,
            source_version_label=metadata.version_label,
            source_version_identity_sha256=version_hash,
            source_doi=metadata.doi,
            source_license_evidence_source=verified_license_source
            or metadata.license_evidence_source,
            source_license_evidence_reference=(
                verified_source.license_evidence_reference
                if verified_source
                else metadata.license_evidence_reference
            ),
            source_license_evidence_sha256=(
                verified_source.license_evidence_sha256
                if verified_source
                else (
                    metadata.response_sha256
                    if metadata.license_evidence_source is not None
                    else None
                )
            ),
            source_license_evidence_observed_at=(
                verified_source.license_evidence_observed_at
                if verified_source
                else (
                    metadata.observed_at if metadata.license_evidence_source is not None else None
                )
            ),
            source_document_sha256=(verified_source.document_sha256 if verified_source else None),
            source_document_size_bytes=(
                verified_source.document_size_bytes if verified_source else None
            ),
            source_document_observed_at=(
                verified_source.document_observed_at if verified_source else None
            ),
            source_document_reference=(
                verified_source.document_reference if verified_source else None
            ),
        )
        return PaperCard.model_validate(payload)

    @staticmethod
    def _build_clients(
        *,
        sec_user_agent: str | None,
        fred_api_key: str | None,
    ) -> dict[ResearchMetadataProvider, SafeHttpClient]:
        api_hosts = {
            ResearchMetadataProvider.ARXIV_API: "export.arxiv.org",
            ResearchMetadataProvider.OPENALEX_API: "api.openalex.org",
            ResearchMetadataProvider.CROSSREF_API: "api.crossref.org",
            ResearchMetadataProvider.GITHUB_RELEASE_API: "api.github.com",
        }
        clients = {
            provider: SafeHttpClient(
                HttpClientConfig(
                    allowed_hosts=(host,),
                    timeout_seconds=_METADATA_TIMEOUT_SECONDS,
                    max_retries=0,
                    # The Scout applies cancellation-aware per-provider pacing
                    # before calling the transport. Keep the client rate gate
                    # from adding a second, non-cancellable wait.
                    requests_per_second=100,
                    max_response_bytes=_MAX_METADATA_RESPONSE_BYTES,
                    user_agent="advisorai-v3/research-metadata-scout",
                )
            )
            for provider, host in api_hosts.items()
        }
        if sec_user_agent is not None:
            if not _valid_sec_user_agent(sec_user_agent):
                raise ValueError("SEC User-Agent must identify a software contact email")
            clients[ResearchMetadataProvider.SEC_EDGAR_API] = SafeHttpClient(
                HttpClientConfig(
                    allowed_hosts=("data.sec.gov",),
                    timeout_seconds=_METADATA_TIMEOUT_SECONDS,
                    max_retries=0,
                    requests_per_second=100,
                    max_response_bytes=_MAX_SEC_METADATA_RESPONSE_BYTES,
                    user_agent=sec_user_agent,
                )
            )
        if fred_api_key is not None:
            clients[ResearchMetadataProvider.FRED_API] = SafeHttpClient(
                HttpClientConfig(
                    allowed_hosts=("api.stlouisfed.org",),
                    timeout_seconds=_METADATA_TIMEOUT_SECONDS,
                    max_retries=0,
                    requests_per_second=100,
                    max_response_bytes=_MAX_METADATA_RESPONSE_BYTES,
                    user_agent="advisorai-v3/research-metadata-scout",
                ),
                secret_values={"FRED_API_KEY": fred_api_key},
            )
        return clients

    @staticmethod
    def _build_source_clients(
        *,
        openalex_source_hosts: tuple[str, ...],
        crossref_source_hosts: tuple[str, ...],
    ) -> dict[str, SafeHttpClient]:
        clients = {
            "arxiv_version_page": SafeHttpClient(
                HttpClientConfig(
                    allowed_hosts=("arxiv.org",),
                    timeout_seconds=_METADATA_TIMEOUT_SECONDS,
                    max_retries=0,
                    requests_per_second=100,
                    max_response_bytes=_MAX_METADATA_RESPONSE_BYTES,
                    user_agent="advisorai-v3/research-metadata-scout",
                )
            ),
            "arxiv_document": SafeHttpClient(
                HttpClientConfig(
                    allowed_hosts=("arxiv.org",),
                    timeout_seconds=_METADATA_TIMEOUT_SECONDS,
                    max_retries=0,
                    requests_per_second=100,
                    max_response_bytes=_MAX_SOURCE_DOCUMENT_BYTES,
                    user_agent="advisorai-v3/research-metadata-scout",
                )
            ),
            "github_release_archive": SafeHttpClient(
                HttpClientConfig(
                    allowed_hosts=("codeload.github.com",),
                    timeout_seconds=_METADATA_TIMEOUT_SECONDS,
                    max_retries=0,
                    requests_per_second=1,
                    max_response_bytes=_MAX_SOURCE_DOCUMENT_BYTES,
                    user_agent="advisorai-v3/research-metadata-scout",
                )
            ),
            "github_release_asset": SafeHttpClient(
                HttpClientConfig(
                    allowed_hosts=(
                        "github.com",
                        "objects.githubusercontent.com",
                        "release-assets.githubusercontent.com",
                    ),
                    timeout_seconds=_METADATA_TIMEOUT_SECONDS,
                    max_retries=0,
                    requests_per_second=1,
                    max_response_bytes=_MAX_SOURCE_DOCUMENT_BYTES,
                    user_agent="advisorai-v3/research-metadata-scout",
                )
            ),
        }
        for host in openalex_source_hosts:
            clients[f"openalex_version_page:{host}"] = SafeHttpClient(
                HttpClientConfig(
                    allowed_hosts=(host,),
                    timeout_seconds=_METADATA_TIMEOUT_SECONDS,
                    max_retries=0,
                    requests_per_second=100,
                    max_response_bytes=_MAX_METADATA_RESPONSE_BYTES,
                    user_agent="advisorai-v3/research-metadata-scout",
                )
            )
            clients[f"openalex_document:{host}"] = SafeHttpClient(
                HttpClientConfig(
                    allowed_hosts=(host,),
                    timeout_seconds=_METADATA_TIMEOUT_SECONDS,
                    max_retries=0,
                    requests_per_second=100,
                    max_response_bytes=_MAX_SOURCE_DOCUMENT_BYTES,
                    user_agent="advisorai-v3/research-metadata-scout",
                )
            )
        for host in crossref_source_hosts:
            clients[f"crossref_version_page:{host}"] = SafeHttpClient(
                HttpClientConfig(
                    allowed_hosts=(host,),
                    timeout_seconds=_METADATA_TIMEOUT_SECONDS,
                    max_retries=0,
                    requests_per_second=100,
                    max_response_bytes=_MAX_METADATA_RESPONSE_BYTES,
                    user_agent="advisorai-v3/research-metadata-scout",
                )
            )
            clients[f"crossref_document:{host}"] = SafeHttpClient(
                HttpClientConfig(
                    allowed_hosts=(host,),
                    timeout_seconds=_METADATA_TIMEOUT_SECONDS,
                    max_retries=0,
                    requests_per_second=100,
                    max_response_bytes=_MAX_SOURCE_DOCUMENT_BYTES,
                    user_agent="advisorai-v3/research-metadata-scout",
                )
            )
        return clients


class _RateBudgetExpired(RuntimeError):
    """No provider slot fits inside the running job's remaining time budget."""


class _ArxivLicensePageParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.license_links: list[str] = []
        self._active_href: str | None = None
        self._active_text: list[str] = []

    def handle_starttag(self, tag: str, attrs) -> None:
        if tag.lower() == "a":
            self._active_href = dict(attrs).get("href")
            self._active_text = []

    def handle_data(self, data: str) -> None:
        if self._active_href is not None:
            self._active_text.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() == "a" and self._active_href is not None:
            if "license" in " ".join(self._active_text).casefold():
                self.license_links.append(self._active_href)
            self._active_href = None
            self._active_text = []


class _DoiVersionPageParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.doi_claims: list[str] = []
        self.license_links: list[str] = []
        self.document_links: list[str] = []
        self._active_href: str | None = None
        self._active_license = False
        self._active_document = False
        self._active_text: list[str] = []

    def handle_starttag(self, tag: str, attrs) -> None:
        attributes = {key.lower(): value for key, value in attrs}
        lowered_tag = tag.lower()
        if lowered_tag == "meta":
            name = (attributes.get("name") or "").strip().casefold()
            content = attributes.get("content")
            if content and name in {"citation_doi", "dc.identifier", "doi"}:
                self.doi_claims.append(content)
            if content and name == "citation_pdf_url":
                self.document_links.append(content)
        if lowered_tag == "link":
            href = attributes.get("href")
            rel = set((attributes.get("rel") or "").casefold().split())
            media_type = (attributes.get("type") or "").casefold()
            if href and "license" in rel:
                self.license_links.append(href)
            if href and media_type == "application/pdf":
                self.document_links.append(href)
        if lowered_tag == "a":
            self._active_href = attributes.get("href")
            rel = set((attributes.get("rel") or "").casefold().split())
            media_type = (attributes.get("type") or "").casefold()
            self._active_license = "license" in rel
            path = urlsplit(self._active_href or "").path.casefold()
            self._active_document = media_type == "application/pdf" or path.endswith(".pdf")
            self._active_text = []

    def handle_data(self, data: str) -> None:
        if self._active_href is not None:
            self._active_text.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() != "a" or self._active_href is None:
            return
        label = " ".join(self._active_text).casefold()
        if self._active_license or "license" in label or "licence" in label:
            self.license_links.append(self._active_href)
        if self._active_document:
            self.document_links.append(self._active_href)
        self._active_href = None
        self._active_license = False
        self._active_document = False
        self._active_text = []


def _has_xml_declaration(body: bytes) -> bool:
    upper = body.upper()
    return b"<!DOCTYPE" in upper or b"<!ENTITY" in upper


def _arxiv_license_claim(body: bytes, version_reference: str) -> str:
    try:
        parser = _ArxivLicensePageParser()
        parser.feed(body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise ValueError("arXiv version page failed license parsing") from None
    claims = [
        _recognized_cc_license(urljoin(version_reference, href)) for href in parser.license_links
    ]
    if not claims or any(claim is None for claim in claims) or len(set(claims)) != 1:
        raise ValueError("arXiv version page does not establish one allowlisted license")
    return claims[0]


def _first_party_license_claim(
    body: bytes,
    version_reference: str,
    *,
    expected_doi: str,
    expected_document_reference: str,
    allowed_hosts: tuple[str, ...],
) -> str:
    try:
        parser = _DoiVersionPageParser()
        parser.feed(body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise ValueError("first-party source version page failed typed parsing") from None
    observed_dois = {_canonical_doi(value) for value in parser.doi_claims}
    canonical_expected_doi = _canonical_doi(expected_doi)
    if canonical_expected_doi is None or observed_dois != {canonical_expected_doi}:
        raise ValueError("first-party source version page does not identify the metadata DOI")
    claims = [
        _recognized_cc_license(urljoin(version_reference, href)) for href in parser.license_links
    ]
    if not claims or any(claim is None for claim in claims) or len(set(claims)) != 1:
        raise ValueError(
            "first-party source version page does not establish one allowlisted license"
        )
    canonical_expected_document = _canonical_reviewed_source_reference(
        expected_document_reference,
        allowed_hosts=allowed_hosts,
    )
    expected_document_host = urlsplit(canonical_expected_document).hostname
    observed_documents = set()
    for reference in parser.document_links:
        absolute = urljoin(version_reference, reference)
        try:
            canonical_document = _canonical_reviewed_source_reference(
                absolute,
                allowed_hosts=allowed_hosts,
            )
        except ValueError:
            continue
        if urlsplit(canonical_document).hostname == expected_document_host:
            observed_documents.add(canonical_document)
    if canonical_expected_document not in observed_documents:
        raise ValueError("first-party source version page does not identify its selected PDF")
    return claims[0]


def _recognized_cc_license(value: str) -> str | None:
    try:
        parsed = urlsplit(value)
        port = parsed.port
    except ValueError:
        return None
    if (
        parsed.scheme != "https"
        or parsed.hostname != "creativecommons.org"
        or parsed.username is not None
        or parsed.password is not None
        or port is not None
        or parsed.query
        or parsed.fragment
    ):
        return None
    path = parsed.path.rstrip("/")
    if path in {"/licenses/by/4.0", "/licenses/by/4.0/legalcode"}:
        return "CC-BY-4.0"
    if path in {
        "/publicdomain/zero/1.0",
        "/publicdomain/zero/1.0/legalcode",
    }:
        return "CC0-1.0"
    return None


def _arxiv_document_url(version_reference: str) -> str:
    parsed = urlsplit(version_reference)
    if (
        parsed.scheme != "https"
        or parsed.hostname != "arxiv.org"
        or not parsed.path.startswith("/abs/")
    ):
        raise ValueError("arXiv source document reference is not canonical")
    return f"https://arxiv.org/pdf/{parsed.path.removeprefix('/abs/')}"


def _header_value(headers, name: str) -> str:
    return next((value.lower() for key, value in headers if key.lower() == name), "")


def _json_object(body: bytes) -> dict[str, object]:
    try:
        value = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise ValueError("metadata response is not valid UTF-8 JSON") from None
    if not isinstance(value, dict):
        raise ValueError("metadata response must be a JSON object")
    return value


def _github_release_source_parts(source_url: str) -> tuple[str, str, str | None]:
    parsed = urlsplit(source_url)
    parts = parsed.path.split("/")
    if (
        parsed.scheme != "https"
        or parsed.hostname != "github.com"
        or len(parts) not in {5, 6}
        or parts[3] != "releases"
        or parts[4] not in {"latest", "tag"}
    ):
        raise ValueError("GitHub citation is not an exact release path")
    owner, repository = parts[1], parts[2]
    if parts[4] == "latest":
        if len(parts) != 5:
            raise ValueError("GitHub latest-release citation has an unexpected path")
        return owner, repository, None
    if len(parts) != 6 or _GITHUB_RELEASE_TAG.fullmatch(parts[5]) is None:
        raise ValueError("GitHub release citation has an invalid tag")
    return owner, repository, parts[5]


def _github_release_references(
    source_url: str,
    release: dict[str, object],
) -> tuple[str, str, str]:
    owner, repository, requested_tag = _github_release_source_parts(source_url)
    tag = release.get("tag_name")
    if (
        not isinstance(tag, str)
        or _GITHUB_RELEASE_TAG.fullmatch(tag) is None
        or (requested_tag is not None and tag != requested_tag)
        or type(release.get("id")) is not int
        or release["id"] <= 0
        or release.get("draft") is True
    ):
        raise ValueError("GitHub metadata does not identify the cited release tag")
    encoded_tag = quote(tag, safe="._-~")
    expected_page = f"https://github.com/{owner}/{repository}/releases/tag/{encoded_tag}"
    expected_zipball = f"https://api.github.com/repos/{owner}/{repository}/zipball/{encoded_tag}"
    if not _github_exact_reference(release.get("html_url"), expected_page, "github.com"):
        raise ValueError("GitHub release record page does not match its repository and tag")
    if not _github_exact_reference(release.get("zipball_url"), expected_zipball, "api.github.com"):
        raise ValueError("GitHub release archive locator does not match its repository and tag")
    archive_reference = (
        f"https://codeload.github.com/{owner}/{repository}/zip/refs/tags/{encoded_tag}"
    )
    return expected_page, tag, archive_reference


def _github_exact_reference(value: object, expected: str, expected_host: str) -> bool:
    if not isinstance(value, str):
        return False
    try:
        parsed = urlsplit(value)
        port = parsed.port
    except ValueError:
        return False
    return bool(
        parsed.scheme == "https"
        and parsed.hostname == expected_host
        and parsed.username is None
        and parsed.password is None
        and port is None
        and parsed.netloc.lower() == expected_host
        and not parsed.query
        and not parsed.fragment
        and "\\" not in value
        and parsed.path.startswith("/")
        and "//" not in parsed.path
        and not any(segment in {".", ".."} for segment in parsed.path.split("/"))
        and not any(character.isspace() or ord(character) < 0x20 for character in value)
        and value == expected
    )


def _github_release_reference_parts(version_reference: str) -> tuple[str, str, str]:
    parsed = urlsplit(version_reference)
    parts = parsed.path.split("/")
    if (
        parsed.scheme != "https"
        or parsed.hostname != "github.com"
        or parsed.netloc.lower() != "github.com"
        or parsed.query
        or parsed.fragment
        or len(parts) != 6
        or parts[3:5] != ["releases", "tag"]
    ):
        raise ValueError("GitHub release page reference is not canonical")
    owner, repository, raw_tag = parts[1], parts[2], parts[5]
    tag = unquote(raw_tag)
    if _GITHUB_RELEASE_TAG.fullmatch(tag) is None or raw_tag != quote(tag, safe="._-~"):
        raise ValueError("GitHub release page reference has an invalid tag")
    return owner, repository, tag


def _github_archive_reference(version_reference: str) -> str:
    owner, repository, tag = _github_release_reference_parts(version_reference)
    encoded_tag = quote(tag, safe="._-~")
    return f"https://codeload.github.com/{owner}/{repository}/zip/refs/tags/{encoded_tag}"


def _github_license_reference(version_reference: str, license_file: str) -> str:
    if license_file.casefold() not in _GITHUB_LICENSE_FILES:
        raise ValueError("GitHub release archive has an unsupported root license filename")
    owner, repository, tag = _github_release_reference_parts(version_reference)
    encoded_tag = quote(tag, safe="._-~")
    return f"https://github.com/{owner}/{repository}/blob/{encoded_tag}/{license_file}"


def _valid_sec_user_agent(value: str) -> bool:
    return (
        bool(value)
        and len(value) <= 200
        and _EMAIL.search(value) is not None
        and all(0x20 <= ord(character) <= 0x7E for character in value)
    )


def _normalize_openalex_source_hosts(hosts: tuple[str, ...]) -> tuple[str, ...]:
    return _normalize_reviewed_source_hosts(hosts, provider="OpenAlex")


def _normalize_crossref_source_hosts(hosts: tuple[str, ...]) -> tuple[str, ...]:
    return _normalize_reviewed_source_hosts(hosts, provider="Crossref")


def _normalize_reviewed_source_hosts(hosts: tuple[str, ...], *, provider: str) -> tuple[str, ...]:
    normalized = []
    host_pattern = re.compile(r"^(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$")
    for raw_host in hosts:
        host = raw_host.strip().lower()
        if (
            not host
            or host != raw_host
            or not host_pattern.fullmatch(host)
            or host.endswith((".localhost", ".local", ".internal", ".test"))
        ):
            raise ValueError(f"{provider} source hosts must be exact public DNS hostnames")
        normalized.append(host)
    return tuple(dict.fromkeys(normalized))


def _reviewed_source_reference_host(value: str, *, allowed_hosts: tuple[str, ...]) -> str:
    try:
        parsed = urlsplit(value)
        port = parsed.port
    except ValueError:
        raise ValueError("reviewed source URL is malformed") from None
    host = parsed.hostname.lower() if parsed.hostname else ""
    if (
        parsed.scheme != "https"
        or not host
        or parsed.username is not None
        or parsed.password is not None
        or port is not None
        or parsed.netloc.lower() != host
        or parsed.netloc.endswith(".")
        or "\\" in value
        or not parsed.path.startswith("/")
        or "//" in parsed.path
        or "%" in parsed.path
        or any(segment in {".", ".."} for segment in parsed.path.split("/"))
        or parsed.query
        or parsed.fragment
        or any(ord(character) < 0x20 or character.isspace() for character in value)
    ):
        raise ValueError("reviewed source URL is not a canonical HTTPS reference")
    if host not in allowed_hosts:
        raise ValueError("reviewed source URL host is not in the operator-reviewed allowlist")
    return host


def _canonical_reviewed_source_reference(value: str, *, allowed_hosts: tuple[str, ...]) -> str:
    host = _reviewed_source_reference_host(value, allowed_hosts=allowed_hosts)
    parsed = urlsplit(value)
    return f"https://{host}{parsed.path}"


def _canonical_doi(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    value = value.strip()
    if value[:4].casefold() == "doi:":
        value = value[4:]
    if not value.casefold().startswith("https://doi.org/"):
        value = f"https://doi.org/{value}"
    try:
        parsed = urlsplit(value)
        port = parsed.port
    except ValueError:
        return None
    if (
        parsed.scheme != "https"
        or parsed.hostname != "doi.org"
        or parsed.username is not None
        or parsed.password is not None
        or port is not None
        or parsed.netloc.lower() != "doi.org"
        or parsed.query
        or parsed.fragment
        or _DOI_PATH.fullmatch(parsed.path) is None
        or any(character.isspace() or ord(character) < 0x20 for character in value)
    ):
        return None
    return f"https://doi.org{parsed.path.casefold()}"


def _sec_filing_record(
    body: bytes,
    expected_cik: str,
    accession: str,
    document: str,
) -> dict[str, str] | None:
    data = _json_object(body)
    cik_value = data.get("cik")
    if not isinstance(cik_value, (str, int)) or not str(cik_value).isdigit():
        return None
    if str(int(cik_value)) != expected_cik:
        return None
    filings = data.get("filings")
    recent = filings.get("recent") if isinstance(filings, dict) else None
    records = recent if isinstance(recent, dict) else data
    accessions = records.get("accessionNumber")
    forms = records.get("form")
    filing_dates = records.get("filingDate")
    primary_documents = records.get("primaryDocument")
    columns = (accessions, forms, filing_dates, primary_documents)
    if not all(isinstance(column, list) for column in columns):
        return None
    lengths = {len(column) for column in columns}
    if len(lengths) != 1:
        return None
    found = [
        index
        for index, candidate in enumerate(accessions)
        if isinstance(candidate, str)
        and candidate == accession
        and isinstance(primary_documents[index], str)
        and primary_documents[index].casefold() == document
    ]
    if len(found) != 1:
        return None
    index = found[0]
    form, filing_date = forms[index], filing_dates[index]
    if not isinstance(form, str) or not isinstance(filing_date, str):
        return None
    return {
        "issuer": str(data.get("name", "")),
        "form": form,
        "filing_date": filing_date,
    }


def _checkpoint_payload(
    paper: PaperCard,
    *,
    stage: str,
    response_sha256: str | None = None,
) -> str:
    return json.dumps(
        {
            "stage": stage,
            "paper": paper.model_dump(mode="json", round_trip=True),
            "response_sha256": response_sha256,
        },
        sort_keys=True,
        separators=(",", ":"),
    )


def _paper_from_job_detail(detail: str) -> PaperCard:
    try:
        return PaperCard.model_validate_json(detail)
    except Exception:
        checkpoint = json.loads(detail)
        if not isinstance(checkpoint, dict) or not isinstance(checkpoint.get("paper"), dict):
            raise ValueError("Scout checkpoint does not contain a PaperCard") from None
        return PaperCard.model_validate(checkpoint["paper"])


def _validate_arxiv_version(
    source_url: str,
    returned_reference: str,
) -> tuple[str | None, str | None]:
    requested = urlsplit(source_url)
    returned = urlsplit(returned_reference)
    if (
        returned.scheme not in {"http", "https"}
        or returned.hostname != "arxiv.org"
        or returned.username is not None
        or returned.password is not None
        or returned.port is not None
        or returned.query
        or returned.fragment
        or not returned.path.startswith("/abs/")
    ):
        raise ValueError("arXiv returned an invalid version reference")
    requested_path_segments = requested.path.split("/", 2)
    requested_id = requested_path_segments[2] if len(requested_path_segments) == 3 else ""
    returned_id = returned.path.removeprefix("/abs/")
    requested_base = _ARXIV_VERSION_SUFFIX.sub("", requested_id)
    returned_base = _ARXIV_VERSION_SUFFIX.sub("", returned_id)
    if not requested_base or requested_base != returned_base:
        raise ValueError("arXiv response identifies a different source record")
    requested_version = _ARXIV_VERSION_SUFFIX.search(requested_id)
    returned_version = _ARXIV_VERSION_SUFFIX.search(returned_id)
    if (
        requested_version
        and returned_version
        and requested_version.group() != returned_version.group()
    ):
        raise ValueError("arXiv response version does not match the requested version")
    exact_id = returned_id
    if requested_version and not returned_version:
        exact_id = requested_id
        returned_version = requested_version
    if returned_version is None:
        return None, None
    return f"https://arxiv.org/abs/{exact_id}", returned_version.group()


def _safe_https_reference(value: str) -> str | None:
    try:
        parsed = urlsplit(value)
        port = parsed.port
    except ValueError:
        return None
    if (
        parsed.scheme != "https"
        or parsed.hostname is None
        or parsed.username is not None
        or parsed.password is not None
        or port is not None
        or parsed.query
        or parsed.fragment
        or parsed.netloc.lower() != parsed.hostname.lower()
        or parsed.netloc.endswith(".")
    ):
        return None
    return value


def _required_text(value: object, field: str, *, maximum: int) -> str:
    text = _optional_text(value, maximum=maximum)
    if text is None:
        raise ValueError(f"metadata response is missing {field}")
    return text


def _optional_text(value: object, *, maximum: int) -> str | None:
    if not isinstance(value, str):
        return None
    normalized = " ".join(value.split())
    if not normalized:
        return None
    return normalized[:maximum]


def _authors(value: object) -> tuple[str, ...]:
    if not isinstance(value, list):
        return ()
    normalized = tuple(
        text for item in value[:64] if (text := _optional_text(item, maximum=256)) is not None
    )
    return normalized


def _first_string(value: object) -> str | None:
    if isinstance(value, list) and value:
        return _optional_text(value[0], maximum=2048)
    return None


def _crossref_publication_date(message: dict[str, object]) -> str | None:
    for key in ("published-online", "published-print", "issued"):
        date_object = message.get(key)
        date_parts = date_object.get("date-parts") if isinstance(date_object, dict) else None
        if (
            not isinstance(date_parts, list)
            or not date_parts
            or not isinstance(date_parts[0], list)
        ):
            continue
        parts = date_parts[0]
        if not parts or len(parts) > 3 or not all(isinstance(part, int) for part in parts):
            continue
        return "-".join(
            f"{part:02d}" if index else f"{part:04d}" for index, part in enumerate(parts)
        )
    return None


def _crossref_content_location(message: dict[str, object]) -> dict[str, object]:
    raw_links = message.get("link")
    links = raw_links if isinstance(raw_links, list) else []
    documents_by_version: dict[str, set[str]] = {}
    for item in links:
        if not isinstance(item, dict):
            continue
        version = item.get("content-version")
        content_type = item.get("content-type")
        application = item.get("intended-application")
        reference = item.get("URL")
        if (
            not isinstance(version, str)
            or version.casefold() not in _CROSSREF_CONTENT_VERSIONS
            or not isinstance(content_type, str)
            or content_type.split(";", 1)[0].strip().casefold() != "application/pdf"
            or application not in {None, "unspecified"}
            or not isinstance(reference, str)
        ):
            continue
        documents_by_version.setdefault(version.casefold(), set()).add(reference)

    raw_licenses = message.get("license")
    licenses = raw_licenses if isinstance(raw_licenses, list) else []
    licenses_by_version: dict[str, set[str | None]] = {}
    for item in licenses:
        if not isinstance(item, dict):
            continue
        version = item.get("content-version")
        reference = item.get("URL")
        if not isinstance(version, str):
            continue
        version = version.casefold()
        if version not in _CROSSREF_CONTENT_VERSIONS:
            continue
        license_claim = (
            _crossref_license_identifier(reference) if isinstance(reference, str) else None
        )
        licenses_by_version.setdefault(version, set()).add(license_claim)

    candidates = []
    for version, references in documents_by_version.items():
        license_claims = licenses_by_version.get(version, set())
        if len(references) == 1 and len(license_claims) == 1 and None not in license_claims:
            candidates.append((version, next(iter(references)), next(iter(license_claims))))
    if len(candidates) != 1:
        return {
            "version_reference": None,
            "version_label": None,
            "source_document_reference": None,
            "license": "unknown",
        }

    version, document_reference, license_claim = candidates[0]
    return {
        "version_reference": message.get("URL"),
        "version_label": version,
        "source_document_reference": document_reference,
        "license": license_claim,
    }


def _crossref_license_identifier(value: str) -> str | None:
    try:
        parsed = urlsplit(value)
        port = parsed.port
    except ValueError:
        return None
    if (
        parsed.scheme not in {"https", "http"}
        or parsed.hostname != "creativecommons.org"
        or parsed.username is not None
        or parsed.password is not None
        or port is not None
        or parsed.query
        or parsed.fragment
        or parsed.netloc.lower() != "creativecommons.org"
        or parsed.netloc.endswith(".")
        or "\\" in value
    ):
        return None
    secure_reference = f"https://creativecommons.org{parsed.path}"
    return _recognized_cc_license(secure_reference)


def _github_archive_license(body: bytes) -> tuple[str, str, str]:
    try:
        with zipfile.ZipFile(io.BytesIO(body)) as archive:
            entries = archive.infolist()
            if not entries or len(entries) > _MAX_GITHUB_ARCHIVE_ENTRIES:
                raise ValueError("GitHub source archive has an unsupported entry count")
            roots = set()
            license_entries = []
            for entry in entries:
                name = entry.filename
                if (
                    not name
                    or name.startswith("/")
                    or "\\" in name
                    or any(part in {".", ".."} for part in name.rstrip("/").split("/"))
                ):
                    raise ValueError("GitHub source archive contains an unsafe path")
                parts = name.rstrip("/").split("/")
                if not parts or not parts[0]:
                    raise ValueError("GitHub source archive has no root directory")
                roots.add(parts[0])
                if (
                    not entry.is_dir()
                    and len(parts) == 2
                    and parts[1].casefold() in _GITHUB_LICENSE_FILES
                ):
                    license_entries.append((entry, parts[1]))
            if len(roots) != 1 or len(license_entries) != 1:
                raise ValueError("GitHub release must contain one unambiguous root license file")
            entry, license_file = license_entries[0]
            file_type = stat.S_IFMT(entry.external_attr >> 16)
            if (
                entry.flag_bits & 0x1
                or entry.compress_type not in {zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED}
                or file_type not in {0, stat.S_IFREG}
                or entry.file_size < 1
                or entry.file_size > _MAX_GITHUB_LICENSE_BYTES
                or entry.file_size / max(1, entry.compress_size) > 200
            ):
                raise ValueError("GitHub root license file exceeds its parsing bounds")
            with archive.open(entry) as stream:
                license_body = stream.read(_MAX_GITHUB_LICENSE_BYTES + 1)
    except (OSError, zipfile.BadZipFile, zipfile.LargeZipFile, RuntimeError, NotImplementedError):
        raise ValueError("GitHub release source archive is not a supported ZIP file") from None
    if len(license_body) != entry.file_size or len(license_body) > _MAX_GITHUB_LICENSE_BYTES:
        raise ValueError("GitHub root license file failed bounded ZIP integrity checks")
    try:
        license_text = license_body.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise ValueError("GitHub root license file is not UTF-8 text") from None
    license_claim = _github_license_identifier(license_text)
    return license_claim, license_file, hashlib.sha256(license_body).hexdigest()


def _github_license_identifier(license_text: str) -> str:
    normalized = " ".join(license_text.casefold().split())
    spdx_lines = re.findall(
        r"(?im)^\s*(?:\*\s*|#\s*|//\s*|<!--\s*)?SPDX-License-Identifier:\s*([^\r\n]+)",
        license_text,
    )
    spdx_identifiers = {
        value.strip().removesuffix("*/").removesuffix("-->").strip() for value in spdx_lines
    }
    if len(spdx_identifiers) > 1:
        raise ValueError("GitHub release has conflicting SPDX license identifiers")
    if spdx_identifiers:
        license_claim = next(iter(spdx_identifiers))
    elif (
        "mit license" in normalized and "permission is hereby granted, free of charge" in normalized
    ):
        license_claim = "MIT"
    elif (
        "apache license" in normalized
        and "version 2.0" in normalized
        and "appendix: how to apply the apache license" in normalized
    ):
        license_claim = "Apache-2.0"
    elif "bsd 2-clause" in normalized or "simplified bsd license" in normalized:
        license_claim = "BSD-2-Clause"
    elif "bsd 3-clause" in normalized or "new or revised bsd license" in normalized:
        license_claim = "BSD-3-Clause"
    else:
        raise ValueError("GitHub root license file does not identify one supported SPDX license")

    if license_claim == "MIT":
        required = (
            "mit license",
            "permission is hereby granted, free of charge",
            "the above copyright notice and this permission notice shall be included",
            'the software is provided "as is"',
            "without warranty of any kind",
        )
    elif license_claim == "Apache-2.0":
        required = (
            "apache license",
            "version 2.0",
            "appendix: how to apply the apache license",
            "end of terms and conditions",
        )
    elif license_claim in {"BSD-2-Clause", "BSD-3-Clause"}:
        required = (
            "redistribution and use in source and binary forms",
            "redistributions of source code must retain the above copyright notice",
            "redistributions in binary form must reproduce the above copyright notice",
            'this software is provided by the copyright holders and contributors "as is"',
            "in no event shall the copyright holder or contributors be liable",
        )
        has_third_clause = (
            "neither the name of" in normalized and "endorse or promote" in normalized
        )
        if (license_claim == "BSD-3-Clause") != has_third_clause:
            raise ValueError("GitHub BSD license text does not match its declared variant")
    else:
        raise ValueError("GitHub root license file uses an unsupported SPDX license")
    if any(phrase not in normalized for phrase in required):
        raise ValueError("GitHub root license text does not match its declared SPDX license")
    return license_claim


__all__ = ["ResearchMetadataScout", "ResearchScoutRun"]
