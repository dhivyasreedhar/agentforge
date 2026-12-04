"""`query_logs` against the real OTel Demo's OpenSearch instance (the demo's
documented log backend — see `docs/DATA_SOURCES.md`, whose log-backend row was
previously "not verified"; confirmed from
`src/otel-collector/otelcol-config-observability.yml`'s `opensearch` exporter:
`logs_index: otel-logs`, daily-dated as `otel-logs-yyyy-MM-dd`). Queries the
`otel-logs-*` index pattern via OpenSearch's own read-only `_search` REST API —
a structured query body built from typed arguments, never a raw query string the
model could shape into something else.
"""

from __future__ import annotations

from typing import Any

import httpx
from pydantic import BaseModel

from agentforge.core.models import ToolDefinition, ToolPermission
from agentforge.tools.adapters.python_function import build_python_function_tool
from agentforge.tools.registry import ToolHandler

_INDEX_PATTERN = "otel-logs-*"


class QueryLogsOutput(BaseModel):
    """Real top-level shape of `query_logs`'s output, declared so the planner can
    build a correct `$ref` path into it (key is `matches`) instead of guessing.
    """

    matches: list[dict[str, Any]]


def build_query_logs_tool(client: httpx.AsyncClient) -> tuple[ToolDefinition, ToolHandler]:
    host = client.base_url.host

    async def query_logs(
        contains: str | None = None, service: str | None = None, max_results: int = 20
    ) -> dict[str, Any]:
        must: list[dict[str, Any]] = []
        if contains is not None:
            must.append({"match": {"Body": contains}})
        if service is not None:
            must.append({"match": {"Resource.service.name": service}})
        query: dict[str, Any] = (
            {"query": {"bool": {"must": must}}} if must else {"query": {"match_all": {}}}
        )
        query["size"] = max_results
        response = await client.post(f"/{_INDEX_PATTERN}/_search", json=query)
        response.raise_for_status()
        hits = response.json().get("hits", {}).get("hits", [])
        return {"matches": [hit.get("_source", {}) for hit in hits]}

    return build_python_function_tool(
        query_logs,
        name="query_logs",
        description="Search real ingested OTel Demo service logs in OpenSearch.",
        permission=ToolPermission(
            level="read_only", network_access="allow_list", allowed_hosts=[host] if host else []
        ),
        output_model=QueryLogsOutput,
        timeout_seconds=15.0,
        tags=["otel_demo", "logs"],
    )
