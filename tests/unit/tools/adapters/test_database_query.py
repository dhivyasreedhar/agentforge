"""Unit tests for the read-only guard — no real Postgres needed; the real
`BEGIN READ ONLY` enforcement against an actual server is covered by
`tests/integration/test_tools_real_postgres.py` (marked `integration`).
"""

from __future__ import annotations

import pytest

from agentforge.tools.adapters.database_query import UnsafeQueryError, build_database_query_tool


def test_select_statement_is_accepted() -> None:
    definition, _ = build_database_query_tool(
        name="list_schema",
        description="test",
        sql="SELECT table_name FROM information_schema.tables WHERE table_schema = $1",
        param_names=["schema"],
        dsn="postgresql://user:pass@localhost:5433/db",
    )
    assert definition.permission.level == "read_only"
    assert definition.permission.allowed_hosts == ["localhost"]
    assert definition.idempotent is True


@pytest.mark.parametrize(
    "sql",
    [
        "DELETE FROM users WHERE id = $1",
        "UPDATE users SET name = $1",
        "INSERT INTO users (name) VALUES ($1)",
        "DROP TABLE users",
        "SELECT * FROM users; DELETE FROM users",
    ],
)
def test_write_shaped_or_multi_statement_queries_are_rejected(sql: str) -> None:
    with pytest.raises(UnsafeQueryError):
        build_database_query_tool(
            name="bad_query",
            description="test",
            sql=sql,
            param_names=[],
            dsn="postgresql://user:pass@localhost:5433/db",
        )


def test_non_select_with_statement_prefix_is_rejected() -> None:
    with pytest.raises(UnsafeQueryError):
        build_database_query_tool(
            name="not_a_query",
            description="test",
            sql="EXPLAIN SELECT * FROM users",
            param_names=[],
            dsn="postgresql://user:pass@localhost:5433/db",
        )


def test_with_cte_select_is_accepted() -> None:
    definition, _ = build_database_query_tool(
        name="cte_query",
        description="test",
        sql="WITH t AS (SELECT 1 AS n) SELECT n FROM t",
        param_names=[],
        dsn="postgresql://user:pass@localhost:5433/db",
    )
    assert definition.name == "cte_query"


def test_param_types_override_the_default_string_type() -> None:
    definition, _ = build_database_query_tool(
        name="typed_query",
        description="test",
        sql="SELECT * FROM t WHERE n = $1",
        param_names=["n"],
        param_types={"n": "integer"},
        dsn="postgresql://user:pass@localhost:5433/db",
    )
    assert definition.input_schema["properties"]["n"]["type"] == "integer"
