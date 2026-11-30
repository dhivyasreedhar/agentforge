"""Connector for GitHub Contents API resources — a single file or a (flat)
directory listing — fetched without cloning. Resolves the configured ref to a
commit SHA once per run (one extra API call) so every item gets a real
revision; per-item change tokens come from the blob `sha` the Contents API
already returns in listings, so unchanged files are skipped without a second
request. Retrying is the pipeline's job (`ingestion.pipeline`), not this
connector's — it only raises the right typed error for each HTTP outcome.
"""

from __future__ import annotations

import base64
from datetime import UTC, datetime
from typing import Any

import httpx

from agentforge.core.config import Settings
from agentforge.core.errors import (
    ConnectorAuthError,
    ConnectorError,
    ConnectorNotFoundError,
    ConnectorRateLimitError,
    ConnectorTransientError,
)
from agentforge.ingestion.config import SourceConfig
from agentforge.ingestion.connectors.base import FetchedItem, SourceItem, matches_globs
from agentforge.ingestion.rate_limit import GitHubRateLimiter

GITHUB_API_BASE = "https://api.github.com"


class GitHubApiConnector:
    def __init__(
        self,
        config: SourceConfig,
        *,
        settings: Settings,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        """`client` is accepted for tests only (inject an `httpx.AsyncClient`
        built with a `MockTransport` instead of reaching into private attrs of
        a real client) — production code always leaves it as None.
        """

        if not (config.owner and config.repo):
            raise ConnectorError(f"source {config.name!r}: github_api requires 'owner' and 'repo'")
        self.source_name = config.name
        self._owner = config.owner
        self._repo = config.repo
        self._api_path = config.api_path
        self._ref = config.ref
        self._include = config.include_globs
        self._exclude = config.exclude_globs
        self._limiter = GitHubRateLimiter()
        self._revision: str | None = None

        if client is not None:
            self._client = client
        else:
            headers = {
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28",
            }
            if settings.github_token is not None:
                headers["Authorization"] = f"Bearer {settings.github_token.get_secret_value()}"
            self._client = httpx.AsyncClient(
                base_url=GITHUB_API_BASE, headers=headers, timeout=30.0
            )

    async def aclose(self) -> None:
        await self._client.aclose()

    async def _get(self, path: str, *, params: dict[str, str] | None = None) -> httpx.Response:
        await self._limiter.wait_if_needed()
        try:
            response = await self._client.get(path, params=params)
        except httpx.TransportError as exc:
            raise ConnectorTransientError(f"network error calling {path}: {exc}") from exc
        self._limiter.update_from_headers(response.headers)

        if response.status_code == 404:
            raise ConnectorNotFoundError(f"GitHub API 404: {path}")
        if response.status_code in (401, 403):
            if response.headers.get("x-ratelimit-remaining") == "0":
                reset = response.headers.get("x-ratelimit-reset")
                retry_after = (
                    max(0.0, float(reset) - datetime.now(UTC).timestamp()) if reset else None
                )
                raise ConnectorRateLimitError(
                    f"GitHub API rate limit exceeded: {path}", retry_after_seconds=retry_after
                )
            raise ConnectorAuthError(f"GitHub API auth error ({response.status_code}): {path}")
        if response.status_code >= 500:
            raise ConnectorTransientError(
                f"GitHub API server error ({response.status_code}): {path}"
            )
        if response.status_code >= 400:
            raise ConnectorError(f"GitHub API error ({response.status_code}): {path}")
        return response

    async def _resolve_revision(self) -> str:
        if self._revision is None:
            response = await self._get(f"/repos/{self._owner}/{self._repo}/commits/{self._ref}")
            data = response.json()
            sha = data.get("sha")
            if not isinstance(sha, str):
                raise ConnectorError(f"unexpected GitHub API commit response for ref {self._ref!r}")
            self._revision = sha
        return self._revision

    async def list_items(self) -> list[SourceItem]:
        revision = await self._resolve_revision()
        response = await self._get(
            f"/repos/{self._owner}/{self._repo}/contents/{self._api_path}",
            params={"ref": self._ref},
        )
        data: Any = response.json()
        entries = data if isinstance(data, list) else [data]

        items: list[SourceItem] = []
        for entry in entries:
            if entry.get("type") != "file":
                continue  # one level deep only — no recursion into subdirectories this phase
            relative_path = entry["path"]
            if not matches_globs(relative_path, self._include, self._exclude):
                continue
            items.append(
                SourceItem(
                    source_name=self.source_name,
                    relative_path=relative_path,
                    uri=entry.get("html_url") or entry["url"],
                    size_bytes=entry.get("size"),
                    revision=revision,
                    change_token=entry.get("sha"),
                )
            )
        return items

    async def fetch_item(self, item: SourceItem) -> FetchedItem:
        response = await self._get(
            f"/repos/{self._owner}/{self._repo}/contents/{item.relative_path}",
            params={"ref": self._ref},
        )
        data = response.json()
        encoding = data.get("encoding")
        content_b64 = data.get("content")
        if encoding != "base64" or content_b64 is None:
            raise ConnectorError(
                f"unexpected GitHub API content encoding for {item.relative_path}: {encoding!r}"
            )
        try:
            content = base64.b64decode(content_b64)
        except (ValueError, TypeError) as exc:
            raise ConnectorError(
                f"failed to decode content for {item.relative_path}: {exc}"
            ) from exc
        return FetchedItem(item=item, content=content, fetched_at=datetime.now(UTC))
