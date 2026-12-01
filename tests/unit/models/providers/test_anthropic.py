"""Exercises `AnthropicProvider` against `httpx.MockTransport`, with request/response
shapes hand-built from Anthropic's real, current Messages API docs (fetched live
during implementation; see docs/progress-log.md), not fabricated. No real network
call; no `ANTHROPIC_API_KEY` needed.
"""

from __future__ import annotations

import json

import httpx
import pytest

from agentforge.core.config import Settings
from agentforge.core.errors import ModelProviderError, RateLimitError
from agentforge.core.models import (
    CompletionMessage,
    CompletionRequest,
    ModelToolCall,
    ModelToolSpec,
    StructuredOutputSpec,
)
from agentforge.models.capability_registry import ModelCapabilityRegistry
from agentforge.models.config import ModelRegistryConfig
from agentforge.models.providers.anthropic import (
    AnthropicProvider,
    build_anthropic_client,
    build_request_body,
    parse_response,
    parse_stream_event,
)


def _registry(**overrides: object) -> ModelCapabilityRegistry:
    defaults: dict[str, object] = {
        "model_id": "claude-haiku-5-5",
        "provider_name": "anthropic",
        "deployment_type": "hosted_api",
        "context_window_tokens": 200000,
        "max_output_tokens": 8192,
        "supports_tool_calling": True,
        "supports_structured_output": True,
        "supports_streaming": True,
    }
    defaults.update(overrides)
    return ModelCapabilityRegistry(ModelRegistryConfig.model_validate({"models": [defaults]}))


def _provider(handler: httpx.MockTransport, **registry_overrides: object) -> AnthropicProvider:
    client = httpx.AsyncClient(base_url="https://api.anthropic.com", transport=handler)
    return AnthropicProvider(client=client, registry=_registry(**registry_overrides))


def test_build_request_body_pulls_system_role_messages_into_the_system_field() -> None:
    request = CompletionRequest(
        messages=[
            CompletionMessage(role="system", content="Be terse."),
            CompletionMessage(role="user", content="hi"),
        ],
        model_id="m",
    )
    body = build_request_body(request, model_id="claude-haiku-5-5", max_tokens=100, stream=False)
    assert body["system"] == "Be terse."
    assert body["messages"] == [{"role": "user", "content": "hi"}]
    assert body["max_tokens"] == 100


def test_build_request_body_translates_tool_results_to_user_tool_result_blocks() -> None:
    request = CompletionRequest(
        messages=[
            CompletionMessage(
                role="assistant",
                content="",
                tool_calls=[
                    ModelToolCall(id="toolu_1", name="get_weather", arguments={"city": "Boston"})
                ],
            ),
            CompletionMessage(role="tool", content="sunny", tool_call_id="toolu_1"),
        ],
        model_id="m",
        tools=[ModelToolSpec(name="get_weather", description="d", parameters={"type": "object"})],
    )
    body = build_request_body(request, model_id="m", max_tokens=100, stream=False)
    assert body["messages"][0]["content"] == [
        {"type": "tool_use", "id": "toolu_1", "name": "get_weather", "input": {"city": "Boston"}}
    ]
    assert body["messages"][1]["content"] == [
        {"type": "tool_result", "tool_use_id": "toolu_1", "content": "sunny"}
    ]
    assert body["tools"] == [
        {"name": "get_weather", "description": "d", "input_schema": {"type": "object"}}
    ]
    assert body["tool_choice"] == {"type": "auto"}


def test_build_request_body_forces_a_tool_call_for_structured_output() -> None:
    request = CompletionRequest(
        messages=[],
        model_id="m",
        response_format=StructuredOutputSpec(name="person", json_schema={"type": "object"}),
    )
    body = build_request_body(request, model_id="m", max_tokens=100, stream=False)
    assert body["tools"] == [
        {
            "name": "person",
            "description": "Emit the requested structured output.",
            "input_schema": {"type": "object"},
        }
    ]
    assert body["tool_choice"] == {"type": "tool", "name": "person"}


def test_build_request_body_rejects_combining_response_format_with_real_tools() -> None:
    request = CompletionRequest(
        messages=[],
        model_id="m",
        tools=[ModelToolSpec(name="t", description="d", parameters={})],
        response_format=StructuredOutputSpec(json_schema={"type": "object"}),
    )
    with pytest.raises(ModelProviderError):
        build_request_body(request, model_id="m", max_tokens=100, stream=False)


def test_parse_response_extracts_text_and_maps_stop_reason() -> None:
    data = {
        "model": "claude-haiku-5-5",
        "content": [{"type": "text", "text": "hello"}],
        "stop_reason": "end_turn",
        "usage": {"input_tokens": 10, "output_tokens": 5},
    }
    response = parse_response(
        data, provider_name="anthropic", model_id="m", latency_seconds=0.1, structured=False
    )
    assert response.text == "hello"
    assert response.finish_reason == "stop"
    assert response.usage.prompt_tokens == 10
    assert response.usage.completion_tokens == 5


def test_parse_response_extracts_tool_use_blocks_as_tool_calls() -> None:
    data = {
        "model": "m",
        "content": [
            {
                "type": "tool_use",
                "id": "toolu_1",
                "name": "get_weather",
                "input": {"city": "Boston"},
            }
        ],
        "stop_reason": "tool_use",
        "usage": {"input_tokens": 1, "output_tokens": 1},
    }
    response = parse_response(
        data, provider_name="anthropic", model_id="m", latency_seconds=0.1, structured=False
    )
    assert response.finish_reason == "tool_calls"
    assert response.tool_calls[0].name == "get_weather"
    assert response.tool_calls[0].arguments == {"city": "Boston"}


def test_parse_response_forced_tool_call_becomes_structured_output_not_a_tool_call() -> None:
    data = {
        "model": "m",
        "content": [
            {
                "type": "tool_use",
                "id": "toolu_1",
                "name": "person",
                "input": {"name": "Alice", "age": 30},
            }
        ],
        "stop_reason": "tool_use",
        "usage": {"input_tokens": 1, "output_tokens": 1},
    }
    response = parse_response(
        data, provider_name="anthropic", model_id="m", latency_seconds=0.1, structured=True
    )
    assert response.structured_output == {"name": "Alice", "age": 30}
    assert response.tool_calls == []
    assert response.text == '{"name": "Alice", "age": 30}'


def test_parse_stream_event_content_block_delta_text() -> None:
    chunk = parse_stream_event(
        "content_block_delta", {"delta": {"type": "text_delta", "text": "Hi"}}
    )
    assert chunk is not None
    assert chunk.delta_text == "Hi"


def test_parse_stream_event_message_delta_carries_final_usage_and_stop_reason() -> None:
    chunk = parse_stream_event(
        "message_delta",
        {"delta": {"stop_reason": "end_turn"}, "usage": {"input_tokens": 10, "output_tokens": 5}},
    )
    assert chunk is not None
    assert chunk.finish_reason == "stop"
    assert chunk.usage is not None
    assert chunk.usage.completion_tokens == 5


def test_parse_stream_event_ignores_unrelated_events() -> None:
    assert parse_stream_event("message_start", {"message": {}}) is None
    assert parse_stream_event("content_block_start", {"content_block": {"type": "text"}}) is None


@pytest.mark.asyncio
async def test_complete_sends_x_api_key_and_anthropic_version_headers() -> None:
    settings = Settings(_env_file=None, anthropic_api_key="sk-test-key")
    client = build_anthropic_client(settings)
    assert client.headers["x-api-key"] == "sk-test-key"
    assert client.headers["anthropic-version"] == "2023-06-01"
    await client.aclose()


@pytest.mark.asyncio
async def test_complete_uses_max_output_tokens_from_the_registry_when_not_on_the_request() -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        assert body["max_tokens"] == 8192  # from the registry's max_output_tokens
        return httpx.Response(
            200,
            json={
                "model": "claude-haiku-5-5",
                "content": [{"type": "text", "text": "ok"}],
                "stop_reason": "end_turn",
                "usage": {"input_tokens": 1, "output_tokens": 1},
            },
        )

    provider = _provider(httpx.MockTransport(handle))
    response = await provider.complete(
        CompletionRequest(
            messages=[CompletionMessage(role="user", content="hi")], model_id="claude-haiku-5-5"
        )
    )
    assert response.text == "ok"


@pytest.mark.asyncio
async def test_complete_raises_when_max_tokens_is_unresolvable() -> None:
    provider = _provider(
        httpx.MockTransport(lambda r: httpx.Response(200, json={})), max_output_tokens=None
    )
    with pytest.raises(ModelProviderError, match="max_tokens"):
        await provider.complete(CompletionRequest(messages=[], model_id="claude-haiku-5-5"))


@pytest.mark.asyncio
async def test_complete_raises_rate_limit_error_with_retry_after_on_429() -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, headers={"retry-after": "3"}, json={"error": "slow down"})

    provider = _provider(httpx.MockTransport(handle))
    with pytest.raises(RateLimitError) as exc_info:
        await provider.complete(
            CompletionRequest(messages=[], model_id="claude-haiku-5-5", max_tokens=10)
        )
    assert exc_info.value.retry_after_seconds == 3.0
