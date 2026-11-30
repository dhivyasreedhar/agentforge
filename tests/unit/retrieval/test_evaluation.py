from __future__ import annotations

from pathlib import Path

import pytest

from agentforge.core.errors import ConfigurationError
from agentforge.core.models import RetrievalResult
from agentforge.retrieval.evaluation import (
    build_eval_report,
    load_eval_queries,
    ndcg_at_k,
    recall_at_k,
    reciprocal_rank,
)


def _result(chunk_id: str) -> RetrievalResult:
    return RetrievalResult(
        chunk_id=chunk_id,
        document_id="d1",
        content="x",
        source_location="file:///x",
        document_type="text",
        retrieval_rank=0,
        strategy="dense",
    )


def test_recall_at_k_full_hit() -> None:
    retrieved = [_result("a"), _result("b"), _result("c")]
    assert recall_at_k(retrieved, {"a", "b"}, k=3) == 1.0


def test_recall_at_k_partial_hit() -> None:
    retrieved = [_result("a"), _result("x"), _result("y")]
    assert recall_at_k(retrieved, {"a", "b"}, k=3) == 0.5


def test_recall_at_k_respects_k_cutoff() -> None:
    retrieved = [_result("x"), _result("y"), _result("a")]  # "a" is relevant but rank 3
    assert recall_at_k(retrieved, {"a"}, k=2) == 0.0
    assert recall_at_k(retrieved, {"a"}, k=3) == 1.0


def test_recall_at_k_empty_relevant_set_is_zero() -> None:
    # the deliberately-irrelevant-query convention: no ground truth -> 0,
    # never an undefined/divide-by-zero result
    assert recall_at_k([_result("a")], set(), k=5) == 0.0


def test_reciprocal_rank_first_hit_at_rank_one() -> None:
    assert reciprocal_rank([_result("a"), _result("b")], {"a"}) == 1.0


def test_reciprocal_rank_hit_at_rank_three() -> None:
    retrieved = [_result("x"), _result("y"), _result("a")]
    assert reciprocal_rank(retrieved, {"a"}) == pytest.approx(1 / 3)


def test_reciprocal_rank_no_hit_is_zero() -> None:
    assert reciprocal_rank([_result("x"), _result("y")], {"a"}) == 0.0


def test_ndcg_at_k_perfect_ranking_is_one() -> None:
    # both relevant docs rank first — this is the ideal ordering
    retrieved = [_result("a"), _result("b"), _result("x")]
    assert ndcg_at_k(retrieved, {"a", "b"}, k=3) == pytest.approx(1.0)


def test_ndcg_at_k_worse_ranking_is_less_than_one() -> None:
    retrieved = [_result("x"), _result("a"), _result("b")]
    score = ndcg_at_k(retrieved, {"a", "b"}, k=3)
    assert 0.0 < score < 1.0


def test_ndcg_at_k_no_relevant_results_retrieved_is_zero() -> None:
    assert ndcg_at_k([_result("x"), _result("y")], {"a"}, k=2) == 0.0


def test_ndcg_at_k_empty_relevant_set_is_zero() -> None:
    assert ndcg_at_k([_result("a")], set(), k=5) == 0.0


def test_build_eval_report_aggregates_across_queries() -> None:
    from agentforge.retrieval.evaluation import EvalQuery

    q1 = EvalQuery(query_id="q1", source="s", query="query one", relevant_chunk_ids=["a"])
    q2 = EvalQuery(query_id="q2", source="s", query="query two", relevant_chunk_ids=["z"])

    per_query_results = [
        (q1, [_result("a"), _result("b")], 5.0),
        (q2, [_result("x"), _result("y")], 7.0),
    ]
    report = build_eval_report(strategy="dense", k=2, per_query_results=per_query_results)

    assert report.mean_recall_at_k == 0.5  # q1 hits, q2 misses
    assert len(report.per_query) == 2
    assert report.latency_p50_ms in (5.0, 7.0)


def test_load_eval_queries_real_file_parses_and_has_entries() -> None:
    path = Path("configs/eval/retrieval_queries.yaml")
    query_set = load_eval_queries(path)
    assert len(query_set.queries) >= 15
    assert all(q.query_id for q in query_set.queries)


def test_load_eval_queries_missing_file_raises() -> None:
    with pytest.raises(ConfigurationError):
        load_eval_queries(Path("/tmp/does-not-exist-retrieval-queries.yaml"))


def test_eval_query_set_for_source_filters_correctly() -> None:
    path = Path("configs/eval/retrieval_queries.yaml")
    query_set = load_eval_queries(path)
    otel_queries = query_set.for_source("otel-io-concepts")
    assert all(q.source == "otel-io-concepts" for q in otel_queries)
    assert len(otel_queries) < len(query_set.queries)


def test_eval_query_set_includes_deliberately_irrelevant_queries() -> None:
    """Confirms the 'irrelevant queries' test requirement is represented in
    the real hand-verified dataset, not just as a synthetic unit test.
    """

    path = Path("configs/eval/retrieval_queries.yaml")
    query_set = load_eval_queries(path)
    irrelevant = [q for q in query_set.queries if not q.relevant_chunk_ids]
    assert len(irrelevant) >= 2
