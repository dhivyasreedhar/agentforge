"""Shared helpers every retriever uses: turning a Qdrant `ScoredPoint` into a
`RetrievalResult`, and wrapping a Qdrant call with the configured timeout.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable

from qdrant_client.models import ScoredPoint

from agentforge.core.errors import RetrievalTimeoutError
from agentforge.core.models import RetrievalResult, RetrievalStrategy


def point_to_result(
    point: ScoredPoint,
    *,
    strategy: RetrievalStrategy,
    retrieval_rank: int,
    hop: int = 0,
    dense_score: float | None = None,
    sparse_score: float | None = None,
) -> RetrievalResult:
    payload = point.payload or {}
    return RetrievalResult(
        chunk_id=payload["chunk_id"],
        document_id=payload["document_id"],
        content=payload["content"],
        source_location=payload["source_location"],
        source_revision=payload.get("source_revision"),
        document_type=payload["document_type"],
        heading_context=payload.get("heading_context") or [],
        retrieval_rank=retrieval_rank,
        strategy=strategy,
        hop=hop,
        parent_chunk_id=payload.get("parent_chunk_id"),
        dense_score=dense_score,
        sparse_score=sparse_score,
    )


async def with_timeout[T](func: Callable[[], Awaitable[T]], *, timeout_seconds: float) -> T:
    """Runs `func()` under `timeout_seconds`, raising `RetrievalTimeoutError`
    (not a bare `TimeoutError`) on expiry — every retriever's one Qdrant call
    goes through this.
    """

    try:
        return await asyncio.wait_for(func(), timeout=timeout_seconds)
    except TimeoutError as exc:
        raise RetrievalTimeoutError(
            f"retrieval did not complete within {timeout_seconds}s"
        ) from exc
