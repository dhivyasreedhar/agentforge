"""`LocalOpenAICompatibleProvider` reuses the exact same translation/transport code as
`OpenAIProvider` (`_openai_wire.py`) — these tests cover only what's actually
different: construction and capability delegation. Full wire-format coverage lives
in `test_openai_wire.py`; the real local server is exercised in
`tests/integration/test_models_real_local_ollama.py`.
"""

from __future__ import annotations

import httpx
import pytest

from agentforge.core.models import CompletionRequest
from agentforge.models.capability_registry import ModelCapabilityRegistry
from agentforge.models.config import ModelRegistryConfig
from agentforge.models.providers.local_openai_compatible import LocalOpenAICompatibleProvider


def _registry() -> ModelCapabilityRegistry:
    config = ModelRegistryConfig.model_validate(
        {
            "models": [
                {
                    "model_id": "llama3.2:3b",
                    "provider_name": "local",
                    "deployment_type": "local",
                    "context_window_tokens": 131072,
                    "supports_tool_calling": True,
                    "supports_structured_output": True,
                    "supports_streaming": True,
                }
            ]
        }
    )
    return ModelCapabilityRegistry(config)


@pytest.mark.asyncio
async def test_complete_calls_the_configured_base_url() -> None:
    seen = {}

    def handle(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        return httpx.Response(
            200,
            json={
                "model": "llama3.2:3b",
                "choices": [
                    {"message": {"role": "assistant", "content": "hi"}, "finish_reason": "stop"}
                ],
                "usage": {"prompt_tokens": 1, "completion_tokens": 1},
            },
        )

    client = httpx.AsyncClient(
        base_url="http://localhost:11434/v1", transport=httpx.MockTransport(handle)
    )
    provider = LocalOpenAICompatibleProvider(client=client, registry=_registry())

    response = await provider.complete(CompletionRequest(messages=[], model_id="llama3.2:3b"))
    assert response.provider_name == "local"
    assert seen["url"] == "http://localhost:11434/v1/chat/completions"


@pytest.mark.asyncio
async def test_capabilities_delegates_to_the_registry() -> None:
    client = httpx.AsyncClient(
        transport=httpx.MockTransport(lambda r: httpx.Response(200, json={}))
    )
    provider = LocalOpenAICompatibleProvider(client=client, registry=_registry())
    capabilities = await provider.capabilities("llama3.2:3b")
    assert capabilities.deployment_type == "local"
