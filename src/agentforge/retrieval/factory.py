"""Wires up a full retrieval stack (every strategy) against one Qdrant
connection + one set of embedding providers, so the CLI (and tests) build this
once instead of duplicating the wiring. Not a "framework" — a plain
constructor function, kept here because `agentforge kb query`/`benchmark` and
the integration tests all need the identical wiring.
"""

from __future__ import annotations

from dataclasses import dataclass

from qdrant_client import AsyncQdrantClient

from agentforge.core.config import Settings
from agentforge.ingestion.embedding.providers import (
    DEFAULT_DENSE_MODEL,
    DEFAULT_RERANK_MODEL,
    DEFAULT_SPARSE_MODEL,
    CrossEncoderReranker,
    DenseEmbeddingProvider,
    LocalCrossEncoderReranker,
    LocalDenseEmbeddingProvider,
    LocalSparseEmbeddingProvider,
    SparseEmbeddingProvider,
)
from agentforge.retrieval.config import RetrievalConfig
from agentforge.retrieval.context_assembler import ContextAssembler
from agentforge.retrieval.dense import DenseRetriever
from agentforge.retrieval.hybrid import HybridRetriever
from agentforge.retrieval.multi_hop import MultiHopRetriever
from agentforge.retrieval.parent_child import ParentChildRetriever
from agentforge.retrieval.query_decomposition import QueryDecompositionRetriever
from agentforge.retrieval.reranking import CrossEncoderRerankingRetriever
from agentforge.retrieval.sparse import SparseRetriever


@dataclass
class RetrievalStack:
    client: AsyncQdrantClient
    dense_embedder: DenseEmbeddingProvider
    sparse_embedder: SparseEmbeddingProvider
    reranker: CrossEncoderReranker
    dense: DenseRetriever
    sparse: SparseRetriever
    hybrid: HybridRetriever
    reranked: CrossEncoderRerankingRetriever
    query_decomposition: QueryDecompositionRetriever
    multi_hop: MultiHopRetriever

    def parent_child_for(self, source_name: str, settings: Settings) -> ParentChildRetriever:
        return ParentChildRetriever(
            base_retriever=self.dense, source_name=source_name, settings=settings
        )

    def context_assembler(self, *, token_budget: int) -> ContextAssembler:
        return ContextAssembler(
            token_budget=token_budget, dense_model_name=self.dense_embedder.model_name
        )

    async def aclose(self) -> None:
        await self.client.close()


def build_retrieval_stack(
    *,
    client: AsyncQdrantClient,
    config: RetrievalConfig | None = None,
    dense_model: str = DEFAULT_DENSE_MODEL,
    sparse_model: str = DEFAULT_SPARSE_MODEL,
    rerank_model: str = DEFAULT_RERANK_MODEL,
) -> RetrievalStack:
    config = config or RetrievalConfig()
    dense_embedder = LocalDenseEmbeddingProvider(dense_model)
    sparse_embedder = LocalSparseEmbeddingProvider(sparse_model)
    reranker = LocalCrossEncoderReranker(rerank_model)

    dense = DenseRetriever(client=client, embedder=dense_embedder, config=config)
    sparse = SparseRetriever(client=client, embedder=sparse_embedder, config=config)
    hybrid = HybridRetriever(dense_retriever=dense, sparse_retriever=sparse, rrf_k=config.rrf_k)
    reranked = CrossEncoderRerankingRetriever(
        base_retriever=hybrid, reranker=reranker, config=config
    )

    return RetrievalStack(
        client=client,
        dense_embedder=dense_embedder,
        sparse_embedder=sparse_embedder,
        reranker=reranker,
        dense=dense,
        sparse=sparse,
        hybrid=hybrid,
        reranked=reranked,
        query_decomposition=QueryDecompositionRetriever(base_retriever=hybrid, rrf_k=config.rrf_k),
        multi_hop=MultiHopRetriever(base_retriever=hybrid, config=config),
    )
