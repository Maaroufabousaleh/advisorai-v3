"""Fail-closed GitHub release asset verification (synthetic HTTP, no network)."""

from __future__ import annotations

import hashlib
import json
import os

import pytest

from advisorai.integrations.http import HttpClientConfig, SafeHttpClient
from advisorai.research.github_release import (
    GitHubReleaseContentVerifier,
    GitHubReleaseVerificationError,
    PinnedGitHubRelease,
    build_github_release_clients,
    parse_github_release_assets,
    parse_pinned_github_release,
    verify_asset_bytes,
)

PIN = PinnedGitHubRelease(owner="example-owner", repository="example-repo", tag="v1.2.3")
ASSET_BODY = b"checksums-fixture\n"
ASSET_DIGEST = hashlib.sha256(ASSET_BODY).hexdigest()
ASSET_NAME = "example_1.2.3_checksums.txt"
DOWNLOAD_URL = (
    f"https://github.com/example-owner/example-repo/releases/download/v1.2.3/{ASSET_NAME}"
)


def _asset(**overrides) -> dict:
    asset = {
        "id": 42,
        "name": ASSET_NAME,
        "size": len(ASSET_BODY),
        "digest": f"sha256:{ASSET_DIGEST}",
        "content_type": "text/plain",
        "state": "uploaded",
        "browser_download_url": DOWNLOAD_URL,
    }
    asset.update(overrides)
    return asset


def _release(**overrides) -> bytes:
    payload = {
        "id": 777,
        "tag_name": "v1.2.3",
        "draft": False,
        "prerelease": False,
        "published_at": "2026-01-01T00:00:00Z",
        "html_url": PIN.page_url,
        "zipball_url": PIN.zipball_url,
        "assets": [_asset()],
    }
    payload.update(overrides)
    return json.dumps(payload).encode()


def _client(hosts, requester, *, max_bytes=1024 * 1024):
    return SafeHttpClient(
        HttpClientConfig(
            allowed_hosts=hosts,
            max_retries=0,
            max_response_bytes=max_bytes,
            requests_per_second=100,
        ),
        requester=requester,
        sleeper=lambda _delay: None,
    )


def _verifier(requester, *, max_asset_bytes=1024 * 1024):
    return GitHubReleaseContentVerifier(
        _client(("api.github.com",), requester),
        _client(
            ("github.com", "objects.githubusercontent.com"),
            requester,
            max_bytes=max_asset_bytes,
        ),
        max_asset_bytes=max_asset_bytes,
    )


def _happy_requester(redirect: bool = False):
    calls: list[str] = []

    def requester(method, url, headers, body, timeout):
        calls.append(url)
        if url == PIN.api_url:
            return 200, _release(), (("Content-Type", "application/json"),)
        if url == DOWNLOAD_URL and redirect:
            return (
                302,
                b"",
                (("Location", "https://objects.githubusercontent.com/signed/asset?sig=x"),),
            )
        if url.startswith("https://objects.githubusercontent.com/"):
            return 200, ASSET_BODY, (("Content-Type", "text/plain"),)
        return 404, b"nope", ()

    return requester, calls


# --- pinning ---------------------------------------------------------------


@pytest.mark.parametrize(
    "url",
    [
        "https://github.com/example-owner/example-repo/releases/latest",
        "https://github.com/example-owner/example-repo/releases/tag/",
        "https://github.com/example-owner/example-repo/tree/main",
        "http://github.com/example-owner/example-repo/releases/tag/v1.2.3",
        "https://github.com/example-owner/example-repo/releases/tag/v1.2.3?x=1",
        "https://evil.example/example-owner/example-repo/releases/tag/v1.2.3",
        "https://github.com/example-owner/example-repo/releases/tag/v1.2.3/extra",
        "https://github.com/example-owner/example-repo/releases/tag/latest",
    ],
)
def test_unpinned_or_noncanonical_release_urls_fail_closed(url):
    with pytest.raises(GitHubReleaseVerificationError):
        PinnedGitHubRelease.from_url(url)


def test_pinned_release_requires_exact_tag_record():
    verified = parse_pinned_github_release(_release(), PIN)
    assert verified.release_id == 777
    assert verified.assets[0].digest_sha256 == ASSET_DIGEST

    for overrides in (
        {"tag_name": "v9.9.9"},
        {"draft": True},
        {"html_url": "https://github.com/example-owner/other/releases/tag/v1.2.3"},
        {"html_url": "https://evil.example/example-owner/example-repo/releases/tag/v1.2.3"},
        {"zipball_url": "https://api.github.com/repos/example-owner/example-repo/zipball/v9.9.9"},
        {"id": 0},
        {"id": "777"},
    ):
        with pytest.raises(GitHubReleaseVerificationError):
            parse_pinned_github_release(_release(**overrides), PIN)

    payload = json.loads(_release())
    del payload["draft"]
    with pytest.raises(GitHubReleaseVerificationError):
        parse_pinned_github_release(payload, PIN)


# --- asset record validation -----------------------------------------------


@pytest.mark.parametrize(
    "asset",
    [
        _asset(
            browser_download_url="https://github.com/example-owner/example-repo/releases/download/v9.9.9/x"
        ),
        _asset(browser_download_url="https://github.com/other/repo/releases/download/v1.2.3/x"),
        _asset(browser_download_url="https://evil.example/releases/download/v1.2.3/x"),
        _asset(digest="md5:abc"),
        _asset(digest="sha256:not-hex"),
        _asset(name="../escape.txt"),
        _asset(name="a/b.txt"),
        _asset(size=-1),
        _asset(size="12"),
        _asset(id=0),
        _asset(state="starter"),
    ],
)
def test_malformed_asset_records_fail_closed(asset):
    with pytest.raises(GitHubReleaseVerificationError):
        parse_github_release_assets(
            [asset], owner=PIN.owner, repository=PIN.repository, tag=PIN.tag
        )


def test_duplicate_asset_names_fail_closed():
    with pytest.raises(GitHubReleaseVerificationError):
        parse_github_release_assets(
            [_asset(), _asset(id=43)], owner=PIN.owner, repository=PIN.repository, tag=PIN.tag
        )


def test_missing_digest_fails_closed_when_required():
    (asset,) = parse_github_release_assets(
        [_asset(digest=None)], owner=PIN.owner, repository=PIN.repository, tag=PIN.tag
    )
    assert asset.digest_sha256 is None
    with pytest.raises(GitHubReleaseVerificationError, match="no sha256 digest"):
        verify_asset_bytes(asset, ASSET_BODY)
    # Explicit opt-out records the computed hash but never pretends it matched API.
    unverified = verify_asset_bytes(asset, ASSET_BODY, require_digest=False)
    assert unverified.sha256 == ASSET_DIGEST


def test_asset_size_and_digest_mismatches_fail_closed():
    (asset,) = parse_github_release_assets(
        [_asset()], owner=PIN.owner, repository=PIN.repository, tag=PIN.tag
    )
    with pytest.raises(GitHubReleaseVerificationError, match="size does not match"):
        verify_asset_bytes(asset, ASSET_BODY + b"!")
    with pytest.raises(GitHubReleaseVerificationError, match="does not match the API digest"):
        verify_asset_bytes(asset, b"X" * len(ASSET_BODY))
    with pytest.raises(GitHubReleaseVerificationError, match="size cap"):
        verify_asset_bytes(asset, ASSET_BODY, max_asset_bytes=4)


# --- end-to-end verifier over synthetic HTTP --------------------------------


def test_verifier_downloads_and_digests_asset_directly():
    requester, calls = _happy_requester()

    # Direct-download fixture: asset client sees github.com URL.
    def direct(method, url, headers, body, timeout):
        if url == DOWNLOAD_URL:
            calls.append(url)
            return 200, ASSET_BODY, (("Content-Type", "application/octet-stream"),)
        return requester(method, url, headers, body, timeout)

    result = _verifier(direct).verify_release(PIN)
    assert result.assets[0].name == ASSET_NAME
    assert result.assets[0].sha256 == ASSET_DIGEST
    assert result.assets[0].size_bytes == len(ASSET_BODY)
    assert PIN.api_url in calls


def test_verifier_follows_only_reviewed_redirect_to_cdn():
    requester, _calls = _happy_requester(redirect=True)
    result = _verifier(requester).verify_release(PIN)
    assert result.assets[0].sha256 == ASSET_DIGEST


def test_verifier_rejects_redirect_to_unreviewed_host():
    def requester(method, url, headers, body, timeout):
        if url == PIN.api_url:
            return 200, _release(), ()
        if url == DOWNLOAD_URL:
            return 302, b"", (("Location", "https://evil.example/steal"),)
        return 404, b"", ()

    with pytest.raises(GitHubReleaseVerificationError, match="redirect host"):
        _verifier(requester).verify_release(PIN)


def test_verifier_rejects_asset_digest_mismatch_and_missing_selection():
    def requester(method, url, headers, body, timeout):
        if url == PIN.api_url:
            return 200, _release(), ()
        return 200, b"X" * len(ASSET_BODY), ()

    with pytest.raises(GitHubReleaseVerificationError, match="API digest"):
        _verifier(requester).verify_release(PIN)

    happy, _ = _happy_requester()
    with pytest.raises(GitHubReleaseVerificationError, match="not in the pinned release"):
        _verifier(happy).verify_release(PIN, asset_names=("absent.txt",))


def test_verifier_rejects_declared_oversize_asset_before_download():
    calls: list[str] = []

    def requester(method, url, headers, body, timeout):
        calls.append(url)
        if url == PIN.api_url:
            big = _asset(size=10 * 1024 * 1024)
            return 200, _release(assets=[big]), ()
        return 200, ASSET_BODY, ()

    with pytest.raises(GitHubReleaseVerificationError, match="size cap"):
        _verifier(requester, max_asset_bytes=1024).verify_release(PIN)
    assert calls == [PIN.api_url]


def test_production_clients_are_host_bounded():
    metadata_client, asset_client = build_github_release_clients(max_asset_bytes=2048)
    assert metadata_client.config.allowed_hosts == ("api.github.com",)
    assert "objects.githubusercontent.com" in asset_client.config.allowed_hosts
    assert "evil.example" not in asset_client.config.allowed_hosts
    assert asset_client.config.max_response_bytes == 2048


@pytest.mark.skipif(
    os.environ.get("ADVISORAI_LIVE_GITHUB_SMOKE") != "1",
    reason="live GitHub smoke is opt-in (bounded, unauthenticated); set ADVISORAI_LIVE_GITHUB_SMOKE=1",
)
def test_live_github_release_asset_smoke():
    """One bounded live check: cli/cli pinned tag, 1971-byte checksums asset."""
    pin = PinnedGitHubRelease(owner="cli", repository="cli", tag="v2.106.1")
    metadata_client, asset_client = build_github_release_clients(max_asset_bytes=64 * 1024)
    verifier = GitHubReleaseContentVerifier(
        metadata_client, asset_client, max_asset_bytes=64 * 1024
    )
    result = verifier.verify_release(pin, asset_names=("gh_2.106.1_checksums.txt",))
    assert result.assets[0].size_bytes == 1971
    assert len(result.assets[0].sha256) == 64
