from __future__ import annotations

import httpx
import pytest

from agentforge.integrations.otel_demo.log_query import build_query_logs_tool


def _client(handle: object) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        base_url="http://opensearch.local:9200", transport=httpx.MockTransport(handle)
    )


@pytest.mark.asyncio
async def test_query_logs_builds_bool_query_and_unwraps_hits() -> None:
    seen: dict[str, object] = {}

    def handle(request: httpx.Request) -> httpx.Response:
        seen["path"] = request.url.path
        return httpx.Response(
            200,
            json={
                "hits": {
                    "hits": [
                        {"_source": {"Body": "boom", "Resource": {"service": {"name": "cart"}}}}
                    ]
                }
            },
        )

    _, handler = build_query_logs_tool(_client(handle))
    result = await handler({"contains": "boom", "service": "cart"})

    assert seen["path"] == "/otel-logs-*/_search"
    assert result == {"matches": [{"Body": "boom", "Resource": {"service": {"name": "cart"}}}]}


@pytest.mark.asyncio
async def test_query_logs_with_no_filters_uses_match_all() -> None:
    seen: dict[str, object] = {}

    def handle(request: httpx.Request) -> httpx.Response:
        seen["content"] = request.content
        return httpx.Response(200, json={"hits": {"hits": []}})

    _, handler = build_query_logs_tool(_client(handle))
    await handler({})

    assert b"match_all" in seen["content"]
