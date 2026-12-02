"""`CheckpointStore` implementations — `ARCHITECTURE.md` Section 6's dual event-log +
state-snapshot design for `AgentState`/`ExecutionEvent`. `InMemoryCheckpointStore` is
process-local only — stated plainly: a resume after a real process restart reads back
nothing, so it is not a real resumability guarantee, just a convenient default for
tests and no-Postgres-configured runs. `PostgresCheckpointStore` is real, persisted
storage, bootstrapped with a `CREATE TABLE IF NOT EXISTS` pair (same proportional-
infra convention as `ingestion.embedding.qdrant_schema`'s `ensure_collection`) rather
than a migration framework — this phase needs two tables, not a framework.

Verified live against the real compose Postgres: `asyncpg` returns a `jsonb` column
as a plain JSON string by default (no custom codec needed), which is exactly what
`AgentState.model_validate_json`/`ExecutionEvent.model_validate_json` expect.
"""

from __future__ import annotations

import asyncpg

from agentforge.core.models import AgentState, ExecutionEvent

_CREATE_STATE_TABLE = """
CREATE TABLE IF NOT EXISTS agent_task_state (
    task_id TEXT PRIMARY KEY,
    state JSONB NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
)
"""

_CREATE_EVENTS_TABLE = """
CREATE TABLE IF NOT EXISTS agent_execution_events (
    event_id TEXT PRIMARY KEY,
    task_id TEXT NOT NULL,
    occurred_at TIMESTAMPTZ NOT NULL,
    event JSONB NOT NULL
)
"""

_CREATE_EVENTS_INDEX = """
CREATE INDEX IF NOT EXISTS agent_execution_events_task_id_idx
    ON agent_execution_events (task_id, occurred_at)
"""


class InMemoryCheckpointStore:
    """Process-local only — see module docstring. Default for unit tests and for
    running without `DATABASE_URL` configured.
    """

    def __init__(self) -> None:
        self._states: dict[str, AgentState] = {}
        self._events: dict[str, list[ExecutionEvent]] = {}

    async def save_state(self, state: AgentState) -> None:
        self._states[state.task_id] = state

    async def load_state(self, task_id: str) -> AgentState | None:
        return self._states.get(task_id)

    async def append_event(self, event: ExecutionEvent) -> None:
        self._events.setdefault(event.task_id, []).append(event)

    async def list_events(self, task_id: str) -> list[ExecutionEvent]:
        return list(self._events.get(task_id, []))


class PostgresCheckpointStore:
    """Real, persisted checkpoint storage. `connect()` bootstraps the schema (safe
    to call repeatedly — `CREATE TABLE IF NOT EXISTS`); `aclose()` releases the pool.
    """

    def __init__(self, dsn: str) -> None:
        self._dsn = dsn
        self._pool: asyncpg.Pool | None = None

    async def connect(self) -> None:
        self._pool = await asyncpg.create_pool(self._dsn)
        async with self._pool.acquire() as conn:
            await conn.execute(_CREATE_STATE_TABLE)
            await conn.execute(_CREATE_EVENTS_TABLE)
            await conn.execute(_CREATE_EVENTS_INDEX)

    async def aclose(self) -> None:
        if self._pool is not None:
            await self._pool.close()

    def _pool_or_raise(self) -> asyncpg.Pool:
        if self._pool is None:
            raise RuntimeError("PostgresCheckpointStore.connect() was never called")
        return self._pool

    async def save_state(self, state: AgentState) -> None:
        pool = self._pool_or_raise()
        async with pool.acquire() as conn:
            await conn.execute(
                "INSERT INTO agent_task_state (task_id, state, updated_at) "
                "VALUES ($1, $2::jsonb, $3) "
                "ON CONFLICT (task_id) DO UPDATE SET state = $2::jsonb, updated_at = $3",
                state.task_id,
                state.model_dump_json(),
                state.updated_at,
            )

    async def load_state(self, task_id: str) -> AgentState | None:
        pool = self._pool_or_raise()
        async with pool.acquire() as conn:
            row = await conn.fetchrow(
                "SELECT state FROM agent_task_state WHERE task_id = $1", task_id
            )
        if row is None:
            return None
        return AgentState.model_validate_json(row["state"])

    async def append_event(self, event: ExecutionEvent) -> None:
        pool = self._pool_or_raise()
        async with pool.acquire() as conn:
            await conn.execute(
                "INSERT INTO agent_execution_events (event_id, task_id, occurred_at, event) "
                "VALUES ($1, $2, $3, $4::jsonb) ON CONFLICT (event_id) DO NOTHING",
                event.event_id,
                event.task_id,
                event.occurred_at,
                event.model_dump_json(),
            )

    async def list_events(self, task_id: str) -> list[ExecutionEvent]:
        pool = self._pool_or_raise()
        async with pool.acquire() as conn:
            rows = await conn.fetch(
                "SELECT event FROM agent_execution_events WHERE task_id = $1 ORDER BY occurred_at",
                task_id,
            )
        return [ExecutionEvent.model_validate_json(row["event"]) for row in rows]
