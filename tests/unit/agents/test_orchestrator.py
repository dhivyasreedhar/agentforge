"""`AgentOrchestrator`'s own lifecycle guarantees — distinct from the strategy-level
tests in `test_react.py`/`test_plan_and_execute.py`/`test_planner_executor_verifier.py`,
which exercise each `ExecutionStrategy` directly, not the orchestrator wrapping it.
"""

from __future__ import annotations

import pytest

from agentforge.agents import orchestrator as orchestrator_module
from agentforge.agents.checkpoint import InMemoryCheckpointStore
from agentforge.agents.orchestrator import AgentOrchestrator
from agentforge.agents.runtime import AgentDependencies
from agentforge.core.errors import PlanningError
from tests.fakes import FakeModelProvider
from tests.unit.agents._fakes import FakeToolCatalog, FakeToolExecutor
from tests.unit.agents.test_react import _task


class _CrashingStrategy:
    async def run(self, task, state, deps):  # type: ignore[no-untyped-def]
        raise PlanningError("the planner model named an unknown tool")


async def test_a_strategy_crash_is_persisted_as_a_failed_terminal_state(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Found live running a real llama3.2:3b incident investigation through the
    Phase 12 API: before this fix, an uncaught `PlanningError` left the checkpointed
    state at whatever was last saved (often still "running"), so a poller (the API,
    a future resume) saw a task stuck running forever with no sign anything failed.
    """

    monkeypatch.setitem(orchestrator_module._STRATEGIES, "react", _CrashingStrategy())
    checkpoint_store = InMemoryCheckpointStore()
    deps = AgentDependencies(
        model=FakeModelProvider(responses=[]),
        tool_catalog=FakeToolCatalog([]),
        tool_executor=FakeToolExecutor(),
        checkpoint_store=checkpoint_store,
    )
    orchestrator = AgentOrchestrator(deps)
    task = _task(strategy="react")

    with pytest.raises(PlanningError):
        await orchestrator.start(task)

    saved = await checkpoint_store.load_state(task.task_id)
    assert saved is not None
    assert saved.status == "failed"
