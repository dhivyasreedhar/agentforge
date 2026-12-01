"""A deterministic tool dependency graph: which tools' output fields could feed which
other tools' input fields, decided by matching JSON Schema field name + declared type.

This is explicitly *not* LLM or embedding semantic similarity — "semantic" here means
"the field names and types line up" (e.g. a `commit_sha: string` output field is
considered compatible with a `sha: string` input field only because both are typed
`string`, never because an embedding judged them similar). Stated plainly so nobody
mistakes this for a learned matcher.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from agentforge.core.models import ToolDefinition

# Field names considered aliases of one another for matching purposes — a small, fixed
# list, not a learned synonym table. Extend this list, don't add fuzzy matching, when a
# new real integration needs another alias.
_FIELD_ALIASES: dict[str, set[str]] = {
    "sha": {"sha", "commit_sha", "commit"},
    "id": {"id", "identifier"},
    "repo": {"repo", "repository", "repo_name"},
    "owner": {"owner", "org", "organization"},
}


@dataclass(frozen=True)
class FieldEdge:
    """One candidate output-to-input compatibility between two registered tools."""

    producer_tool: str
    producer_field: str
    consumer_tool: str
    consumer_field: str
    json_type: str


def build_dependency_graph(definitions: list[ToolDefinition]) -> list[FieldEdge]:
    """Every (producer output field, consumer input field) pair across `definitions`
    whose names match (exactly, or via `_FIELD_ALIASES`) and whose declared JSON types
    agree. A tool is never matched against itself.
    """

    edges: list[FieldEdge] = []
    for producer in definitions:
        if producer.output_schema is None:
            continue
        producer_fields = _top_level_fields(producer.output_schema)
        for consumer in definitions:
            if consumer.name == producer.name:
                continue
            consumer_fields = _top_level_fields(consumer.input_schema)
            for p_name, p_type in producer_fields.items():
                for c_name, c_type in consumer_fields.items():
                    if p_type == c_type and _names_compatible(p_name, c_name):
                        edges.append(
                            FieldEdge(
                                producer_tool=producer.name,
                                producer_field=p_name,
                                consumer_tool=consumer.name,
                                consumer_field=c_name,
                                json_type=p_type,
                            )
                        )
    return edges


def _top_level_fields(schema: dict[str, Any]) -> dict[str, str]:
    properties = schema.get("properties", {})
    if not isinstance(properties, dict):
        return {}
    fields: dict[str, str] = {}
    for name, spec in properties.items():
        if isinstance(spec, dict) and isinstance(spec.get("type"), str):
            fields[name] = spec["type"]
    return fields


def _names_compatible(a: str, b: str) -> bool:
    if a == b:
        return True
    return any(a in group and b in group for group in _FIELD_ALIASES.values())
