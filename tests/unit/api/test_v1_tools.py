from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import pytest
from fastapi.testclient import TestClient

from agentforge.api.app import create_app
from agentforge.core.errors import ToolNotFoundError
from agentforge.core.models import ToolDefinition, ToolInvocation, ToolPermission, ToolResult
from tests.unit.api._builders import AUTH_HEADERS, override_settings

_DEFINITION = ToolDefinition(
    name="echo",
    description="echoes its input",
    source_kind="python_function",
    input_schema={"type": "object", "properties": {}},
    permission=ToolPermission(level="read_only", requires_approval=False),
)


class _FakeRegistryHandle:
    def __init__(self, definition: ToolDefinition) -> None:
        self.definition = definition


class _FakeRegistry:
    def __init__(self, definitions: list[ToolDefinition]) -> None:
        self._definitions = {d.name: d for d in definitions}

    def list_definitions(self) -> list[ToolDefinition]:
        return list(self._definitions.values())

    def get(self, name: str) -> _FakeRegistryHandle:
        try:
            return _FakeRegistryHandle(self._definitions[name])
        except KeyError:
            raise ToolNotFoundError(f"no tool {name!r}") from None


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> TestClient:
    @asynccontextmanager
    async def fake_default_registry(settings: object) -> AsyncIterator[_FakeRegistry]:
        yield _FakeRegistry([_DEFINITION])

    monkeypatch.setattr("agentforge.api.v1.tools._default_registry", fake_default_registry)

    async def fake_execute(self: object, invocation: ToolInvocation) -> ToolResult:
        return ToolResult(
            invocation_id=invocation.invocation_id,
            tool_name=invocation.tool_name,
            ok=True,
            output={"echoed": invocation.arguments},
            latency_seconds=0.001,
        )

    monkeypatch.setattr("agentforge.tools.executor.ToolExecutor.execute", fake_execute)

    app = create_app()
    override_settings(app)
    return TestClient(app)


def test_list_tools(client: TestClient) -> None:
    response = client.get("/v1/tools", headers=AUTH_HEADERS)
    assert response.status_code == 200
    body = response.json()
    assert len(body) == 1
    assert body[0]["name"] == "echo"


def test_get_tool_found(client: TestClient) -> None:
    response = client.get("/v1/tools/echo", headers=AUTH_HEADERS)
    assert response.status_code == 200
    assert response.json()["name"] == "echo"


def test_get_tool_404s_when_missing(client: TestClient) -> None:
    response = client.get("/v1/tools/not-a-real-tool", headers=AUTH_HEADERS)
    assert response.status_code == 404


def test_invoke_tool_404s_when_missing(client: TestClient) -> None:
    response = client.post("/v1/tools/not-a-real-tool/invoke", json={}, headers=AUTH_HEADERS)
    assert response.status_code == 404


def test_invoke_tool_executes_and_returns_result_and_traces(client: TestClient) -> None:
    response = client.post(
        "/v1/tools/echo/invoke", json={"arguments": {"x": 1}}, headers=AUTH_HEADERS
    )
    assert response.status_code == 200
    body = response.json()
    assert body["result"]["ok"] is True
    assert body["traces"] == []
