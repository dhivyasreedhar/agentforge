"""Exercises `OpenAIProvider` against `httpx.MockTransport` — same pattern as
`ingestion.connectors.github_api`'s tests. No real network call; no `OPENAI_API_KEY`
needed.
"""

from __future__ import annotations

import httpx
import pytest

from agentforge.core.errors import ModelProviderError, RateLimitError
from agentforge.core.models import CompletionMessage, CompletionRequest
from agentforge.models.capability_registry import ModelCapabilityRegistry
from agentforge.models.config import ModelRegistryConfig
from agentforge.models.providers.openai import OpenAIProvider


def _registry() -> ModelCapabilityRegistry:
    config = ModelRegistryConfig.model_validate(
        {
            "models": [
                {
                    "model_id": "gpt-6.2-astra",
                    "provider_name": "openai",
                    "deployment_type": "hosted_api",
                    "context_window_tokens": 128000,
                    "supports_tool_calling": True,
                    "supports_structured_output": True,
                    "supports_streaming": True,
                }
            ]
        }
    )
    return ModelCapabilityRegistry(config)


def _provider(handler: httpx.MockTransport) -> OpenAIProvider:
    client = httpx.AsyncClient(base_url="https://api.openai.com/v1", transport=handler)
    return OpenAIProvider(client=client, registry=_registry())


@pytest.mark.asyncio
async def test_complete_against_a_real_shaped_openai_response() -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/chat/completions"
        return httpx.Response(
            200,
            json={
                "model": "gpt-6.2-astra",
                "choices": [
                    {"message": {"role": "assistant", "content": "hello"}, "finish_reason": "stop"}
                ],
                "usage": {"prompt_tokens": 5, "completion_tokens": 1, "total_tokens": 6},
            },
        )

    provider = _provider(httpx.MockTransport(handle))
    response = await provider.complete(
        CompletionRequest(
            messages=[CompletionMessage(role="user", content="hi")], model_id="gpt-6.2-astra"
        )
    )
    assert response.text == "hello"
    assert response.provider_name == "openai"
    assert response.usage.prompt_tokens == 5


@pytest.mark.asyncio
async def test_complete_raises_rate_limit_error_with_retry_after_on_429() -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, headers={"retry-after": "2.5"}, json={"error": "slow down"})

    provider = _provider(httpx.MockTransport(handle))
    with pytest.raises(RateLimitError) as exc_info:
        await provider.complete(CompletionRequest(messages=[], model_id="gpt-6.2-astra"))
    assert exc_info.value.retry_after_seconds == 2.5


@pytest.mark.asyncio
async def test_complete_raises_on_a_server_error() -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, json={"error": "boom"})

    provider = _provider(httpx.MockTransport(handle))
    with pytest.raises(ModelProviderError):
        await provider.complete(CompletionRequest(messages=[], model_id="gpt-6.2-astra"))


@pytest.mark.asyncio
async def test_capabilities_delegates_to_the_registry() -> None:
    provider = _provider(httpx.MockTransport(lambda r: httpx.Response(200, json={})))
    capabilities = await provider.capabilities("gpt-6.2-astra")
    assert capabilities.provider_name == "openai"


@pytest.mark.asyncio
async def test_stream_yields_text_deltas_from_a_real_shaped_sse_response() -> None:
    sse_body = (
        b'data: {"choices":[{"delta":{"content":"Hel"},"finish_reason":null}]}\n\n'
        b'data: {"choices":[{"delta":{"content":"lo"},"finish_reason":"stop"}]}\n\n'
        b'data: {"choices":[],"usage":{"prompt_tokens":3,"completion_tokens":2}}\n\n'
        b"data: [DONE]\n\n"
    )

    def handle(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=sse_body, headers={"content-type": "text/event-stream"})

    provider = _provider(httpx.MockTransport(handle))
    chunks = [
        chunk
        async for chunk in provider.stream(CompletionRequest(messages=[], model_id="gpt-6.2-astra"))
    ]
    assert "".join(c.delta_text for c in chunks) == "Hello"
    assert chunks[-1].usage is not None
    assert chunks[-1].usage.completion_tokens == 2
