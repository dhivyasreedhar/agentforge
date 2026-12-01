from __future__ import annotations

from decimal import Decimal

import pytest

from agentforge.core.errors import AllRoutesExhaustedError, ModelProviderError
from agentforge.core.models import CompletionResponse, CostEstimate, RoutingPolicy, TokenUsage
from agentforge.models.router import apply_routing


def _response(model_id: str) -> CompletionResponse:
    return CompletionResponse(
        text="ok",
        finish_reason="stop",
        usage=TokenUsage(prompt_tokens=1, completion_tokens=1),
        cost=CostEstimate(amount_usd=Decimal(0), model_id=model_id),
        latency_seconds=0.01,
        model_id=model_id,
        provider_name="fake",
    )


@pytest.mark.asyncio
async def test_first_model_succeeds_and_short_circuits() -> None:
    calls: list[str] = []

    async def call(model_id: str) -> CompletionResponse:
        calls.append(model_id)
        return _response(model_id)

    policy = RoutingPolicy(name="r", model_ids=["a", "b", "c"])
    result = await apply_routing(policy, call)

    assert result.model_id == "a"
    assert calls == ["a"]


@pytest.mark.asyncio
async def test_falls_through_to_a_later_model_on_failure() -> None:
    calls: list[str] = []

    async def call(model_id: str) -> CompletionResponse:
        calls.append(model_id)
        if model_id == "a":
            raise ModelProviderError("a is down")
        return _response(model_id)

    policy = RoutingPolicy(name="r", model_ids=["a", "b", "c"])
    result = await apply_routing(policy, call)

    assert result.model_id == "b"
    assert calls == ["a", "b"]


@pytest.mark.asyncio
async def test_raises_all_routes_exhausted_when_every_model_fails() -> None:
    async def call(model_id: str) -> CompletionResponse:
        raise ModelProviderError(f"{model_id} is down")

    policy = RoutingPolicy(name="r", model_ids=["a", "b"])
    with pytest.raises(AllRoutesExhaustedError):
        await apply_routing(policy, call)


@pytest.mark.asyncio
async def test_a_non_model_provider_error_propagates_immediately() -> None:
    async def call(model_id: str) -> CompletionResponse:
        raise ValueError("not a provider error")

    policy = RoutingPolicy(name="r", model_ids=["a", "b"])
    with pytest.raises(ValueError, match="not a provider error"):
        await apply_routing(policy, call)
