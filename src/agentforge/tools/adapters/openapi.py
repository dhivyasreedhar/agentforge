"""Parses an OpenAPI 3.x document into one registered tool per operation, built on
top of `rest_api.build_rest_api_tool`. Only `path`/`query` parameters are supported
(no request bodies, headers, or cookies this phase) — enough for genuinely read-only
GET operations, which is deliberately all `include_methods` allows by default, since
write operations need the permission/approval machinery wired in explicitly by the
caller rather than auto-registered as safe.
"""

from __future__ import annotations

import re
from typing import Any

import httpx

from agentforge.core.models import ToolDefinition, ToolPermission
from agentforge.tools.adapters.rest_api import RestApiParam, build_rest_api_tool
from agentforge.tools.registry import ToolHandler


def build_tools_from_openapi(
    spec: dict[str, Any],
    *,
    client: httpx.AsyncClient,
    base_url: str | None = None,
    include_methods: frozenset[str] = frozenset({"get"}),
    permission: ToolPermission | None = None,
    timeout_seconds: float = 30.0,
    max_retries: int = 2,
    tags: list[str] | None = None,
) -> list[tuple[ToolDefinition, ToolHandler]]:
    servers = spec.get("servers", [])
    resolved_base = base_url if base_url is not None else (servers[0]["url"] if servers else "")

    results: list[tuple[ToolDefinition, ToolHandler]] = []
    for path, path_item in spec.get("paths", {}).items():
        if not isinstance(path_item, dict):
            continue
        for method, operation in path_item.items():
            if method.lower() not in include_methods or not isinstance(operation, dict):
                continue
            operation_id = operation.get("operationId") or f"{method}_{path}"
            name = _sanitize_tool_name(operation_id)
            description = (
                operation.get("summary")
                or operation.get("description")
                or f"{method.upper()} {path}"
            )
            params: list[RestApiParam] = []
            for param in operation.get("parameters", []):
                location = param.get("in")
                if location not in ("path", "query"):
                    continue
                schema = param.get("schema", {}) or {}
                params.append(
                    RestApiParam(
                        name=param["name"],
                        location=location,
                        json_type=schema.get("type", "string"),
                        required=bool(param.get("required", False)),
                    )
                )
            url_template = resolved_base.rstrip("/") + path
            definition, handler = build_rest_api_tool(
                name=name,
                description=description,
                method=method.upper(),
                url_template=url_template,
                params=params,
                client=client,
                permission=permission,
                timeout_seconds=timeout_seconds,
                max_retries=max_retries,
                tags=[*(tags or []), "openapi"],
            )
            results.append((definition, handler))
    return results


_CAMEL_BOUNDARY = re.compile(r"(?<!^)(?=[A-Z])")


def _sanitize_tool_name(operation_id: str) -> str:
    """`findPetsByStatus` -> `find_pets_by_status` — operationIds are conventionally
    camelCase; splitting on case boundaries keeps generated tool names readable.
    """

    spaced = _CAMEL_BOUNDARY.sub("_", operation_id)
    return re.sub(r"[^a-zA-Z0-9_]+", "_", spaced).strip("_").lower()
