"""Real read-only enforcement against the compose Postgres container — not just the
static keyword guard (covered by unit tests): a genuine `START TRANSACTION READ ONLY`
rejects a write even if it somehow bypassed `database_query`'s own SQL-template guard.

Requires `docker compose --profile infra up -d postgres` (host port 5434 — see
docker-compose.yml's comment on why not 5432/5433). Skipped by default.
"""

from __future__ import annotations

from datetime import UTC, datetime

import asyncpg
import pytest

from agentforge.core.models import ToolInvocation
from agentforge.integrations.postgres_query import build_postgres_list_tables_tool
from agentforge.tools.adapters.database_query import UnsafeQueryError, build_database_query_tool
from agentforge.tools.executor import ToolExecutor
from agentforge.tools.registry import ToolRegistry

DSN = "postgresql://agentforge:agentforge@localhost:5434/agentforge"


@pytest.mark.integration
@pytest.mark.asyncio
async def test_postgres_list_tables_against_the_real_server() -> None:
    registry = ToolRegistry()
    registry.register(*build_postgres_list_tables_tool(DSN))
    executor = ToolExecutor(registry)

    result = await executor.execute(
        ToolInvocation(
            invocation_id="it-1",
            tool_name="postgres_list_tables",
            arguments={"schema": "pg_catalog"},
            requested_at=datetime.now(UTC),
        )
    )

    assert result.ok is True, result.error
    assert result.output["row_count"] > 0
    assert any(row["table_name"] == "pg_tables" for row in result.output["rows"])


@pytest.mark.integration
@pytest.mark.asyncio
async def test_read_only_transaction_rejects_a_real_write_at_the_database_level() -> None:
    """Even bypassing `database_query`'s own template guard entirely, a write
    inside a `conn.transaction(readonly=True)` block is rejected by Postgres itself.
    """

    conn = await asyncpg.connect(DSN)
    try:
        with pytest.raises(asyncpg.PostgresError):
            async with conn.transaction(readonly=True):
                await conn.execute("CREATE TABLE agentforge_should_never_be_created (id int)")
    finally:
        await conn.close()


@pytest.mark.integration
@pytest.mark.asyncio
async def test_unsafe_query_is_rejected_before_ever_reaching_the_database() -> None:
    with pytest.raises(UnsafeQueryError):
        build_database_query_tool(
            name="bad",
            description="test",
            sql="DELETE FROM pg_tables",
            param_names=[],
            dsn=DSN,
        )
