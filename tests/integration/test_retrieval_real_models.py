"""Integration tests against the real `fastembed` models (downloaded to
`~/.cache/huggingface` on first use — real network access, real model
inference, not fakes) and, where `QDRANT_URL` is set, a real Qdrant server.
Skipped by default (`pytest -m "not integration"`); run explicitly with
`pytest -m integration tests/integration/test_retrieval_real_models.py`.

Falls back to an embedded-local Qdrant store (still the real `qdrant-client`
code path, just no server process) when `QDRANT_URL` isn't set, so this is
runnable without docker-compose — only the real embedding models are
mandatory for this file.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from agentforge.core.config import Settings, get_settings
from agentforge.ingestion.embedding.cache import EmbeddingCache
from agentforge.ingestion.embedding.indexer import Indexer
from agentforge.ingestion.embedding.providers import (
    LocalCrossEncoderReranker,
    LocalDenseEmbeddingProvider,
    LocalSparseEmbeddingProvider,
)
from agentforge.ingestion.embedding.qdrant_schema import get_async_qdrant_client, get_qdrant_client
from agentforge.ingestion.embedding.selection import select_default_chunks
from agentforge.retrieval.factory import build_retrieval_stack

pytestmark = pytest.mark.integration


def _qdrant_kwargs(tmp_path: Path, settings: Settings) -> dict[str, str | None]:
    if settings.qdrant_url is not None:
        return {}
    return {"local_path": str(tmp_path / "qdrant")}


@pytest.mark.asyncio
async def test_real_dense_and_sparse_embedding_models_index_and_retrieve(tmp_path: Path) -> None:
    settings = get_settings()
    chunks = select_default_chunks("otel-io-concepts", settings)
    assert chunks, "otel-io-concepts must already be ingested+chunked (Phase 1/4) for this test"

    sync_kwargs = _qdrant_kwargs(tmp_path, settings)
    client = get_qdrant_client(settings, **sync_kwargs)  # type: ignore[arg-type]
    cache = EmbeddingCache(tmp_path / "cache.db")
    indexer = Indexer(
        client=client,
        dense_provider=LocalDenseEmbeddingProvider(),
        sparse_provider=LocalSparseEmbeddingProvider(),
        cache=cache,
        index_dir=tmp_path / "index",
    )
    report = await indexer.index(chunks[:20])
    assert report.errors == []
    assert report.chunks_upserted == 20
    client.close()
    cache.close()

    async_client = get_async_qdrant_client(settings, **sync_kwargs)  # type: ignore[arg-type]
    try:
        stack = build_retrieval_stack(client=async_client)
        results = await stack.hybrid.retrieve("What is sampling in OpenTelemetry?", 5)
        assert len(results) > 0
        assert all(r.dense_score is not None or r.sparse_score is not None for r in results)
    finally:
        await stack.aclose()


@pytest.mark.asyncio
async def test_real_cross_encoder_reranker_scores_relevance_correctly() -> None:
    """A real model, not the fake bag-of-words reranker: a genuinely relevant
    sentence must score higher than an unrelated one.
    """

    reranker = LocalCrossEncoderReranker()
    scores = await reranker.score(
        "What is retrieval augmented generation?",
        [
            "Retrieval augmented generation combines a retriever with a language model.",
            "The weather today is sunny with a light breeze.",
        ],
    )
    assert scores[0] > scores[1]
