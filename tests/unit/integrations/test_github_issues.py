from __future__ import annotations

import httpx
import pytest

from agentforge.integrations.github_issues import build_github_issue_create_tool


@pytest.mark.asyncio
async def test_create_tool_is_pinned_to_the_authorized_repo_and_requires_approval() -> None:
    seen: dict[str, object] = {}

    def handle(request: httpx.Request) -> httpx.Response:
        seen["path"] = request.url.path
        return httpx.Response(201, json={"number": 1, "title": "test"})

    client = httpx.AsyncClient(
        base_url="https://api.github.com", transport=httpx.MockTransport(handle)
    )
    definition, handler = build_github_issue_create_tool(client, "acme/test-repo")

    assert definition.permission.level == "write"
    assert definition.permission.requires_approval is True

    result = await handler({"title": "found a bug"})

    assert seen["path"] == "/repos/acme/test-repo/issues"
    assert result == {"issue": {"number": 1, "title": "test"}}
