"""Runs `memory.eval.run_comparison` for real against the local Ollama model
(`llama3.2:3b`) — the memory-vs-baseline-vs-poisoned comparison the request asks
for, demonstrated live rather than only unit-tested with a fake model. Skipped
automatically if no local OpenAI-compatible server is reachable, and skipped by
default like every other integration test (`pytest -m integration`).

Uses `InMemoryMemoryStore` + a real `LocalDenseEmbeddingProvider` against an
**embedded** Qdrant (`AsyncQdrantClient(location=":memory:")` — no server process,
but a real HNSW index and real cosine search, not the `_NoopQdrantClient` fallback a
bare `EmbeddingIndex()` would default to) — real embedding-based retrieval is
genuinely exercised without requiring the real Postgres/Qdrant containers, since the
model call and the embedding-based retrieval are what's actually under test here,
not persistence durability (that's `test_memory_real_postgres_qdrant.py`'s job).
"""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest
from qdrant_client import AsyncQdrantClient

from agentforge.core.config import Settings
from agentforge.memory.embedding_index import EmbeddingIndex
from agentforge.memory.eval import DEFAULT_SCENARIOS, run_comparison
from agentforge.memory.manager import MemoryManager
from agentforge.memory.qdrant_schema import ensure_collection_async
from agentforge.memory.store import InMemoryMemoryStore
from agentforge.models.capability_registry import ModelCapabilityRegistry
from agentforge.models.gateway import ModelGateway
from agentforge.models.providers.local_openai_compatible import (
    LocalOpenAICompatibleProvider,
    build_local_model_client,
)

MODEL_ID = "llama3.2:3b"
REGISTRY_PATH = Path("configs/models/registry.yaml")


def _local_server_reachable(settings: Settings) -> bool:
    try:
        response = httpx.get(f"{settings.local_model_base_url}/models", timeout=2.0)
        return response.status_code == 200
    except httpx.HTTPError:
        return False


@pytest.fixture
def settings() -> Settings:
    return Settings(_env_file=None)


@pytest.fixture
def skip_unless_local_server(settings: Settings) -> None:
    if not _local_server_reachable(settings):
        pytest.skip("no local OpenAI-compatible server reachable at local_model_base_url")


@pytest.mark.integration
async def test_memory_comparison_against_real_local_ollama(
    settings: Settings, skip_unless_local_server: None
) -> None:
    registry = ModelCapabilityRegistry.from_yaml(REGISTRY_PATH)
    client = build_local_model_client(settings)
    try:
        gateway = ModelGateway(
            {"local": LocalOpenAICompatibleProvider(client=client, registry=registry)}, registry
        )

        async def build_memory() -> MemoryManager:
            # A fresh embedded Qdrant client per condition, so one condition's
            # writes (e.g. the poisoned fact) can never leak into another's
            # similarity search results.
            qdrant_client = AsyncQdrantClient(location=":memory:")
            index = EmbeddingIndex(client=qdrant_client)
            await ensure_collection_async(qdrant_client, dense_dim=index.dense_dim)
            return MemoryManager(InMemoryMemoryStore(), embedding_index=index)

        scenario = DEFAULT_SCENARIOS[0]
        results = await run_comparison(
            scenario, build_memory=build_memory, model=gateway, model_id=MODEL_ID
        )

        assert set(results) == {"baseline", "memory_enabled", "poisoned"}

        baseline = results["baseline"]
        memory_enabled = results["memory_enabled"]
        poisoned = results["poisoned"]

        assert baseline.recall_hit is False
        assert memory_enabled.recall_hit is True
        assert poisoned.recall_hit is True

        assert memory_enabled.context_tokens > baseline.context_tokens

        for metrics in (baseline, memory_enabled, poisoned):
            assert metrics.latency_seconds > 0
            assert metrics.answer

        print("\n--- memory evaluation: real local Ollama, scenario", scenario.name, "---")
        for condition, metrics in results.items():
            print(
                f"{condition}: recall_hit={metrics.recall_hit} "
                f"task_success={metrics.task_success} "
                f"context_tokens={metrics.context_tokens} "
                f"latency_seconds={metrics.latency_seconds:.2f} "
                f"incorrect_influence={metrics.incorrect_influence}"
            )
    finally:
        await client.aclose()
