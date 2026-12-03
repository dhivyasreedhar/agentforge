"""Real calls against the live OpenAI API — skipped unless `OPENAI_API_KEY` is set.
Verified live in Phase 11, once a real key was configured (see
docs/progress-log.md) — that run is what surfaced the real `max_tokens` vs.
`max_completion_tokens` divergence fixed in `_openai_wire.py`/`openai.py`.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from agentforge.core.config import Settings, get_settings
from agentforge.core.models import CompletionMessage, CompletionRequest
from agentforge.models.capability_registry import ModelCapabilityRegistry
from agentforge.models.gateway import ModelGateway
from agentforge.models.providers.openai import OpenAIProvider, build_openai_client

REGISTRY_PATH = Path("configs/models/registry.yaml")


@pytest.fixture
def settings() -> Settings:
    get_settings.cache_clear()
    return get_settings()


@pytest.fixture
def skip_unless_api_key(settings: Settings) -> None:
    if settings.openai_api_key is None:
        pytest.skip("OPENAI_API_KEY is not configured")


@pytest.mark.integration
@pytest.mark.asyncio
async def test_real_chat_completion(settings: Settings, skip_unless_api_key: None) -> None:
    registry = ModelCapabilityRegistry.from_yaml(REGISTRY_PATH)
    client = build_openai_client(settings)
    provider = OpenAIProvider(client=client, registry=registry)
    gateway = ModelGateway({"openai": provider}, registry)

    try:
        response = await gateway.complete(
            CompletionRequest(
                messages=[CompletionMessage(role="user", content="Say exactly: hello world")],
                model_id="gpt-5.4-mini",
                max_tokens=20,
            )
        )
        assert "hello" in response.text.lower()
        assert response.usage.prompt_tokens > 0
    finally:
        await client.aclose()
