"""Shared test-only fakes for the `agents` package — deterministic, no network, no
real tools/models. Never shipped as real implementations.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable

from agentforge.core.models import (
    ToolDefinition,
    ToolInvocation,
    ToolPermission,
    ToolResult,
    ToolSourceKind,
)

ToolHandler = Callable[[ToolInvocation], Awaitable[ToolResult]]


def make_tool_definition(
    name: str, *, requires_approval: bool = False, tags: list[str] | None = None
) -> ToolDefinition:
    return ToolDefinition(
        name=name,
        description=f"fake tool {name}",
        source_kind="python_function",
        input_schema={"type": "object", "properties": {}},
        permission=ToolPermission(
            level="write" if requires_approval else "read_only",
            requires_approval=requires_approval,
        ),
        tags=tags or [],
    )


class FakeToolCatalog:
    def __init__(self, definitions: list[ToolDefinition]) -> None:
        self._definitions = definitions

    def list_definitions(self) -> list[ToolDefinition]:
        return list(self._definitions)

    def discover(
        self,
        *,
        query: str | None = None,
        tags: list[str] | None = None,
        source_kind: ToolSourceKind | None = None,
    ) -> list[ToolDefinition]:
        return self.list_definitions()


class FakeToolExecutor:
    """Dispatches by `tool_name` to a configured handler (default: a canned
    success), and records every invocation for call-count/ordering assertions.
    """

    def __init__(self, handlers: dict[str, ToolHandler] | None = None) -> None:
        self._handlers = handlers or {}
        self.calls: list[ToolInvocation] = []

    async def execute(self, invocation: ToolInvocation) -> ToolResult:
        self.calls.append(invocation)
        handler = self._handlers.get(invocation.tool_name)
        if handler is not None:
            return await handler(invocation)
        return ToolResult(
            invocation_id=invocation.invocation_id,
            tool_name=invocation.tool_name,
            ok=True,
            output={"ok": True},
            latency_seconds=0.001,
        )

    async def invoke_many(self, invocations: list[ToolInvocation]) -> dict[str, ToolResult]:
        results = await asyncio.gather(*(self.execute(inv) for inv in invocations))
        return dict(zip((inv.invocation_id for inv in invocations), results, strict=True))
