"""point_to_result and with_timeout — with_timeout tested against a
controlled artificially-slow coroutine, not real Qdrant latency (an embedded-
local Qdrant store is too fast for a real timeout to be reliably observable).
"""

from __future__ import annotations

import asyncio

import pytest

from agentforge.core.errors import RetrievalTimeoutError
from agentforge.retrieval.base import with_timeout


@pytest.mark.asyncio
async def test_with_timeout_returns_result_when_fast_enough() -> None:
    async def fast() -> str:
        return "done"

    assert await with_timeout(fast, timeout_seconds=1.0) == "done"


@pytest.mark.asyncio
async def test_with_timeout_raises_retrieval_timeout_error_when_too_slow() -> None:
    async def slow() -> str:
        await asyncio.sleep(1.0)
        return "too late"

    with pytest.raises(RetrievalTimeoutError):
        await with_timeout(slow, timeout_seconds=0.01)
