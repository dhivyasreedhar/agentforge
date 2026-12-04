"""`search_traces` / `get_trace` against the real OTel Demo's Jaeger v2 instance
(the demo's documented trace backend — see `docs/DATA_SOURCES.md`). Jaeger v2's
`jaeger_query` extension (confirmed from `src/jaeger/config.yml` in the pinned
upstream checkout) serves its HTTP query API under `base_path: /jaeger/ui`, keeping
the classic Jaeger v1 API shape (`/api/traces`, `/api/traces/{traceID}`) underneath
that prefix. This exact path was later confirmed against a real running instance —
`service_dependencies.py`'s `/dependencies` endpoint lives under the same
`/jaeger/ui/api` base and was live-verified there.

The `client` passed to each builder is a shared `httpx.AsyncClient` built once by
`otel_demo_clients.build_jaeger_client` and torn down by whoever built it (same
lifecycle convention as `integrations.github_common.build_github_client`) — these
builders never construct their own client.
"""

from __future__ import annotations

from typing import Any

import httpx
from pydantic import BaseModel

from agentforge.core.models import ToolDefinition, ToolPermission
from agentforge.tools.adapters.python_function import build_python_function_tool
from agentforge.tools.registry import ToolHandler

_API_BASE = "/jaeger/ui/api"


class SearchTracesOutput(BaseModel):
    """Real top-level shape of `search_traces`'s output — declared so the planner
    can see the real key (`traces`, plural) and build a correct `$ref` path into
    it instead of guessing (a real, observed failure was the model guessing
    `data` — Jaeger's own raw envelope key — instead of this tool's actual
    `traces` key). Each trace's own fields (e.g. its real id is `traceID`,
    Jaeger's camelCase convention) are left as `dict[str, Any]`, not modeled
    field-by-field — that's Jaeger's own large, variable schema, not this tool's.
    """

    traces: list[dict[str, Any]]


class GetTraceOutput(BaseModel):
    """Real top-level shape of `get_trace`'s output — the key is singular
    (`trace`), not `traces` like `search_traces`; `None` when the id wasn't found.
    """

    trace: dict[str, Any] | None


def _permission(client: httpx.AsyncClient) -> ToolPermission:
    host = client.base_url.host
    return ToolPermission(
        level="read_only", network_access="allow_list", allowed_hosts=[host] if host else []
    )


def build_search_traces_tool(client: httpx.AsyncClient) -> tuple[ToolDefinition, ToolHandler]:
    async def search_traces(
        service: str, operation: str | None = None, lookback_minutes: int = 60, limit: int = 20
    ) -> dict[str, Any]:
        params: dict[str, Any] = {
            "service": service,
            "limit": limit,
            "lookback": f"{lookback_minutes}m",
        }
        if operation is not None:
            params["operation"] = operation
        response = await client.get(f"{_API_BASE}/traces", params=params)
        response.raise_for_status()
        return {"traces": response.json().get("data", [])}

    return build_python_function_tool(
        search_traces,
        name="search_traces",
        description="Search Jaeger traces for a service, optionally filtered by operation.",
        permission=_permission(client),
        output_model=SearchTracesOutput,
        timeout_seconds=15.0,
        tags=["otel_demo", "traces"],
    )


def build_get_trace_tool(client: httpx.AsyncClient) -> tuple[ToolDefinition, ToolHandler]:
    async def get_trace(trace_id: str) -> dict[str, Any]:
        response = await client.get(f"{_API_BASE}/traces/{trace_id}")
        response.raise_for_status()
        data = response.json().get("data", [])
        return {"trace": data[0] if data else None}

    return build_python_function_tool(
        get_trace,
        name="get_trace",
        description="Fetch one Jaeger trace by its trace ID.",
        permission=_permission(client),
        output_model=GetTraceOutput,
        idempotent=True,
        timeout_seconds=15.0,
        tags=["otel_demo", "traces"],
    )
