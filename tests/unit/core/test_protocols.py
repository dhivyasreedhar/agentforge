"""Protocol conformance tests. Each fake below is a test-only double that exists to
prove the Protocol's shape is actually implementable — it is never shipped as a real
subsystem implementation (see docs/ARCHITECTURE.md Section 9).
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime
from decimal import Decimal

import pytest
from pydantic import BaseModel

from agentforge.core.models import (
    AgentState,
    AgentTask,
    Budget,
    CompletionChunk,
    CompletionRequest,
    CompletionResponse,
    CostEstimate,
    EvidenceReference,
    ExecutionEvent,
    ExecutionPlan,
    ExecutionResult,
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
    ToolPermission,
    ToolResult,
    ToolSourceKind,
)
from agentforge.core.protocols import (
    BudgetController,
    CheckpointStore,
    EvaluationMetric,
    MemoryStore,
    ModelProvider,
    Planner,
    Reranker,
    Retriever,
    Tool,
    ToolCatalog,
    ToolExecutorProtocol,
    Verifier,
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


def _fake_tool_definition() -> ToolDefinition:
    return ToolDefinition(
        name="fake_tool",
        description="a tool that does nothing real",
        source_kind="python_function",
        input_schema={"type": "object", "properties": {}},
        permission=ToolPermission(level="read_only"),
    )


class _FakeToolCatalog:
    def list_definitions(self) -> list[ToolDefinition]:
        return [_fake_tool_definition()]

    def discover(
        self,
        *,
        query: str | None = None,
        tags: list[str] | None = None,
        source_kind: ToolSourceKind | None = None,
    ) -> list[ToolDefinition]:
        return self.list_definitions()


class _FakeToolExecutor:
    async def execute(self, invocation: ToolInvocation) -> ToolResult:
        return ToolResult(
            invocation_id=invocation.invocation_id,
            tool_name=invocation.tool_name,
            ok=True,
            output={},
            latency_seconds=0.001,
        )

    async def invoke_many(self, invocations: list[ToolInvocation]) -> dict[str, ToolResult]:
        return {inv.invocation_id: await self.execute(inv) for inv in invocations}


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
        self._records: dict[str, MemoryRecord] = {}

    async def write(self, record: MemoryRecord) -> None:
        self._records[record.record_id] = record

    async def get(self, record_id: str, *, tenant_id: str | None = None) -> MemoryRecord | None:
        record = self._records.get(record_id)
        if record is None or record.tenant_id != tenant_id:
            return None
        return record

    async def query(self, query: MemoryQuery) -> list[MemoryRecord]:
        return [
            r
            for r in self._records.values()
            if r.tenant_id == query.tenant_id and (query.kind is None or r.kind == query.kind)
        ][: query.k]

    async def delete(self, record_id: str, *, tenant_id: str | None = None) -> None:
        record = self._records.get(record_id)
        if record is not None and record.tenant_id == tenant_id:
            del self._records[record_id]


class _FakeCheckpointStore:
    def __init__(self) -> None:
        self._states: dict[str, AgentState] = {}
        self._events: dict[str, list[ExecutionEvent]] = {}

    async def save_state(self, state: AgentState) -> None:
        self._states[state.task_id] = state

    async def load_state(self, task_id: str) -> AgentState | None:
        return self._states.get(task_id)

    async def append_event(self, event: ExecutionEvent) -> None:
        self._events.setdefault(event.task_id, []).append(event)

    async def list_events(self, task_id: str) -> list[ExecutionEvent]:
        return list(self._events.get(task_id, []))


class _FakePlanner:
    async def plan(self, goal: str, evidence: list[EvidenceReference]) -> ExecutionPlan:
        return ExecutionPlan(
            plan_id="p1",
            goal=goal,
            steps=[PlanStep(step_id="s1", description=goal, kind="model_call")],
        )

    async def replan(
        self, plan: ExecutionPlan, new_evidence: list[EvidenceReference]
    ) -> ExecutionPlan:
        return plan


class _FakeVerifier:
    async def verify(self, goal: str, evidence: list[EvidenceReference]) -> tuple[bool, float, str]:
        return bool(evidence), 1.0 if evidence else 0.0, "fake verification"


class _FakeBudgetController:
    async def allocate(self, task: AgentTask, state: AgentState, step: PlanStep) -> StepBudget:
        return StepBudget(
            model_tier="cheap", retrieval_k=3, use_rerank=False, use_multi_hop=False, max_tokens=512
        )

    async def record_spend(
        self, task_id: str, step_id: str, usage: TokenUsage, cost_usd: float, seconds: float
    ) -> None:
        return None

    async def should_verify(self, task: AgentTask, state: AgentState) -> bool:
        return True

    async def should_stop(self, task: AgentTask, state: AgentState) -> tuple[bool, str]:
        return False, ""


class _FakeEvaluationMetric:
    def score(self, context: ScoringContext, ground_truth: GoldenScenario) -> MetricResult:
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


def test_tool_catalog_protocol_conformance() -> None:
    catalog: ToolCatalog = _FakeToolCatalog()
    assert isinstance(catalog, ToolCatalog)
    assert catalog.list_definitions()[0].name == "fake_tool"
    assert catalog.discover(query="fake")[0].name == "fake_tool"


@pytest.mark.asyncio
async def test_tool_executor_protocol_conformance() -> None:
    executor: ToolExecutorProtocol = _FakeToolExecutor()
    assert isinstance(executor, ToolExecutorProtocol)
    invocation = ToolInvocation(
        invocation_id="i1", tool_name="fake_tool", arguments={}, requested_at=datetime.now(UTC)
    )
    result = await executor.execute(invocation)
    assert result.ok is True
    results = await executor.invoke_many([invocation])
    assert results["i1"].ok is True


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
    record = MemoryRecord(
        record_id="f1",
        kind="semantic",
        content="cartservice is flaky",
        source_refs=["tool:search"],
        created_at=datetime.now(UTC),
        updated_at=datetime.now(UTC),
    )
    await store.write(record)
    loaded = await store.get("f1")
    assert loaded is not None
    assert loaded.content == "cartservice is flaky"
    matches = await store.query(MemoryQuery(kind="semantic", k=5))
    assert len(matches) == 1
    await store.delete("f1")
    assert await store.get("f1") is None


@pytest.mark.asyncio
async def test_checkpoint_store_protocol_conformance() -> None:
    store: CheckpointStore = _FakeCheckpointStore()
    assert isinstance(store, CheckpointStore)
    budget = Budget(total_tokens=100, total_usd=Decimal("1.00"), total_seconds=60.0, max_steps=5)
    plan = ExecutionPlan(plan_id="p1", goal="test goal")
    state = AgentState(
        task_id="t1",
        status="running",
        plan=plan,
        budget=budget,
        strategy="react",
        model_id="fake-model",
        created_at=datetime.now(UTC),
        updated_at=datetime.now(UTC),
    )
    await store.save_state(state)
    loaded = await store.load_state("t1")
    assert loaded is not None
    assert loaded.task_id == "t1"
    assert await store.load_state("missing") is None

    event = ExecutionEvent(
        event_id="e1",
        task_id="t1",
        event_type="task_started",
        occurred_at=datetime.now(UTC),
        summary="started",
    )
    await store.append_event(event)
    events = await store.list_events("t1")
    assert len(events) == 1


@pytest.mark.asyncio
async def test_planner_protocol_conformance() -> None:
    planner: Planner = _FakePlanner()
    assert isinstance(planner, Planner)
    plan = await planner.plan("find root cause", [])
    revised = await planner.replan(plan, [])
    assert revised.steps[0].step_id == "s1"


@pytest.mark.asyncio
async def test_verifier_protocol_conformance() -> None:
    verifier: Verifier = _FakeVerifier()
    assert isinstance(verifier, Verifier)
    sufficient, confidence, summary = await verifier.verify("find root cause", [])
    assert sufficient is False
    assert confidence == 0.0
    assert summary == "fake verification"


@pytest.mark.asyncio
async def test_budget_controller_protocol_conformance() -> None:
    controller: BudgetController = _FakeBudgetController()
    assert isinstance(controller, BudgetController)
    budget = Budget(total_tokens=1000, total_usd=Decimal("1.00"), total_seconds=60.0, max_steps=10)
    task = AgentTask(
        task_id="t1",
        goal="check traces",
        strategy="react",
        budget=budget,
        model_id="fake-model",
        created_at=datetime.now(UTC),
    )
    step = PlanStep(step_id="s1", description="check traces", kind="tool_call")
    plan = ExecutionPlan(plan_id="p1", goal="check traces", steps=[step])
    state = AgentState(
        task_id="t1",
        status="running",
        plan=plan,
        budget=budget,
        strategy="react",
        model_id="fake-model",
        created_at=datetime.now(UTC),
        updated_at=datetime.now(UTC),
    )
    step_budget = await controller.allocate(task, state, step)
    assert step_budget.model_tier == "cheap"
    assert await controller.should_verify(task, state) is True
    stop, reason = await controller.should_stop(task, state)
    assert stop is False
    assert reason == ""


def test_evaluation_metric_protocol_conformance() -> None:
    metric: EvaluationMetric = _FakeEvaluationMetric()
    assert isinstance(metric, EvaluationMetric)
    scenario = GoldenScenario(
        scenario_id="s1",
        category="failed_requests",
        injected_fault="cartServiceFailure",
        expected_service="cartservice",
        expected_root_cause="downstream timeout",
        symptom="users report the cart is failing to update",
    )
    budget = Budget(total_tokens=1000, total_usd=Decimal("1.00"), total_seconds=60.0, max_steps=10)
    result = ExecutionResult(
        task_id="t1", status="done", summary="root cause found", budget_spent=budget
    )
    context = ScoringContext(result=result)
    scored = metric.score(context, scenario)
    assert scored.passed is True
