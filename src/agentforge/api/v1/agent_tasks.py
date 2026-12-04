"""`/v1/agent-tasks` — agent task creation/execution/status/cancel/approve/reject,
plus the live SSE event stream. Thin wrappers over the real `agents.sdk` functions
(`run_agent_task`, `get_task_status`, `get_task_events`, `cancel_agent_task`,
`approve_step`, `reject_step`) — the one piece of real composition is the same
"run in the background, optionally publish every event to Redis" wiring `cli.py`'s
`_run_agent_task_streaming` already does; duplicated here in full rather than
imported from `cli.py`'s private helpers, since `cli.py` and this router are two
independent composition roots (see `docs/ARCHITECTURE.md` Section 3), not one
depending on the other.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime
from decimal import Decimal
from typing import Annotated, Literal
from uuid import uuid4

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from agentforge.agents import sdk as agent_sdk
from agentforge.agents.workflows import (
    build_docs_investigation_task,
    build_github_issue_investigation_task,
    build_incident_investigation_task,
    build_multi_source_qa_task,
)
from agentforge.api.auth import require_api_key
from agentforge.core.config import Settings, get_settings
from agentforge.core.errors import PersistenceError
from agentforge.core.logging import get_logger
from agentforge.core.models import AgentStrategy, AgentTask, Budget
from agentforge.core.protocols import BudgetController
from agentforge.evaluation.policies import BUDGET_POLICY_NAMES, build_budget_controller
from agentforge.models.capability_registry import ModelCapabilityRegistry
from agentforge.observability.live import build_redis_on_event
from agentforge.observability.redis_bus import RedisEventBus

logger = get_logger(__name__)

router = APIRouter(
    prefix="/agent-tasks", tags=["agent-tasks"], dependencies=[Depends(require_api_key)]
)

WorkflowName = Literal["docs-investigation", "github-issue", "incident", "multi-source-qa"]


class AgentTaskCreate(BaseModel):
    """Either `goal` (a free-form task) or `workflow` (+ its required fields) must
    be given — validated in the route, not here, since which fields are required
    depends on which of the two (and which workflow) was chosen.
    """

    goal: str | None = None
    workflow: WorkflowName | None = None
    question: str | None = None
    owner: str | None = None
    repo: str | None = None
    issue_number: int | None = None
    symptom: str | None = None
    scenario_id: str | None = None

    strategy: AgentStrategy = "planner_executor_verifier"
    model_id: str = "llama3.2:3b"
    max_tokens_budget: int = Field(default=200_000, ge=0)
    max_usd_budget: float = Field(default=2.0, ge=0)
    max_seconds_budget: float = Field(default=600.0, ge=0)
    max_steps: int = Field(default=20, ge=0)
    max_replan_rounds: int = Field(default=3, ge=0)
    budget_policy: str = "none"


class AgentTaskCreated(BaseModel):
    task_id: str


def _budget(body: AgentTaskCreate) -> Budget:
    return Budget(
        total_tokens=body.max_tokens_budget,
        total_usd=Decimal(str(body.max_usd_budget)),
        total_seconds=body.max_seconds_budget,
        max_steps=body.max_steps,
    )


def _build_task(body: AgentTaskCreate) -> AgentTask:
    budget = _budget(body)
    if body.workflow is None:
        if not body.goal:
            raise HTTPException(status_code=400, detail="either 'goal' or 'workflow' is required")
        return AgentTask(
            task_id=str(uuid4()),
            goal=body.goal,
            strategy=body.strategy,
            budget=budget,
            model_id=body.model_id,
            max_replan_rounds=body.max_replan_rounds,
            created_at=datetime.now(UTC),
        )

    if body.workflow == "docs-investigation":
        if not body.question:
            raise HTTPException(status_code=400, detail="'question' is required for this workflow")
        return build_docs_investigation_task(
            body.question,
            model_id=body.model_id,
            strategy=body.strategy,
            budget=budget,
            max_replan_rounds=body.max_replan_rounds,
        )
    if body.workflow == "github-issue":
        if not (body.owner and body.repo and body.issue_number is not None):
            raise HTTPException(
                status_code=400,
                detail="'owner', 'repo', and 'issue_number' are required for this workflow",
            )
        return build_github_issue_investigation_task(
            body.owner,
            body.repo,
            body.issue_number,
            model_id=body.model_id,
            strategy=body.strategy,
            budget=budget,
            max_replan_rounds=body.max_replan_rounds,
        )
    if body.workflow == "incident":
        if not body.symptom:
            raise HTTPException(status_code=400, detail="'symptom' is required for this workflow")
        return build_incident_investigation_task(
            body.symptom,
            model_id=body.model_id,
            scenario_id=body.scenario_id,
            strategy=body.strategy,
            budget=budget,
            max_replan_rounds=body.max_replan_rounds,
        )
    if not body.question:
        raise HTTPException(status_code=400, detail="'question' is required for this workflow")
    return build_multi_source_qa_task(
        body.question,
        model_id=body.model_id,
        strategy=body.strategy,
        budget=budget,
        max_replan_rounds=body.max_replan_rounds,
    )


async def _run_task_in_background(
    task: AgentTask,
    *,
    settings: Settings,
    scenario_id: str | None,
    budget_controller: BudgetController | None,
) -> None:
    bus: RedisEventBus | None = None
    try:
        on_event = None
        if settings.redis_url is not None:
            bus = RedisEventBus(str(settings.redis_url))
            on_event = build_redis_on_event(bus)
        await agent_sdk.run_agent_task(
            task,
            settings=settings,
            on_event=on_event,
            scenario_id=scenario_id,
            budget_controller=budget_controller,
        )
    except Exception:
        logger.exception("agent_task_background_run_failed", task_id=task.task_id)
    finally:
        if bus is not None:
            await bus.aclose()


@router.post("", status_code=202)
async def create_agent_task(
    body: AgentTaskCreate,
    background_tasks: BackgroundTasks,
    settings: Annotated[Settings, Depends(get_settings)],
) -> AgentTaskCreated:
    if body.budget_policy not in BUDGET_POLICY_NAMES:
        raise HTTPException(
            status_code=400,
            detail=f"budget_policy must be one of {BUDGET_POLICY_NAMES}",
        )
    task = _build_task(body)
    budget_controller = None
    if body.budget_policy != "none":
        registry = ModelCapabilityRegistry.from_yaml(agent_sdk.DEFAULT_MODEL_REGISTRY_CONFIG)
        budget_controller = build_budget_controller(body.budget_policy, registry)
    background_tasks.add_task(
        _run_task_in_background,
        task,
        settings=settings,
        scenario_id=body.scenario_id,
        budget_controller=budget_controller,
    )
    return AgentTaskCreated(task_id=task.task_id)


@router.get("/{task_id}")
async def get_agent_task(
    task_id: str, settings: Annotated[Settings, Depends(get_settings)]
) -> dict[str, object]:
    state = await agent_sdk.get_task_status(task_id, settings=settings)
    if state is None:
        raise HTTPException(status_code=404, detail=f"no task {task_id!r}")
    return state.model_dump(mode="json")


@router.get("/{task_id}/events")
async def list_agent_task_events(
    task_id: str, settings: Annotated[Settings, Depends(get_settings)]
) -> list[dict[str, object]]:
    state = await agent_sdk.get_task_status(task_id, settings=settings)
    if state is None:
        raise HTTPException(status_code=404, detail=f"no task {task_id!r}")
    events = await agent_sdk.get_task_events(task_id, settings=settings)
    return [e.model_dump(mode="json") for e in events]


@router.get("/{task_id}/events/stream")
async def stream_agent_task_events(
    task_id: str, settings: Annotated[Settings, Depends(get_settings)]
) -> StreamingResponse:
    state = await agent_sdk.get_task_status(task_id, settings=settings)
    if state is None:
        raise HTTPException(status_code=404, detail=f"no task {task_id!r}")
    if settings.redis_url is None:
        raise HTTPException(status_code=503, detail="live streaming requires REDIS_URL")

    bus = RedisEventBus(str(settings.redis_url))
    # Subscribe (and wait for Redis to confirm it) before reading the durable
    # backfill, so an event published in the gap between the two is still
    # captured live instead of silently lost — subscribing only after the
    # backfill read (the original order) left exactly that gap open.
    pubsub = await bus.open_subscription(task_id)
    backfill = await agent_sdk.get_task_events(task_id, settings=settings)
    seen_ids = {event.event_id for event in backfill}

    async def event_source() -> AsyncIterator[str]:
        try:
            for event in backfill:
                yield f"data: {event.model_dump_json()}\n\n"
            async for event in bus.listen(pubsub, task_id):
                if event.event_id in seen_ids:
                    continue
                yield f"data: {event.model_dump_json()}\n\n"
        finally:
            await bus.aclose()

    return StreamingResponse(event_source(), media_type="text/event-stream")


@router.post("/{task_id}/cancel")
async def cancel_agent_task(
    task_id: str, settings: Annotated[Settings, Depends(get_settings)]
) -> dict[str, object]:
    try:
        state = await agent_sdk.cancel_agent_task(task_id, settings=settings)
    except PersistenceError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return state.model_dump(mode="json")


@router.post("/{task_id}/approve")
async def approve_agent_task_step(
    task_id: str, settings: Annotated[Settings, Depends(get_settings)]
) -> dict[str, object]:
    try:
        result = await agent_sdk.approve_step(task_id, settings=settings)
    except PersistenceError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return result.model_dump(mode="json")


@router.post("/{task_id}/reject")
async def reject_agent_task_step(
    task_id: str, settings: Annotated[Settings, Depends(get_settings)]
) -> dict[str, object]:
    try:
        state = await agent_sdk.reject_step(task_id, settings=settings)
    except PersistenceError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return state.model_dump(mode="json")
