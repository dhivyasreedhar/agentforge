"""Planner-Executor-Verifier strategy: plan, execute the DAG, then ask a `Verifier`
whether the evidence actually satisfies the goal. If not, replan with the gathered
evidence and go again — bounded by `AgentTask.max_replan_rounds`, unlike
`plan_and_execute`'s fixed single replan. DAG execution itself (concurrency,
cancellation, budget checks, approval handling) is identical to `plan_and_execute`'s,
so it's reused directly rather than re-implemented — the only new behavior here is
the verify-then-maybe-replan loop around it.

Additive: when `deps.budget_controller` is set and its `should_verify` returns
`False` for the current state, the verifier call is skipped entirely and the
executor's "done" state is accepted as-is -- the hook a disabled-verification
ablation needs to actually save the verifier's model call, not just ignore its
result.
"""

from __future__ import annotations

from datetime import UTC, datetime

from agentforge.agents.events import build_event, emit
from agentforge.agents.planner import StructuredPlanner
from agentforge.agents.runtime import AgentDependencies
from agentforge.agents.strategies.plan_and_execute import PlanAndExecuteStrategy
from agentforge.agents.verifier import StructuredVerifier
from agentforge.core.models import AgentState, AgentTask


class PlannerExecutorVerifierStrategy:
    strategy_name = "planner_executor_verifier"

    def __init__(self) -> None:
        self._executor = PlanAndExecuteStrategy()

    async def run(self, task: AgentTask, state: AgentState, deps: AgentDependencies) -> AgentState:
        planner = StructuredPlanner(
            model=deps.model, model_id=task.model_id, tool_catalog=deps.tool_catalog
        )
        verifier = StructuredVerifier(model=deps.model, model_id=task.model_id)

        while True:
            state = await self._executor.run(task, state, deps)
            if state.status != "done":
                return state

            skip_verification = (
                deps.budget_controller is not None
                and not await deps.budget_controller.should_verify(task, state)
            )
            if skip_verification:
                await emit(
                    deps,
                    build_event(
                        task.task_id,
                        "verification_completed",
                        "verification skipped by budget policy",
                        data={"skipped": True},
                    ),
                )
                return state

            sufficient, confidence, summary = await verifier.verify(task.goal, state.evidence)
            await emit(
                deps,
                build_event(
                    task.task_id,
                    "verification_completed",
                    summary,
                    data={"sufficient": sufficient, "confidence": confidence},
                ),
            )

            if sufficient:
                return state

            if state.replan_rounds_used >= task.max_replan_rounds:
                state = state.model_copy(
                    update={"status": "failed", "updated_at": datetime.now(UTC)}
                )
                await deps.checkpoint_store.save_state(state)
                await emit(
                    deps,
                    build_event(
                        task.task_id,
                        "task_failed",
                        f"evidence still insufficient after {state.replan_rounds_used} "
                        "replan round(s); giving up",
                    ),
                )
                return state

            revised = await planner.replan(
                state.plan, state.evidence, step_results=state.step_results
            )
            state = state.model_copy(
                update={
                    "plan": revised,
                    "replan_rounds_used": state.replan_rounds_used + 1,
                    "status": "running",
                    "updated_at": datetime.now(UTC),
                }
            )
            await deps.checkpoint_store.save_state(state)
            replan_summary = f"replanned after insufficient evidence: {len(revised.steps)} steps"
            await emit(deps, build_event(task.task_id, "plan_revised", replan_summary))

    async def reject_step(
        self, task: AgentTask, state: AgentState, deps: AgentDependencies
    ) -> AgentState:
        """DAG execution (including approval handling) is `plan_and_execute`'s —
        delegate directly, same as `run` does for the happy path."""

        return await self._executor.reject_step(task, state, deps)
