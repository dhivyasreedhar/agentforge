"""`PostgresEvaluationStore` — persists scored runs for regression tracking over
time, same `CREATE TABLE IF NOT EXISTS` bootstrap convention as
`agents.checkpoint.PostgresCheckpointStore`. One table, `evaluation_runs`, designed
from the start with `policy_name`/`repetition`/`ablation_flags` columns so the
adaptive-budget-aware-execution experiment sweep writes into the same table instead
of inventing a second one — `policy_name` defaults to `"baseline"` for a plain
evaluation run with no adaptive policy involved.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from uuid import uuid4

import asyncpg

from agentforge.core.models import MetricResult

_CREATE_TABLE = """
CREATE TABLE IF NOT EXISTS evaluation_runs (
    id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL,
    task_id TEXT NOT NULL,
    scenario_id TEXT NOT NULL,
    policy_name TEXT NOT NULL DEFAULT 'baseline',
    repetition INTEGER NOT NULL DEFAULT 0,
    ablation_flags JSONB NOT NULL DEFAULT '{}',
    metric_name TEXT NOT NULL,
    value DOUBLE PRECISION NOT NULL,
    passed BOOLEAN,
    recorded_at TIMESTAMPTZ NOT NULL DEFAULT now()
)
"""

_CREATE_INDEX = """
CREATE INDEX IF NOT EXISTS evaluation_runs_scenario_policy_idx
    ON evaluation_runs (scenario_id, policy_name, recorded_at)
"""


class PostgresEvaluationStore:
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
            raise RuntimeError("PostgresEvaluationStore.connect() was never called")
        return self._pool

    async def record(
        self,
        *,
        run_id: str,
        task_id: str,
        scenario_id: str,
        metrics: list[MetricResult],
        policy_name: str = "baseline",
        repetition: int = 0,
        ablation_flags: dict[str, bool] | None = None,
    ) -> None:
        pool = self._pool_or_raise()
        recorded_at = datetime.now(UTC)
        flags = json.dumps(ablation_flags or {})
        async with pool.acquire() as conn:
            for metric in metrics:
                await conn.execute(
                    "INSERT INTO evaluation_runs "
                    "(id, run_id, task_id, scenario_id, policy_name, repetition, "
                    "ablation_flags, metric_name, value, passed, recorded_at) "
                    "VALUES ($1, $2, $3, $4, $5, $6, $7::jsonb, $8, $9, $10, $11)",
                    str(uuid4()),
                    run_id,
                    task_id,
                    scenario_id,
                    policy_name,
                    repetition,
                    flags,
                    metric.metric_name,
                    metric.value,
                    metric.passed,
                    recorded_at,
                )

    async def history_for_scenario(
        self, scenario_id: str, *, policy_name: str | None = None
    ) -> list[dict[str, object]]:
        pool = self._pool_or_raise()
        query = "SELECT * FROM evaluation_runs WHERE scenario_id = $1"
        args: list[object] = [scenario_id]
        if policy_name is not None:
            query += " AND policy_name = $2"
            args.append(policy_name)
        query += " ORDER BY recorded_at"
        async with pool.acquire() as conn:
            rows = await conn.fetch(query, *args)
        return [dict(row) for row in rows]
