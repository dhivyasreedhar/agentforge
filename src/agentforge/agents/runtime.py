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
    """Optional, additive (Phase 8): when set, `AgentOrchestrator` writes an
    episodic summary when a task reaches a terminal status. `None` changes nothing
    about any strategy's behavior — memory integration is deliberately this thin,
    not rewired into strategy control flow (see `docs/MEMORY.md`).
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
