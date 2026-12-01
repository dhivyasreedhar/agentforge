from __future__ import annotations

from typing import Any

import pytest

from agentforge.core.errors import ToolNotFoundError
from agentforge.core.models import ToolDefinition, ToolPermission
from agentforge.tools.registry import ToolRegistry


def _definition(
    name: str, *, description: str = "", tags: list[str] | None = None
) -> ToolDefinition:
    return ToolDefinition(
        name=name,
        description=description or name,
        source_kind="python_function",
        input_schema={"type": "object", "properties": {}},
        permission=ToolPermission(level="read_only"),
        tags=tags or [],
    )


async def _noop(arguments: dict[str, Any]) -> dict[str, Any]:
    return {}


def test_get_unknown_tool_raises_not_found() -> None:
    registry = ToolRegistry()
    with pytest.raises(ToolNotFoundError):
        registry.get("missing")


def test_register_and_get_roundtrip() -> None:
    registry = ToolRegistry()
    definition = _definition("alpha")
    registry.register(definition, _noop)

    registered = registry.get("alpha")
    assert registered.definition == definition
    assert registered.handler is _noop


def test_registering_same_name_twice_replaces_the_prior_registration() -> None:
    registry = ToolRegistry()
    registry.register(_definition("alpha", description="v1"), _noop)

    async def other(arguments: dict[str, Any]) -> dict[str, Any]:
        return {"v": 2}

    registry.register(_definition("alpha", description="v2"), other)

    registered = registry.get("alpha")
    assert registered.definition.description == "v2"
    assert registered.handler is other


def test_discover_by_query_matches_name_or_description() -> None:
    registry = ToolRegistry()
    registry.register(_definition("github_issue_list", description="List GitHub issues"), _noop)
    registry.register(_definition("log_query", description="Query local logs"), _noop)

    results = registry.discover(query="github")
    assert [d.name for d in results] == ["github_issue_list"]

    results = registry.discover(query="logs")
    assert [d.name for d in results] == ["log_query"]


def test_discover_by_tags_requires_all_given_tags() -> None:
    registry = ToolRegistry()
    registry.register(_definition("a", tags=["github", "search"]), _noop)
    registry.register(_definition("b", tags=["github"]), _noop)

    results = registry.discover(tags=["github", "search"])
    assert [d.name for d in results] == ["a"]


def test_discover_by_source_kind() -> None:
    registry = ToolRegistry()
    registry.register(_definition("py_tool"), _noop)

    assert [d.name for d in registry.discover(source_kind="python_function")] == ["py_tool"]
    assert registry.discover(source_kind="rest_api") == []
