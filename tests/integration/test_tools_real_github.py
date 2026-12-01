"""Real calls against the live GitHub REST API — no mocked transport. Same
unauthenticated 60-requests/hour situation as Phase 1's ingestion integration tests
(no `GITHUB_TOKEN` configured in CI); skipped by default, run explicitly with
`uv run pytest -m integration`.
"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from agentforge.core.config import Settings
from agentforge.core.models import ToolInvocation
from agentforge.integrations.github_commits import (
    build_github_commit_get_tool,
    build_github_commit_list_tool,
)
from agentforge.integrations.github_common import build_github_client
from agentforge.integrations.github_issues import build_github_issue_list_tool
from agentforge.integrations.github_search import build_github_repository_search_tool
from agentforge.tools.executor import ToolExecutor
from agentforge.tools.registry import ToolRegistry


def _invocation(tool_name: str, arguments: dict[str, object]) -> ToolInvocation:
    return ToolInvocation(
        invocation_id=f"it-{tool_name}",
        tool_name=tool_name,
        arguments=arguments,
        requested_at=datetime.now(UTC),
    )


@pytest.mark.integration
@pytest.mark.asyncio
async def test_github_repository_search_returns_real_results() -> None:
    settings = Settings(app_env="test")
    client = build_github_client(settings)
    registry = ToolRegistry()
    registry.register(*build_github_repository_search_tool(client))
    executor = ToolExecutor(registry)

    try:
        result = await executor.execute(
            _invocation("github_repository_search", {"q": "open-telemetry demo", "per_page": 5})
        )
        assert result.ok is True, result.error
        assert result.output["total_count"] >= 1
        assert len(result.output["items"]) >= 1
    finally:
        await client.aclose()


@pytest.mark.integration
@pytest.mark.asyncio
async def test_github_issue_list_against_a_real_repository() -> None:
    settings = Settings(app_env="test")
    client = build_github_client(settings)
    registry = ToolRegistry()
    registry.register(*build_github_issue_list_tool(client))
    executor = ToolExecutor(registry)

    try:
        result = await executor.execute(
            _invocation(
                "github_issue_list",
                {
                    "owner": "open-telemetry",
                    "repo": "opentelemetry-demo",
                    "state": "all",
                    "per_page": 5,
                },
            )
        )
        assert result.ok is True, result.error
        assert isinstance(result.output["issues"], list)
    finally:
        await client.aclose()


@pytest.mark.integration
@pytest.mark.asyncio
async def test_github_commit_list_and_get_with_real_diffs() -> None:
    settings = Settings(app_env="test")
    client = build_github_client(settings)
    registry = ToolRegistry()
    registry.register(*build_github_commit_list_tool(client))
    registry.register(*build_github_commit_get_tool(client))
    executor = ToolExecutor(registry)

    try:
        listed = await executor.execute(
            _invocation(
                "github_commit_list",
                {"owner": "open-telemetry", "repo": "opentelemetry-demo", "per_page": 1},
            )
        )
        assert listed.ok is True, listed.error
        commits = listed.output["commits"]
        assert len(commits) == 1
        sha = commits[0]["sha"]

        fetched = await executor.execute(
            _invocation(
                "github_commit_get",
                {"owner": "open-telemetry", "repo": "opentelemetry-demo", "ref": sha},
            )
        )
        assert fetched.ok is True, fetched.error
        assert fetched.output["sha"] == sha
        assert "files" in fetched.output
    finally:
        await client.aclose()


@pytest.mark.integration
@pytest.mark.asyncio
async def test_invoke_many_chains_commit_list_into_commit_get_via_ref() -> None:
    """Demonstrates the explicit `$ref` dependency mechanism end to end against real
    GitHub data: `github_commit_get`'s `ref` argument is grounded in
    `github_commit_list`'s real output, never a fabricated/guessed sha.
    """

    settings = Settings(app_env="test")
    client = build_github_client(settings)
    registry = ToolRegistry()
    registry.register(*build_github_commit_list_tool(client))
    registry.register(*build_github_commit_get_tool(client))
    executor = ToolExecutor(registry)

    try:
        results = await executor.invoke_many(
            [
                ToolInvocation(
                    invocation_id="list-1",
                    tool_name="github_commit_list",
                    arguments={
                        "owner": "open-telemetry",
                        "repo": "opentelemetry-demo",
                        "per_page": 1,
                    },
                    requested_at=datetime.now(UTC),
                ),
                ToolInvocation(
                    invocation_id="get-1",
                    tool_name="github_commit_get",
                    arguments={
                        "owner": "open-telemetry",
                        "repo": "opentelemetry-demo",
                        "ref": {"$ref": "invocation:list-1.output.commits.0.sha"},
                    },
                    requested_at=datetime.now(UTC),
                ),
            ]
        )
        assert results["list-1"].ok is True
        assert results["get-1"].ok is True, results["get-1"].error
    finally:
        await client.aclose()
