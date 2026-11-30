from __future__ import annotations

from pathlib import Path

from agentforge.core.models import RetrievalResult
from agentforge.ingestion.embedding.cache import EmbeddingCache
from agentforge.ingestion.hashing import text_content_hash
from agentforge.retrieval.context_assembler import ContextAssembler


def _result(chunk_id: str, content: str, source_location: str = "file:///x") -> RetrievalResult:
    return RetrievalResult(
        chunk_id=chunk_id,
        document_id="d1",
        content=content,
        source_location=source_location,
        document_type="text",
        retrieval_rank=0,
        strategy="dense",
    )


def test_empty_results_produce_empty_context() -> None:
    assembler = ContextAssembler(token_budget=1000)
    context = assembler.assemble([])
    assert context.evidence == []
    assert context.total_tokens == 0
    assert context.render() == ""


def test_assembles_within_budget() -> None:
    assembler = ContextAssembler(token_budget=1000)
    results = [_result("a", "short content one"), _result("b", "short content two")]
    context = assembler.assemble(results)
    assert len(context.evidence) == 2
    assert context.dropped_over_budget == 0


def test_drops_results_exceeding_token_budget() -> None:
    assembler = ContextAssembler(token_budget=5)  # tiny budget
    results = [_result("a", "word " * 50), _result("b", "word " * 50)]
    context = assembler.assemble(results)
    assert len(context.evidence) == 0
    assert context.dropped_over_budget == 2


def test_fills_budget_greedily_in_given_order() -> None:
    results = [_result("a", "x" * 10), _result("b", "y" * 10), _result("c", "z" * 10)]
    # budget fits exactly 2 of these (rough token estimate)
    assembler = ContextAssembler(token_budget=10)
    context = assembler.assemble(results)
    kept_ids = [e.chunk_id for e in context.evidence]
    assert kept_ids == sorted(kept_ids, key=lambda cid: ["a", "b", "c"].index(cid))


def test_exact_duplicate_content_is_dropped_as_redundant() -> None:
    assembler = ContextAssembler(token_budget=1000)
    results = [
        _result("a", "identical content here"),
        _result("b", "identical content here"),  # byte-identical to "a"
    ]
    context = assembler.assemble(results)
    assert len(context.evidence) == 1
    assert context.evidence[0].chunk_id == "a"  # first-seen wins
    assert context.dropped_redundant == 1


def test_duplicate_documents_scenario_keeps_first_occurrence_per_content(tmp_path: Path) -> None:
    """Simulates the 'duplicate documents' test requirement: the same
    underlying content indexed under two different document ids (e.g. a
    license header appearing in many files) must not inflate the assembled
    context with repeated evidence.
    """

    assembler = ContextAssembler(token_budget=1000)
    shared_text = "Copyright Notice: all rights reserved."
    results = [
        _result("a", shared_text, source_location="file:///doc1"),
        _result("b", shared_text, source_location="file:///doc2"),
        _result("c", "actually distinct content"),
    ]
    context = assembler.assemble(results)
    assert len(context.evidence) == 2  # one copy of the shared text + the distinct one
    assert context.dropped_redundant == 1


def test_semantic_duplicate_via_embedding_cache_is_dropped(tmp_path: Path) -> None:
    cache = EmbeddingCache(tmp_path / "cache.db")
    model_name = "test-model"
    text_a = "paragraph about kubernetes pods"
    text_b = "paragraph about kubernetes pod"  # near-identical paraphrase
    # same vector for both — simulates two near-duplicate chunks the embedder
    # would score as nearly identical
    cache.put(text_content_hash(text_a), model_name, [1.0, 0.0, 0.0])
    cache.put(text_content_hash(text_b), model_name, [0.999, 0.001, 0.0])

    assembler = ContextAssembler(
        token_budget=1000,
        embedding_cache=cache,
        dense_model_name=model_name,
        semantic_similarity_threshold=0.99,
    )
    context = assembler.assemble([_result("a", text_a), _result("b", text_b)])
    assert len(context.evidence) == 1
    assert context.dropped_redundant == 1
    cache.close()


def test_citation_is_preserved_per_evidence_item() -> None:
    assembler = ContextAssembler(token_budget=1000)
    context = assembler.assemble([_result("a", "content", source_location="file:///a.md#L1-L5")])
    assert context.evidence[0].citation == "file:///a.md#L1-L5"
    assert "[file:///a.md#L1-L5]" in context.render()
    assert "content" in context.render()
