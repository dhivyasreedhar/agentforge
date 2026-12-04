"""`/v1/retrieval` — direct access to the real retrieval infrastructure's
`RetrievalStack`, for the
dashboard's retrieval-debugging page (comparing `dense_score`/`sparse_score`/
`fused_score`/`rerank_score` across strategies for the same query). The stack
itself is built once at app startup (`api/app.py`'s `lifespan`), not per request —
unlike `/v1/tools`/`/v1/memory`, which rebuild their resources every call, because
`RetrievalStack` explicitly exists to be built once and reused (see
`retrieval.factory`'s own docstring).
"""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from agentforge.api.auth import require_api_key
from agentforge.retrieval.factory import RetrievalStack

router = APIRouter(prefix="/retrieval", tags=["retrieval"], dependencies=[Depends(require_api_key)])

RetrievalStrategyName = Literal[
    "dense", "sparse", "hybrid", "reranked", "query_decomposition", "multi_hop"
]


def get_retrieval_stack(request: Request) -> RetrievalStack:
    stack: RetrievalStack | None = getattr(request.app.state, "retrieval_stack", None)
    if stack is None:
        raise HTTPException(
            status_code=503, detail="retrieval is not configured (QDRANT_URL unset)"
        )
    return stack


class RetrievalQueryRequest(BaseModel):
    query: str
    k: int = 5
    strategy: RetrievalStrategyName = "hybrid"


@router.post("/query")
async def query_retrieval(
    body: RetrievalQueryRequest, stack: RetrievalStack = Depends(get_retrieval_stack)
) -> list[dict[str, object]]:
    retriever = getattr(stack, body.strategy)
    results = await retriever.retrieve(body.query, body.k)
    return [r.model_dump(mode="json") for r in results]
