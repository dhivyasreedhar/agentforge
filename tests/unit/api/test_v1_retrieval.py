from __future__ import annotations

from fastapi.testclient import TestClient

from agentforge.api.app import create_app
from agentforge.api.v1.retrieval import get_retrieval_stack
from agentforge.core.models import RetrievalResult
from tests.unit.api._builders import AUTH_HEADERS, override_settings

_RESULT = RetrievalResult(
    chunk_id="c1",
    document_id="d1",
    content="the payment service calls the checkout service over gRPC",
    source_location="otel-io-concepts",
    document_type="markdown",
    dense_score=0.9,
    retrieval_rank=0,
    strategy="hybrid_rrf",
)


class _FakeRetriever:
    async def retrieve(self, query: str, k: int) -> list[RetrievalResult]:
        return [_RESULT]


class _FakeStack:
    hybrid = _FakeRetriever()
    dense = _FakeRetriever()


def test_query_retrieval_503s_when_not_configured() -> None:
    app = create_app()
    override_settings(app)
    client = TestClient(app)
    response = client.post(
        "/v1/retrieval/query", json={"query": "how does checkout work"}, headers=AUTH_HEADERS
    )
    assert response.status_code == 503


def test_query_retrieval_returns_results_when_configured() -> None:
    app = create_app()
    override_settings(app)
    app.dependency_overrides[get_retrieval_stack] = lambda: _FakeStack()
    client = TestClient(app)
    response = client.post(
        "/v1/retrieval/query", json={"query": "how does checkout work"}, headers=AUTH_HEADERS
    )
    assert response.status_code == 200
    body = response.json()
    assert len(body) == 1
    assert body[0]["chunk_id"] == "c1"
