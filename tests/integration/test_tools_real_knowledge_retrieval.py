"""Exercises `knowledge_retrieval` against the real Phase 5 retrieval stack (real
Qdrant collection, real embedding models) — requires `docker compose --profile infra
up -d qdrant` and that collection to already be indexed (`agentforge kb index --all`).
Skipped by default; loads real ONNX embedding models on first call, so noticeably
slower than the rest of the suite.
"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from agentforge.core.config import Settings
from agentforge.core.models import ToolInvocation
from agentforge.integrations.knowledge_retrieval import build_knowledge_retrieval_tool
from agentforge.tools.executor import ToolExecutor
from agentforge.tools.registry import ToolRegistry


@pytest.mark.integration
@pytest.mark.asyncio
async def test_knowledge_retrieval_returns_real_hybrid_results() -> None:
    settings = Settings(app_env="test", qdrant_url="http://localhost:6333")
    registry = ToolRegistry()
    registry.register(*build_knowledge_retrieval_tool(settings))
    executor = ToolExecutor(registry)

    result = await executor.execute(
        ToolInvocation(
            invocation_id="it-1",
            tool_name="knowledge_retrieval",
            arguments={"query": "What is sampling?", "k": 3},
            requested_at=datetime.now(UTC),
        )
    )

    assert result.ok is True, result.error
    results = result.output["results"]
    assert len(results) > 0
    assert all("content" in r and "chunk_id" in r for r in results)
