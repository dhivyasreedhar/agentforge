"""The one composition root in `agentforge.agents` — mirrors `cli.py`'s existing
precedent of importing concrete `tools`/`models`/`integrations` modules to wire a
real `AgentDependencies` for a caller who just wants to run a task end to end. Every
other module in this package depends only on `core.protocols` (see
`core/protocols.py`'s module docstring for why `ToolCatalog`/`ToolExecutorProtocol`
are shaped exactly like the real `ToolRegistry`/`ToolExecutor`); this one is the
deliberate, documented exception.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from agentforge.agents.checkpoint import InMemoryCheckpointStore, PostgresCheckpointStore
from agentforge.agents.orchestrator import AgentOrchestrator
from agentforge.agents.runtime import AgentDependencies, OnEvent
from agentforge.core.config import Settings, get_settings
from agentforge.core.models import AgentState, AgentTask, ExecutionEvent, ExecutionResult
from agentforge.core.protocols import CheckpointStore
from agentforge.integrations.github_common import build_github_client
from agentforge.integrations.registry_setup import build_default_registry
from agentforge.models.capability_registry import ModelCapabilityRegistry
from agentforge.models.gateway import ModelGateway
from agentforge.models.providers.anthropic import AnthropicProvider, build_anthropic_client
from agentforge.models.providers.local_openai_compatible import (
    LocalOpenAICompatibleProvider,
    build_local_model_client,
)
from agentforge.models.providers.openai import OpenAIProvider, build_openai_client
from agentforge.tools.executor import ToolExecutor

DEFAULT_MODEL_REGISTRY_CONFIG = Path("configs/models/registry.yaml")


@asynccontextmanager
async def build_dependencies(
    settings: Settings | None = None, *, on_event: OnEvent | None = None
) -> AsyncIterator[AgentDependencies]:
    """Wires real Phase 2 tools + Phase 3 model gateway + a `CheckpointStore`
    (`PostgresCheckpointStore` when `settings.database_url` is configured, else
    `InMemoryCheckpointStore` — honestly process-local only, per its own docstring)
    into one `AgentDependencies`, and tears every opened client/connection back down
    on exit.
    """

    settings = settings or get_settings()
    registry = ModelCapabilityRegistry.from_yaml(DEFAULT_MODEL_REGISTRY_CONFIG)
    openai_client = build_openai_client(settings)
    anthropic_client = build_anthropic_client(settings)
    local_client = build_local_model_client(settings)
    github_client = build_github_client(settings)
    postgres_store: PostgresCheckpointStore | None = None
    try:
        gateway = ModelGateway(
            {
                "openai": OpenAIProvider(client=openai_client, registry=registry),
                "anthropic": AnthropicProvider(client=anthropic_client, registry=registry),
                "local": LocalOpenAICompatibleProvider(client=local_client, registry=registry),
            },
            registry,
        )
        tool_registry = build_default_registry(settings, github_client=github_client)
        executor = ToolExecutor(tool_registry)

        checkpoint_store: CheckpointStore
        if settings.database_url is not None:
            postgres_store = PostgresCheckpointStore(str(settings.database_url))
            await postgres_store.connect()
            checkpoint_store = postgres_store
        else:
            checkpoint_store = InMemoryCheckpointStore()

        yield AgentDependencies(
            model=gateway,
            tool_catalog=tool_registry,
            tool_executor=executor,
            checkpoint_store=checkpoint_store,
            on_event=on_event,
        )
    finally:
        if postgres_store is not None:
            await postgres_store.aclose()
        for client in (openai_client, anthropic_client, local_client, github_client):
            await client.aclose()


async def run_agent_task(
    task: AgentTask, *, settings: Settings | None = None, on_event: OnEvent | None = None
) -> ExecutionResult:
    async with build_dependencies(settings, on_event=on_event) as deps:
        orchestrator = AgentOrchestrator(deps)
        state = await orchestrator.start(task)
        return orchestrator.build_result(state)


async def resume_agent_task(
    task_id: str, *, settings: Settings | None = None, on_event: OnEvent | None = None
) -> ExecutionResult:
    async with build_dependencies(settings, on_event=on_event) as deps:
        orchestrator = AgentOrchestrator(deps)
        state = await orchestrator.resume(task_id)
        return orchestrator.build_result(state)


async def approve_step(
    task_id: str, *, settings: Settings | None = None, on_event: OnEvent | None = None
) -> ExecutionResult:
    async with build_dependencies(settings, on_event=on_event) as deps:
        orchestrator = AgentOrchestrator(deps)
        state = await orchestrator.approve_step(task_id)
        return orchestrator.build_result(state)


async def cancel_agent_task(task_id: str, *, settings: Settings | None = None) -> AgentState:
    async with build_dependencies(settings) as deps:
        orchestrator = AgentOrchestrator(deps)
        return await orchestrator.cancel(task_id)


async def get_task_status(task_id: str, *, settings: Settings | None = None) -> AgentState | None:
    async with build_dependencies(settings) as deps:
        return await deps.checkpoint_store.load_state(task_id)


async def get_task_events(
    task_id: str, *, settings: Settings | None = None
) -> list[ExecutionEvent]:
    async with build_dependencies(settings) as deps:
        return await deps.checkpoint_store.list_events(task_id)
