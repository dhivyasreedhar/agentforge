"""ReAct strategy: a single interleaved loop of model-driven tool selection and tool
execution, using the model's native tool-calling rather than a separately-produced
plan. Each turn becomes one more `PlanStep` appended to `state.plan` — not because
ReAct plans ahead, but so every strategy's run is checkpointed and visualized the
same way (a growing DAG of steps), and so a crash mid-loop can be resumed by
replaying the already-`done` steps back into the model's message history.

A failed tool call is fed back to the model as the tool turn's content rather than
halting the run — the model seeing its own failure and adapting is exactly what
distinguishes ReAct's recovery from the other two strategies' explicit replanning.
Only `approval_required` halts the loop, since that genuinely needs a human.

Convention shared by all three strategies: the run's final synthesized answer is
recorded as `state.step_results[<final_step_id>]["answer"]` on a `model_call` step
with no `tool_name` — the orchestrator reads this to build `ExecutionResult.summary`.
`EvidenceReference`s, by contrast, only ever come from real tool/retrieval output
(`EvidenceSourceKind` has no "model" variant) — a model's own say-so is never treated
as evidence.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from uuid import uuid4

from agentforge.agents.budget import exhausted_dimension, record_step_spend
from agentforge.agents.events import build_event, emit
from agentforge.agents.runtime import AgentDependencies
from agentforge.core.models import (
    AgentState,
    AgentTask,
    CompletionMessage,
    CompletionRequest,
    EvidenceReference,
    ModelToolCall,
    ModelToolSpec,
    PlanStep,
    StepDependency,
    ToolDefinition,
    ToolError,
    ToolInvocation,
    ToolResult,
)

_SYSTEM_PROMPT_TEMPLATE = (
    "You are an autonomous investigation agent. Goal: {goal}\n"
    "Use the available tools as needed to gather real evidence before answering. "
    "When you have enough evidence, respond with your final answer in plain text "
    "and call no further tools."
)


def _tool_spec(definition: ToolDefinition) -> ModelToolSpec:
    return ModelToolSpec(
        name=definition.name,
        description=definition.description,
        parameters=definition.input_schema,
    )


def _reconstruct_messages(task: AgentTask, state: AgentState) -> list[CompletionMessage]:
    messages = [
        CompletionMessage(role="system", content=_SYSTEM_PROMPT_TEMPLATE.format(goal=task.goal))
    ]
    for step in state.plan.steps:
        if step.kind != "tool_call" or step.status not in ("done", "failed"):
            continue
        messages.append(
            CompletionMessage(
                role="assistant",
                content="",
                tool_calls=[
                    ModelToolCall(
                        id=step.step_id,
                        name=step.tool_name or "",
                        arguments=step.tool_arguments or {},
                    )
                ],
            )
        )
        output = state.step_results.get(step.step_id, {})
        messages.append(
            CompletionMessage(role="tool", content=json.dumps(output), tool_call_id=step.step_id)
        )
    return messages


def _replace_last_step(state: AgentState, updated: PlanStep) -> AgentState:
    steps = [*state.plan.steps[:-1], updated]
    return state.model_copy(update={"plan": state.plan.model_copy(update={"steps": steps})})


def _pending_approval_step(state: AgentState) -> PlanStep | None:
    if not state.plan.steps:
        return None
    last = state.plan.steps[-1]
    return last if last.status == "awaiting_approval" else None


class ReActStrategy:
    strategy_name = "react"

    async def run(self, task: AgentTask, state: AgentState, deps: AgentDependencies) -> AgentState:
        tool_specs = [_tool_spec(d) for d in deps.tool_catalog.list_definitions()]

        pending = _pending_approval_step(state)
        if pending is not None:
            invocation = ToolInvocation(
                invocation_id=pending.step_id,
                tool_name=pending.tool_name or "",
                arguments=pending.tool_arguments or {},
                pre_approved=True,
                requested_at=datetime.now(UTC),
            )
            result = await deps.tool_executor.execute(invocation)
            state, requires_approval = await self._record_tool_result(
                task, state, deps, pending, result
            )
            if requires_approval:
                return state

        messages = _reconstruct_messages(task, state)
        return await self._loop(task, state, deps, tool_specs, messages)

    async def reject_step(
        self, task: AgentTask, state: AgentState, deps: AgentDependencies
    ) -> AgentState:
        """Mirrors `run`'s own pending-approval resolution, but synthesizes a human
        denial (`ToolError(code="permission_denied")`) instead of re-invoking the
        tool — reuses `_record_tool_result` exactly, so a rejected step is recorded
        the same way any other failed tool call is: fed back to the model as the
        tool turn's content, never halting the run (see module docstring).
        """

        pending = _pending_approval_step(state)
        if pending is None:
            return state

        denied = ToolResult(
            invocation_id=pending.step_id,
            tool_name=pending.tool_name or "",
            ok=False,
            error=ToolError(
                code="permission_denied", message="rejected by a human reviewer", retryable=False
            ),
            latency_seconds=0.0,
        )
        state, requires_approval = await self._record_tool_result(
            task, state, deps, pending, denied
        )
        if requires_approval:
            return state

        tool_specs = [_tool_spec(d) for d in deps.tool_catalog.list_definitions()]
        messages = _reconstruct_messages(task, state)
        return await self._loop(task, state, deps, tool_specs, messages)

    async def _loop(
        self,
        task: AgentTask,
        state: AgentState,
        deps: AgentDependencies,
        tool_specs: list[ModelToolSpec],
        messages: list[CompletionMessage],
    ) -> AgentState:
        while True:
            dimension = exhausted_dimension(state.budget)
            if dimension is not None:
                return await self._exhausted(task, state, deps, dimension)

            request = CompletionRequest(messages=messages, model_id=task.model_id, tools=tool_specs)
            response = await deps.model.complete(request)
            state = state.model_copy(
                update={
                    "budget": record_step_spend(
                        state.budget, usage=response.usage, cost_usd=response.cost.amount_usd
                    ),
                    "updated_at": datetime.now(UTC),
                }
            )

            if not response.tool_calls:
                return await self._finish(task, state, deps, response.text)

            messages.append(
                CompletionMessage(
                    role="assistant", content=response.text, tool_calls=response.tool_calls
                )
            )
            for call in response.tool_calls:
                step = PlanStep(
                    step_id=call.id,
                    description=f"call {call.name}",
                    kind="tool_call",
                    tool_name=call.name,
                    tool_arguments=call.arguments,
                    status="running",
                )
                plan = state.plan.model_copy(update={"steps": [*state.plan.steps, step]})
                state = state.model_copy(update={"plan": plan})
                await deps.checkpoint_store.save_state(state)
                await emit(
                    deps,
                    build_event(
                        task.task_id, "step_started", f"calling {call.name}", step_id=step.step_id
                    ),
                )

                invocation = ToolInvocation(
                    invocation_id=call.id,
                    tool_name=call.name,
                    arguments=call.arguments,
                    requested_at=datetime.now(UTC),
                )
                result = await deps.tool_executor.execute(invocation)
                state, requires_approval = await self._record_tool_result(
                    task, state, deps, step, result
                )
                if requires_approval:
                    return state

                output = state.step_results.get(step.step_id, {})
                messages.append(
                    CompletionMessage(role="tool", content=json.dumps(output), tool_call_id=call.id)
                )

    async def _record_tool_result(
        self,
        task: AgentTask,
        state: AgentState,
        deps: AgentDependencies,
        step: PlanStep,
        result: ToolResult,
    ) -> tuple[AgentState, bool]:
        if not result.ok and result.error is not None and result.error.code == "approval_required":
            state = _replace_last_step(
                state, step.model_copy(update={"status": "awaiting_approval"})
            )
            state = state.model_copy(
                update={"status": "awaiting_approval", "updated_at": datetime.now(UTC)}
            )
            await deps.checkpoint_store.save_state(state)
            await emit(
                deps,
                build_event(
                    task.task_id,
                    "step_awaiting_approval",
                    f"{step.tool_name} requires human approval",
                    step_id=step.step_id,
                ),
            )
            return state, True

        new_status = "done" if result.ok else "failed"
        state = _replace_last_step(state, step.model_copy(update={"status": new_status}))
        state = state.model_copy(
            update={
                "step_results": {**state.step_results, step.step_id: result.output},
                "updated_at": datetime.now(UTC),
            }
        )
        if result.ok:
            evidence = EvidenceReference(
                evidence_id=str(uuid4()),
                source_step_id=step.step_id,
                source_kind="tool_result",
                content=json.dumps(result.output)[:2000],
                citation=f"tool:{step.tool_name}",
            )
            state = state.model_copy(update={"evidence": [*state.evidence, evidence]})
            event = build_event(
                task.task_id, "step_succeeded", f"{step.tool_name} succeeded", step_id=step.step_id
            )
        else:
            message = result.error.message if result.error else "unknown error"
            event = build_event(
                task.task_id,
                "step_failed",
                f"{step.tool_name} failed: {message}",
                step_id=step.step_id,
            )
        await deps.checkpoint_store.save_state(state)
        await emit(deps, event)
        return state, False

    async def _finish(
        self, task: AgentTask, state: AgentState, deps: AgentDependencies, text: str
    ) -> AgentState:
        step_id = str(uuid4())
        step = PlanStep(
            step_id=step_id, description="synthesize final answer", kind="model_call", status="done"
        )
        dependencies = state.plan.dependencies
        if state.plan.steps:
            dependencies = [
                *dependencies,
                StepDependency(step_id=step_id, depends_on_step_id=state.plan.steps[-1].step_id),
            ]
        plan = state.plan.model_copy(
            update={"steps": [*state.plan.steps, step], "dependencies": dependencies}
        )
        state = state.model_copy(
            update={
                "plan": plan,
                "status": "done",
                "step_results": {**state.step_results, step_id: {"answer": text}},
                "updated_at": datetime.now(UTC),
            }
        )
        await deps.checkpoint_store.save_state(state)
        await emit(
            deps,
            build_event(task.task_id, "task_completed", "produced a final answer", step_id=step_id),
        )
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
