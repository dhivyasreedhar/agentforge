"""`MemoryStore` implementations. `InMemoryMemoryStore` is process-local only — stated
plainly: a resume after a real process restart reads back nothing, so it is not a real
persistence guarantee, just a convenient default for tests and no-Postgres-configured
runs (the same documented limitation as `agents.checkpoint.InMemoryCheckpointStore`).
`PostgresMemoryStore` is real, persisted storage: one wide table, `memory_records`,
bootstrapped with `CREATE TABLE IF NOT EXISTS` (the same proportional-infra convention
as `agents.checkpoint.PostgresCheckpointStore` and `ingestion.embedding.qdrant_schema`'s
`ensure_collection`) rather than a migration framework.

Tenant isolation is enforced here, inside the store, not left to callers: `get`/
`delete` return `None`/no-op on a `tenant_id` mismatch, and `query` always filters by
its own `tenant_id` field (including the `tenant_id=None` case — a query with no tenant
set never returns a record that belongs to some other, explicitly-set tenant).
"""

from __future__ import annotations

import asyncpg

from agentforge.core.models import MemoryQuery, MemoryRecord

_CREATE_TABLE = """
CREATE TABLE IF NOT EXISTS memory_records (
    record_id TEXT PRIMARY KEY,
    record JSONB NOT NULL,
    kind TEXT NOT NULL,
    task_id TEXT,
    session_id TEXT,
    tenant_id TEXT,
    status TEXT NOT NULL,
    confidence DOUBLE PRECISION NOT NULL,
    created_at TIMESTAMPTZ NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL
)
"""

_CREATE_INDEX = """
CREATE INDEX IF NOT EXISTS memory_records_scope_idx
    ON memory_records (kind, task_id, session_id, tenant_id)
"""


def _matches(record: MemoryRecord, query: MemoryQuery) -> bool:
    if record.tenant_id != query.tenant_id:
        return False
    if query.kind is not None and record.kind != query.kind:
        return False
    if query.task_id is not None and record.task_id != query.task_id:
        return False
    if query.session_id is not None and record.session_id != query.session_id:
        return False
    if query.min_confidence is not None and record.confidence < query.min_confidence:
        return False
    return query.include_expired or record.status not in ("expired", "deleted")


class InMemoryMemoryStore:
    """Process-local only — see module docstring. Default for unit tests and for
    running without `DATABASE_URL` configured.
    """

    def __init__(self) -> None:
        self._records: dict[str, MemoryRecord] = {}

    async def write(self, record: MemoryRecord) -> None:
        self._records[record.record_id] = record

    async def get(self, record_id: str, *, tenant_id: str | None = None) -> MemoryRecord | None:
        record = self._records.get(record_id)
        if record is None or record.tenant_id != tenant_id:
            return None
        return record

    async def query(self, query: MemoryQuery) -> list[MemoryRecord]:
        matches = [r for r in self._records.values() if _matches(r, query)]
        matches.sort(key=lambda r: r.created_at, reverse=True)
        return matches[: query.k]

    async def delete(self, record_id: str, *, tenant_id: str | None = None) -> None:
        record = self._records.get(record_id)
        if record is not None and record.tenant_id == tenant_id:
            del self._records[record_id]


class PostgresMemoryStore:
    """Real, persisted memory storage. `connect()` bootstraps the schema (safe to
    call repeatedly); `aclose()` releases the pool.
    """

    def __init__(self, dsn: str) -> None:
        self._dsn = dsn
        self._pool: asyncpg.Pool | None = None

    async def connect(self) -> None:
        self._pool = await asyncpg.create_pool(self._dsn)
        async with self._pool.acquire() as conn:
            await conn.execute(_CREATE_TABLE)
            await conn.execute(_CREATE_INDEX)

    async def aclose(self) -> None:
        if self._pool is not None:
            await self._pool.close()

    def _pool_or_raise(self) -> asyncpg.Pool:
        if self._pool is None:
            raise RuntimeError("PostgresMemoryStore.connect() was never called")
        return self._pool

    async def write(self, record: MemoryRecord) -> None:
        pool = self._pool_or_raise()
        async with pool.acquire() as conn:
            await conn.execute(
                "INSERT INTO memory_records "
                "(record_id, record, kind, task_id, session_id, tenant_id, status, "
                " confidence, created_at, updated_at) "
                "VALUES ($1, $2::jsonb, $3, $4, $5, $6, $7, $8, $9, $10) "
                "ON CONFLICT (record_id) DO UPDATE SET "
                "record = $2::jsonb, kind = $3, task_id = $4, session_id = $5, "
                "tenant_id = $6, status = $7, confidence = $8, updated_at = $10",
                record.record_id,
                record.model_dump_json(),
                record.kind,
                record.task_id,
                record.session_id,
                record.tenant_id,
                record.status,
                record.confidence,
                record.created_at,
                record.updated_at,
            )

    async def get(self, record_id: str, *, tenant_id: str | None = None) -> MemoryRecord | None:
        pool = self._pool_or_raise()
        async with pool.acquire() as conn:
            row = await conn.fetchrow(
                "SELECT record FROM memory_records WHERE record_id = $1", record_id
            )
        if row is None:
            return None
        record = MemoryRecord.model_validate_json(row["record"])
        if record.tenant_id != tenant_id:
            return None
        return record

    async def query(self, query: MemoryQuery) -> list[MemoryRecord]:
        pool = self._pool_or_raise()
        conditions = ["tenant_id IS NOT DISTINCT FROM $1"]
        params: list[object] = [query.tenant_id]

        def _add(column: str, value: object) -> None:
            params.append(value)
            conditions.append(f"{column} = ${len(params)}")

        if query.kind is not None:
            _add("kind", query.kind)
        if query.task_id is not None:
            _add("task_id", query.task_id)
        if query.session_id is not None:
            _add("session_id", query.session_id)
        if not query.include_expired:
            conditions.append("status NOT IN ('expired', 'deleted')")
        if query.min_confidence is not None:
            _add("confidence", query.min_confidence)
            conditions[-1] = conditions[-1].replace("=", ">=")

        sql = (
            f"SELECT record FROM memory_records WHERE {' AND '.join(conditions)} "
            f"ORDER BY created_at DESC LIMIT {int(query.k)}"
        )
        async with pool.acquire() as conn:
            rows = await conn.fetch(sql, *params)
        return [MemoryRecord.model_validate_json(row["record"]) for row in rows]

    async def delete(self, record_id: str, *, tenant_id: str | None = None) -> None:
        pool = self._pool_or_raise()
        async with pool.acquire() as conn:
            await conn.execute(
                "DELETE FROM memory_records WHERE record_id = $1 "
                "AND tenant_id IS NOT DISTINCT FROM $2",
                record_id,
                tenant_id,
            )
