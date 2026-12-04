"""`query_metrics` against the real OTel Demo's Prometheus instance (the demo's
documented metrics backend — see `docs/DATA_SOURCES.md`). The model supplies a raw
PromQL expression (typed string argument, same "no model-constructed shell/SQL"
rule as every other tool here — PromQL is itself a safe, read-only query language,
not a command interpreter); this tool only ever calls Prometheus's own read-only
HTTP API (`/api/v1/query`, `/api/v1/query_range`), never anything that can mutate
state.
"""

from __future__ import annotations

from typing import Any

import httpx
from pydantic import BaseModel

from agentforge.core.models import ToolDefinition, ToolPermission
from agentforge.tools.adapters.python_function import build_python_function_tool
from agentforge.tools.registry import ToolHandler


class QueryMetricsOutput(BaseModel):
    """Real top-level shape of `query_metrics`'s output, declared so the planner
    can build a correct `$ref` path into it (the result list is under `result`,
    Prometheus's own key) instead of guessing.
    """

    status: str | None
    result: list[dict[str, Any]]


def build_query_metrics_tool(client: httpx.AsyncClient) -> tuple[ToolDefinition, ToolHandler]:
    host = client.base_url.host

    async def query_metrics(
        promql: str, start: str | None = None, end: str | None = None, step: str = "60s"
    ) -> dict[str, Any]:
        if start is not None and end is not None:
            response = await client.get(
                "/api/v1/query_range",
                params={"query": promql, "start": start, "end": end, "step": step},
            )
        else:
            response = await client.get("/api/v1/query", params={"query": promql})
        response.raise_for_status()
        payload = response.json()
        return {
            "status": payload.get("status"),
            "result": payload.get("data", {}).get("result", []),
        }

    return build_python_function_tool(
        query_metrics,
        name="query_metrics",
        description=(
            "Run a read-only PromQL query against the real Prometheus instance "
            "(instant query by default; set start+end for a range query). start/end "
            "must be an RFC3339 timestamp (e.g. '2024-01-01T00:00:00Z') or a Unix "
            "timestamp in seconds (e.g. '1704067200') — never a relative string like "
            "'now' or 'now-1h', which this API does not accept."
        ),
        permission=ToolPermission(
            level="read_only", network_access="allow_list", allowed_hosts=[host] if host else []
        ),
        output_model=QueryMetricsOutput,
        timeout_seconds=15.0,
        tags=["otel_demo", "metrics"],
    )
