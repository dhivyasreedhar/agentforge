"""Read-only PostgreSQL query tool. Real enforcement, not just convention: a static
SQL template is rejected at registration time unless it is a single `SELECT`/`WITH`
statement with no write-shaped keywords, and every real query additionally runs
inside a `START TRANSACTION READ ONLY` (via `asyncpg`'s `conn.transaction(readonly=
True)`) — so even a write statement that slipped past the keyword guard would still
be rejected by Postgres itself.

Opens one connection per call rather than pooling — proportional to current scope,
where exactly one example query tool exists; a connection pool is future work once
there are enough database tools to justify one.
"""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import urlparse

import asyncpg

from agentforge.core.models import ToolDefinition, ToolPermission
from agentforge.tools.registry import ToolHandler

_WRITE_KEYWORDS = re.compile(
    r"(?i)\b(insert|update|delete|drop|alter|create|truncate|grant|revoke|copy|merge|call|exec)\b"
)


class UnsafeQueryError(ValueError):
    """Raised at tool-build time when a query template is not provably read-only."""


def _ensure_read_only(sql: str) -> None:
    stripped = sql.strip().rstrip(";")
    if ";" in stripped:
        raise UnsafeQueryError(
            "only a single statement is allowed in a read-only database query tool"
        )
    if not stripped.lower().startswith(("select", "with")):
        raise UnsafeQueryError(
            "only SELECT/WITH statements are allowed in a read-only database query tool"
        )
    if _WRITE_KEYWORDS.search(stripped):
        raise UnsafeQueryError(
            f"write-shaped keyword detected in a read-only database query: {sql!r}"
        )


def build_database_query_tool(
    *,
    name: str,
    description: str,
    sql: str,
    param_names: list[str],
    dsn: str,
    param_types: dict[str, str] | None = None,
    output_schema: dict[str, Any] | None = None,
    timeout_seconds: float = 10.0,
    max_retries: int = 1,
    tags: list[str] | None = None,
    row_limit: int = 200,
) -> tuple[ToolDefinition, ToolHandler]:
    """`sql` must use `$1, $2, ...` positional placeholders, in the same order as
    `param_names` — asyncpg's native parameterization, so arguments are always bound
    as data, never interpolated into the query string.
    """

    _ensure_read_only(sql)
    param_types = param_types or {}

    properties = {p: {"type": param_types.get(p, "string")} for p in param_names}
    input_schema = {"type": "object", "properties": properties, "required": list(param_names)}

    host = urlparse(dsn).hostname
    permission = ToolPermission(
        level="read_only",
        requires_approval=False,
        network_access="allow_list",
        allowed_hosts=[host] if host else [],
    )

    definition = ToolDefinition(
        name=name,
        description=description,
        source_kind="database_query",
        input_schema=input_schema,
        output_schema=output_schema,
        permission=permission,
        idempotent=True,
        timeout_seconds=timeout_seconds,
        max_retries=max_retries,
        tags=list(tags) if tags else [],
    )

    async def handler(arguments: dict[str, Any]) -> dict[str, Any]:
        values = [arguments[p] for p in param_names]
        conn = await asyncpg.connect(dsn)
        try:
            async with conn.transaction(readonly=True):
                rows = await conn.fetch(sql, *values)
        finally:
            await conn.close()
        limited = rows[:row_limit]
        return {
            "rows": [dict(row) for row in limited],
            "row_count": len(limited),
            "truncated": len(rows) > row_limit,
        }

    return definition, handler
