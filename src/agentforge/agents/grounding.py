"""Resolves `{"$ref": "step:<step_id>.output.<path>"}` markers in a `PlanStep`'s
`tool_arguments` against prior steps' real recorded outputs (`AgentState.
step_results`) — the same explicit, anti-fabrication `$ref` convention the tool
execution framework's `tools.executor` uses for invocation outputs, independently
implemented here (not imported) since `agents` must not depend on `tools`'s
concrete module. A literal
value — even one that merely looks like a plausible id — is never reinterpreted as a
reference; only an explicit `$ref` marker that resolves to a real, already-recorded
step output is ever treated as grounded.
"""

from __future__ import annotations

from typing import Any

from agentforge.core.errors import GroundingViolationError

_REF_PREFIX = "step:"


def resolve_arguments(
    arguments: dict[str, Any], step_results: dict[str, dict[str, Any]]
) -> dict[str, Any]:
    return {key: _resolve_value(value, step_results) for key, value in arguments.items()}


def _resolve_value(value: Any, step_results: dict[str, dict[str, Any]]) -> Any:
    if isinstance(value, dict) and set(value.keys()) == {"$ref"} and isinstance(value["$ref"], str):
        return _resolve_ref(value["$ref"], step_results)
    if isinstance(value, dict):
        return {k: _resolve_value(v, step_results) for k, v in value.items()}
    if isinstance(value, list):
        return [_resolve_value(v, step_results) for v in value]
    return value


def _resolve_ref(ref: str, step_results: dict[str, dict[str, Any]]) -> Any:
    if not ref.startswith(_REF_PREFIX):
        raise GroundingViolationError(f"malformed $ref (must start with {_REF_PREFIX!r}): {ref!r}")
    rest = ref[len(_REF_PREFIX) :]
    step_id, _, path = rest.partition(".")
    if not step_id or step_id not in step_results:
        raise GroundingViolationError(
            f"$ref {ref!r} does not resolve to any recorded step output — a step's "
            "output may only be referenced after it has actually run"
        )
    path_parts = path.split(".") if path else []
    if not path_parts or path_parts[0] != "output":
        raise GroundingViolationError(f"$ref {ref!r} must reference a path under 'output'")

    node: Any = step_results[step_id]
    for part in path_parts[1:]:
        if isinstance(node, list):
            if not part.isdigit() or int(part) >= len(node):
                raise GroundingViolationError(
                    f"$ref {ref!r}: index {part!r} was not found in step {step_id!r}'s output"
                )
            node = node[int(part)]
        elif isinstance(node, dict):
            if part not in node:
                raise GroundingViolationError(
                    f"$ref {ref!r}: field {part!r} was not found in step {step_id!r}'s output"
                )
            node = node[part]
        else:
            raise GroundingViolationError(
                f"$ref {ref!r}: cannot navigate into a non-container value at {part!r}"
            )
    return node
