"""`AgentOrchestrator` — owns the `AgentTask` lifecycle end to end: creates the
initial `AgentState`, dispatches to the right `ExecutionStrategy` by
`AgentTask.strategy`, and exposes the lifecycle operations the strategies'
resumability conventions depend on. `resume`/`approve_step`/`cancel` take only a
`task_id`: everything else needed to reconstruct the original `AgentTask` is read
back from the checkpointed `AgentState` (see its docstring) — a fresh orchestrator
in a fresh process, holding nothing but a `task_id` and a `CheckpointStore`, can
resume a task exactly like the one that started it.

- `start` — create a fresh `AgentState` from a caller-supplied `AgentTask` and run it.
- `resume` — reload a checkpointed, non-terminal state and run it again (a strategy
  reconstructs its own progress from `AgentState.plan`/`step_results`; see each
  strategy module's docstring).
- `approve_step` — flip an `awaiting_approval` task back to `running` and resume it;
  the strategy itself re-submits the specific pending invocation with
  `pre_approved=True` (see `plan_and_execute._resume_approval`/`react`'s equivalent).
- `cancel` — cooperative: writes `status="cancelled"` directly to the
  `CheckpointStore` without touching any strategy that may currently be running;
  every strategy polls for exactly this between DAG scheduling levels (see
  `plan_and_execute._check_cancelled`).

`build_result` turns a terminal `AgentState` into the user-facing `ExecutionResult`,
reading the final synthesized answer from the convention every strategy follows: the
plan's last step, if it's a `model_call`, has `step_results[step_id]["answer"]`.
"""

from __future__ import annotations

from datetime import UTC, datetime

from agentforge.agents.events import build_event, emit
from agentforge.agents.runtime import AgentDependencies, ExecutionStrategy
from agentforge.agents.strategies.plan_and_execute import PlanAndExecuteStrategy
from agentforge.agents.strategies.planner_executor_verifier import (
    PlannerExecutorVerifierStrategy,
)
from agentforge.agents.strategies.react import ReActStrategy
from agentforge.core.errors import AgentForgeError, PersistenceError
from agentforge.core.models import (
    AgentRunStatus,
    AgentState,
    AgentTask,
    ExecutionPlan,
    ExecutionResult,
)

_TERMINAL_STATUSES: tuple[AgentRunStatus, ...] = ("done", "failed", "budget_exhausted", "cancelled")

_STRATEGIES: dict[str, ExecutionStrategy] = {
    "react": ReActStrategy(),
    "plan_and_execute": PlanAndExecuteStrategy(),
    "planner_executor_verifier": PlannerExecutorVerifierStrategy(),
}


def _task_from_state(state: AgentState) -> AgentTask:
    return AgentTask(
        task_id=state.task_id,
        goal=state.plan.goal,
        strategy=state.strategy,
        budget=state.budget,
        model_id=state.model_id,
        max_replan_rounds=state.max_replan_rounds,
        created_at=state.created_at,
    )


class AgentOrchestrator:
    def __init__(self, deps: AgentDependencies) -> None:
        self._deps = deps

    async def start(self, task: AgentTask) -> AgentState:
        state = AgentState(
            task_id=task.task_id,
            status="running",
            plan=ExecutionPlan(plan_id=f"{task.task_id}-plan", goal=task.goal),
            budget=task.budget,
            strategy=task.strategy,
            model_id=task.model_id,
            max_replan_rounds=task.max_replan_rounds,
            created_at=task.created_at,
            updated_at=datetime.now(UTC),
        )
        await self._deps.checkpoint_store.save_state(state)
        await emit(self._deps, build_event(task.task_id, "task_started", f"starting: {task.goal}"))
        return await self._run(task, state)

    async def resume(self, task_id: str) -> AgentState:
        state = await self._load_or_raise(task_id, "resume")
        if state.status in _TERMINAL_STATUSES:
            return state
        return await self._run(_task_from_state(state), state)

    async def approve_step(self, task_id: str) -> AgentState:
        state = await self._load_or_raise(task_id, "approve")
        if state.status != "awaiting_approval":
            return state
        state = state.model_copy(update={"status": "running", "updated_at": datetime.now(UTC)})
        await self._deps.checkpoint_store.save_state(state)
        await emit(
            self._deps,
            build_event(task_id, "approval_granted", "a human approved the pending step"),
        )
        return await self._run(_task_from_state(state), state)

    async def reject_step(self, task_id: str) -> AgentState:
        state = await self._load_or_raise(task_id, "reject")
        if state.status != "awaiting_approval":
            return state
        strategy = _STRATEGIES[state.strategy]
        state = await strategy.reject_step(_task_from_state(state), state, self._deps)
        if state.status in _TERMINAL_STATUSES and self._deps.memory is not None:
            await self._write_episodic_summary(_task_from_state(state), state)
        return state

    async def cancel(self, task_id: str) -> AgentState:
        state = await self._load_or_raise(task_id, "cancel")
        if state.status in _TERMINAL_STATUSES:
            return state
        state = state.model_copy(update={"status": "cancelled", "updated_at": datetime.now(UTC)})
        await self._deps.checkpoint_store.save_state(state)
        if self._deps.memory is not None:
            await self._write_episodic_summary(_task_from_state(state), state)
        return state

    async def _run(self, task: AgentTask, state: AgentState) -> AgentState:
        strategy = _STRATEGIES[task.strategy]
        try:
            state = await strategy.run(task, state, self._deps)
        except (AgentForgeError, TimeoutError) as exc:
            # Found live while building the dashboard's API: an uncaught strategy
            # error used to leave the last checkpointed state (often still
            # "running") stuck forever for any poller — a direct CLI caller sees the
            # crash, but `GET /v1/agent-tasks/{id}` has no exception to show, just
            # whatever was last saved. Persist a real terminal state before
            # re-raising, so every caller, not just the one that happened to crash,
            # sees the run actually ended.
            state = state.model_copy(update={"status": "failed", "updated_at": datetime.now(UTC)})
            await self._deps.checkpoint_store.save_state(state)
            await emit(self._deps, build_event(task.task_id, "task_failed", f"run crashed: {exc}"))
            if self._deps.memory is not None:
                await self._write_episodic_summary(task, state)
            raise
        if state.status in _TERMINAL_STATUSES and self._deps.memory is not None:
            await self._write_episodic_summary(task, state)
        return state

    async def _write_episodic_summary(self, task: AgentTask, state: AgentState) -> None:
        if self._deps.memory is None:
            return
        result = self.build_result(state)
        source_refs = [e.citation for e in state.evidence] or [f"task:{task.task_id}"]
        await self._deps.memory.write_episodic_summary(
            task_id=task.task_id,
            goal=task.goal,
            summary=result.summary,
            status=state.status,
            source_refs=source_refs,
        )

    async def _load_or_raise(self, task_id: str, action: str) -> AgentState:
        state = await self._deps.checkpoint_store.load_state(task_id)
        if state is None:
            raise PersistenceError(f"no checkpointed state for task {task_id!r} to {action}")
        return state

    @staticmethod
    def build_result(state: AgentState) -> ExecutionResult:
        gaps = [step.step_id for step in state.plan.steps if step.status in ("failed", "skipped")]
        final_step = state.plan.steps[-1] if state.plan.steps else None
        answer = None
        if final_step is not None and final_step.kind == "model_call":
            answer = state.step_results.get(final_step.step_id, {}).get("answer")
        summary = answer if isinstance(answer, str) and answer else _fallback_summary(state)
        return ExecutionResult(
            task_id=state.task_id,
            status=state.status,
            summary=summary,
            evidence=state.evidence,
            gaps=gaps,
            budget_spent=state.budget,
        )


def _fallback_summary(state: AgentState) -> str:
    if state.status == "done":
        return f"completed with {len(state.evidence)} piece(s) of evidence gathered"
    if state.status == "budget_exhausted":
        return "stopped: execution budget exhausted before the goal was satisfied"
    if state.status == "cancelled":
        return "cancelled before completion"
    if state.status == "awaiting_approval":
        return "paused: awaiting human approval for a pending action"
    return "failed to produce a final answer"
