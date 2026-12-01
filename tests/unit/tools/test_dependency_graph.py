from __future__ import annotations

from agentforge.core.models import ToolDefinition, ToolPermission
from agentforge.tools.dependency_graph import build_dependency_graph


def _definition(
    name: str, *, input_schema: dict[str, object], output_schema: dict[str, object] | None = None
) -> ToolDefinition:
    return ToolDefinition(
        name=name,
        description=name,
        source_kind="python_function",
        input_schema=input_schema,
        output_schema=output_schema,
        permission=ToolPermission(level="read_only"),
    )


def test_matches_output_to_input_by_exact_field_name_and_type() -> None:
    producer = _definition(
        "github_commit_get",
        input_schema={"type": "object", "properties": {"ref": {"type": "string"}}},
        output_schema={"type": "object", "properties": {"sha": {"type": "string"}}},
    )
    consumer = _definition(
        "source_code_search",
        input_schema={"type": "object", "properties": {"sha": {"type": "string"}}},
    )

    edges = build_dependency_graph([producer, consumer])

    assert len(edges) == 1
    edge = edges[0]
    assert edge.producer_tool == "github_commit_get"
    assert edge.producer_field == "sha"
    assert edge.consumer_tool == "source_code_search"
    assert edge.consumer_field == "sha"
    assert edge.json_type == "string"


def test_matches_known_aliases_like_commit_sha_to_sha() -> None:
    producer = _definition(
        "github_commit_get",
        input_schema={"type": "object", "properties": {}},
        output_schema={"type": "object", "properties": {"commit_sha": {"type": "string"}}},
    )
    consumer = _definition(
        "database_lookup",
        input_schema={"type": "object", "properties": {"sha": {"type": "string"}}},
    )

    edges = build_dependency_graph([producer, consumer])
    assert len(edges) == 1


def test_does_not_match_fields_with_different_types() -> None:
    producer = _definition(
        "tool_a",
        input_schema={"type": "object", "properties": {}},
        output_schema={"type": "object", "properties": {"id": {"type": "integer"}}},
    )
    consumer = _definition(
        "tool_b",
        input_schema={"type": "object", "properties": {"id": {"type": "string"}}},
    )

    assert build_dependency_graph([producer, consumer]) == []


def test_never_matches_a_tool_against_itself() -> None:
    tool = _definition(
        "self_referential",
        input_schema={"type": "object", "properties": {"id": {"type": "string"}}},
        output_schema={"type": "object", "properties": {"id": {"type": "string"}}},
    )
    assert build_dependency_graph([tool]) == []


def test_producer_with_no_output_schema_contributes_no_edges() -> None:
    producer = _definition("no_output", input_schema={"type": "object", "properties": {}})
    consumer = _definition(
        "consumer", input_schema={"type": "object", "properties": {"id": {"type": "string"}}}
    )
    assert build_dependency_graph([producer, consumer]) == []
