from __future__ import annotations

import httpx
import pytest

from agentforge.core.errors import ToolRateLimitError
from agentforge.tools.adapters.rest_api import RestApiParam, build_rest_api_tool


def _client(handler: httpx.MockTransport) -> httpx.AsyncClient:
    return httpx.AsyncClient(base_url="https://api.example.com", transport=handler)


@pytest.mark.asyncio
async def test_substitutes_path_params_and_passes_query_params() -> None:
    seen: dict[str, object] = {}

    def handle(request: httpx.Request) -> httpx.Response:
        seen["path"] = request.url.path
        seen["query"] = dict(request.url.params)
        return httpx.Response(200, json={"ok": True})

    _, handler = build_rest_api_tool(
        name="get_item",
        description="test",
        method="GET",
        url_template="/items/{item_id}",
        params=[
            RestApiParam(name="item_id", location="path", json_type="string"),
            RestApiParam(name="verbose", location="query", json_type="boolean", required=False),
        ],
        client=_client(httpx.MockTransport(handle)),
    )

    output = await handler({"item_id": "42", "verbose": True})
    assert output == {"ok": True}
    assert seen["path"] == "/items/42"
    assert seen["query"] == {"verbose": "true"}


@pytest.mark.asyncio
async def test_429_raises_a_retryable_rate_limit_error_with_retry_after() -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, headers={"retry-after": "1.5"}, json={"message": "slow down"})

    _, handler = build_rest_api_tool(
        name="rate_limited_tool",
        description="test",
        method="GET",
        url_template="/thing",
        params=[],
        client=_client(httpx.MockTransport(handle)),
    )

    with pytest.raises(ToolRateLimitError) as exc_info:
        await handler({})
    assert exc_info.value.retry_after_seconds == 1.5


@pytest.mark.asyncio
async def test_404_raises_a_plain_runtime_error() -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, json={"message": "not found"})

    _, handler = build_rest_api_tool(
        name="missing_tool",
        description="test",
        method="GET",
        url_template="/missing",
        params=[],
        client=_client(httpx.MockTransport(handle)),
    )

    with pytest.raises(RuntimeError):
        await handler({})


def test_allowed_hosts_are_derived_from_the_client_base_url() -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={})

    definition, _ = build_rest_api_tool(
        name="t",
        description="test",
        method="GET",
        url_template="/x",
        params=[],
        client=_client(httpx.MockTransport(handle)),
    )
    assert definition.permission.allowed_hosts == ["api.example.com"]
    assert definition.permission.network_access == "allow_list"
