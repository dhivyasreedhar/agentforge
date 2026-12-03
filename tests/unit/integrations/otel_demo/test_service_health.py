from __future__ import annotations

import httpx
import pytest

from agentforge.integrations.otel_demo.service_health import build_service_health_tool


@pytest.mark.asyncio
async def test_get_service_health_runs_three_promql_queries() -> None:
    queries: list[str] = []

    def handle(request: httpx.Request) -> httpx.Response:
        queries.append(dict(request.url.params)["query"])
        return httpx.Response(200, json={"data": {"result": []}})

    client = httpx.AsyncClient(
        base_url="http://prometheus.local:9090", transport=httpx.MockTransport(handle)
    )
    _, handler = build_service_health_tool(client)

    result = await handler({"service": "cart"})

    assert len(queries) == 3
    assert all('service_name="cart"' in q for q in queries)
    assert result["service"] == "cart"
    assert result["request_rate"] == []
