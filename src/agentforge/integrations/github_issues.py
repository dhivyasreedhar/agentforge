"""GitHub issue retrieval — list an owner/repo's issues, or fetch one by number —
plus `build_github_issue_create_tool`, built for the OTel Demo reference
application's GitHub-issue workflow, the one write/approval-gated tool in this
module, hardcoded to a single operator-authorized test repository.
"""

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


def build_github_issue_create_tool(
    client: httpx.AsyncClient, repo: str
) -> tuple[ToolDefinition, ToolHandler]:
    """`repo` (`"owner/repo"`) is fixed at build time from `settings.github_test_repo`
    — never an argument the model/caller can supply — so this tool can only ever
    target the one repository an operator explicitly authorized for test issues
    (see `docs/OTEL_DEMO.md`). Write-level and `requires_approval=True`: the
    tool execution framework's existing `ApprovalPolicy` mechanism decides whether
    any given call actually runs; `AutoDenyApprovalPolicy`, the default everywhere,
    means this tool creates nothing without a human explicitly approving that one
    call.
    """
    owner, _, repo_name = repo.partition("/")

    return build_rest_api_tool(
        name="github_issue_create",
        description=(
            f"Create an issue in the authorized test repository {repo!r}. "
            "Requires explicit human approval."
        ),
        method="POST",
        url_template=f"/repos/{owner}/{repo_name}/issues",
        params=[
            RestApiParam(name="title", location="json", json_type="string", required=True),
            RestApiParam(name="body", location="json", json_type="string", required=False),
        ],
        client=client,
        permission=ToolPermission(
            level="write",
            requires_approval=True,
            network_access="allow_list",
            allowed_hosts=["api.github.com"],
        ),
        timeout_seconds=15.0,
        max_retries=1,
        tags=["github", "issues", "write"],
        response_transform=lambda response: {"issue": response.json()},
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
