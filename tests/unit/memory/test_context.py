from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

from agentforge.core.models import (
    CompletionResponse,
    CostEstimate,
    MemoryRecord,
    RetrievalResult,
    TokenUsage,
    ToolDefinition,
    ToolPermission,
)
from agentforge.memory.context import ContextAssembler
from tests.fakes import FakeModelProvider


def _memory_record(content: str, **overrides: object) -> MemoryRecord:
    now = datetime.now(UTC)
    defaults: dict[str, object] = {
        "record_id": "m1",
        "kind": "semantic",
        "content": content,
        "created_at": now,
        "updated_at": now,
    }
    defaults.update(overrides)
    return MemoryRecord(**defaults)  # type: ignore[arg-type]


def _retrieval_result(content: str, **overrides: object) -> RetrievalResult:
    defaults: dict[str, object] = {
        "chunk_id": "c1",
        "document_id": "d1",
        "content": content,
        "source_location": "fake://d1",
        "document_type": "text",
        "retrieval_rank": 0,
        "strategy": "dense",
    }
    defaults.update(overrides)
    return RetrievalResult(**defaults)  # type: ignore[arg-type]


async def test_assemble_includes_system_and_task_always() -> None:
    assembler = ContextAssembler(token_budget=1000)
    result = await assembler.assemble(system_instructions="be helpful", task="find the bug")
    rendered = result.render()
    assert "be helpful" in rendered
    assert "find the bug" in rendered


async def test_assemble_includes_tool_definitions_and_knowledge() -> None:
    assembler = ContextAssembler(token_budget=1000)
    tool = ToolDefinition(
        name="search",
        description="search the web",
        source_kind="python_function",
        input_schema={"type": "object", "properties": {}},
        permission=ToolPermission(level="read_only"),
    )
    knowledge = [_retrieval_result("cartservice crashes under load")]
    result = await assembler.assemble(
        system_instructions="be helpful",
        task="find the bug",
        knowledge=knowledge,
        tool_definitions=[tool],
    )
    rendered = result.render()
    assert "search" in rendered
    assert "cartservice crashes under load" in rendered


async def test_assemble_drops_exact_duplicate_content_across_sections() -> None:
    assembler = ContextAssembler(token_budget=1000)
    knowledge = [_retrieval_result("the same evidence text")]
    memories = [_memory_record("the same evidence text", record_id="m1")]
    result = await assembler.assemble(
        system_instructions="be helpful",
        task="find the bug",
        knowledge=knowledge,
        memories=memories,
    )
    assert result.dropped_redundant == 1
    occurrences = result.render().count("the same evidence text")
    assert occurrences == 1


async def test_assemble_drops_lower_priority_items_over_budget() -> None:
    assembler = ContextAssembler(token_budget=20)
    knowledge = [_retrieval_result("x " * 200)]
    result = await assembler.assemble(
        system_instructions="be helpful", task="find the bug", knowledge=knowledge
    )
    assert result.dropped_over_budget >= 1
    assert "x x x" not in result.render()


async def test_assemble_never_drops_system_or_task_even_under_tight_budget() -> None:
    assembler = ContextAssembler(token_budget=1)
    result = await assembler.assemble(system_instructions="be helpful", task="find the bug")
    rendered = result.render()
    assert "be helpful" in rendered
    assert "find the bug" in rendered


async def test_assemble_summarizes_overflowing_section_and_preserves_citations() -> None:
    response = CompletionResponse(
        text="a short summary",
        finish_reason="stop",
        usage=TokenUsage(prompt_tokens=10, completion_tokens=5),
        cost=CostEstimate(amount_usd=Decimal("0.001"), model_id="fake-model"),
        latency_seconds=0.01,
        model_id="fake-model",
        provider_name="fake",
    )
    model = FakeModelProvider(responses=[response])
    assembler = ContextAssembler(token_budget=30, summarizer=model)
    knowledge = [
        _retrieval_result("x " * 200, chunk_id="c1"),
        _retrieval_result("y " * 200, chunk_id="c2"),
    ]
    result = await assembler.assemble(
        system_instructions="be helpful",
        task="find the bug",
        knowledge=knowledge,
        model_id="fake-model",
    )
    assert "knowledge" in result.summarized_sections
    knowledge_section = next(s for s in result.sections if s.name == "knowledge")
    assert knowledge_section.items[0].text == "a short summary"
    assert "source_citations" in knowledge_section.items[0].metadata
