"""Embedding provider abstraction: local open-weight models (via `fastembed`,
ONNX-based — no `torch`) and an optional hosted-API provider. Also the sparse
(BM25-compatible) embedding provider and the cross-encoder reranker, since all
three are the same kind of thing (text in, numbers out, model-backed) and
`fastembed` is the one library backing all of them.

`fastembed`'s models are synchronous/CPU-bound; every provider here wraps calls in
`asyncio.to_thread` so the rest of the (async-first) codebase can await them
without blocking the event loop.
"""

from __future__ import annotations

import asyncio
from typing import Protocol, runtime_checkable

from pydantic import BaseModel

from agentforge.core.config import Settings
from agentforge.core.errors import ConfigurationError

DEFAULT_DENSE_MODEL = "BAAI/bge-small-en-v1.5"
DEFAULT_SPARSE_MODEL = "Qdrant/bm25"
DEFAULT_RERANK_MODEL = "Xenova/ms-marco-MiniLM-L-6-v2"


class SparseVector(BaseModel):
    """A sparse embedding: parallel arrays of token-hash indices and weights,
    the shape Qdrant's sparse vectors expect.
    """

    indices: list[int]
    values: list[float]


@runtime_checkable
class DenseEmbeddingProvider(Protocol):
    model_name: str
    dimensions: int

    async def embed_documents(self, texts: list[str]) -> list[list[float]]: ...

    async def embed_query(self, text: str) -> list[float]: ...


@runtime_checkable
class SparseEmbeddingProvider(Protocol):
    model_name: str

    async def embed_documents(self, texts: list[str]) -> list[SparseVector]: ...

    async def embed_query(self, text: str) -> SparseVector: ...


@runtime_checkable
class CrossEncoderReranker(Protocol):
    model_name: str

    async def score(self, query: str, documents: list[str]) -> list[float]: ...


def _dense_model_dim(model_name: str) -> int:
    from fastembed import TextEmbedding

    for entry in TextEmbedding.list_supported_models():
        if entry["model"] == model_name:
            return int(entry["dim"])
    raise ConfigurationError(f"unknown fastembed dense model: {model_name!r}")


class LocalDenseEmbeddingProvider:
    """Local open-weight dense embeddings via `fastembed` (ONNX runtime, no
    network after the model is cached locally — see docs/RETRIEVAL_ANALYSIS.md
    for why these model files aren't vendored into the repo the way the
    chunking subsystem's tokenizer is: they're 100MB+, crossing into "large
    dataset" territory).
    """

    def __init__(self, model_name: str = DEFAULT_DENSE_MODEL) -> None:
        from fastembed import TextEmbedding

        self.model_name = model_name
        self.dimensions = _dense_model_dim(model_name)
        self._model = TextEmbedding(model_name=model_name)

    def _embed_sync(self, texts: list[str]) -> list[list[float]]:
        return [vec.tolist() for vec in self._model.embed(texts)]

    async def embed_documents(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        return await asyncio.to_thread(self._embed_sync, texts)

    async def embed_query(self, text: str) -> list[float]:
        [vector] = await self.embed_documents([text])
        return vector


class LocalSparseEmbeddingProvider:
    """BM25-compatible sparse embeddings via `fastembed`'s `Qdrant/bm25` model —
    a real BM25 implementation (term-frequency weighting over hashed token
    indices), not an approximation, exposed as a sparse vector Qdrant can index
    and search natively.
    """

    def __init__(self, model_name: str = DEFAULT_SPARSE_MODEL) -> None:
        from fastembed import SparseTextEmbedding

        self.model_name = model_name
        self._model = SparseTextEmbedding(model_name=model_name)

    def _embed_sync(self, texts: list[str]) -> list[SparseVector]:
        return [
            SparseVector(indices=vec.indices.tolist(), values=vec.values.tolist())
            for vec in self._model.embed(texts)
        ]

    async def embed_documents(self, texts: list[str]) -> list[SparseVector]:
        if not texts:
            return []
        return await asyncio.to_thread(self._embed_sync, texts)

    async def embed_query(self, text: str) -> SparseVector:
        [vector] = await self.embed_documents([text])
        return vector


class LocalCrossEncoderReranker:
    """Cross-encoder reranking via `fastembed`'s ONNX cross-encoder models."""

    def __init__(self, model_name: str = DEFAULT_RERANK_MODEL) -> None:
        from fastembed.rerank.cross_encoder import TextCrossEncoder

        self.model_name = model_name
        self._model = TextCrossEncoder(model_name=model_name)

    def _score_sync(self, query: str, documents: list[str]) -> list[float]:
        return [float(s) for s in self._model.rerank(query, documents)]

    async def score(self, query: str, documents: list[str]) -> list[float]:
        if not documents:
            return []
        return await asyncio.to_thread(self._score_sync, query, documents)


class HostedEmbeddingProvider:
    """An OpenAI-Embeddings-API-compatible hosted provider, for when a local
    model isn't wanted. **Optional and unexercised with real credentials this
    session** (no API key configured in this environment) — same honesty
    convention as this project's other optional external integrations (the
    GitHub token, hosted model providers): implemented for real, documented as
    untested against a live endpoint.
    """

    def __init__(self, *, settings: Settings, model_name: str, dimensions: int) -> None:
        if settings.hosted_embedding_api_key is None or settings.hosted_embedding_base_url is None:
            raise ConfigurationError(
                "HostedEmbeddingProvider requires hosted_embedding_api_key and "
                "hosted_embedding_base_url to be configured"
            )
        import httpx

        self.model_name = model_name
        self.dimensions = dimensions
        self._base_url = str(settings.hosted_embedding_base_url)
        self._client = httpx.AsyncClient(
            base_url=self._base_url,
            headers={
                "Authorization": f"Bearer {settings.hosted_embedding_api_key.get_secret_value()}"
            },
            timeout=30.0,
        )

    async def embed_documents(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        response = await self._client.post(
            "/embeddings", json={"model": self.model_name, "input": texts}
        )
        response.raise_for_status()
        data = response.json()
        return [item["embedding"] for item in data["data"]]

    async def embed_query(self, text: str) -> list[float]:
        [vector] = await self.embed_documents([text])
        return vector

    async def aclose(self) -> None:
        await self._client.aclose()
