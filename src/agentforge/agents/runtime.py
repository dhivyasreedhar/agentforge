"""`AgentDependencies` — the dependency-injection bundle every execution strategy and
the orchestrator receive: a plain container of `core.protocols`-typed references,
never itself a `Protocol`, and never a concrete `tools`/`models` import (see
`core/protocols.py`'s module docstring for why `ToolCatalog`/`ToolExecutorProtocol`
are shaped exactly like the real `ToolRegistry`/`ToolExecutor`).

`ExecutionStrategy` lives here rather than in `core.protocols` deliberately: unlike
`ModelProvider`/`Tool`/`Retriever` (cross-cutting abstractions other future
subsystems might reference), a strategy is implemented and consumed entirely within
`agentforge.agents` — it has no reason to be a `core`-level abstraction.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Protocol, runtime_checkable

from agentforge.core.models import AgentState, AgentTask, ExecutionEvent
from agentforge.core.protocols import (
    BudgetController,
    CheckpointStore,
    MemoryWriter,
    ModelProvider,
    ToolCatalog,
    ToolExecutorProtocol,
)

OnEvent = Callable[[ExecutionEvent], Awaitable[None]]


@dataclass
class AgentDependencies:
    model: ModelProvider
    tool_catalog: ToolCatalog
    tool_executor: ToolExecutorProtocol
    checkpoint_store: CheckpointStore
    on_event: OnEvent | None = None
    """Optional: called with every `ExecutionEvent` in addition to it being
    persisted via `checkpoint_store.append_event` — the hook a live observability
    stream or frontend would attach to.
    """
    memory: MemoryWriter | None = None
    """Optional, additive: when set, `AgentOrchestrator` writes an episodic summary
    when a task reaches a terminal status. `None` changes nothing about any
    strategy's behavior — memory integration is deliberately this thin, not rewired
    into strategy control flow (see `docs/MEMORY.md`).
    """
    budget_controller: BudgetController | None = None
    """Optional, additive: when set, `plan_and_execute`/`planner_executor_verifier`
    consult it for per-step model-tier/retrieval-depth allocation and for the
    verify/stop decisions. `None` (the default) reproduces the fixed, non-adaptive
    behavior every strategy had before adaptive budget-aware execution existed —
    always `task.model_id`, no retrieval-depth override, verification always runs,
    no early stop — which is itself one of that research contribution's fixed
    baselines ("no adaptive policy at all"), not a placeholder.
    """


@runtime_checkable
class ExecutionStrategy(Protocol):
    """One of ReAct / Plan-and-Execute / Planner-Executor-Verifier — interchangeable
    per `AgentTask.strategy`. Real implementations: `agentforge.agents.strategies.
    {react.ReActStrategy, plan_and_execute.PlanAndExecuteStrategy,
    planner_executor_verifier.PlannerExecutorVerifierStrategy}`.
    """

    strategy_name: str

    async def run(
        self, task: AgentTask, state: AgentState, deps: AgentDependencies
    ) -> AgentState: ...

    async def reject_step(
        self, task: AgentTask, state: AgentState, deps: AgentDependencies
    ) -> AgentState:
        """A human denial of the one pending `awaiting_approval` step — the
        counterpart to `AgentOrchestrator.approve_step`'s resume-via-`run`. No
        tool is re-invoked; each strategy records the denial exactly as it already
        records any other failed step, per that strategy's own recovery semantics
        (ReAct feeds it back to the model and continues; Plan-and-Execute/Planner-
        Executor-Verifier end the run as "failed", with no auto-replan, matching
        the existing precedent that a tool failing even after approval already
        behaves this way). A no-op (returns `state` unchanged) if nothing is
        actually pending.
        """
        ...
