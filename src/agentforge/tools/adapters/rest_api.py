"""A config-driven generic JSON REST call tool. Not a new HTTP client — reuses an
injected `httpx.AsyncClient` (same inject-for-tests, real-client-in-production
pattern as `ingestion.connectors.github_api.GitHubApiConnector`). The OpenAPI adapter
builds one of these per operation; a one-off REST tool can also be built directly.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Literal
from urllib.parse import urlparse

import httpx

from agentforge.core.errors import ToolRateLimitError
from agentforge.core.models import ToolDefinition, ToolPermission
from agentforge.tools.registry import ToolHandler

ParamLocation = Literal["path", "query", "json"]


@dataclass(frozen=True)
class RestApiParam:
    name: str
    location: ParamLocation
    json_type: str = "string"
    required: bool = True


def build_rest_api_tool(
    *,
    name: str,
    description: str,
    method: str,
    url_template: str,
    params: list[RestApiParam],
    client: httpx.AsyncClient,
    output_schema: dict[str, Any] | None = None,
    permission: ToolPermission | None = None,
    idempotent: bool = False,
    timeout_seconds: float = 30.0,
    max_retries: int = 2,
    tags: list[str] | None = None,
    response_transform: Callable[[httpx.Response], dict[str, Any]] | None = None,
) -> tuple[ToolDefinition, ToolHandler]:
    properties: dict[str, Any] = {}
    required: list[str] = []
    for param in params:
        properties[param.name] = {"type": param.json_type}
        if param.required:
            required.append(param.name)
    input_schema = {"type": "object", "properties": properties, "required": required}

    host = urlparse(str(client.base_url) or url_template).hostname
    resolved_permission = permission or ToolPermission(
        level="read_only",
        network_access="allow_list",
        allowed_hosts=[host] if host else [],
    )

    definition = ToolDefinition(
        name=name,
        description=description,
        source_kind="rest_api",
        input_schema=input_schema,
        output_schema=output_schema,
        permission=resolved_permission,
        idempotent=idempotent,
        timeout_seconds=timeout_seconds,
        max_retries=max_retries,
        tags=list(tags) if tags else [],
    )

    async def handler(arguments: dict[str, Any]) -> dict[str, Any]:
        path_args = {
            p.name: arguments[p.name]
            for p in params
            if p.location == "path" and p.name in arguments
        }
        query_args = {
            p.name: arguments[p.name]
            for p in params
            if p.location == "query" and p.name in arguments
        }
        json_args = {
            p.name: arguments[p.name]
            for p in params
            if p.location == "json" and p.name in arguments
        }
        url = url_template.format(**path_args)

        try:
            response = await client.request(
                method, url, params=query_args or None, json=json_args or None
            )
        except httpx.TransportError as exc:
            raise RuntimeError(f"network error calling {method} {url}: {exc}") from exc

        if response.status_code == 429 or (
            response.status_code == 403 and response.headers.get("x-ratelimit-remaining") == "0"
        ):
            retry_after_header = response.headers.get("retry-after")
            retry_after = float(retry_after_header) if retry_after_header else None
            raise ToolRateLimitError(
                f"rate limited calling {method} {url}", retry_after_seconds=retry_after
            )
        if response.status_code >= 400:
            raise RuntimeError(
                f"HTTP {response.status_code} calling {method} {url}: {response.text[:500]}"
            )

        if response_transform is not None:
            return response_transform(response)
        data: Any = response.json()
        return data if isinstance(data, dict) else {"result": data}

    return definition, handler
