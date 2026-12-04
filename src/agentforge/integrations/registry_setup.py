"""Builds one `ToolRegistry` with every concrete integration registered. The CLI's
`tools {list,inspect,run}` commands, and anything else that wants "every tool
AgentForge knows about," call `build_default_registry` rather than wiring adapters by
hand. Registering a new integration here is the only change needed to make it show up
everywhere — see `docs/TOOLS.md`.
"""

from __future__ import annotations

import httpx

from agentforge.core.config import Settings
from agentforge.integrations.github_commits import (
    build_github_commit_get_tool,
    build_github_commit_list_tool,
)
from agentforge.integrations.github_common import build_github_client
from agentforge.integrations.github_issues import (
    build_github_issue_create_tool,
    build_github_issue_get_tool,
    build_github_issue_list_tool,
)
from agentforge.integrations.github_search import build_github_repository_search_tool
from agentforge.integrations.knowledge_retrieval import build_knowledge_retrieval_tool
from agentforge.integrations.log_query import build_log_query_tool
from agentforge.integrations.otel_demo.incident_report import build_generate_incident_report_tool
from agentforge.integrations.otel_demo.log_query import build_query_logs_tool
from agentforge.integrations.otel_demo.metric_query import build_query_metrics_tool
from agentforge.integrations.otel_demo.service_dependencies import (
    build_service_dependencies_tool,
)
from agentforge.integrations.otel_demo.service_health import build_service_health_tool
from agentforge.integrations.otel_demo.similar_incidents import (
    build_retrieve_similar_incidents_tool,
)
from agentforge.integrations.otel_demo.trace_query import (
    build_get_trace_tool,
    build_search_traces_tool,
)
from agentforge.integrations.postgres_query import build_postgres_list_tables_tool
from agentforge.integrations.source_code_search import (
    build_search_source_code_tool,
    build_source_code_search_tool,
)
from agentforge.memory.episodic import EpisodicMemory
from agentforge.tools.registry import ToolRegistry


def build_default_registry(
    settings: Settings,
    *,
    github_client: httpx.AsyncClient | None = None,
    jaeger_client: httpx.AsyncClient | None = None,
    prometheus_client: httpx.AsyncClient | None = None,
    opensearch_client: httpx.AsyncClient | None = None,
    episodic: EpisodicMemory | None = None,
    scenario_id: str | None = None,
) -> ToolRegistry:
    """Every `*_client` parameter is accepted for tests only (inject an
    `httpx.AsyncClient` built with a `MockTransport`) — production code always
    leaves them as `None` and gets a real client built from `settings`.
    `episodic` wires `retrieve_similar_incidents` in when the caller already has a
    real `MemoryManager` (the memory subsystem); left `None`, that one tool simply
    doesn't register, same conditional pattern as the Postgres tool below. `scenario_id`
    is threaded into `generate_incident_report` so reports produced during a
    fault-injection scenario run carry it — `None` for an organic investigation.
    """

    registry = ToolRegistry()
    client = github_client if github_client is not None else build_github_client(settings)
    jaeger = jaeger_client or httpx.AsyncClient(
        base_url=str(settings.otel_demo_jaeger_url), timeout=15.0
    )
    prometheus = prometheus_client or httpx.AsyncClient(
        base_url=str(settings.otel_demo_prometheus_url), timeout=15.0
    )
    opensearch = opensearch_client or httpx.AsyncClient(
        base_url=str(settings.otel_demo_opensearch_url), timeout=15.0
    )

    registry.register(*build_knowledge_retrieval_tool(settings))
    registry.register(*build_github_repository_search_tool(client))
    registry.register(*build_github_issue_list_tool(client))
    registry.register(*build_github_issue_get_tool(client))
    registry.register(*build_github_commit_list_tool(client))
    registry.register(*build_github_commit_get_tool(client))
    registry.register(*build_source_code_search_tool(settings))
    registry.register(*build_log_query_tool(settings))

    registry.register(*build_search_traces_tool(jaeger))
    registry.register(*build_get_trace_tool(jaeger))
    registry.register(*build_service_dependencies_tool(jaeger))
    registry.register(*build_query_metrics_tool(prometheus))
    registry.register(*build_service_health_tool(prometheus))
    registry.register(*build_query_logs_tool(opensearch))
    registry.register(*build_generate_incident_report_tool(scenario_id=scenario_id))

    if settings.database_url is not None:
        registry.register(*build_postgres_list_tables_tool(str(settings.database_url)))

    if settings.otel_demo_source_path.is_dir():
        registry.register(*build_search_source_code_tool(settings.otel_demo_source_path))

    if settings.github_test_repo is not None:
        registry.register(*build_github_issue_create_tool(client, settings.github_test_repo))

    if episodic is not None:
        registry.register(*build_retrieve_similar_incidents_tool(episodic))

    return registry
