from __future__ import annotations

import httpx
import pytest

from agentforge.integrations.otel_demo.metric_query import build_query_metrics_tool


def _client(handle: object) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        base_url="http://prometheus.local:9090", transport=httpx.MockTransport(handle)
    )


@pytest.mark.asyncio
async def test_instant_query_hits_query_endpoint() -> None:
    seen: dict[str, object] = {}

    def handle(request: httpx.Request) -> httpx.Response:
        seen["path"] = request.url.path
        seen["query"] = dict(request.url.params)
        return httpx.Response(
            200, json={"status": "success", "data": {"result": [{"value": [0, "1"]}]}}
        )

    _, handler = build_query_metrics_tool(_client(handle))
    result = await handler({"promql": 'up{job="cart"}'})

    assert seen["path"] == "/api/v1/query"
    assert seen["query"] == {"query": 'up{job="cart"}'}
    assert result == {"status": "success", "result": [{"value": [0, "1"]}]}


@pytest.mark.asyncio
async def test_range_query_used_when_start_and_end_given() -> None:
    seen: dict[str, object] = {}

    def handle(request: httpx.Request) -> httpx.Response:
        seen["path"] = request.url.path
        return httpx.Response(200, json={"status": "success", "data": {"result": []}})

    _, handler = build_query_metrics_tool(_client(handle))
    await handler({"promql": "up", "start": "0", "end": "60"})

    assert seen["path"] == "/api/v1/query_range"
