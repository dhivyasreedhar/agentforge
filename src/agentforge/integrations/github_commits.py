"""GitHub commit and diff retrieval — list a repository's commits, or fetch one
commit's real per-file patches (`files[].patch`)."""

from __future__ import annotations

import httpx

from agentforge.core.models import ToolDefinition, ToolPermission
from agentforge.tools.adapters.rest_api import RestApiParam, build_rest_api_tool
from agentforge.tools.registry import ToolHandler

_PERMISSION = ToolPermission(
    level="read_only", network_access="allow_list", allowed_hosts=["api.github.com"]
)


def build_github_commit_list_tool(client: httpx.AsyncClient) -> tuple[ToolDefinition, ToolHandler]:
    return build_rest_api_tool(
        name="github_commit_list",
        description="List commits for a GitHub repository (GET /repos/{owner}/{repo}/commits).",
        method="GET",
        url_template="/repos/{owner}/{repo}/commits",
        params=[
            RestApiParam(name="owner", location="path", json_type="string", required=True),
            RestApiParam(name="repo", location="path", json_type="string", required=True),
            RestApiParam(name="sha", location="query", json_type="string", required=False),
            RestApiParam(name="path", location="query", json_type="string", required=False),
            RestApiParam(name="per_page", location="query", json_type="integer", required=False),
        ],
        client=client,
        output_schema={
            "type": "object",
            "properties": {"commits": {"type": "array"}},
            "required": ["commits"],
        },
        permission=_PERMISSION,
        timeout_seconds=15.0,
        max_retries=2,
        tags=["github", "commits"],
        response_transform=lambda response: {"commits": response.json()},
    )


def build_github_commit_get_tool(client: httpx.AsyncClient) -> tuple[ToolDefinition, ToolHandler]:
    """Fetches one commit, including its real `files[].patch` unified diffs — GitHub's
    Commits API returns these directly, no separate diff endpoint needed.
    """

    return build_rest_api_tool(
        name="github_commit_get",
        description=(
            "Fetch one GitHub commit including per-file diffs "
            "(GET /repos/{owner}/{repo}/commits/{ref})."
        ),
        method="GET",
        url_template="/repos/{owner}/{repo}/commits/{ref}",
        params=[
            RestApiParam(name="owner", location="path", json_type="string", required=True),
            RestApiParam(name="repo", location="path", json_type="string", required=True),
            RestApiParam(name="ref", location="path", json_type="string", required=True),
        ],
        client=client,
        permission=_PERMISSION,
        idempotent=True,
        timeout_seconds=15.0,
        max_retries=2,
        tags=["github", "commits"],
    )
