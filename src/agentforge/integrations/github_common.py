"""Shared GitHub REST API client construction for the GitHub tool integrations —
same headers/auth convention as `ingestion.connectors.github_api.GitHubApiConnector`
(unauthenticated works, capped at 60 requests/hour; set `GITHUB_TOKEN` to raise it).
"""

from __future__ import annotations

import httpx

from agentforge.core.config import Settings

GITHUB_API_BASE = "https://api.github.com"


def build_github_client(settings: Settings) -> httpx.AsyncClient:
    headers = {
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    if settings.github_token is not None:
        headers["Authorization"] = f"Bearer {settings.github_token.get_secret_value()}"
    return httpx.AsyncClient(base_url=GITHUB_API_BASE, headers=headers, timeout=30.0)
