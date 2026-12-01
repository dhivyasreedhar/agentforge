"""GitHub repository search — a real call against the GitHub Search API."""

from __future__ import annotations

import httpx

from agentforge.core.models import ToolDefinition, ToolPermission
from agentforge.tools.adapters.rest_api import RestApiParam, build_rest_api_tool
from agentforge.tools.registry import ToolHandler


def build_github_repository_search_tool(
    client: httpx.AsyncClient,
) -> tuple[ToolDefinition, ToolHandler]:
    return build_rest_api_tool(
        name="github_repository_search",
        description="Search public GitHub repositories (GET /search/repositories).",
        method="GET",
        url_template="/search/repositories",
        params=[
            RestApiParam(name="q", location="query", json_type="string", required=True),
            RestApiParam(name="sort", location="query", json_type="string", required=False),
            RestApiParam(name="per_page", location="query", json_type="integer", required=False),
        ],
        client=client,
        permission=ToolPermission(
            level="read_only", network_access="allow_list", allowed_hosts=["api.github.com"]
        ),
        timeout_seconds=15.0,
        max_retries=2,
        tags=["github", "search"],
    )
