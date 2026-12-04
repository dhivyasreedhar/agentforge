"""`/v1/evaluations` — the evaluation harness's regression-tracking history,
read-only. Scoped
to the project's fixed 5 golden scenarios (`scenarios.definitions.SCENARIOS_BY_ID`,
never expanded — see `docs/RESEARCH_PLAN.md`): `PostgresEvaluationStore` only
exposes `history_for_scenario(scenario_id)`, so listing "all" evaluations loops
those 5 known ids rather than needing a new store method. Returns an empty list
(never an error) when `DATABASE_URL` isn't configured — same optional-infra
posture as every other Postgres-backed feature in this project.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from agentforge.api.auth import require_api_key
from agentforge.core.config import Settings, get_settings
from agentforge.evaluation.regression_store import PostgresEvaluationStore
from agentforge.scenarios.definitions import SCENARIOS_BY_ID

router = APIRouter(
    prefix="/evaluations", tags=["evaluations"], dependencies=[Depends(require_api_key)]
)


@router.get("")
async def list_evaluations(settings: Settings = Depends(get_settings)) -> list[dict[str, object]]:
    if settings.database_url is None:
        return []
    store = PostgresEvaluationStore(str(settings.database_url))
    await store.connect()
    try:
        rows: list[dict[str, object]] = []
        for scenario_id in SCENARIOS_BY_ID:
            rows.extend(await store.history_for_scenario(scenario_id))
        return rows
    finally:
        await store.aclose()


@router.get("/{scenario_id}")
async def get_evaluation_history(
    scenario_id: str, settings: Settings = Depends(get_settings)
) -> list[dict[str, object]]:
    if scenario_id not in SCENARIOS_BY_ID:
        raise HTTPException(status_code=404, detail=f"unknown scenario_id {scenario_id!r}")
    if settings.database_url is None:
        return []
    store = PostgresEvaluationStore(str(settings.database_url))
    await store.connect()
    try:
        return await store.history_for_scenario(scenario_id)
    finally:
        await store.aclose()
