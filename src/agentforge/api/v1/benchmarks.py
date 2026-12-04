"""`/v1/benchmarks` — runs one or all of the 5 golden scenarios for real (the OTel
Demo reference application's fault injection + a real investigation) and scores
them via the evaluation harness, through the shared `scenarios.harness`
composition functions `cli.py`'s `evaluate run-scenarios` also uses. Each run is
real: it injects a real fault against the OTel Demo, so this route is
deliberately synchronous (not backgrounded) — a caller gets the real scored
result back, same shape as the CLI command.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from agentforge.api.auth import require_api_key
from agentforge.core.config import Settings, get_settings
from agentforge.core.errors import AgentForgeError
from agentforge.evaluation.regression_store import PostgresEvaluationStore
from agentforge.scenarios.definitions import SCENARIOS_BY_ID
from agentforge.scenarios.harness import run_golden_scenario, score_scenario_run

router = APIRouter(
    prefix="/benchmarks", tags=["benchmarks"], dependencies=[Depends(require_api_key)]
)


class BenchmarkRunRequest(BaseModel):
    scenario_id: str | None = None
    """`None` means run every golden scenario."""
    model_id: str = "llama3.2:3b"


@router.post("/run")
async def run_benchmark(
    body: BenchmarkRunRequest, settings: Settings = Depends(get_settings)
) -> list[dict[str, object]]:
    if body.scenario_id is not None and body.scenario_id not in SCENARIOS_BY_ID:
        raise HTTPException(status_code=404, detail=f"unknown scenario_id {body.scenario_id!r}")
    scenario_ids = [body.scenario_id] if body.scenario_id else list(SCENARIOS_BY_ID)

    eval_store: PostgresEvaluationStore | None = None
    if settings.database_url is not None:
        eval_store = PostgresEvaluationStore(str(settings.database_url))
        await eval_store.connect()

    reports: list[dict[str, object]] = []
    try:
        for scenario_id in scenario_ids:
            try:
                _record, task_id, result = await run_golden_scenario(
                    scenario_id, settings=settings, model_id=body.model_id
                )
            except (AgentForgeError, TimeoutError) as exc:
                reports.append(
                    {
                        "scenario_id": scenario_id,
                        "task_id": None,
                        "status": "error",
                        "error": str(exc),
                        "metrics": [],
                    }
                )
                continue

            metrics = await score_scenario_run(task_id, scenario_id, eval_store=eval_store)
            reports.append(
                {
                    "scenario_id": scenario_id,
                    "task_id": task_id,
                    "status": result.status,
                    "metrics": [m.model_dump(mode="json") for m in metrics],
                }
            )
    finally:
        if eval_store is not None:
            await eval_store.aclose()
    return reports
