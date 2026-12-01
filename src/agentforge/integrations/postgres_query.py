"""Read-only PostgreSQL query integration. Queries `information_schema.tables`
rather than an invented application table — that catalog view is real and always
present on any real Postgres server, so this tool is genuinely exercisable against
the compose Postgres with no fixture data to invent.
"""

from __future__ import annotations

from agentforge.core.models import ToolDefinition
from agentforge.tools.adapters.database_query import build_database_query_tool
from agentforge.tools.registry import ToolHandler


def build_postgres_list_tables_tool(dsn: str) -> tuple[ToolDefinition, ToolHandler]:
    return build_database_query_tool(
        name="postgres_list_tables",
        description="List tables in a given schema of the configured Postgres database, read-only.",
        sql=(
            "SELECT table_schema, table_name FROM information_schema.tables "
            "WHERE table_schema = $1 ORDER BY table_name"
        ),
        param_names=["schema"],
        dsn=dsn,
        output_schema={
            "type": "object",
            "properties": {
                "rows": {"type": "array"},
                "row_count": {"type": "integer"},
                "truncated": {"type": "boolean"},
            },
            "required": ["rows", "row_count", "truncated"],
        },
        timeout_seconds=10.0,
        max_retries=1,
        tags=["postgres", "database"],
    )
