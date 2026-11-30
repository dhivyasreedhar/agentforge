"""Retrieval evaluation metrics: Recall@K, MRR, nDCG@K, computed from a
hand-verified query/relevant-chunk-id dataset (see
configs/eval/retrieval_queries.yaml and docs/RETRIEVAL_ANALYSIS.md for why
these labels are hand-verified, not LLM-generated). Binary relevance (a chunk
is either relevant or not — no graded relevance judgments were made).
"""

from __future__ import annotations

import math
from pathlib import Path

import yaml
from pydantic import BaseModel

from agentforge.core.errors import ConfigurationError
from agentforge.core.models import RetrievalResult


class EvalQuery(BaseModel):
    query_id: str
    source: str
    query: str
    relevant_chunk_ids: list[str]
    notes: str = ""


class EvalQuerySet(BaseModel):
    queries: list[EvalQuery]

    def for_source(self, source: str) -> list[EvalQuery]:
        return [q for q in self.queries if q.source == source]


def load_eval_queries(path: Path) -> EvalQuerySet:
    if not path.exists():
        raise ConfigurationError(f"eval query set not found: {path}")
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ConfigurationError(f"eval query set {path} must be a YAML mapping")
    return EvalQuerySet.model_validate(raw)


def recall_at_k(retrieved: list[RetrievalResult], relevant_ids: set[str], k: int) -> float:
    if not relevant_ids:
        return 0.0
    retrieved_ids = {r.chunk_id for r in retrieved[:k]}
    return len(retrieved_ids & relevant_ids) / len(relevant_ids)


def reciprocal_rank(retrieved: list[RetrievalResult], relevant_ids: set[str]) -> float:
    for rank, result in enumerate(retrieved, start=1):
        if result.chunk_id in relevant_ids:
            return 1.0 / rank
    return 0.0


def ndcg_at_k(retrieved: list[RetrievalResult], relevant_ids: set[str], k: int) -> float:
    """Binary-relevance nDCG@K: DCG uses relevance in {0, 1}; the ideal DCG
    (IDCG) assumes all `min(len(relevant_ids), k)` relevant items rank first.
    """

    if not relevant_ids:
        return 0.0

    dcg = sum(
        1.0 / math.log2(rank + 1)
        for rank, result in enumerate(retrieved[:k], start=1)
        if result.chunk_id in relevant_ids
    )
    ideal_hits = min(len(relevant_ids), k)
    idcg = sum(1.0 / math.log2(rank + 1) for rank in range(1, ideal_hits + 1))
    return dcg / idcg if idcg > 0 else 0.0


class QueryEvalResult(BaseModel):
    query_id: str
    recall_at_k: float
    reciprocal_rank: float
    ndcg_at_k: float
    retrieved_chunk_ids: list[str]


class EvalReport(BaseModel):
    strategy: str
    k: int
    per_query: list[QueryEvalResult]
    mean_recall_at_k: float
    mean_reciprocal_rank: float
    mean_ndcg_at_k: float
    latency_p50_ms: float
    latency_p90_ms: float
    latency_p99_ms: float


def _percentile(sorted_values: list[float], fraction: float) -> float:
    if not sorted_values:
        return 0.0
    index = min(len(sorted_values) - 1, int(len(sorted_values) * fraction))
    return sorted_values[index]


def build_eval_report(
    *,
    strategy: str,
    k: int,
    per_query_results: list[tuple[EvalQuery, list[RetrievalResult], float]],
) -> EvalReport:
    """`per_query_results` is (query, retrieved_results, latency_ms) for each
    query in the eval set, already run against `strategy`.
    """

    per_query: list[QueryEvalResult] = []
    latencies: list[float] = []
    for query, retrieved, latency_ms in per_query_results:
        relevant_ids = set(query.relevant_chunk_ids)
        per_query.append(
            QueryEvalResult(
                query_id=query.query_id,
                recall_at_k=recall_at_k(retrieved, relevant_ids, k),
                reciprocal_rank=reciprocal_rank(retrieved, relevant_ids),
                ndcg_at_k=ndcg_at_k(retrieved, relevant_ids, k),
                retrieved_chunk_ids=[r.chunk_id for r in retrieved[:k]],
            )
        )
        latencies.append(latency_ms)

    n = len(per_query) or 1
    latencies.sort()
    return EvalReport(
        strategy=strategy,
        k=k,
        per_query=per_query,
        mean_recall_at_k=sum(q.recall_at_k for q in per_query) / n,
        mean_reciprocal_rank=sum(q.reciprocal_rank for q in per_query) / n,
        mean_ndcg_at_k=sum(q.ndcg_at_k for q in per_query) / n,
        latency_p50_ms=_percentile(latencies, 0.50),
        latency_p90_ms=_percentile(latencies, 0.90),
        latency_p99_ms=_percentile(latencies, 0.99),
    )
