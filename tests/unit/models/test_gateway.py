from __future__ import annotations

from decimal import Decimal

import pytest

from agentforge.core.errors import (
    AllRoutesExhaustedError,
    ContextLengthExceededError,
    ModelCapabilityError,
    RateLimitError,
)
from agentforge.core.models import (
    CompletionMessage,
    CompletionRequest,
    CompletionResponse,
    CostEstimate,
    ModelCapabilities,
    ModelToolSpec,
    StructuredOutputSpec,
    TokenUsage,
)
from agentforge.models.caching import InMemoryResponseCache
from agentforge.models.capability_registry import ModelCapabilityRegistry
from agentforge.models.config import ModelRegistryConfig
from agentforge.models.gateway import GatewayConfig, ModelGateway
from tests.fakes import FakeModelProvider


def _registry(**capability_overrides: object) -> ModelCapabilityRegistry:
    defaults: dict[str, object] = {
        "model_id": "m1",
        "provider_name": "fake",
        "deployment_type": "local",
        "context_window_tokens": 1000,
        "supports_tool_calling": False,
        "supports_structured_output": False,
        "supports_streaming": True,
        "input_price_per_1k_tokens": "1.00",
        "output_price_per_1k_tokens": "2.00",
    }
    defaults.update(capability_overrides)
    config = ModelRegistryConfig.model_validate(
        {"models": [defaults], "routes": [{"name": "default", "model_ids": ["m1"]}]}
    )
    return ModelCapabilityRegistry(config)


def _request(**overrides: object) -> CompletionRequest:
    defaults: dict[str, object] = {
        "messages": [CompletionMessage(role="user", content="hi")],
        "model_id": "m1",
    }
    defaults.update(overrides)
    return CompletionRequest.model_validate(defaults)


@pytest.mark.asyncio
async def test_oversized_request_is_rejected_before_calling_the_provider() -> None:
    registry = _registry(context_window_tokens=1)
    provider = FakeModelProvider()
    gateway = ModelGateway({"fake": provider}, registry)

    with pytest.raises(ContextLengthExceededError):
        await gateway.complete(_request())
    assert provider.complete_call_count == 0


@pytest.mark.asyncio
async def test_tool_calling_request_against_an_unsupporting_model_is_rejected() -> None:
    registry = _registry(supports_tool_calling=False)
    provider = FakeModelProvider()
    gateway = ModelGateway({"fake": provider}, registry)

    request = _request(tools=[ModelToolSpec(name="t", description="d", parameters={})])
    with pytest.raises(ModelCapabilityError):
        await gateway.complete(request)
    assert provider.complete_call_count == 0


@pytest.mark.asyncio
async def test_structured_output_request_against_an_unsupporting_model_is_rejected() -> None:
    registry = _registry(supports_structured_output=False)
    provider = FakeModelProvider()
    gateway = ModelGateway({"fake": provider}, registry)

    request = _request(response_format=StructuredOutputSpec(json_schema={"type": "object"}))
    with pytest.raises(ModelCapabilityError):
        await gateway.complete(request)
    assert provider.complete_call_count == 0


@pytest.mark.asyncio
async def test_streaming_against_an_unsupporting_model_is_rejected() -> None:
    registry = _registry(supports_streaming=False)
    provider = FakeModelProvider()
    gateway = ModelGateway({"fake": provider}, registry)

    with pytest.raises(ModelCapabilityError):
        async for _ in gateway.stream(_request()):
            pass


@pytest.mark.asyncio
async def test_rate_limit_is_retried_until_bounded_retries_exhaust() -> None:
    registry = _registry()
    provider = FakeModelProvider(
        errors=[
            RateLimitError("limited", retry_after_seconds=0.01),
            RateLimitError("limited", retry_after_seconds=0.01),
            RateLimitError("limited", retry_after_seconds=0.01),
        ]
    )
    gateway = ModelGateway({"fake": provider}, registry, config=GatewayConfig(max_retries=2))

    with pytest.raises(RateLimitError):
        await gateway.complete(_request())
    assert provider.complete_call_count == 3  # 1 + 2 retries


@pytest.mark.asyncio
async def test_a_transient_rate_limit_eventually_succeeds_within_the_retry_budget() -> None:
    registry = _registry()
    provider = FakeModelProvider(errors=[RateLimitError("limited", retry_after_seconds=0.01)])
    gateway = ModelGateway({"fake": provider}, registry, config=GatewayConfig(max_retries=2))

    result = await gateway.complete(_request())
    assert result.text == "fake response"
    assert provider.complete_call_count == 2


@pytest.mark.asyncio
async def test_a_hanging_provider_is_retried_then_times_out() -> None:
    registry = _registry()
    provider = FakeModelProvider(delay_seconds=10)
    gateway = ModelGateway(
        {"fake": provider}, registry, config=GatewayConfig(timeout_seconds=0.02, max_retries=1)
    )

    with pytest.raises(TimeoutError):
        await gateway.complete(_request())
    assert provider.complete_call_count == 2


@pytest.mark.asyncio
async def test_routing_falls_back_to_a_later_model_and_reports_which_one_served_it() -> None:
    config = ModelRegistryConfig.model_validate(
        {
            "models": [
                {
                    "model_id": "a",
                    "provider_name": "down",
                    "deployment_type": "local",
                    "context_window_tokens": 1000,
                    "supports_tool_calling": False,
                    "supports_structured_output": False,
                    "supports_streaming": True,
                },
                {
                    "model_id": "b",
                    "provider_name": "up",
                    "deployment_type": "local",
                    "context_window_tokens": 1000,
                    "supports_tool_calling": False,
                    "supports_structured_output": False,
                    "supports_streaming": True,
                },
            ],
            "routes": [{"name": "r", "model_ids": ["a", "b"]}],
        }
    )
    registry = ModelCapabilityRegistry(config)
    down_provider = FakeModelProvider(provider_name="down", errors=[RateLimitError("down")] * 5)
    up_provider = FakeModelProvider(provider_name="up")
    gateway = ModelGateway(
        {"down": down_provider, "up": up_provider}, registry, config=GatewayConfig(max_retries=0)
    )

    result = await gateway.complete_with_routing(_request(model_id="unused"), route="r")
    assert result.model_id == "b"
    assert down_provider.complete_call_count == 1
    assert up_provider.complete_call_count == 1


@pytest.mark.asyncio
async def test_routing_raises_all_routes_exhausted_when_every_model_fails() -> None:
    config = ModelRegistryConfig.model_validate(
        {
            "models": [
                {
                    "model_id": "a",
                    "provider_name": "down",
                    "deployment_type": "local",
                    "context_window_tokens": 1000,
                    "supports_tool_calling": False,
                    "supports_structured_output": False,
                    "supports_streaming": True,
                }
            ],
            "routes": [{"name": "r", "model_ids": ["a"]}],
        }
    )
    registry = ModelCapabilityRegistry(config)
    provider = FakeModelProvider(provider_name="down", errors=[RateLimitError("down")] * 5)
    gateway = ModelGateway({"down": provider}, registry, config=GatewayConfig(max_retries=0))

    with pytest.raises(AllRoutesExhaustedError):
        await gateway.complete_with_routing(_request(model_id="unused"), route="r")


@pytest.mark.asyncio
async def test_cache_hit_avoids_a_second_provider_call() -> None:
    registry = _registry()
    provider = FakeModelProvider()
    cache = InMemoryResponseCache()
    gateway = ModelGateway(
        {"fake": provider}, registry, config=GatewayConfig(cache_enabled=True), cache=cache
    )

    request = _request()
    first = await gateway.complete(request)
    second = await gateway.complete(request)

    assert provider.complete_call_count == 1
    assert second == first


@pytest.mark.asyncio
async def test_cache_disabled_by_default_calls_the_provider_every_time() -> None:
    registry = _registry()
    provider = FakeModelProvider()
    gateway = ModelGateway({"fake": provider}, registry)

    await gateway.complete(_request())
    await gateway.complete(_request())
    assert provider.complete_call_count == 2


@pytest.mark.asyncio
async def test_gateway_overwrites_the_response_cost_from_registry_pricing() -> None:
    registry = _registry(input_price_per_1k_tokens="1.00", output_price_per_1k_tokens="2.00")
    provider = FakeModelProvider(
        responses=[
            CompletionResponse(
                text="hi",
                finish_reason="stop",
                usage=TokenUsage(prompt_tokens=1000, completion_tokens=0),
                # the wrong cost; the Gateway must overwrite it from registry pricing
                cost=CostEstimate(amount_usd=Decimal("999"), model_id="m1"),
                latency_seconds=0.01,
                model_id="m1",
                provider_name="fake",
            )
        ]
    )
    gateway = ModelGateway({"fake": provider}, registry)

    result = await gateway.complete(_request())
    assert result.cost.amount_usd == Decimal("1.00")


@pytest.mark.asyncio
async def test_capabilities_delegates_to_the_registry() -> None:
    registry = _registry()
    gateway = ModelGateway({"fake": FakeModelProvider()}, registry)
    capabilities = await gateway.capabilities("m1")
    assert isinstance(capabilities, ModelCapabilities)
    assert capabilities.model_id == "m1"
