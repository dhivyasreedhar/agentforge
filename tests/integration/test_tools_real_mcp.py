"""Exercises the MCP client adapter against a real, tiny local MCP server
(`tests/fixtures/mcp_server/fixture_server.py`), spawned as a genuine subprocess over
stdio — not a mock of the MCP protocol. Skipped by default (spawning a subprocess is
slow/flaky to depend on in a normal unit-test run); run explicitly with
`uv run pytest -m integration`.
"""

from __future__ import annotations

import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest
from mcp.client.stdio import StdioServerParameters

from agentforge.core.models import ToolInvocation
from agentforge.tools.adapters.mcp_server import discover_mcp_tools
from agentforge.tools.executor import ToolExecutor
from agentforge.tools.registry import ToolRegistry

FIXTURE_SERVER = Path(__file__).parent.parent / "fixtures" / "mcp_server" / "fixture_server.py"


def _server_params() -> StdioServerParameters:
    return StdioServerParameters(command=sys.executable, args=[str(FIXTURE_SERVER)])


@pytest.mark.integration
@pytest.mark.asyncio
async def test_discover_mcp_tools_lists_the_real_servers_tools() -> None:
    tools = await discover_mcp_tools(_server_params())
    names = {d.name for d, _ in tools}
    assert names == {"mcp_add", "mcp_echo"}


@pytest.mark.integration
@pytest.mark.asyncio
async def test_calling_an_mcp_tool_runs_over_a_real_stdio_connection() -> None:
    tools = await discover_mcp_tools(_server_params())
    registry = ToolRegistry()
    for definition, handler in tools:
        registry.register(definition, handler)
    executor = ToolExecutor(registry)

    result = await executor.execute(
        ToolInvocation(
            invocation_id="it-1",
            tool_name="mcp_add",
            arguments={"a": 2, "b": 3},
            requested_at=datetime.now(UTC),
        )
    )

    assert result.ok is True, result.error
    assert result.output == {"result": 5}


@pytest.mark.integration
@pytest.mark.asyncio
async def test_mcp_tool_input_schema_rejects_invalid_arguments_before_calling_the_server() -> None:
    tools = await discover_mcp_tools(_server_params())
    registry = ToolRegistry()
    for definition, handler in tools:
        registry.register(definition, handler)
    executor = ToolExecutor(registry)

    result = await executor.execute(
        ToolInvocation(
            invocation_id="it-2",
            tool_name="mcp_add",
            arguments={"a": "not a number", "b": 3},
            requested_at=datetime.now(UTC),
        )
    )

    assert result.ok is False
    assert result.error is not None
    assert result.error.code == "validation"
