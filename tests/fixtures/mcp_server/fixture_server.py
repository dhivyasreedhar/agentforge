"""A real, tiny local MCP server, used only by
`tests/integration/test_tools_real_mcp.py` to exercise AgentForge's MCP client
adapter over a genuine stdio connection — not a mock of the MCP protocol.

Run directly (`python fixture_server.py`), never imported — the test spawns it as a
subprocess via `mcp.client.stdio.StdioServerParameters`.
"""

from __future__ import annotations

from mcp.server.mcpserver import MCPServer

server = MCPServer("agentforge-fixture")


@server.tool()
def add(a: int, b: int) -> int:
    """Add two integers."""
    return a + b


@server.tool()
def echo(text: str) -> str:
    """Echo the given text back unchanged."""
    return text


if __name__ == "__main__":
    server.run()
