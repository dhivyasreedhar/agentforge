"""`ContextAssembler` — the multi-source prompt assembler: system instructions,
current task, conversation history, retrieved knowledge, relevant memories, tool
definitions, and selected prior tool results, combined under one deterministic
token budget. This is a new, more general module — it does not replace
`retrieval.context_assembler.ContextAssembler` (that one stays the single-source,
`RetrievalResult`-specific assembler `kb`/retrieval code already uses); this one is
the multi-source assembler this phase's request asks for, reusing the same
hash+cosine dedup *technique* (`memory.scoring`) independently rather than importing
that module, per the project's layering rule.

**Untrusted data**: every `content`/`text` string this module assembles is rendered
as plain text in the final prompt — never executed, interpreted, or treated as an
instruction. A retrieved document or memory record that contains text shaped like an
instruction is just more text to the model, exactly like any other evidence.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field

from agentforge.core.models import (
    CompletionMessage,
    CompletionRequest,
    MemoryRecord,
    RetrievalResult,
    ToolDefinition,
    ToolResult,
)
from agentforge.core.protocols import ModelProvider
from agentforge.ingestion.chunking.tokenizer import count_tokens
from agentforge.ingestion.embedding.providers import DenseEmbeddingProvider
from agentforge.memory.scoring import content_hash, is_near_duplicate

_SECTION_PRIORITY = {
    "system": 0,
    "task": 1,
    "tools": 2,
    "memories": 3,
    "knowledge": 4,
    "history": 5,
    "tool_results": 6,
}
_NEVER_SUMMARIZED = frozenset({"system", "task"})
_NEAR_DUPLICATE_SIMILARITY_THRESHOLD = 0.97


class ContextItem(BaseModel):
    text: str
    citation: str
    token_count: int
    metadata: dict[str, Any] = Field(default_factory=dict)


class ContextSection(BaseModel):
    name: str
    priority: int
    items: list[ContextItem] = Field(default_factory=list)

    @property
    def token_count(self) -> int:
        return sum(item.token_count for item in self.items)


class AssembledContext(BaseModel):
    sections: list[ContextSection] = Field(default_factory=list)
    total_tokens: int = 0
    dropped_redundant: int = 0
    dropped_over_budget: int = 0
    summarized_sections: list[str] = Field(default_factory=list)

    def render(self) -> str:
        parts = []
        for section in self.sections:
            if not section.items:
                continue
            body = "\n\n".join(f"[{item.citation}]\n{item.text}" for item in section.items)
            parts.append(f"## {section.name}\n{body}")
        return "\n\n".join(parts)


def _item(text: str, citation: str) -> ContextItem:
    return ContextItem(text=text, citation=citation, token_count=count_tokens(text))


def _history_items(history: list[MemoryRecord]) -> list[ContextItem]:
    return [
        _item(
            f"{turn.metadata.get('role', 'user')}: {turn.content}",
            f"session:{turn.session_id}#{turn.record_id}",
        )
        for turn in history
    ]


def _knowledge_items(knowledge: list[RetrievalResult]) -> list[ContextItem]:
    return [_item(result.content, result.source_location) for result in knowledge]


def _memory_items(memories: list[MemoryRecord]) -> list[ContextItem]:
    return [
        _item(record.content, f"memory:{record.kind}:{record.record_id}") for record in memories
    ]


def _tool_items(tool_definitions: list[ToolDefinition]) -> list[ContextItem]:
    return [
        _item(f"{t.name}: {t.description}", f"tool_definition:{t.name}") for t in tool_definitions
    ]


def _tool_result_items(tool_results: list[ToolResult]) -> list[ContextItem]:
    return [
        _item(str(r.output), f"tool_result:{r.tool_name}:{r.invocation_id}") for r in tool_results
    ]


class ContextAssembler:
    """`embedder`, when given, enables the second dedup tier: a near-duplicate
    paraphrase (not an exact text match, but cosine-similar above threshold) is
    dropped the same way `retrieval.context_assembler`'s semantic-duplicate check
    works. Without it, only the cheap exact-hash tier runs — deliberately opt-in,
    since embedding every context item on every assembly has a real cost unit tests
    shouldn't pay by default.
    """

    def __init__(
        self,
        *,
        token_budget: int,
        summarizer: ModelProvider | None = None,
        embedder: DenseEmbeddingProvider | None = None,
    ) -> None:
        self._token_budget = token_budget
        self._summarizer = summarizer
        self._embedder = embedder

    async def assemble(
        self,
        *,
        system_instructions: str,
        task: str,
        history: list[MemoryRecord] | None = None,
        knowledge: list[RetrievalResult] | None = None,
        memories: list[MemoryRecord] | None = None,
        tool_definitions: list[ToolDefinition] | None = None,
        tool_results: list[ToolResult] | None = None,
        model_id: str | None = None,
    ) -> AssembledContext:
        items_by_section: dict[str, list[ContextItem]] = {
            "system": [_item(system_instructions, "system")],
            "task": [_item(task, "task")],
            "tools": _tool_items(tool_definitions or []),
            "memories": _memory_items(memories or []),
            "knowledge": _knowledge_items(knowledge or []),
            "history": _history_items(history or []),
            "tool_results": _tool_result_items(tool_results or []),
        }
        sections = [
            ContextSection(name=name, priority=priority, items=items_by_section[name])
            for name, priority in sorted(_SECTION_PRIORITY.items(), key=lambda pair: pair[1])
        ]

        dropped_redundant = await self._dedup(sections)
        dropped_over_budget, summarized = await self._fit_budget(sections, model_id)

        total_tokens = sum(s.token_count for s in sections)
        return AssembledContext(
            sections=sections,
            total_tokens=total_tokens,
            dropped_redundant=dropped_redundant,
            dropped_over_budget=dropped_over_budget,
            summarized_sections=summarized,
        )

    async def _dedup(self, sections: list[ContextSection]) -> int:
        """Drops a later (lower-priority) item whose content duplicates an earlier
        one — across *all* sections together, not per-section, so a memory fact
        that restates a retrieved chunk verbatim is dropped once. Two tiers: exact
        content-hash match (always), and cosine-similarity near-duplicate match
        (only when `self._embedder` was given).
        """

        seen_hashes: set[str] = set()
        kept_vectors: list[list[float]] = []
        dropped = 0
        for section in sections:
            kept: list[ContextItem] = []
            for item in section.items:
                item_hash = content_hash(item.text)
                if item_hash in seen_hashes:
                    dropped += 1
                    continue

                if self._embedder is not None:
                    [vector] = await self._embedder.embed_documents([item.text])
                    if is_near_duplicate(vector, kept_vectors):
                        dropped += 1
                        continue
                    kept_vectors.append(vector)

                seen_hashes.add(item_hash)
                kept.append(item)
            section.items = kept
        return dropped

    async def _fit_budget(
        self, sections: list[ContextSection], model_id: str | None
    ) -> tuple[int, list[str]]:
        """Greedily fills `self._token_budget` by priority order. `system`/`task`
        are always kept in full. Once a lower-priority section would overflow the
        remaining budget, its lowest-priority items are either summarized (if a
        `summarizer` was given) or dropped.
        """

        remaining = self._token_budget
        dropped = 0
        summarized: list[str] = []

        for section in sections:
            if section.name in _NEVER_SUMMARIZED:
                remaining -= section.token_count
                continue

            if section.token_count <= remaining:
                remaining -= section.token_count
                continue

            if self._summarizer is not None and model_id is not None and section.items:
                summary_text = await self._summarize(section, remaining, model_id)
                if summary_text is not None:
                    citations = [item.citation for item in section.items]
                    summary_item = ContextItem(
                        text=summary_text,
                        citation=f"{section.name}:summary",
                        token_count=count_tokens(summary_text),
                        metadata={"source_citations": citations},
                    )
                    section.items = [summary_item]
                    remaining -= summary_item.token_count
                    summarized.append(section.name)
                    continue

            kept: list[ContextItem] = []
            used = 0
            for item in section.items:
                if used + item.token_count > remaining:
                    dropped += 1
                    continue
                kept.append(item)
                used += item.token_count
            section.items = kept
            remaining -= used

        return dropped, summarized

    async def _summarize(self, section: ContextSection, budget: int, model_id: str) -> str | None:
        if self._summarizer is None:
            return None
        combined = "\n\n".join(item.text for item in section.items)
        request = CompletionRequest(
            messages=[
                CompletionMessage(
                    role="system",
                    content=(
                        f"Summarize the following {section.name} content in at most "
                        f"{max(budget, 1)} tokens, preserving the key facts."
                    ),
                ),
                CompletionMessage(role="user", content=combined),
            ],
            model_id=model_id,
            max_tokens=max(budget, 1),
        )
        response = await self._summarizer.complete(request)
        return response.text
