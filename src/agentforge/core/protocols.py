"""Typed interfaces for every swappable subsystem. See docs/ARCHITECTURE.md Section 2
and ADR 0001 for why these are `typing.Protocol` (structural typing) rather than ABCs:
a new model provider, tool, or planner implementation never has to inherit from an
AgentForge base class, only to match a shape.

Most of these have no concrete implementation yet — defining the interface with no
implementation is not a placeholder: a `Protocol` makes no claim about behavior, only
about shape, so there is nothing here that could be mistaken for working
functionality. `Tool` is implemented as of Phase 2 in `agentforge.tools`
(`ToolRegistry`/`ToolExecutor` and the adapters under `agentforge.tools.adapters`);
`ModelProvider` is implemented as of Phase 3 in `agentforge.models`
(`ModelGateway` and the adapters under `agentforge.models.providers`); `Retriever`
and `Reranker` are implemented as of Phase 7 in `agentforge.retrieval` (dense/sparse/
hybrid/filtered/reranking/parent-child/query-decomposition/multi-hop).
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any, Protocol, runtime_checkable

from pydantic import BaseModel

from agentforge.core.models import (
    CompletionChunk,
    CompletionRequest,
    CompletionResponse,
    GoldenScenario,
    InvestigationRun,
    MetricResult,
    ModelCapabilities,
    Plan,
    PlanNode,
    RetrievalResult,
    SemanticFact,
    StepBudget,
    TokenUsage,
    ToolResult,
)


@runtime_checkable
class ModelProvider(Protocol):
    """A frontier or open-weight model backend. Every `complete`/`stream` call must
    return usage/cost/latency on the response — the Budget Controller (Phase 12's
    research contribution) depends on this data existing for every call, not bolted
    on later. Real implementations as of Phase 3: `agentforge.models.providers`
    (OpenAI, Anthropic, local/OpenAI-compatible) and `agentforge.models.gateway.
    ModelGateway` (itself a `ModelProvider`, composing one or more others).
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
    """Episodic (per-run transcript) and semantic (distilled facts) memory."""

    async def append_episodic(self, run_id: str, event: dict[str, Any]) -> None: ...

    async def write_semantic(self, fact: SemanticFact) -> None: ...

    async def query_semantic(self, query: str, k: int) -> list[SemanticFact]: ...


@runtime_checkable
class Planner(Protocol):
    """Builds and revises an investigation's plan DAG."""

    async def plan(self, goal: str, evidence: list[RetrievalResult]) -> Plan: ...

    async def replan(self, plan: Plan, new_evidence: list[RetrievalResult]) -> Plan: ...


@runtime_checkable
class BudgetController(Protocol):
    """Allocates and tracks budget across an investigation's plan nodes. This is
    where the project's original research contribution (adaptive budget-aware
    execution, docs/RESEARCH_PLAN.md) lives, once implemented in Phase 12.
    """

    async def allocate(self, run: InvestigationRun, node: PlanNode) -> StepBudget: ...

    async def record_spend(
        self,
        run_id: str,
        node_id: str,
        usage: TokenUsage,
        cost_usd: float,
        seconds: float,
    ) -> None: ...


@runtime_checkable
class EvaluationMetric(Protocol):
    """Scores a completed run against a golden scenario's ground truth."""

    def score(self, run: InvestigationRun, ground_truth: GoldenScenario) -> MetricResult: ...
