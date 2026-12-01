"""Shared test-only fakes — deterministic, no network, no real models/providers.
Never shipped as real implementations (see docs/ARCHITECTURE.md Section 9's
unit-test convention).

The embedding/retrieval fakes embed "meaning" as simple bag-of-words counts over a
fixed small vocabulary — enough for a test to assert that a query about "kubernetes
pod" scores closer to a document containing those words than one about unrelated
terms, without needing a real model. `FakeModelProvider` (Phase 3) returns configured
canned responses/errors and counts calls, for `ModelGateway`/provider-adapter tests.
"""

from __future__ import annotations

import asyncio
import re
from collections import Counter
from collections.abc import AsyncIterator
from decimal import Decimal

from agentforge.core.models import (
    CompletionChunk,
    CompletionRequest,
    CompletionResponse,
    CostEstimate,
    ModelCapabilities,
    TokenUsage,
)
from agentforge.ingestion.embedding.providers import SparseVector

_VOCAB = [
    "python",
    "error",
    "kubernetes",
    "pod",
    "database",
    "timeout",
    "sampling",
    "trace",
    "docker",
    "namespace",
]


def _bag_of_words_vector(text: str) -> list[float]:
    lower = text.lower()
    return [float(lower.count(term)) for term in _VOCAB]


class FakeDenseEmbeddingProvider:
    model_name = "fake-dense"
    dimensions = len(_VOCAB)

    def __init__(self) -> None:
        self.embed_documents_call_count = 0

    async def embed_documents(self, texts: list[str]) -> list[list[float]]:
        self.embed_documents_call_count += 1
        return [_bag_of_words_vector(t) or [0.0] * self.dimensions for t in texts]

    async def embed_query(self, text: str) -> list[float]:
        [vector] = await self.embed_documents([text])
        return vector


class FakeSparseEmbeddingProvider:
    model_name = "fake-sparse"

    async def embed_documents(self, texts: list[str]) -> list[SparseVector]:
        vectors = []
        for text in texts:
            words = re.findall(r"\w+", text.lower())
            counts = Counter(words)
            indices = [abs(hash(w)) % 10_000 for w in counts]
            values = [float(c) for c in counts.values()]
            vectors.append(SparseVector(indices=indices or [0], values=values or [0.0]))
        return vectors

    async def embed_query(self, text: str) -> SparseVector:
        [vector] = await self.embed_documents([text])
        return vector


class FakeCrossEncoderReranker:
    model_name = "fake-reranker"

    async def score(self, query: str, documents: list[str]) -> list[float]:
        query_words = set(query.lower().split())
        return [float(len(query_words & set(doc.lower().split()))) for doc in documents]


class FakeModelProvider:
    """A `ModelProvider` test double: `complete()` returns a configured canned
    response (cycling through `responses`, or repeating the last one), or raises a
    configured error (cycling through `errors` then falling back to a canned
    response) — enough to drive retry-exhaustion, fallback-chain, and timeout tests
    without a real network call. `delay_seconds` simulates a slow/hanging provider
    for timeout tests.
    """

    def __init__(
        self,
        *,
        provider_name: str = "fake",
        responses: list[CompletionResponse] | None = None,
        errors: list[Exception] | None = None,
        capabilities: ModelCapabilities | None = None,
        stream_chunks: list[CompletionChunk] | None = None,
        delay_seconds: float = 0.0,
    ) -> None:
        self.provider_name = provider_name
        self._responses = responses or []
        self._errors = errors or []
        self._capabilities = capabilities
        self._stream_chunks = stream_chunks or []
        self._delay_seconds = delay_seconds
        self.complete_call_count = 0
        self.stream_call_count = 0
        self.received_requests: list[CompletionRequest] = []

    async def complete(self, request: CompletionRequest) -> CompletionResponse:
        self.complete_call_count += 1
        self.received_requests.append(request)
        if self._delay_seconds:
            await asyncio.sleep(self._delay_seconds)
        if self.complete_call_count <= len(self._errors):
            raise self._errors[self.complete_call_count - 1]
        if self._responses:
            index = min(self.complete_call_count - 1 - len(self._errors), len(self._responses) - 1)
            return self._responses[max(index, 0)]
        return CompletionResponse(
            text="fake response",
            finish_reason="stop",
            usage=TokenUsage(prompt_tokens=1, completion_tokens=1),
            cost=CostEstimate(amount_usd=Decimal(0), model_id=request.model_id),
            latency_seconds=0.001,
            model_id=request.model_id,
            provider_name=self.provider_name,
        )

    async def stream(self, request: CompletionRequest) -> AsyncIterator[CompletionChunk]:
        self.stream_call_count += 1
        self.received_requests.append(request)
        for chunk in self._stream_chunks:
            yield chunk

    async def capabilities(self, model_id: str) -> ModelCapabilities:
        if self._capabilities is not None:
            return self._capabilities
        return ModelCapabilities(
            model_id=model_id,
            provider_name=self.provider_name,
            deployment_type="local",
            context_window_tokens=8192,
            supports_tool_calling=True,
            supports_structured_output=True,
            supports_streaming=True,
        )
