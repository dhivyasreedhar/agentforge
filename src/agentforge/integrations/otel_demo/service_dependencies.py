"""`get_service_dependencies` — the service dependency graph derived from Jaeger's
real trace data (its `/api/dependencies` endpoint, same `base_path` caveat as
`trace_query.py`). Returns the graph Jaeger itself computed from ingested spans —
this tool never infers dependencies itself.
"""

from __future__ import annotations

import time
from typing import Any

import httpx
from pydantic import BaseModel

from agentforge.core.models import ToolDefinition, ToolPermission
from agentforge.tools.adapters.python_function import build_python_function_tool
from agentforge.tools.registry import ToolHandler

_API_BASE = "/jaeger/ui/api"


class ServiceDependenciesOutput(BaseModel):
    """Real top-level shape of `get_service_dependencies`'s output, declared so
    the planner can build a correct `$ref` path into it instead of guessing.
    """

    dependencies: list[dict[str, Any]]


def build_service_dependencies_tool(
    client: httpx.AsyncClient,
) -> tuple[ToolDefinition, ToolHandler]:
    host = client.base_url.host

    async def get_service_dependencies(lookback_minutes: int = 60) -> dict[str, Any]:
        # Confirmed against a real running instance (live verification):
        # unlike /traces, this endpoint takes endTs (epoch milliseconds) + lookback
        # in milliseconds — a "60m"-style duration string here is a 400, not a
        # degraded-but-valid query.
        end_ts_ms = int(time.time() * 1000)
        response = await client.get(
            f"{_API_BASE}/dependencies",
            params={"endTs": end_ts_ms, "lookback": lookback_minutes * 60 * 1000},
        )
        response.raise_for_status()
        return {"dependencies": response.json().get("data", [])}

    return build_python_function_tool(
        get_service_dependencies,
        name="get_service_dependencies",
        description="The service dependency graph Jaeger has derived from recent real traces.",
        permission=ToolPermission(
            level="read_only", network_access="allow_list", allowed_hosts=[host] if host else []
        ),
        output_model=ServiceDependenciesOutput,
        timeout_seconds=15.0,
        tags=["otel_demo", "traces", "dependencies"],
    )
