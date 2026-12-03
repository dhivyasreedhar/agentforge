from __future__ import annotations

import httpx
import pytest

from agentforge.integrations.otel_demo.trace_query import (
    build_get_trace_tool,
    build_search_traces_tool,
)


def _client(handle: object) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        base_url="http://jaeger.local:16686", transport=httpx.MockTransport(handle)
    )


@pytest.mark.asyncio
async def test_search_traces_passes_service_and_limit_and_unwraps_data() -> None:
    seen: dict[str, object] = {}

    def handle(request: httpx.Request) -> httpx.Response:
        seen["path"] = request.url.path
        seen["params"] = dict(request.url.params)
        return httpx.Response(200, json={"data": [{"traceID": "abc"}]})

    _, handler = build_search_traces_tool(_client(handle))
    result = await handler({"service": "cart", "limit": 5})

    assert result == {"traces": [{"traceID": "abc"}]}
    assert seen["path"] == "/jaeger/ui/api/traces"
    assert seen["params"]["service"] == "cart"
    assert seen["params"]["limit"] == "5"


@pytest.mark.asyncio
async def test_get_trace_returns_none_when_no_data() -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"data": []})

    _, handler = build_get_trace_tool(_client(handle))
    result = await handler({"trace_id": "missing"})

    assert result == {"trace": None}
