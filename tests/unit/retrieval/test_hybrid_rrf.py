"""reciprocal_rank_fusion as a pure function — no Qdrant, no embedders needed."""

from __future__ import annotations

from agentforge.core.models import RetrievalResult
from agentforge.retrieval.hybrid import reciprocal_rank_fusion


def _result(
    chunk_id: str, *, dense_score: float | None = None, sparse_score: float | None = None
) -> RetrievalResult:
    return RetrievalResult(
        chunk_id=chunk_id,
        document_id="d1",
        content="x",
        source_location="file:///x",
        document_type="text",
        retrieval_rank=0,
        strategy="dense",
        dense_score=dense_score,
        sparse_score=sparse_score,
    )


def test_fusion_of_empty_lists_is_empty() -> None:
    assert reciprocal_rank_fusion([[], []], rrf_k=60) == []


def test_fusion_of_single_list_preserves_order() -> None:
    results = [_result("a"), _result("b"), _result("c")]
    fused = reciprocal_rank_fusion([results], rrf_k=60)
    assert [r.chunk_id for r in fused] == ["a", "b", "c"]


def test_item_appearing_in_both_lists_ranks_above_single_list_items() -> None:
    dense = [_result("a"), _result("b")]
    sparse = [_result("b"), _result("c")]
    fused = reciprocal_rank_fusion([dense, sparse], rrf_k=60)
    # "b" appears in both lists (rank 1 in dense, rank 0 in sparse) and should
    # out-rank "a"/"c", which each appear in only one list
    assert fused[0].chunk_id == "b"


def test_known_rrf_score_values() -> None:
    # RRF formula: 1 / (rrf_k + rank), rank 0-indexed
    dense = [_result("a"), _result("b")]
    sparse = [_result("a"), _result("c")]
    fused = reciprocal_rank_fusion([dense, sparse], rrf_k=60)
    scores = {r.chunk_id: r.fused_score for r in fused}
    assert scores["a"] == 1 / 60 + 1 / 60  # rank 0 in both lists
    assert scores["b"] == 1 / 61  # rank 1 in dense only
    assert scores["c"] == 1 / 61  # rank 1 in sparse only


def test_fused_results_are_reindexed_and_carry_the_fusion_strategy() -> None:
    fused = reciprocal_rank_fusion([[_result("a")], [_result("b")]], rrf_k=60)
    for rank, result in enumerate(fused):
        assert result.retrieval_rank == rank
        assert result.strategy == "hybrid_rrf"


def test_fusion_merges_score_fields_from_each_source_list() -> None:
    dense = [_result("a", dense_score=0.9)]
    sparse = [_result("a", sparse_score=5.0)]
    [fused] = reciprocal_rank_fusion([dense, sparse], rrf_k=60)
    assert fused.dense_score == 0.9
    assert fused.sparse_score == 5.0


def test_fusion_accepts_more_than_two_lists() -> None:
    fused = reciprocal_rank_fusion([[_result("a")], [_result("a")], [_result("a")]], rrf_k=60)
    assert len(fused) == 1
    assert fused[0].fused_score == 3 / 60
