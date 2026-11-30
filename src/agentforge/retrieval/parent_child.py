"""Parent-child document retrieval: searches over child chunks (small,
topically precise — better match quality) but returns the parent chunk's
full content for context (better for downstream generation), matching the
Phase 4 chunking subsystem's `parent_child` strategy output.

Parent chunks aren't embedded/indexed separately — they're read directly out of
the Phase 4 `parent_child` chunks.jsonl via `parent_chunk_id`, since they're
already on disk and re-embedding them would be redundant work. The indexed
collection is shared across sources, so this retriever is constructed with an
explicit `source_name` (the caller always knows which source it's querying —
e.g. the CLI's `--source` flag) rather than guessing it from a result's URI.
"""

from __future__ import annotations

from agentforge.core.config import Settings
from agentforge.core.models import Chunk, RetrievalResult
from agentforge.retrieval.dense import DenseRetriever


def _load_parent_child_chunks_by_id(source_name: str, settings: Settings) -> dict[str, Chunk]:
    path = (
        settings.data_dir / "processed" / source_name / "chunks" / "parent_child" / "chunks.jsonl"
    )
    if not path.exists():
        return {}
    chunks: dict[str, Chunk] = {}
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            if line.strip():
                chunk = Chunk.model_validate_json(line)
                chunks[chunk.chunk_id] = chunk
    return chunks


class ParentChildRetriever:
    """Wraps a `DenseRetriever` (or any retriever returning child-chunk
    results, as long as it's over the `parent_child`-strategy chunks of
    `source_name`); expands each result with a `parent_chunk_id` to its
    parent's full content.
    """

    def __init__(
        self, *, base_retriever: DenseRetriever, source_name: str, settings: Settings
    ) -> None:
        self._base = base_retriever
        self._parents = _load_parent_child_chunks_by_id(source_name, settings)

    async def retrieve(self, query: str, k: int | None = None) -> list[RetrievalResult]:
        child_results = await self._base.retrieve(query, k)
        expanded: list[RetrievalResult] = []
        for result in child_results:
            parent = self._parents.get(result.parent_chunk_id) if result.parent_chunk_id else None
            if parent is None:
                expanded.append(result.model_copy(update={"strategy": "parent_child"}))
                continue
            expanded.append(
                result.model_copy(
                    update={
                        "content": parent.content,
                        "chunk_id": parent.chunk_id,
                        "heading_context": parent.metadata.heading_context,
                        "expanded_from_child_id": result.chunk_id,
                        "strategy": "parent_child",
                    }
                )
            )
        return expanded
