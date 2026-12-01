from __future__ import annotations

import time
from decimal import Decimal

from agentforge.core.models import (
    CompletionMessage,
    CompletionRequest,
    CompletionResponse,
    CostEstimate,
    TokenUsage,
)
from agentforge.models.caching import InMemoryResponseCache, cache_key


def _response() -> CompletionResponse:
    return CompletionResponse(
        text="hi",
        finish_reason="stop",
        usage=TokenUsage(prompt_tokens=1, completion_tokens=1),
        cost=CostEstimate(amount_usd=Decimal(0), model_id="m"),
        latency_seconds=0.01,
        model_id="m",
        provider_name="fake",
    )


def test_cache_key_differs_for_different_requests() -> None:
    a = CompletionRequest(messages=[CompletionMessage(role="user", content="a")], model_id="m")
    b = CompletionRequest(messages=[CompletionMessage(role="user", content="b")], model_id="m")
    assert cache_key(a) != cache_key(b)


def test_cache_key_differs_when_only_temperature_differs() -> None:
    a = CompletionRequest(messages=[], model_id="m", temperature=0.0)
    b = CompletionRequest(messages=[], model_id="m", temperature=1.0)
    assert cache_key(a) != cache_key(b)


def test_cache_key_is_stable_for_identical_requests() -> None:
    a = CompletionRequest(messages=[CompletionMessage(role="user", content="x")], model_id="m")
    b = CompletionRequest(messages=[CompletionMessage(role="user", content="x")], model_id="m")
    assert cache_key(a) == cache_key(b)


def test_set_then_get_returns_the_cached_response() -> None:
    cache = InMemoryResponseCache()
    response = _response()
    cache.set("k", response, ttl_seconds=60.0)
    assert cache.get("k") == response


def test_get_miss_returns_none() -> None:
    assert InMemoryResponseCache().get("missing") is None


def test_expired_entry_is_evicted_and_returns_none() -> None:
    cache = InMemoryResponseCache()
    cache.set("k", _response(), ttl_seconds=0.0)
    time.sleep(0.01)
    assert cache.get("k") is None
