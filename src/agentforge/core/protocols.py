"""Typed interfaces for every swappable subsystem. See docs/ARCHITECTURE.md Section 2
and ADR 0001 for why these are `typing.Protocol` (structural typing) rather than ABCs:
a new model provider, tool, or planner implementation never has to inherit from an
AgentForge base class, only to match a shape.

No concrete implementation of any of these exists yet — that starts in Phase 1 and
later. Defining the interface now, with no implementation, is not a placeholder: a
`Protocol` makes no claim about behavior, only about shape, so there is nothing here
that could be mistaken for working functionality.
"""

from __future__ import annotations

from typing import Any, Protocol, runtime_checkable

from pydantic import BaseModel

from agentforge.core.models import (
    CompletionRequest,
    CompletionResponse,
    GoldenScenario,
    InvestigationRun,
    MetricResult,
    Plan,
    PlanNode,
    RetrievedChunk,
    SemanticFact,
    StepBudget,
    TokenUsage,
    ToolResult,
)


@runtime_checkable
class ModelProvider(Protocol):
    """A frontier or open-weight model backend. Every `complete` call must return
    usage/cost/latency on the response — the Budget Controller (Phase 9's research
    contribution) depends on this data existing for every call, not bolted on later.
    """

    async def complete(self, request: CompletionRequest) -> CompletionResponse: ...


@runtime_checkable
class Tool(Protocol):
    """A single typed, sandboxed capability the agent can invoke."""

    name: str
    description: str
    input_schema: type[BaseModel]

    async def execute(self, input: BaseModel) -> ToolResult: ...


@runtime_checkable
class Retriever(Protocol):
    """Dense/lexical retrieval over ingested content."""

    async def retrieve(self, query: str, k: int) -> list[RetrievedChunk]: ...


@runtime_checkable
class Reranker(Protocol):
    """Reranks retrieved chunks against a query."""

    async def rerank(self, query: str, chunks: list[RetrievedChunk]) -> list[RetrievedChunk]: ...


@runtime_checkable
class MemoryStore(Protocol):
    """Episodic (per-run transcript) and semantic (distilled facts) memory."""

    async def append_episodic(self, run_id: str, event: dict[str, Any]) -> None: ...

    async def write_semantic(self, fact: SemanticFact) -> None: ...

    async def query_semantic(self, query: str, k: int) -> list[SemanticFact]: ...


@runtime_checkable
class Planner(Protocol):
    """Builds and revises an investigation's plan DAG."""

    async def plan(self, goal: str, evidence: list[RetrievedChunk]) -> Plan: ...

    async def replan(self, plan: Plan, new_evidence: list[RetrievedChunk]) -> Plan: ...


@runtime_checkable
class BudgetController(Protocol):
    """Allocates and tracks budget across an investigation's plan nodes. This is
    where the project's original research contribution (adaptive budget-aware
    execution, docs/RESEARCH_PLAN.md) lives, once implemented in Phase 9.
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
