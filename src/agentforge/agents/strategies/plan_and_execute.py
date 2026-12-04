"""Plan-and-Execute strategy: produce one `ExecutionPlan` up front, execute its whole
DAG — independent steps within a topological level run concurrently via
`asyncio.gather` — and allow exactly one bounded replan pass if any step fails.
`AgentTask.max_replan_rounds` still caps this at zero if a caller wants no recovery
at all; otherwise `plan_and_execute` never uses more than one round (that bound is
what distinguishes it from `planner_executor_verifier`, which may use all of them).

A level's steps are read against one snapshot of `state` (safe: a DAG level's steps
never depend on each other) and run truly concurrently; their individual outcomes are
folded back into `state` sequentially, after the whole level finishes, so the
checkpointed snapshot is never written from two coroutines at once, and so budget
spend (one step + whatever tokens/cost/seconds it used) is recorded exactly once per
attempted step.

Additive: when `deps.budget_controller` is set, `_run_step` asks it to
`allocate` each step's model tier/retrieval depth before running it — `StepBudget.
model_tier` is used directly as the `model_id` passed to `deps.model.complete`; a
concrete `BudgetController` (`agentforge.evaluation.policies`) resolves a tier name
to a real model_id itself, since `agents` never imports `agentforge.models` (see
`ARCHITECTURE.md` Section 3). `_execute_dag` also asks `should_stop` after each
level — unrelated to, and never a substitute for, `agents.budget`'s unconditional
hard-budget check just above it, which still runs exactly as before regardless of
whether a `budget_controller` is set.
"""

from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from uuid import uuid4

from agentforge.agents.budget import exhausted_dimension, record_step_spend
from agentforge.agents.events import build_event, emit
from agentforge.agents.grounding import resolve_arguments
from agentforge.agents.planner import StructuredPlanner
from agentforge.agents.runtime import AgentDependencies
from agentforge.agents.scheduler import ready_steps, sink_step_ids, topological_levels
from agentforge.core.models import (
    AgentState,
    AgentTask,
    CompletionMessage,
    CompletionRequest,
    EvidenceReference,
    ExecutionEvent,
    ExecutionEventType,
    PlanStep,
    StepBudget,
    TokenUsage,
    ToolInvocation,
)


@dataclass
class _StepOutcome:
    step_id: str
    status: str
    output: dict[str, object]
    evidence: EvidenceReference | None
    requires_approval: bool
    event: ExecutionEvent
    usage: TokenUsage | None = None
    cost_usd: Decimal = field(default_factory=lambda: Decimal(0))
    seconds: float = 0.0


def _step_by_id(plan_steps: list[PlanStep], step_id: str) -> PlanStep:
    for step in plan_steps:
        if step.step_id == step_id:
            return step
    raise KeyError(step_id)


def _is_retrieval_tool(deps: AgentDependencies, tool_name: str | None) -> bool:
    if tool_name is None:
        return False
    for definition in deps.tool_catalog.list_definitions():
        if definition.name == tool_name:
            return "retrieval" in definition.tags
    return False


class PlanAndExecuteStrategy:
    strategy_name = "plan_and_execute"

    async def run(self, task: AgentTask, state: AgentState, deps: AgentDependencies) -> AgentState:
        planner = StructuredPlanner(
            model=deps.model, model_id=task.model_id, tool_catalog=deps.tool_catalog
        )

        pending = _pending_approval_step(state)
        if pending is not None:
            state = await self._resume_approval(task, state, deps, pending)
            if state.status != "running":
                return state

        if not state.plan.steps:
            plan = await planner.plan(task.goal, state.evidence)
            state = state.model_copy(update={"plan": plan, "updated_at": datetime.now(UTC)})
            await deps.checkpoint_store.save_state(state)
            summary = f"created a plan with {len(plan.steps)} steps"
            await emit(deps, build_event(task.task_id, "plan_created", summary))

        state = await self._execute_dag(task, state, deps)
        if state.status != "failed":
            return state

        if state.replan_rounds_used >= min(1, task.max_replan_rounds):
            await emit(
                deps,
                build_event(
                    task.task_id, "task_failed", "a step failed and no replan round remains"
                ),
            )
            return state

        revised = await planner.replan(state.plan, state.evidence, step_results=state.step_results)
        state = state.model_copy(
            update={
                "plan": revised,
                "replan_rounds_used": state.replan_rounds_used + 1,
                "status": "running",
                "updated_at": datetime.now(UTC),
            }
        )
        await deps.checkpoint_store.save_state(state)
        replan_summary = f"replanned after failure: {len(revised.steps)} steps"
        await emit(deps, build_event(task.task_id, "plan_revised", replan_summary))
        state = await self._execute_dag(task, state, deps)
        if state.status == "failed":
            await emit(
                deps, build_event(task.task_id, "task_failed", "the replanned run also failed")
            )
        return state

    async def _execute_dag(
        self, task: AgentTask, state: AgentState, deps: AgentDependencies
    ) -> AgentState:
        levels = topological_levels(state.plan)
        for level in levels:
            cancelled = await self._check_cancelled(task, deps)
            if cancelled is not None:
                return cancelled

            dimension = exhausted_dimension(state.budget)
            if dimension is not None:
                return await self._exhausted(task, state, deps, dimension)

            runnable = [
                step_id
                for step_id in level
                if _step_by_id(state.plan.steps, step_id).status in ("pending", "ready")
            ]
            if not runnable:
                continue

            outcomes = await asyncio.gather(
                *(self._run_step(task, state, deps, step_id) for step_id in runnable)
            )
            state = self._merge_level(state, outcomes)
            await deps.checkpoint_store.save_state(state)
            # Each step's own resolution (`step_succeeded`/`step_failed`/
            # `step_awaiting_approval`) was previously built but never emitted here
            # — only `step_started` was. `agent events`/`agent replay` silently
            # never showed how or why a step actually resolved.
            for outcome in outcomes:
                await emit(deps, outcome.event)

            approval_needed = next((o for o in outcomes if o.requires_approval), None)
            if approval_needed is not None:
                state = state.model_copy(
                    update={"status": "awaiting_approval", "updated_at": datetime.now(UTC)}
                )
                await deps.checkpoint_store.save_state(state)
                return state

            if any(o.status == "failed" for o in outcomes):
                failed_state = state.model_copy(
                    update={"status": "failed", "updated_at": datetime.now(UTC)}
                )
                await deps.checkpoint_store.save_state(failed_state)
                return failed_state

            if deps.budget_controller is not None:
                stop, reason = await deps.budget_controller.should_stop(task, state)
                if stop:
                    return await self._early_stop(task, state, deps, reason)

        state = state.model_copy(update={"status": "done", "updated_at": datetime.now(UTC)})
        await deps.checkpoint_store.save_state(state)
        await emit(deps, build_event(task.task_id, "task_completed", "plan executed to completion"))
        return state

    def _merge_level(self, state: AgentState, outcomes: list[_StepOutcome]) -> AgentState:
        steps = list(state.plan.steps)
        step_results = dict(state.step_results)
        evidence = list(state.evidence)
        budget = state.budget
        for outcome in outcomes:
            index = next(i for i, s in enumerate(steps) if s.step_id == outcome.step_id)
            new_status = "awaiting_approval" if outcome.requires_approval else outcome.status
            steps[index] = steps[index].model_copy(update={"status": new_status})
            step_results[outcome.step_id] = outcome.output
            if outcome.evidence is not None:
                evidence.append(outcome.evidence)
            if not outcome.requires_approval:
                budget = record_step_spend(
                    budget, usage=outcome.usage, cost_usd=outcome.cost_usd, seconds=outcome.seconds
                )
        plan = state.plan.model_copy(update={"steps": steps})
        return state.model_copy(
            update={
                "plan": plan,
                "step_results": step_results,
                "evidence": evidence,
                "budget": budget,
                "updated_at": datetime.now(UTC),
            }
        )

    async def _run_step(
        self, task: AgentTask, state: AgentState, deps: AgentDependencies, step_id: str
    ) -> _StepOutcome:
        step = _step_by_id(state.plan.steps, step_id)
        await emit(
            deps, build_event(task.task_id, "step_started", step.description, step_id=step_id)
        )

        resolved_args = resolve_arguments(step.tool_arguments or {}, state.step_results)

        step_budget: StepBudget | None = None
        if deps.budget_controller is not None:
            step_budget = await deps.budget_controller.allocate(task, state, step)

        if step.kind == "model_call":
            model_id = step_budget.model_tier if step_budget is not None else task.model_id
            max_tokens = step_budget.max_tokens if step_budget is not None else None
            response = await deps.model.complete(
                CompletionRequest(
                    messages=[
                        CompletionMessage(
                            role="user",
                            content=f"{step.description}\n\nContext:\n{json.dumps(resolved_args)}",
                        )
                    ],
                    model_id=model_id,
                    max_tokens=max_tokens,
                )
            )
            output: dict[str, object] = {"answer": response.text}
            event = build_event(
                task.task_id, "step_succeeded", f"reasoned: {step.description}", step_id=step_id
            )
            outcome = _StepOutcome(
                step_id,
                "done",
                output,
                None,
                False,
                event,
                usage=response.usage,
                cost_usd=response.cost.amount_usd,
                seconds=response.latency_seconds,
            )
            await self._maybe_record_spend(task, deps, outcome)
            return outcome

        if step_budget is not None and _is_retrieval_tool(deps, step.tool_name):
            resolved_args = {
                **resolved_args,
                "k": step_budget.retrieval_k,
                "use_rerank": step_budget.use_rerank,
                "use_multi_hop": step_budget.use_multi_hop,
            }

        invocation = ToolInvocation(
            invocation_id=step_id,
            tool_name=step.tool_name or "",
            arguments=resolved_args,
            requested_at=datetime.now(UTC),
        )
        result = await deps.tool_executor.execute(invocation)

        if not result.ok and result.error is not None and result.error.code == "approval_required":
            event = build_event(
                task.task_id,
                "step_awaiting_approval",
                f"{step.tool_name} requires human approval",
                step_id=step_id,
            )
            return _StepOutcome(step_id, "awaiting_approval", {}, None, True, event)

        if not result.ok:
            message = result.error.message if result.error else "unknown error"
            event = build_event(
                task.task_id, "step_failed", f"{step.tool_name} failed: {message}", step_id=step_id
            )
            # Recorded here (not just in the event above) so a later replan can see
            # *why* this step failed via `state.step_results` — see `planner
            # ._failure_reason`. `result.output` is empty on failure anyway.
            outcome = _StepOutcome(
                step_id,
                "failed",
                {"error": message},
                None,
                False,
                event,
                seconds=result.latency_seconds,
            )
            await self._maybe_record_spend(task, deps, outcome)
            return outcome

        evidence = EvidenceReference(
            evidence_id=str(uuid4()),
            source_step_id=step_id,
            source_kind="tool_result",
            content=json.dumps(result.output)[:2000],
            citation=f"tool:{step.tool_name}",
        )
        event = build_event(
            task.task_id, "step_succeeded", f"{step.tool_name} succeeded", step_id=step_id
        )
        outcome = _StepOutcome(
            step_id, "done", result.output, evidence, False, event, seconds=result.latency_seconds
        )
        await self._maybe_record_spend(task, deps, outcome)
        return outcome

    async def _maybe_record_spend(
        self, task: AgentTask, deps: AgentDependencies, outcome: _StepOutcome
    ) -> None:
        if deps.budget_controller is None:
            return
        usage = (
            outcome.usage
            if outcome.usage is not None
            else TokenUsage(prompt_tokens=0, completion_tokens=0)
        )
        await deps.budget_controller.record_spend(
            task.task_id, outcome.step_id, usage, float(outcome.cost_usd), outcome.seconds
        )

    async def _resume_approval(
        self, task: AgentTask, state: AgentState, deps: AgentDependencies, step: PlanStep
    ) -> AgentState:
        invocation = ToolInvocation(
            invocation_id=step.step_id,
            tool_name=step.tool_name or "",
            arguments=resolve_arguments(step.tool_arguments or {}, state.step_results),
            pre_approved=True,
            requested_at=datetime.now(UTC),
        )
        result = await deps.tool_executor.execute(invocation)

        if not result.ok and result.error is not None and result.error.code == "approval_required":
            still_waiting_event = build_event(
                task.task_id,
                "step_awaiting_approval",
                "still awaiting approval",
                step_id=step.step_id,
            )
            outcome = _StepOutcome(
                step.step_id, "awaiting_approval", {}, None, True, still_waiting_event
            )
        else:
            evidence = (
                EvidenceReference(
                    evidence_id=str(uuid4()),
                    source_step_id=step.step_id,
                    source_kind="tool_result",
                    content=json.dumps(result.output)[:2000],
                    citation=f"tool:{step.tool_name}",
                )
                if result.ok
                else None
            )
            event_type: ExecutionEventType = "approval_granted" if result.ok else "step_failed"
            ran_event = build_event(
                task.task_id,
                event_type,
                f"{step.tool_name} ran after approval",
                step_id=step.step_id,
            )
            outcome = _StepOutcome(
                step.step_id,
                "done" if result.ok else "failed",
                result.output,
                evidence,
                False,
                ran_event,
                seconds=result.latency_seconds,
            )

        state = self._merge_level(state, [outcome])
        new_status = "awaiting_approval" if outcome.requires_approval else "running"
        state = state.model_copy(update={"status": new_status})
        await deps.checkpoint_store.save_state(state)
        await emit(deps, outcome.event)
        return state

    async def reject_step(
        self, task: AgentTask, state: AgentState, deps: AgentDependencies
    ) -> AgentState:
        """A human denial of the one pending step — unlike `approve_step`'s resume,
        there is no tool to run: the step is recorded "failed" directly, exactly as
        `_execute_dag`'s own any-step-failed branch already does, with no auto-replan
        (matching the existing precedent that a tool failing even after approval
        also ends the task without a replan round — see `_resume_approval`'s own
        "else" branch, unchanged by this method).
        """

        pending = _pending_approval_step(state)
        if pending is None:
            return state

        event = build_event(
            task.task_id,
            "approval_denied",
            f"{pending.tool_name} was rejected by a human reviewer",
            step_id=pending.step_id,
        )
        outcome = _StepOutcome(pending.step_id, "failed", {}, None, False, event)
        state = self._merge_level(state, [outcome])
        state = state.model_copy(update={"status": "failed", "updated_at": datetime.now(UTC)})
        await deps.checkpoint_store.save_state(state)
        await emit(deps, event)
        return state

    async def _check_cancelled(self, task: AgentTask, deps: AgentDependencies) -> AgentState | None:
        persisted = await deps.checkpoint_store.load_state(task.task_id)
        if persisted is not None and persisted.status == "cancelled":
            await emit(deps, build_event(task.task_id, "task_cancelled", "run was cancelled"))
            return persisted
        return None

    async def _early_stop(
        self, task: AgentTask, state: AgentState, deps: AgentDependencies, reason: str
    ) -> AgentState:
        """Stops gathering further evidence, but still runs the plan's terminal
        step(s) if they're actually runnable now — skipping them outright used to
        mean "done" sometimes meant no `IncidentReport` (or other goal-mandated
        final output) was ever produced, silently defeating the one thing the task
        was actually asked for. A sink step whose own dependencies never finished
        (because *they* got skipped) still can't run with integrity and is left
        skipped, same as before.
        """
        completed = {s.step_id for s in state.plan.steps if s.status == "done"}
        sinks = sink_step_ids(state.plan)
        runnable_sinks = [
            step_id for step_id in ready_steps(state.plan, completed) if step_id in sinks
        ]

        if runnable_sinks:
            outcomes = await asyncio.gather(
                *(self._run_step(task, state, deps, step_id) for step_id in runnable_sinks)
            )
            state = self._merge_level(state, outcomes)
            for outcome in outcomes:
                await emit(deps, outcome.event)

        steps = [
            step.model_copy(update={"status": "skipped"})
            if step.status in ("pending", "ready")
            else step
            for step in state.plan.steps
        ]
        plan = state.plan.model_copy(update={"steps": steps})
        state = state.model_copy(
            update={"plan": plan, "status": "done", "updated_at": datetime.now(UTC)}
        )
        await deps.checkpoint_store.save_state(state)
        await emit(deps, build_event(task.task_id, "early_stop", reason))
        return state

    async def _exhausted(
        self, task: AgentTask, state: AgentState, deps: AgentDependencies, dimension: str
    ) -> AgentState:
        state = state.model_copy(
            update={"status": "budget_exhausted", "updated_at": datetime.now(UTC)}
        )
        await deps.checkpoint_store.save_state(state)
        await emit(
            deps,
            build_event(
                task.task_id,
                "budget_exhausted",
                f"budget exhausted: {dimension}",
                data={"dimension": dimension},
            ),
        )
        return state


def _pending_approval_step(state: AgentState) -> PlanStep | None:
    for step in state.plan.steps:
        if step.status == "awaiting_approval":
            return step
    return None
