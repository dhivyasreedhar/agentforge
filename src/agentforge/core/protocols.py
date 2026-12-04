"""Typed interfaces for every swappable subsystem. See docs/ARCHITECTURE.md Section 2
and ADR 0001 for why these are `typing.Protocol` (structural typing) rather than ABCs:
a new model provider, tool, or planner implementation never has to inherit from an
AgentForge base class, only to match a shape.

Every protocol here has at least one real implementation (see each protocol's own
docstring for exactly which class) — defining the interface ahead of the
implementation was never a placeholder: a `Protocol` makes no claim about behavior,
only about shape, so there was nothing here that could be mistaken for working
functionality even before the real classes existed. `Tool` is implemented in
`agentforge.tools` (`ToolRegistry`/`ToolExecutor` and the adapters under
`agentforge.tools.adapters`) — `ToolCatalog`/`ToolExecutorProtocol` below are
deliberately shaped to match those real classes exactly, so they satisfy these
protocols with no adapter code and no import from `agentforge.agents` back into
`agentforge.tools` (see ARCHITECTURE.md Section 3's "`agents` depends on protocols
from `core`, never on `tools`'/`models`' concrete classes" rule, which
`agentforge.agents` honors). `ModelProvider` is implemented in `agentforge.models`
(`ModelGateway` and the adapters under `agentforge.models.providers`); `Retriever`
and `Reranker` are implemented in `agentforge.retrieval`
(dense/sparse/hybrid/filtered/reranking/parent-child/query-decomposition/multi-hop);
`CheckpointStore` is implemented in `agentforge.agents.checkpoint`
(`InMemoryCheckpointStore`, `PostgresCheckpointStore`); `MemoryStore` is implemented
in `agentforge.memory.store` (`InMemoryMemoryStore`, `PostgresMemoryStore`).
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Protocol, runtime_checkable

from pydantic import BaseModel

from agentforge.core.models import (
    AgentState,
    AgentTask,
    CompletionChunk,
    CompletionRequest,
    CompletionResponse,
    EvidenceReference,
    ExecutionEvent,
    ExecutionPlan,
    GoldenScenario,
    MemoryQuery,
    MemoryRecord,
    MetricResult,
    ModelCapabilities,
    PlanStep,
    RetrievalResult,
    ScoringContext,
    StepBudget,
    TokenUsage,
    ToolDefinition,
    ToolInvocation,
    ToolResult,
    ToolSourceKind,
)


@runtime_checkable
class ModelProvider(Protocol):
    """A frontier or open-weight model backend. Every `complete`/`stream` call must
    return usage/cost/latency on the response — the Budget Controller (adaptive
    budget-aware execution's research contribution) depends on this data existing
    for every call, not bolted on later. Real implementations: `agentforge.models.
    providers` (OpenAI, Anthropic, local/OpenAI-compatible) and `agentforge.models.
    gateway.ModelGateway` (itself a `ModelProvider`, composing one or more others).
    """

    provider_name: str

    async def complete(self, request: CompletionRequest) -> CompletionResponse: ...

    # Deliberately not `async def`: every real implementation is an
    # `async def ... yield ...` generator, and calling one returns the
    # `AsyncIterator` directly (no `await` needed) — exactly what this plain `def`
    # signature says. Declaring it `async def -> AsyncIterator[...]` would instead
    # describe a coroutine that, once awaited, *produces* an iterator — the wrong
    # shape for how every implementation and caller actually uses this method.
    def stream(self, request: CompletionRequest) -> AsyncIterator[CompletionChunk]: ...

    async def capabilities(self, model_id: str) -> ModelCapabilities: ...


@runtime_checkable
class Tool(Protocol):
    """A single typed, sandboxed capability the agent can invoke."""

    name: str
    description: str
    input_schema: type[BaseModel]

    async def execute(self, input: BaseModel) -> ToolResult: ...


@runtime_checkable
class ToolCatalog(Protocol):
    """Tool discovery — the structural shape of `agentforge.tools.registry.
    ToolRegistry`, depended on here by name/signature only, never by import.
    """

    def list_definitions(self) -> list[ToolDefinition]: ...

    def discover(
        self,
        *,
        query: str | None = None,
        tags: list[str] | None = None,
        source_kind: ToolSourceKind | None = None,
    ) -> list[ToolDefinition]: ...


@runtime_checkable
class ToolExecutorProtocol(Protocol):
    """Tool execution — the structural shape of `agentforge.tools.executor.
    ToolExecutor`, depended on here by name/signature only, never by import.
    """

    async def execute(self, invocation: ToolInvocation) -> ToolResult: ...

    async def invoke_many(self, invocations: list[ToolInvocation]) -> dict[str, ToolResult]: ...


@runtime_checkable
class Retriever(Protocol):
    """Dense/sparse/hybrid retrieval over indexed content. Real implementations:
    `agentforge.retrieval.{dense,sparse,hybrid,filtered,parent_child,
    query_decomposition,multi_hop}`.
    """

    async def retrieve(self, query: str, k: int) -> list[RetrievalResult]: ...


@runtime_checkable
class Reranker(Protocol):
    """Reranks retrieved results against a query. Real implementation:
    `agentforge.retrieval.reranking.CrossEncoderReranker`.
    """

    async def rerank(self, query: str, results: list[RetrievalResult]) -> list[RetrievalResult]: ...


@runtime_checkable
class MemoryStore(Protocol):
    """Generic CRUD+query persistence for a `MemoryRecord`, uniform across all five
    memory kinds (working/session/episodic/semantic/procedural) — kind-specific
    behavior (scoring, dedup, expiration, contradiction handling, write validation)
    is layered on top in `agentforge.memory`, not part of this Protocol. `get`/
    `delete` take `tenant_id` and must return `None`/no-op on a tenant mismatch
    rather than relying on callers to filter correctly — tenant isolation is enforced
    inside the store. Real implementations: `agentforge.memory.store.
    {InMemoryMemoryStore, PostgresMemoryStore}`.
    """

    async def write(self, record: MemoryRecord) -> None: ...

    async def get(self, record_id: str, *, tenant_id: str | None = None) -> MemoryRecord | None: ...

    async def query(self, query: MemoryQuery) -> list[MemoryRecord]: ...

    async def delete(self, record_id: str, *, tenant_id: str | None = None) -> None: ...


@runtime_checkable
class MemoryWriter(Protocol):
    """The narrow slice of memory functionality `agents` depends on: writing an
    episodic summary at task completion. Shaped to match `agentforge.memory.manager.
    MemoryManager.write_episodic_summary` exactly, the same `ToolCatalog`/
    `ToolExecutorProtocol` pattern that lets `agents` depend on `memory`'s real shape
    without ever importing `agentforge.memory`'s concrete module (ARCHITECTURE.md
    Section 3's layering rule).
    """

    async def write_episodic_summary(
        self,
        *,
        task_id: str,
        goal: str,
        summary: str,
        status: str,
        source_refs: list[str],
        tenant_id: str | None = None,
    ) -> MemoryRecord: ...


@runtime_checkable
class CheckpointStore(Protocol):
    """Persists and restores an `AgentTask` run's resumable state and its append-only
    execution event log — `ARCHITECTURE.md` Section 6's dual event-log + state-
    snapshot design. Real implementations: `agentforge.agents.checkpoint.
    {InMemoryCheckpointStore, PostgresCheckpointStore}`.
    """

    async def save_state(self, state: AgentState) -> None: ...

    async def load_state(self, task_id: str) -> AgentState | None: ...

    async def append_event(self, event: ExecutionEvent) -> None: ...

    async def list_events(self, task_id: str) -> list[ExecutionEvent]: ...


@runtime_checkable
class Planner(Protocol):
    """Builds and revises an agent task's `ExecutionPlan` DAG. Real implementation:
    `agentforge.agents.planner.StructuredPlanner`.
    """

    async def plan(self, goal: str, evidence: list[EvidenceReference]) -> ExecutionPlan: ...

    async def replan(
        self, plan: ExecutionPlan, new_evidence: list[EvidenceReference]
    ) -> ExecutionPlan: ...


@runtime_checkable
class Verifier(Protocol):
    """Assesses whether accumulated evidence satisfies a goal's completion criteria,
    with an explicit uncertainty signal — real implementation:
    `agentforge.agents.verifier.StructuredVerifier`.
    """

    async def verify(self, goal: str, evidence: list[EvidenceReference]) -> tuple[bool, float, str]:
        """Returns `(sufficient, confidence, summary)` — `confidence` in `[0, 1]`,
        `summary` a concise, human-readable rationale, never raw chain-of-thought.
        """
        ...


@runtime_checkable
class BudgetController(Protocol):
    """Allocates and tracks budget across an agent task's plan steps — the
    project's original research contribution (adaptive budget-aware execution,
    docs/RESEARCH_PLAN.md), implemented for real:
    `agentforge.evaluation.policies.{fixed.FixedCheapPolicy, fixed.
    FixedExpensivePolicy, fixed.FixedEvenSplitPolicy, heuristic.
    HeuristicAdaptivePolicy, learned.LearnedRoutingPolicy}`. The fixed-policy
    budget *enforcement* (is any dimension exhausted) that every strategy actually
    uses today lives in `agentforge.agents.budget` instead, unconditionally and
    independently of any `BudgetController` — this is what keeps hard budgets
    enforced regardless of what a routing decision below chooses.

    `should_verify`/`should_stop` were added once adaptive budget-aware execution
    was actually implemented — the original design sketch only had
    `allocate`/`record_spend`, which turned out to cover only the per-step
    model-tier/retrieval-depth decision, not the two run-level decisions ("is
    another verification pass worth its cost," "should execution stop before the
    plan's remaining steps run") the research design also needs. Growing a
    design-sketch Protocol on arrival at its real implementation has precedent
    (`MemoryStore` for the memory subsystem, `CheckpointStore` for the agent
    engine).
    """

    async def allocate(self, task: AgentTask, state: AgentState, step: PlanStep) -> StepBudget:
        """Takes `state`, not just `task`/`step`, because the heuristic and learned
        policies' routing decision depends on `evaluation.features.compute_features`,
        which itself needs the live `AgentState` (evidence gathered so far, prior
        step failures, remaining budget) — not just the static original task.
        """
        ...

    async def record_spend(
        self,
        task_id: str,
        step_id: str,
        usage: TokenUsage,
        cost_usd: float,
        seconds: float,
    ) -> None: ...

    async def should_verify(self, task: AgentTask, state: AgentState) -> bool: ...

    async def should_stop(self, task: AgentTask, state: AgentState) -> tuple[bool, str]:
        """Returns `(stop, reason)` — `reason` is a concise, human-readable rationale
        suitable for an `ExecutionEvent.summary`, never raw model chain-of-thought,
        same convention as `Verifier.verify`'s `summary`.
        """
        ...


@runtime_checkable
class EvaluationMetric(Protocol):
    """Scores a completed agent task's result against a golden scenario's ground
    truth. Real implementations: `agentforge.evaluation.metrics.
    {AffectedServiceMatch, RootCauseKeywordMatch, Cost, Latency}`.
    """

    def score(self, context: ScoringContext, ground_truth: GoldenScenario) -> MetricResult: ...
