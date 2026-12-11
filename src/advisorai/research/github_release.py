"""Fail-closed GitHub release asset verification for pinned repo+tag intake.

Mirrors ``source_policy``/``scout``: a release is only usable when the caller
pins owner, repository and tag, the API record for exactly that tag matches,
and every requested asset downloads within a size cap with a SHA-256 digest
(as published by the GitHub API ``digest`` field) matching the downloaded
bytes. Any mismatch, unpinned reference (``latest``, branch, missing tag),
missing/malformed digest, oversize body, unexpected host or redirect fails
closed. Egress is bounded by the injected ``SafeHttpClient`` host allowlists
and response caps; this module adds canonical-URL and redirect-host checks
on top so a compromised or substituted download URL cannot widen egress.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from datetime import datetime
from urllib.parse import quote, unquote, urlsplit

GITHUB_RELEASE_VERIFIER_VERSION = "github-release-content-v1"

_OWNER = re.compile(r"^[A-Za-z0-9][A-Za-z0-9-]{0,38}$")
_REPOSITORY = re.compile(r"^[A-Za-z0-9._-]{1,100}$")
_TAG = re.compile(r"^[A-Za-z0-9._+-]{1,128}$")
_DIGEST = re.compile(r"^sha256:([0-9a-f]{64})$")
_ASSET_NAME = re.compile(r"^[A-Za-z0-9._+-]{1,255}$")
_REDIRECT_HOSTS = frozenset(
    {"github.com", "objects.githubusercontent.com", "release-assets.githubusercontent.com"}
)
_REDIRECT_STATUSES = frozenset({301, 302, 303, 307, 308})
_MAX_REDIRECTS = 3

DEFAULT_MAX_METADATA_BYTES = 512 * 1024
DEFAULT_MAX_ASSET_BYTES = 64 * 1024 * 1024


class GitHubReleaseVerificationError(ValueError):
    """A pinned GitHub release or asset failed verification (fail-closed)."""


def _valid_segment(value: object, pattern: re.Pattern[str]) -> str:
    if not isinstance(value, str) or pattern.fullmatch(value) is None:
        raise GitHubReleaseVerificationError("GitHub release pin is not canonical")
    if value in {".", ".."} or ".." in value.split("."):
        # Tag/repo patterns already exclude '/', but reject dot-segments anyway.
        if value in {".", ".."}:
            raise GitHubReleaseVerificationError("GitHub release pin has an unsafe segment")
    return value


@dataclass(frozen=True, slots=True)
class PinnedGitHubRelease:
    """An exact owner/repository/tag pin. ``latest`` and branches are rejected."""

    owner: str
    repository: str
    tag: str

    def __post_init__(self) -> None:
        _valid_segment(self.owner, _OWNER)
        if self.owner.endswith("-"):
            raise GitHubReleaseVerificationError("GitHub release pin owner is invalid")
        _valid_segment(self.repository, _REPOSITORY)
        if self.repository in {".", ".."} or self.repository.endswith(".git"):
            raise GitHubReleaseVerificationError("GitHub release pin repository is invalid")
        _valid_segment(self.tag, _TAG)
        if self.tag == "latest" or self.tag in {".", ".."}:
            raise GitHubReleaseVerificationError("GitHub release pin must name an exact tag")

    @classmethod
    def from_url(cls, source_url: str) -> PinnedGitHubRelease:
        """Parse ``https://github.com/<owner>/<repo>/releases/tag/<tag>`` only."""
        parsed = urlsplit(source_url)
        parts = parsed.path.split("/")
        if (
            parsed.scheme != "https"
            or parsed.hostname != "github.com"
            or parsed.netloc.lower() != "github.com"
            or parsed.username is not None
            or parsed.password is not None
            or parsed.query
            or parsed.fragment
            or len(parts) != 6
            or parts[3:5] != ["releases", "tag"]
            or "\\" in source_url
        ):
            raise GitHubReleaseVerificationError(
                "GitHub citation is not one pinned release tag URL"
            )
        tag = unquote(parts[5])
        if parts[5] != quote(tag, safe="._-~"):
            raise GitHubReleaseVerificationError("GitHub release tag is not canonically encoded")
        return cls(owner=parts[1], repository=parts[2], tag=tag)

    @property
    def api_url(self) -> str:
        return (
            f"https://api.github.com/repos/{self.owner}/{self.repository}"
            f"/releases/tags/{quote(self.tag, safe='._-~')}"
        )

    @property
    def page_url(self) -> str:
        return (
            f"https://github.com/{self.owner}/{self.repository}"
            f"/releases/tag/{quote(self.tag, safe='._-~')}"
        )

    @property
    def zipball_url(self) -> str:
        return (
            f"https://api.github.com/repos/{self.owner}/{self.repository}"
            f"/zipball/{quote(self.tag, safe='._-~')}"
        )


@dataclass(frozen=True, slots=True)
class GitHubReleaseAsset:
    asset_id: int
    name: str
    size_bytes: int
    digest_sha256: str | None
    download_url: str
    content_type: str | None = None


@dataclass(frozen=True, slots=True)
class VerifiedGitHubAsset:
    name: str
    size_bytes: int
    sha256: str
    download_url: str
    observed_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class VerifiedGitHubRelease:
    pin: PinnedGitHubRelease
    release_id: int
    html_url: str
    published_at: str | None
    assets: tuple[GitHubReleaseAsset, ...]


@dataclass(frozen=True, slots=True)
class VerifiedGitHubReleaseContent:
    release: VerifiedGitHubRelease
    assets: tuple[VerifiedGitHubAsset, ...]
    verifier_version: str = GITHUB_RELEASE_VERIFIER_VERSION


def _exact_url(value: object, expected: str, expected_host: str) -> bool:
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
        and "//" not in parsed.path
        and not any(segment in {".", ".."} for segment in parsed.path.split("/"))
        and not any(character.isspace() or ord(character) < 0x20 for character in value)
        and value == expected
    )


def parse_github_release_assets(
    value: object,
    *,
    owner: str,
    repository: str,
    tag: str,
) -> tuple[GitHubReleaseAsset, ...]:
    """Validate the API ``assets`` array against the pinned repo+tag.

    Fail-closed on any malformed entry. A missing/unusable ``digest`` is
    preserved as ``None`` here; callers that require digest verification
    must reject it (``verify_asset_bytes``/``GitHubReleaseContentVerifier``
    do by default).
    """
    if value is None:
        return ()
    if not isinstance(value, list):
        raise GitHubReleaseVerificationError("GitHub release assets are not a list")
    encoded_tag = quote(tag, safe="._-~")
    assets: list[GitHubReleaseAsset] = []
    seen_names: set[str] = set()
    seen_ids: set[int] = set()
    for entry in value:
        if not isinstance(entry, dict):
            raise GitHubReleaseVerificationError("GitHub release asset is not an object")
        asset_id = entry.get("id")
        if type(asset_id) is not int or asset_id <= 0 or asset_id in seen_ids:
            raise GitHubReleaseVerificationError("GitHub release asset id is invalid or duplicated")
        seen_ids.add(asset_id)
        name = entry.get("name")
        if (
            not isinstance(name, str)
            or _ASSET_NAME.fullmatch(name) is None
            or name in {".", ".."}
            or name in seen_names
        ):
            raise GitHubReleaseVerificationError("GitHub release asset name is invalid")
        seen_names.add(name)
        size = entry.get("size")
        if type(size) is not int or size < 0:
            raise GitHubReleaseVerificationError("GitHub release asset size is invalid")
        digest: str | None = None
        raw_digest = entry.get("digest")
        if raw_digest is not None:
            if not isinstance(raw_digest, str):
                raise GitHubReleaseVerificationError("GitHub release asset digest is invalid")
            match = _DIGEST.fullmatch(raw_digest.strip().lower())
            if match is None:
                raise GitHubReleaseVerificationError(
                    "GitHub release asset digest is not a sha256 digest"
                )
            digest = match.group(1)
        expected_download = (
            f"https://github.com/{owner}/{repository}/releases/download/"
            f"{encoded_tag}/{quote(name, safe='._-~')}"
        )
        if not _exact_url(entry.get("browser_download_url"), expected_download, "github.com"):
            raise GitHubReleaseVerificationError(
                "GitHub release asset download URL does not match the pinned release"
            )
        state = entry.get("state")
        if state is not None and state != "uploaded":
            raise GitHubReleaseVerificationError("GitHub release asset is not uploaded")
        content_type = entry.get("content_type")
        if content_type is not None and not isinstance(content_type, str):
            raise GitHubReleaseVerificationError("GitHub release asset content type is invalid")
        assets.append(
            GitHubReleaseAsset(
                asset_id=asset_id,
                name=name,
                size_bytes=size,
                digest_sha256=digest,
                download_url=expected_download,
                content_type=content_type,
            )
        )
    return tuple(assets)


def parse_pinned_github_release(
    payload: bytes | dict[str, object],
    pin: PinnedGitHubRelease,
) -> VerifiedGitHubRelease:
    """Verify one API release record identifies exactly ``pin``."""
    if isinstance(payload, (bytes, bytearray)):
        try:
            decoded = json.loads(bytes(payload).decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise GitHubReleaseVerificationError("GitHub release metadata is not JSON") from exc
    else:
        decoded = payload
    if not isinstance(decoded, dict):
        raise GitHubReleaseVerificationError("GitHub release metadata is not an object")
    tag = decoded.get("tag_name")
    release_id = decoded.get("id")
    if (
        not isinstance(tag, str)
        or tag != pin.tag
        or type(release_id) is not int
        or release_id <= 0
        or decoded.get("draft") is not False
    ):
        raise GitHubReleaseVerificationError(
            "GitHub release record does not identify the pinned tag"
        )
    if not _exact_url(decoded.get("html_url"), pin.page_url, "github.com"):
        raise GitHubReleaseVerificationError("GitHub release page does not match the pin")
    if not _exact_url(decoded.get("zipball_url"), pin.zipball_url, "api.github.com"):
        raise GitHubReleaseVerificationError("GitHub release zipball URL does not match the pin")
    published_at = decoded.get("published_at")
    if published_at is not None and not isinstance(published_at, str):
        raise GitHubReleaseVerificationError("GitHub release published_at is invalid")
    assets = parse_github_release_assets(
        decoded.get("assets"), owner=pin.owner, repository=pin.repository, tag=pin.tag
    )
    return VerifiedGitHubRelease(
        pin=pin,
        release_id=release_id,
        html_url=pin.page_url,
        published_at=published_at,
        assets=assets,
    )


def verify_asset_bytes(
    asset: GitHubReleaseAsset,
    body: bytes,
    *,
    max_asset_bytes: int = DEFAULT_MAX_ASSET_BYTES,
    require_digest: bool = True,
) -> VerifiedGitHubAsset:
    """Check downloaded bytes against declared size/cap and API sha256 digest."""
    if len(body) > max_asset_bytes:
        raise GitHubReleaseVerificationError("GitHub release asset exceeds the size cap")
    if asset.size_bytes > max_asset_bytes:
        raise GitHubReleaseVerificationError("GitHub release asset exceeds the size cap")
    if len(body) != asset.size_bytes:
        raise GitHubReleaseVerificationError("GitHub release asset size does not match the API")
    if asset.digest_sha256 is None:
        if require_digest:
            raise GitHubReleaseVerificationError(
                "GitHub release asset has no sha256 digest to verify against"
            )
        digest = hashlib.sha256(body).hexdigest()
    else:
        digest = hashlib.sha256(body).hexdigest()
        if digest != asset.digest_sha256:
            raise GitHubReleaseVerificationError(
                "GitHub release asset sha256 does not match the API digest"
            )
    return VerifiedGitHubAsset(
        name=asset.name,
        size_bytes=len(body),
        sha256=digest,
        download_url=asset.download_url,
    )


def _header_value(headers, name: str) -> str:
    return next((str(v) for k, v in headers if str(k).lower() == name), "")


def _redirect_target(location: str) -> str:
    parsed = urlsplit(location)
    if (
        parsed.scheme != "https"
        or parsed.hostname not in _REDIRECT_HOSTS
        or parsed.username is not None
        or parsed.password is not None
        or "\\" in location
        or any(character.isspace() or ord(character) < 0x20 for character in location)
    ):
        raise GitHubReleaseVerificationError("GitHub release asset redirect host is not reviewed")
    try:
        if parsed.port is not None:
            raise GitHubReleaseVerificationError(
                "GitHub release asset redirect port is not allowed"
            )
    except ValueError as exc:
        raise GitHubReleaseVerificationError(
            "GitHub release asset redirect port is not allowed"
        ) from exc
    return location


def fetch_github_asset_body(
    client, asset: GitHubReleaseAsset, *, timeout_seconds: float = 15.0
) -> tuple[bytes, datetime | None]:
    """GET an asset through ``client``, following only reviewed redirects.

    ``client`` is a ``SafeHttpClient`` (host-allowlisted, size-capped);
    redirects to signed CDN URLs are re-validated here before following.
    """
    url = asset.download_url
    observed_at: datetime | None = None
    for _hop in range(_MAX_REDIRECTS + 1):
        try:
            response = client.request(
                "GET",
                url,
                headers={"Accept": "application/octet-stream"},
                acceptable_statuses=frozenset({200, *_REDIRECT_STATUSES}),
                max_retries=0,
                timeout_seconds=timeout_seconds,
            )
        except TypeError:
            response = client.get(
                url,
                headers={"Accept": "application/octet-stream"},
                max_retries=0,
                timeout_seconds=timeout_seconds,
            )
        observed_at = getattr(response, "fetched_at", None) or observed_at
        if response.status_code == 200:
            return response.body, observed_at
        if response.status_code in _REDIRECT_STATUSES:
            location = _header_value(response.headers, "location")
            if not location:
                raise GitHubReleaseVerificationError("GitHub release asset redirect has no target")
            url = _redirect_target(location)
            continue
        raise GitHubReleaseVerificationError(
            f"GitHub release asset download returned HTTP {response.status_code}"
        )
    raise GitHubReleaseVerificationError("GitHub release asset redirect limit exceeded")


class GitHubReleaseContentVerifier:
    """Verify a pinned release and (selected) assets over bounded egress."""

    def __init__(
        self,
        metadata_client,
        asset_client,
        *,
        max_metadata_bytes: int = DEFAULT_MAX_METADATA_BYTES,
        max_asset_bytes: int = DEFAULT_MAX_ASSET_BYTES,
        timeout_seconds: float = 15.0,
        require_digest: bool = True,
    ) -> None:
        if max_metadata_bytes <= 0 or max_asset_bytes <= 0:
            raise ValueError("GitHub release verification size caps must be positive")
        self._metadata_client = metadata_client
        self._asset_client = asset_client
        self._max_metadata_bytes = max_metadata_bytes
        self._max_asset_bytes = max_asset_bytes
        self._timeout_seconds = timeout_seconds
        self._require_digest = require_digest

    def fetch_release(self, pin: PinnedGitHubRelease) -> VerifiedGitHubRelease:
        response = self._metadata_client.get(
            pin.api_url,
            headers={
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28",
            },
            max_retries=0,
            timeout_seconds=self._timeout_seconds,
        )
        if len(response.body) > self._max_metadata_bytes:
            raise GitHubReleaseVerificationError("GitHub release metadata exceeds the size cap")
        return parse_pinned_github_release(response.body, pin)

    def verify_release(
        self,
        pin: PinnedGitHubRelease,
        *,
        asset_names: tuple[str, ...] | None = None,
    ) -> VerifiedGitHubReleaseContent:
        release = self.fetch_release(pin)
        if asset_names is None:
            wanted = release.assets
        else:
            by_name = {asset.name: asset for asset in release.assets}
            missing = [name for name in asset_names if name not in by_name]
            if missing:
                raise GitHubReleaseVerificationError(
                    "requested GitHub release asset is not in the pinned release"
                )
            wanted = tuple(by_name[name] for name in asset_names)
        verified: list[VerifiedGitHubAsset] = []
        for asset in wanted:
            if asset.size_bytes > self._max_asset_bytes:
                raise GitHubReleaseVerificationError("GitHub release asset exceeds the size cap")
            body, observed_at = fetch_github_asset_body(
                self._asset_client, asset, timeout_seconds=self._timeout_seconds
            )
            check = verify_asset_bytes(
                asset,
                body,
                max_asset_bytes=self._max_asset_bytes,
                require_digest=self._require_digest,
            )
            verified.append(
                VerifiedGitHubAsset(
                    name=check.name,
                    size_bytes=check.size_bytes,
                    sha256=check.sha256,
                    download_url=check.download_url,
                    observed_at=observed_at,
                )
            )
        return VerifiedGitHubReleaseContent(release=release, assets=tuple(verified))


def build_github_release_clients(
    *,
    max_metadata_bytes: int = DEFAULT_MAX_METADATA_BYTES,
    max_asset_bytes: int = DEFAULT_MAX_ASSET_BYTES,
    user_agent: str = "advisorai-v3/research-metadata-scout",
):
    """Production ``SafeHttpClient`` pair: api.github.com metadata, asset CDN."""
    from advisorai.integrations.http import HttpClientConfig, SafeHttpClient

    metadata_client = SafeHttpClient(
        HttpClientConfig(
            allowed_hosts=("api.github.com",),
            timeout_seconds=15.0,
            max_retries=0,
            requests_per_second=1,
            max_response_bytes=max_metadata_bytes,
            user_agent=user_agent,
        )
    )
    asset_client = SafeHttpClient(
        HttpClientConfig(
            allowed_hosts=tuple(sorted(_REDIRECT_HOSTS)),
            timeout_seconds=15.0,
            max_retries=0,
            requests_per_second=1,
            max_response_bytes=max_asset_bytes,
            user_agent=user_agent,
        )
    )
    return metadata_client, asset_client


__all__ = [
    "DEFAULT_MAX_ASSET_BYTES",
    "DEFAULT_MAX_METADATA_BYTES",
    "GITHUB_RELEASE_VERIFIER_VERSION",
    "GitHubReleaseAsset",
    "GitHubReleaseContentVerifier",
    "GitHubReleaseVerificationError",
    "PinnedGitHubRelease",
    "VerifiedGitHubAsset",
    "VerifiedGitHubRelease",
    "VerifiedGitHubReleaseContent",
    "build_github_release_clients",
    "fetch_github_asset_body",
    "parse_github_release_assets",
    "parse_pinned_github_release",
    "verify_asset_bytes",
]
