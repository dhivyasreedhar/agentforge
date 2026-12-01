"""Real calls against the live Anthropic API — skipped unless `ANTHROPIC_API_KEY` is
set. **Not run this session**: no key was configured in this environment (see
docs/progress-log.md). This file exists so the adapter is verifiable the moment a
real key is available, not so this session can claim it was verified live.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from agentforge.core.config import Settings, get_settings
from agentforge.core.models import CompletionMessage, CompletionRequest
from agentforge.models.capability_registry import ModelCapabilityRegistry
from agentforge.models.gateway import ModelGateway
from agentforge.models.providers.anthropic import AnthropicProvider, build_anthropic_client

REGISTRY_PATH = Path("configs/models/registry.yaml")


@pytest.fixture
def settings() -> Settings:
    get_settings.cache_clear()
    return get_settings()


@pytest.fixture
def skip_unless_api_key(settings: Settings) -> None:
    if settings.anthropic_api_key is None:
        pytest.skip("ANTHROPIC_API_KEY is not configured")


@pytest.mark.integration
@pytest.mark.asyncio
async def test_real_chat_completion(settings: Settings, skip_unless_api_key: None) -> None:
    registry = ModelCapabilityRegistry.from_yaml(REGISTRY_PATH)
    client = build_anthropic_client(settings)
    provider = AnthropicProvider(client=client, registry=registry)
    gateway = ModelGateway({"anthropic": provider}, registry)

    try:
        response = await gateway.complete(
            CompletionRequest(
                messages=[CompletionMessage(role="user", content="Say exactly: hello world")],
                model_id="claude-haiku-5-5",
                max_tokens=20,
            )
        )
        assert "hello" in response.text.lower()
        assert response.usage.prompt_tokens > 0
    finally:
        await client.aclose()
