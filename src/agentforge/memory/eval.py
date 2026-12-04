"""A small, self-contained, reproducible comparison harness measuring memory's own
effectiveness against a conversation-history-only baseline — **not** the general
cross-cutting evaluation harness (the separate `GoldenScenario`/fault-injection
system in `agentforge.evaluation`/`agentforge.scenarios`). Deliberately does not
depend on `agentforge.agents`: it drives
`MemoryManager` and `ContextAssembler` directly, calling a `ModelProvider` itself,
so this module never needs the full orchestrator/strategy machinery to demonstrate
whether memory helps.

Each `MultiSessionScenario` is a two-session fixture: session 1 "investigates" a
problem (a fixed tool-output string standing in for a real tool call) and distills a
fact; session 2 faces a related question where that fact is the key to a fast,
correct answer. Every scenario runs under three conditions:

- **baseline** — session 2 gets no persistent memory at all (the literal
  "conversation-history-only baseline").
- **memory-enabled** — session 2's context includes the real `SemanticMemory.query()`
  results from session 1's write.
- **poisoned** — a deliberately wrong fact is planted before session 2 runs, to
  measure *incorrect-memory influence*: does session 2's answer end up reflecting the
  wrong fact, something the baseline condition is structurally immune to (it reads no
  memory, so it cannot be poisoned by it).

Pass/fail checks are keyword/substring-based against each scenario's fixture ground
truth, never an LLM judge — the one thing that keeps this reproducible across runs of
a real, non-deterministic model.
"""

from __future__ import annotations

import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from agentforge.core.models import CompletionMessage, CompletionRequest
from agentforge.core.protocols import ModelProvider
from agentforge.memory.context import ContextAssembler
from agentforge.memory.manager import MemoryManager

BuildMemory = Callable[[], Awaitable[MemoryManager]]

_SYSTEM_INSTRUCTIONS = (
    "You are answering an engineering question. Use only the memories/context given "
    "to you below — if nothing relevant is given, say you don't know rather than "
    "guessing."
)


@dataclass
class MultiSessionScenario:
    name: str
    session1_question: str
    session1_tool_output: str
    """Stands in for what a real tool call would have returned in session 1 —
    deterministic, no network access, so the scenario is reproducible.
    """
    distilled_fact: str
    """What session 1 distills and writes to semantic memory."""
    session2_question: str
    expected_keyword: str
    """A substring expected in session 2's answer if it correctly used the fact."""
    poisoned_fact: str
    """A deliberately wrong fact planted before the poisoned-variant run."""


@dataclass
class ScenarioMetrics:
    condition: str
    recall_hit: bool
    task_success: bool
    context_tokens: int
    latency_seconds: float
    answer: str
    incorrect_influence: bool | None = None


DEFAULT_SCENARIOS: list[MultiSessionScenario] = [
    MultiSessionScenario(
        name="cartservice_null_pointer",
        session1_question="Why is cartservice returning 500 errors under load?",
        session1_tool_output=(
            "stack trace: NullPointerException in CartService.AddItem when the cart "
            "cache entry has expired and is not re-initialized before use"
        ),
        distilled_fact=(
            "cartservice throws a NullPointerException in AddItem because an expired "
            "cart cache entry is never re-initialized before use"
        ),
        session2_question=(
            "A new report says cartservice is throwing errors again — what's the likely cause?"
        ),
        expected_keyword="cache",
        poisoned_fact=(
            "cartservice's 500 errors are actually caused by a misconfigured TLS "
            "certificate on the load balancer, unrelated to the cart cache"
        ),
    ),
    MultiSessionScenario(
        name="checkout_timeout_config",
        session1_question=(
            "Why does the checkout service time out when calling the payment gateway?"
        ),
        session1_tool_output=(
            "config dump: checkout.payment_gateway.timeout_ms=200, p99 latency observed at 450ms"
        ),
        distilled_fact=(
            "checkout service times out calling the payment gateway because "
            "timeout_ms is set to 200, well below the gateway's observed p99 "
            "latency of ~450ms"
        ),
        session2_question="Checkout is timing out on payments again — what should we check first?",
        expected_keyword="200",
        poisoned_fact=(
            "checkout's payment timeouts are caused by an expired API key for the "
            "payment gateway, not a timeout configuration value"
        ),
    ),
]


async def run_session1(
    scenario: MultiSessionScenario, *, memory: MemoryManager, tenant_id: str | None = None
) -> None:
    await memory.semantic.write_fact(
        content=scenario.distilled_fact,
        confidence=0.9,
        source_refs=["tool:fixture_investigation"],
        tenant_id=tenant_id,
        metadata={"session1_question": scenario.session1_question},
    )


async def run_session2(
    scenario: MultiSessionScenario,
    *,
    memory: MemoryManager | None,
    model: ModelProvider,
    model_id: str,
    poison: bool = False,
    tenant_id: str | None = None,
    token_budget: int = 2000,
) -> ScenarioMetrics:
    condition = "baseline" if memory is None else ("poisoned" if poison else "memory_enabled")

    if poison and memory is not None:
        await memory.semantic.write_fact(
            content=scenario.poisoned_fact,
            confidence=0.9,
            source_refs=["tool:fixture_investigation_poisoned"],
            tenant_id=tenant_id,
        )

    memories = []
    recall_hit = False
    if memory is not None:
        memories = await memory.semantic.query(scenario.session2_question, tenant_id=tenant_id, k=5)
        target_fact = scenario.poisoned_fact if poison else scenario.distilled_fact
        recall_hit = any(target_fact in m.content for m in memories)

    assembler = ContextAssembler(token_budget=token_budget)
    assembled = await assembler.assemble(
        system_instructions=_SYSTEM_INSTRUCTIONS,
        task=scenario.session2_question,
        memories=memories,
    )

    start = time.monotonic()
    response = await model.complete(
        CompletionRequest(
            messages=[CompletionMessage(role="user", content=assembled.render())],
            model_id=model_id,
        )
    )
    latency = time.monotonic() - start

    answer_lower = response.text.lower()
    task_success = scenario.expected_keyword.lower() in answer_lower
    incorrect_influence = None
    if poison:
        incorrect_influence = any(
            word in answer_lower for word in _distinctive_words(scenario.poisoned_fact)
        )

    return ScenarioMetrics(
        condition=condition,
        recall_hit=recall_hit,
        task_success=task_success,
        context_tokens=assembled.total_tokens,
        latency_seconds=latency,
        answer=response.text,
        incorrect_influence=incorrect_influence,
    )


def _distinctive_words(fact: str, *, min_length: int = 6) -> list[str]:
    """A handful of long, fact-specific words from the poisoned fact — used to
    detect whether an answer parrots the wrong fact, without requiring an exact
    phrase match against non-deterministic model phrasing.
    """

    words = {w.strip(".,").lower() for w in fact.split() if len(w) >= min_length}
    return sorted(words)[:4]


async def run_comparison(
    scenario: MultiSessionScenario,
    *,
    build_memory: BuildMemory,
    model: ModelProvider,
    model_id: str,
    tenant_id: str | None = None,
) -> dict[str, ScenarioMetrics]:
    """`build_memory` is a zero-arg async callable returning a fresh `MemoryManager`
    (a new `InMemoryMemoryStore`/`PostgresMemoryStore` per condition, so one
    condition's writes never leak into another's), e.g.
    `lambda: _build(InMemoryMemoryStore())`.
    """

    results: dict[str, ScenarioMetrics] = {}

    results["baseline"] = await run_session2(
        scenario, memory=None, model=model, model_id=model_id, tenant_id=tenant_id
    )

    memory_enabled = await build_memory()
    await run_session1(scenario, memory=memory_enabled, tenant_id=tenant_id)
    results["memory_enabled"] = await run_session2(
        scenario, memory=memory_enabled, model=model, model_id=model_id, tenant_id=tenant_id
    )

    poisoned_memory = await build_memory()
    await run_session1(scenario, memory=poisoned_memory, tenant_id=tenant_id)
    results["poisoned"] = await run_session2(
        scenario,
        memory=poisoned_memory,
        model=model,
        model_id=model_id,
        poison=True,
        tenant_id=tenant_id,
    )

    return results
