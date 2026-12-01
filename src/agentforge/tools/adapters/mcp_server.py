"""Real MCP client adapter, via the official `mcp` Python SDK's stdio transport.
Connects to a genuine local MCP server subprocess, lists its tools, and registers one
AgentForge tool per MCP tool — each call opens a fresh stdio session (the simplest
correct behavior for a subprocess transport; a persistent session is future work once
a long-lived MCP server is actually used in production).
"""

from __future__ import annotations

from typing import Any

from mcp import ClientSession, types
from mcp.client.stdio import StdioServerParameters, stdio_client

from agentforge.core.models import ToolDefinition, ToolPermission
from agentforge.tools.registry import ToolHandler


async def discover_mcp_tools(
    server: StdioServerParameters,
    *,
    permission: ToolPermission | None = None,
    timeout_seconds: float = 30.0,
    max_retries: int = 1,
    tags: list[str] | None = None,
) -> list[tuple[ToolDefinition, ToolHandler]]:
    async with stdio_client(server) as (read, write), ClientSession(read, write) as session:
        await session.initialize()
        listing = await session.list_tools()

    results: list[tuple[ToolDefinition, ToolHandler]] = []
    for tool in listing.tools:
        definition = ToolDefinition(
            name=f"mcp_{tool.name}",
            description=tool.description or f"MCP tool {tool.name!r}",
            source_kind="mcp_server",
            input_schema=tool.input_schema or {"type": "object", "properties": {}},
            output_schema=tool.output_schema,
            permission=permission or ToolPermission(level="read_only"),
            timeout_seconds=timeout_seconds,
            max_retries=max_retries,
            tags=[*(tags or []), "mcp"],
        )
        results.append((definition, _build_handler(server, tool.name)))
    return results


def _build_handler(server: StdioServerParameters, tool_name: str) -> ToolHandler:
    async def handler(arguments: dict[str, Any]) -> dict[str, Any]:
        async with stdio_client(server) as (read, write), ClientSession(read, write) as session:
            await session.initialize()
            result = await session.call_tool(tool_name, arguments)

        if result.is_error:
            raise RuntimeError(f"MCP tool {tool_name!r} returned an error: {_extract_text(result)}")
        if isinstance(result.structured_content, dict):
            return result.structured_content
        return {"content": _extract_text(result)}

    return handler


def _extract_text(result: types.CallToolResult) -> str:
    parts = [block.text for block in result.content if isinstance(block, types.TextContent)]
    return "\n".join(parts)
