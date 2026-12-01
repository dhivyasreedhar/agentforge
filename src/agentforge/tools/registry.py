"""The universal tool registry: one place a developer registers a tool (of any
`ToolSourceKind`) and the executor looks it up. See `docs/TOOLS.md` for how to add a
new tool without touching `executor.py`.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from agentforge.core.errors import ToolNotFoundError
from agentforge.core.models import ToolDefinition, ToolSourceKind

ToolHandler = Callable[[dict[str, Any]], Awaitable[dict[str, Any]]]
"""A tool's actual execution logic: takes validated arguments, returns a raw output
dict (validated against `output_schema`, if any, by the executor — not the handler).
"""


@dataclass(frozen=True)
class RegisteredTool:
    definition: ToolDefinition
    handler: ToolHandler


class ToolRegistry:
    def __init__(self) -> None:
        self._tools: dict[str, RegisteredTool] = {}

    def register(self, definition: ToolDefinition, handler: ToolHandler) -> None:
        """Registering twice under the same name replaces the prior registration —
        useful for tests swapping in a fake handler for an otherwise-real definition.
        """

        self._tools[definition.name] = RegisteredTool(definition=definition, handler=handler)

    def get(self, name: str) -> RegisteredTool:
        tool = self._tools.get(name)
        if tool is None:
            raise ToolNotFoundError(f"no tool registered under {name!r}")
        return tool

    def list_definitions(self) -> list[ToolDefinition]:
        return [tool.definition for tool in self._tools.values()]

    def discover(
        self,
        *,
        query: str | None = None,
        tags: list[str] | None = None,
        source_kind: ToolSourceKind | None = None,
    ) -> list[ToolDefinition]:
        """Deterministic keyword/tag/kind matching — never LLM-based. `query` matches
        if any of its whitespace-split, lowercased tokens appears as a substring of
        the tool's name or description.
        """

        results = self.list_definitions()
        if source_kind is not None:
            results = [d for d in results if d.source_kind == source_kind]
        if tags:
            wanted = set(tags)
            results = [d for d in results if wanted.issubset(set(d.tags))]
        if query:
            tokens = query.lower().split()
            results = [
                d
                for d in results
                if any(
                    token in d.name.lower() or token in d.description.lower() for token in tokens
                )
            ]
        return results
