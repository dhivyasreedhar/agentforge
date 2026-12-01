"""GitHub issue retrieval — list an owner/repo's issues, or fetch one by number."""

from __future__ import annotations

import httpx

from agentforge.core.models import ToolDefinition, ToolPermission
from agentforge.tools.adapters.rest_api import RestApiParam, build_rest_api_tool
from agentforge.tools.registry import ToolHandler

_PERMISSION = ToolPermission(
    level="read_only", network_access="allow_list", allowed_hosts=["api.github.com"]
)


def build_github_issue_list_tool(client: httpx.AsyncClient) -> tuple[ToolDefinition, ToolHandler]:
    return build_rest_api_tool(
        name="github_issue_list",
        description="List issues for a GitHub repository (GET /repos/{owner}/{repo}/issues).",
        method="GET",
        url_template="/repos/{owner}/{repo}/issues",
        params=[
            RestApiParam(name="owner", location="path", json_type="string", required=True),
            RestApiParam(name="repo", location="path", json_type="string", required=True),
            RestApiParam(name="state", location="query", json_type="string", required=False),
            RestApiParam(name="per_page", location="query", json_type="integer", required=False),
        ],
        client=client,
        output_schema={
            "type": "object",
            "properties": {"issues": {"type": "array"}},
            "required": ["issues"],
        },
        permission=_PERMISSION,
        timeout_seconds=15.0,
        max_retries=2,
        tags=["github", "issues"],
        response_transform=lambda response: {"issues": response.json()},
    )


def build_github_issue_get_tool(client: httpx.AsyncClient) -> tuple[ToolDefinition, ToolHandler]:
    return build_rest_api_tool(
        name="github_issue_get",
        description="Fetch one GitHub issue (GET /repos/{owner}/{repo}/issues/{issue_number}).",
        method="GET",
        url_template="/repos/{owner}/{repo}/issues/{issue_number}",
        params=[
            RestApiParam(name="owner", location="path", json_type="string", required=True),
            RestApiParam(name="repo", location="path", json_type="string", required=True),
            RestApiParam(name="issue_number", location="path", json_type="integer", required=True),
        ],
        client=client,
        permission=_PERMISSION,
        idempotent=True,
        timeout_seconds=15.0,
        max_retries=2,
        tags=["github", "issues"],
    )
