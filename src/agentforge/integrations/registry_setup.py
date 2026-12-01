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
    build_github_issue_get_tool,
    build_github_issue_list_tool,
)
from agentforge.integrations.github_search import build_github_repository_search_tool
from agentforge.integrations.knowledge_retrieval import build_knowledge_retrieval_tool
from agentforge.integrations.log_query import build_log_query_tool
from agentforge.integrations.postgres_query import build_postgres_list_tables_tool
from agentforge.integrations.source_code_search import build_source_code_search_tool
from agentforge.tools.registry import ToolRegistry


def build_default_registry(
    settings: Settings, *, github_client: httpx.AsyncClient | None = None
) -> ToolRegistry:
    """`github_client` is accepted for tests only (inject an `httpx.AsyncClient`
    built with a `MockTransport`) — production code always leaves it as None and
    gets a real client built from `settings.github_token`.
    """

    registry = ToolRegistry()
    client = github_client if github_client is not None else build_github_client(settings)

    registry.register(*build_knowledge_retrieval_tool(settings))
    registry.register(*build_github_repository_search_tool(client))
    registry.register(*build_github_issue_list_tool(client))
    registry.register(*build_github_issue_get_tool(client))
    registry.register(*build_github_commit_list_tool(client))
    registry.register(*build_github_commit_get_tool(client))
    registry.register(*build_source_code_search_tool(settings))
    registry.register(*build_log_query_tool(settings))

    if settings.database_url is not None:
        registry.register(*build_postgres_list_tables_tool(str(settings.database_url)))

    return registry
