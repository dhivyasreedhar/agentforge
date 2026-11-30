"""Exercises GitHubApiConnector against httpx.MockTransport — ships with httpx
already (no new dependency) and lets us assert exact behavior against 200,
404, and rate-limited 403 responses, including real X-RateLimit-* headers.
"""

from __future__ import annotations

import base64

import httpx
import pytest

from agentforge.core.config import Settings
from agentforge.core.errors import ConnectorNotFoundError, ConnectorRateLimitError
from agentforge.ingestion.config import SourceConfig
from agentforge.ingestion.connectors.base import SourceItem
from agentforge.ingestion.connectors.github_api import GITHUB_API_BASE, GitHubApiConnector


def _config(**overrides: object) -> SourceConfig:
    defaults: dict[str, object] = {
        "name": "gh-test",
        "connector_type": "github_api",
        "license": "MIT",
        "owner": "danluu",
        "repo": "post-mortems",
        "api_path": "README.md",
        "ref": "master",
        "include_globs": ["*.md"],
    }
    defaults.update(overrides)
    return SourceConfig.model_validate(defaults)


def _mock_client(
    handler: httpx.MockTransport, headers: dict[str, str] | None = None
) -> httpx.AsyncClient:
    return httpx.AsyncClient(base_url=GITHUB_API_BASE, transport=handler, headers=headers or {})


@pytest.mark.asyncio
async def test_list_items_single_file(settings: Settings) -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/commits/master"):
            return httpx.Response(200, json={"sha": "abc123"})
        if request.url.path.endswith("/contents/README.md"):
            return httpx.Response(
                200,
                json={
                    "type": "file",
                    "path": "README.md",
                    "sha": "blob-sha-1",
                    "size": 42,
                    "url": "x",
                },
            )
        raise AssertionError(f"unexpected request: {request.url}")

    connector = GitHubApiConnector(
        _config(), settings=settings, client=_mock_client(httpx.MockTransport(handle))
    )
    items = await connector.list_items()

    assert len(items) == 1
    assert items[0].relative_path == "README.md"
    assert items[0].revision == "abc123"
    assert items[0].change_token == "blob-sha-1"
    await connector.aclose()


@pytest.mark.asyncio
async def test_list_items_directory_listing_filters_by_glob(settings: Settings) -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/commits/master"):
            return httpx.Response(200, json={"sha": "abc123"})
        return httpx.Response(
            200,
            json=[
                {
                    "type": "file",
                    "path": "Linux/Linux_2k.log",
                    "sha": "sha-a",
                    "size": 10,
                    "url": "x",
                },
                {"type": "file", "path": "Linux/README.md", "sha": "sha-b", "size": 5, "url": "x"},
                {"type": "dir", "path": "Linux/subdir", "sha": "sha-c", "url": "x"},
            ],
        )

    connector = GitHubApiConnector(
        _config(api_path="Linux", include_globs=["*.log"]),
        settings=settings,
        client=_mock_client(httpx.MockTransport(handle)),
    )
    items = await connector.list_items()

    assert [i.relative_path for i in items] == ["Linux/Linux_2k.log"]
    await connector.aclose()


@pytest.mark.asyncio
async def test_fetch_item_decodes_base64_content(settings: Settings) -> None:
    raw = b"hello from github"
    encoded = base64.b64encode(raw).decode()

    def handle(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"content": encoded, "encoding": "base64"})

    connector = GitHubApiConnector(
        _config(), settings=settings, client=_mock_client(httpx.MockTransport(handle))
    )
    item = SourceItem(source_name="gh-test", relative_path="README.md", uri="x")
    fetched = await connector.fetch_item(item)

    assert fetched.content == raw
    await connector.aclose()


@pytest.mark.asyncio
async def test_404_raises_connector_not_found(settings: Settings) -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/commits/master"):
            return httpx.Response(200, json={"sha": "abc123"})
        return httpx.Response(404, json={"message": "Not Found"})

    connector = GitHubApiConnector(
        _config(), settings=settings, client=_mock_client(httpx.MockTransport(handle))
    )

    with pytest.raises(ConnectorNotFoundError):
        await connector.list_items()
    await connector.aclose()


@pytest.mark.asyncio
async def test_rate_limited_403_raises_with_retry_after(settings: Settings) -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            403,
            headers={"x-ratelimit-remaining": "0", "x-ratelimit-reset": "9999999999"},
            json={"message": "API rate limit exceeded"},
        )

    connector = GitHubApiConnector(
        _config(), settings=settings, client=_mock_client(httpx.MockTransport(handle))
    )

    with pytest.raises(ConnectorRateLimitError) as excinfo:
        await connector.list_items()
    assert excinfo.value.retry_after_seconds is not None
    assert excinfo.value.retry_after_seconds > 0
    await connector.aclose()


@pytest.mark.asyncio
async def test_github_token_sets_authorization_header() -> None:
    captured: dict[str, str] = {}

    def handle(request: httpx.Request) -> httpx.Response:
        captured["authorization"] = request.headers.get("authorization", "")
        return httpx.Response(200, json={"sha": "abc123"})

    settings = Settings(_env_file=None, github_token="secret-token-value")  # type: ignore[call-arg]
    connector = GitHubApiConnector(
        _config(), settings=settings
    )  # real client, to exercise header-building
    connector._client = _mock_client(
        httpx.MockTransport(handle), headers=dict(connector._client.headers)
    )

    await connector._resolve_revision()

    assert captured["authorization"] == "Bearer secret-token-value"
    assert "secret-token-value" not in repr(settings)
    await connector.aclose()
