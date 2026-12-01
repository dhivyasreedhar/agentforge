"""Protocol conformance tests. Each fake below is a test-only double that exists to
prove the Protocol's shape is actually implementable — it is never shipped as a real
subsystem implementation (see docs/ARCHITECTURE.md Section 9).
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import pytest
from pydantic import BaseModel

from agentforge.core.models import (
    Budget,
    CompletionChunk,
    CompletionRequest,
    CompletionResponse,
    CostEstimate,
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
from agentforge.core.protocols import (
    BudgetController,
    EvaluationMetric,
    MemoryStore,
    ModelProvider,
    Planner,
    Reranker,
    Retriever,
    Tool,
)


class _FakeModelProvider:
    provider_name = "fake"

    async def complete(self, request: CompletionRequest) -> CompletionResponse:
        return CompletionResponse(
            text="fake response",
            finish_reason="stop",
            usage=TokenUsage(prompt_tokens=10, completion_tokens=5),
            cost=CostEstimate(amount_usd=Decimal("0.001"), model_id=request.model_id),
            latency_seconds=0.01,
            model_id=request.model_id,
            provider_name=self.provider_name,
        )

    async def stream(self, request: CompletionRequest) -> AsyncIterator[CompletionChunk]:
        yield CompletionChunk(delta_text="fake", finish_reason="stop")

    async def capabilities(self, model_id: str) -> ModelCapabilities:
        return ModelCapabilities(
            model_id=model_id,
            provider_name=self.provider_name,
            deployment_type="local",
            context_window_tokens=4096,
            supports_tool_calling=False,
            supports_structured_output=False,
            supports_streaming=True,
        )


class _FakeToolInput(BaseModel):
    query: str


class _FakeTool:
    name = "fake_tool"
    description = "a tool that does nothing real"
    input_schema = _FakeToolInput

    async def execute(self, input: BaseModel) -> ToolResult:
        return ToolResult(
            invocation_id="fake-invocation-1",
            tool_name=self.name,
            ok=True,
            output={"echo": input.model_dump()},
            latency_seconds=0.001,
        )


class _FakeRetriever:
    async def retrieve(self, query: str, k: int) -> list[RetrievalResult]:
        return [
            RetrievalResult(
                chunk_id="c1",
                document_id="d1",
                content=query,
                source_location="fake://d1",
                document_type="text",
                retrieval_rank=0,
                strategy="dense",
            )
        ][:k]


class _FakeReranker:
    async def rerank(self, query: str, results: list[RetrievalResult]) -> list[RetrievalResult]:
        return sorted(results, key=lambda r: r.chunk_id)


class _FakeMemoryStore:
    def __init__(self) -> None:
        self.episodic: list[dict[str, Any]] = []
        self.semantic: list[SemanticFact] = []

    async def append_episodic(self, run_id: str, event: dict[str, Any]) -> None:
        self.episodic.append({"run_id": run_id, **event})

    async def write_semantic(self, fact: SemanticFact) -> None:
        self.semantic.append(fact)

    async def query_semantic(self, query: str, k: int) -> list[SemanticFact]:
        return self.semantic[:k]


class _FakePlanner:
    async def plan(self, goal: str, evidence: list[RetrievalResult]) -> Plan:
        return Plan(nodes=[PlanNode(node_id="n1", goal=goal)])

    async def replan(self, plan: Plan, new_evidence: list[RetrievalResult]) -> Plan:
        return plan


class _FakeBudgetController:
    async def allocate(self, run: InvestigationRun, node: PlanNode) -> StepBudget:
        return StepBudget(
            model_tier="cheap", retrieval_k=3, use_rerank=False, use_multi_hop=False, max_tokens=512
        )

    async def record_spend(
        self, run_id: str, node_id: str, usage: TokenUsage, cost_usd: float, seconds: float
    ) -> None:
        return None


class _FakeEvaluationMetric:
    def score(self, run: InvestigationRun, ground_truth: GoldenScenario) -> MetricResult:
        return MetricResult(metric_name="exact_match", value=1.0, passed=True)


@pytest.mark.asyncio
async def test_model_provider_protocol_conformance() -> None:
    provider: ModelProvider = _FakeModelProvider()
    assert isinstance(provider, ModelProvider)
    response = await provider.complete(CompletionRequest(messages=[], model_id="fake-model"))
    assert response.usage.total_tokens == 15

    chunks = [
        chunk
        async for chunk in provider.stream(CompletionRequest(messages=[], model_id="fake-model"))
    ]
    assert chunks[0].delta_text == "fake"

    capabilities = await provider.capabilities("fake-model")
    assert capabilities.model_id == "fake-model"


@pytest.mark.asyncio
async def test_tool_protocol_conformance() -> None:
    tool: Tool = _FakeTool()
    assert isinstance(tool, Tool)
    result = await tool.execute(_FakeToolInput(query="hello"))
    assert result.ok is True


@pytest.mark.asyncio
async def test_retriever_and_reranker_protocol_conformance() -> None:
    retriever: Retriever = _FakeRetriever()
    reranker: Reranker = _FakeReranker()
    assert isinstance(retriever, Retriever)
    assert isinstance(reranker, Reranker)
    chunks = await retriever.retrieve("what broke", k=1)
    reranked = await reranker.rerank("what broke", chunks)
    assert len(reranked) == 1


@pytest.mark.asyncio
async def test_memory_store_protocol_conformance() -> None:
    store: MemoryStore = _FakeMemoryStore()
    assert isinstance(store, MemoryStore)
    await store.append_episodic("run-1", {"event": "started"})
    fact = SemanticFact(
        fact_id="f1",
        text="cartservice is flaky",
        source="run-1",
        created_at=datetime.now(UTC),
    )
    await store.write_semantic(fact)
    facts = await store.query_semantic("cartservice", k=5)
    assert len(facts) == 1


@pytest.mark.asyncio
async def test_planner_protocol_conformance() -> None:
    planner: Planner = _FakePlanner()
    assert isinstance(planner, Planner)
    plan = await planner.plan("find root cause", [])
    revised = await planner.replan(plan, [])
    assert revised.nodes[0].node_id == "n1"


@pytest.mark.asyncio
async def test_budget_controller_protocol_conformance() -> None:
    controller: BudgetController = _FakeBudgetController()
    assert isinstance(controller, BudgetController)
    run = InvestigationRun(
        run_id="run-1",
        plan=Plan(nodes=[]),
        budget=Budget(total_tokens=1000, total_usd=Decimal("1.00"), total_seconds=60.0),
        created_at=datetime.now(UTC),
    )
    node = PlanNode(node_id="n1", goal="check traces")
    step_budget = await controller.allocate(run, node)
    assert step_budget.model_tier == "cheap"


def test_evaluation_metric_protocol_conformance() -> None:
    metric: EvaluationMetric = _FakeEvaluationMetric()
    assert isinstance(metric, EvaluationMetric)
    scenario = GoldenScenario(
        scenario_id="s1",
        injected_fault="cartServiceFailure",
        expected_service="cartservice",
        expected_root_cause="downstream timeout",
    )
    run = InvestigationRun(
        run_id="run-1",
        plan=Plan(nodes=[]),
        budget=Budget(total_tokens=1000, total_usd=Decimal("1.00"), total_seconds=60.0),
        created_at=datetime.now(UTC),
    )
    result = metric.score(run, scenario)
    assert result.passed is True
