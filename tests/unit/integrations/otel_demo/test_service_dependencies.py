from __future__ import annotations

import httpx
import pytest

from agentforge.integrations.otel_demo.service_dependencies import build_service_dependencies_tool


@pytest.mark.asyncio
async def test_get_service_dependencies_unwraps_data() -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/jaeger/ui/api/dependencies"
        return httpx.Response(200, json={"data": [{"parent": "frontend", "child": "cart"}]})

    client = httpx.AsyncClient(
        base_url="http://jaeger.local:16686", transport=httpx.MockTransport(handle)
    )
    _, handler = build_service_dependencies_tool(client)

    result = await handler({})

    assert result == {"dependencies": [{"parent": "frontend", "child": "cart"}]}
