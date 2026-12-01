"""`ModelGateway` — the one smart layer over provider adapters: capability lookup,
context-window pre-checks, capability checks (tool calling / structured output
requested but unsupported), timeout + bounded retry/backoff, rate-limit handling,
opt-in response caching, simple fallback routing, and authoritative cost accounting
against the capability registry's configurable pricing. Adapters stay dumb (translate
+ call the API + report real usage); this is the only place any of the above happens.
`ModelGateway` itself implements `ModelProvider` (same protocol, composable/nestable).
"""

from __future__ import annotations

import asyncio
import random
from collections.abc import AsyncIterator
from dataclasses import dataclass

from agentforge.core.errors import (
    ContextLengthExceededError,
    ModelCapabilityError,
    ModelProviderError,
    RateLimitError,
)
from agentforge.core.models import (
    CompletionChunk,
    CompletionRequest,
    CompletionResponse,
    ModelCapabilities,
)
from agentforge.core.protocols import ModelProvider
from agentforge.models.caching import ResponseCache, cache_key
from agentforge.models.capability_registry import ModelCapabilityRegistry
from agentforge.models.pricing import cost_for
from agentforge.models.router import apply_routing
from agentforge.models.token_counting import estimate_message_tokens


@dataclass
class GatewayConfig:
    timeout_seconds: float = 30.0
    max_retries: int = 2
    cache_enabled: bool = False
    cache_ttl_seconds: float = 300.0


class ModelGateway:
    provider_name = "gateway"

    def __init__(
        self,
        providers: dict[str, ModelProvider],
        registry: ModelCapabilityRegistry,
        *,
        config: GatewayConfig | None = None,
        cache: ResponseCache | None = None,
    ) -> None:
        self._providers = providers
        self._registry = registry
        self._config = config if config is not None else GatewayConfig()
        self._cache = cache

    async def capabilities(self, model_id: str) -> ModelCapabilities:
        return self._registry.get(model_id)

    async def complete(self, request: CompletionRequest) -> CompletionResponse:
        capabilities = self._registry.get(request.model_id)
        self._check_request(request, capabilities)

        key = cache_key(request) if self._config.cache_enabled else None
        if key is not None and self._cache is not None:
            cached = self._cache.get(key)
            if cached is not None:
                return cached

        provider = self._provider_for(capabilities)
        response = await self._run_with_retry(provider, request)
        response = response.model_copy(update={"cost": cost_for(response.usage, capabilities)})

        if key is not None and self._cache is not None:
            self._cache.set(key, response, ttl_seconds=self._config.cache_ttl_seconds)
        return response

    async def complete_with_routing(
        self, request: CompletionRequest, *, route: str
    ) -> CompletionResponse:
        policy = self._registry.get_route(route)

        async def _call(model_id: str) -> CompletionResponse:
            return await self.complete(request.model_copy(update={"model_id": model_id}))

        return await apply_routing(policy, _call)

    async def stream(self, request: CompletionRequest) -> AsyncIterator[CompletionChunk]:
        capabilities = self._registry.get(request.model_id)
        self._check_request(request, capabilities)
        if not capabilities.supports_streaming:
            raise ModelCapabilityError(
                f"model {capabilities.model_id!r} does not support streaming"
            )
        provider = self._provider_for(capabilities)
        async for chunk in provider.stream(request):
            yield chunk

    def _provider_for(self, capabilities: ModelCapabilities) -> ModelProvider:
        provider = self._providers.get(capabilities.provider_name)
        if provider is None:
            raise ModelProviderError(f"no provider registered under {capabilities.provider_name!r}")
        return provider

    def _check_request(self, request: CompletionRequest, capabilities: ModelCapabilities) -> None:
        if request.tools and not capabilities.supports_tool_calling:
            raise ModelCapabilityError(
                f"model {capabilities.model_id!r} does not support tool calling"
            )
        if request.response_format is not None and not capabilities.supports_structured_output:
            raise ModelCapabilityError(
                f"model {capabilities.model_id!r} does not support structured output"
            )
        estimated = estimate_message_tokens(request.messages) + (request.max_tokens or 0)
        if estimated > capabilities.context_window_tokens:
            raise ContextLengthExceededError(
                f"estimated {estimated} tokens exceeds model {capabilities.model_id!r}'s "
                f"context window of {capabilities.context_window_tokens}"
            )

    async def _run_with_retry(
        self, provider: ModelProvider, request: CompletionRequest
    ) -> CompletionResponse:
        max_attempts = self._config.max_retries + 1
        attempt = 0
        while True:
            attempt += 1
            try:
                return await asyncio.wait_for(
                    provider.complete(request), timeout=self._config.timeout_seconds
                )
            except TimeoutError:
                if attempt >= max_attempts:
                    raise
                await self._sleep_backoff(attempt)
            except RateLimitError as exc:
                if attempt >= max_attempts:
                    raise
                if exc.retry_after_seconds is not None:
                    await asyncio.sleep(exc.retry_after_seconds)
                else:
                    await self._sleep_backoff(attempt)

    async def _sleep_backoff(
        self, attempt: int, *, base_delay_seconds: float = 0.5, max_delay_seconds: float = 8.0
    ) -> None:
        delay = min(max_delay_seconds, base_delay_seconds * (2 ** (attempt - 1)))
        await asyncio.sleep(delay * (0.5 + random.random()))
