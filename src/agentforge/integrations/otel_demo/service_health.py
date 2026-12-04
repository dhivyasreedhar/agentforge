"""`get_service_health` — a service's real request rate, error rate, and latency
(RED metrics), derived from the OTel Collector's `span_metrics` connector output in
Prometheus — never fabricated or estimated. Live verification against a real
running instance found the connector's actual metric names are prefixed with
`traces_span_metrics_` (`traces_span_metrics_calls_total`,
`traces_span_metrics_duration_milliseconds_bucket`), not the bare `calls_total`/
`duration_milliseconds` originally assumed as the connector's documented defaults —
that assumption was wrong, corrected here. `service_name`/`status_code` labels were
confirmed correct as originally assumed.
"""

from __future__ import annotations

from typing import Any

import httpx
from pydantic import BaseModel

from agentforge.core.models import ToolDefinition, ToolPermission
from agentforge.tools.adapters.python_function import build_python_function_tool
from agentforge.tools.registry import ToolHandler

_CALLS_METRIC = "traces_span_metrics_calls_total"
_DURATION_METRIC = "traces_span_metrics_duration_milliseconds"


class ServiceHealthOutput(BaseModel):
    """Real top-level shape of `get_service_health`'s output, declared so the
    planner can build a correct `$ref` path into it instead of guessing.
    """

    service: str
    request_rate: list[dict[str, Any]]
    error_rate: list[dict[str, Any]]
    p95_latency_ms: list[dict[str, Any]]


async def _instant_query(client: httpx.AsyncClient, promql: str) -> list[dict[str, Any]]:
    response = await client.get("/api/v1/query", params={"query": promql})
    response.raise_for_status()
    result: list[dict[str, Any]] = response.json().get("data", {}).get("result", [])
    return result


def build_service_health_tool(client: httpx.AsyncClient) -> tuple[ToolDefinition, ToolHandler]:
    host = client.base_url.host

    async def get_service_health(service: str, window_minutes: int = 5) -> dict[str, Any]:
        window = f"{window_minutes}m"
        request_rate = await _instant_query(
            client, f'sum(rate({_CALLS_METRIC}{{service_name="{service}"}}[{window}]))'
        )
        error_rate = await _instant_query(
            client,
            f'sum(rate({_CALLS_METRIC}{{service_name="{service}",status_code="STATUS_CODE_ERROR"}}[{window}]))',
        )
        p95_latency_ms = await _instant_query(
            client,
            f"histogram_quantile(0.95, sum(rate({_DURATION_METRIC}_bucket"
            f'{{service_name="{service}"}}[{window}])) by (le))',
        )
        return {
            "service": service,
            "request_rate": request_rate,
            "error_rate": error_rate,
            "p95_latency_ms": p95_latency_ms,
        }

    return build_python_function_tool(
        get_service_health,
        name="get_service_health",
        description=(
            "Request rate, error rate, and p95 latency for a service, derived from real "
            "span-metrics in Prometheus."
        ),
        permission=ToolPermission(
            level="read_only", network_access="allow_list", allowed_hosts=[host] if host else []
        ),
        output_model=ServiceHealthOutput,
        timeout_seconds=15.0,
        tags=["otel_demo", "metrics", "health"],
    )
