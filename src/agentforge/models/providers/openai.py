"""`OpenAIProvider` — a real OpenAI Chat Completions API client, built against
OpenAI's current official docs (`developers.openai.com/api/reference/resources/chat`,
the live redirect target of `platform.openai.com/docs/api-reference/chat/create` as of
this writing). **Not exercised against the live API this session** — no
`OPENAI_API_KEY` was configured in this environment; see `docs/progress-log.md`. Do
not treat this adapter as verified-live until a real key-gated integration test has
actually run and passed.
"""

from __future__ import annotations

import time
from collections.abc import AsyncIterator

import httpx

from agentforge.core.config import Settings
from agentforge.core.models import (
    CompletionChunk,
    CompletionRequest,
    CompletionResponse,
    ModelCapabilities,
)
from agentforge.models.capability_registry import ModelCapabilityRegistry
from agentforge.models.providers._openai_wire import (
    build_request_body,
    parse_response,
    parse_stream_chunk,
    post_completion,
    stream_completion,
)

CHAT_COMPLETIONS_PATH = "/chat/completions"


def build_openai_client(settings: Settings) -> httpx.AsyncClient:
    headers = {"Content-Type": "application/json"}
    if settings.openai_api_key is not None:
        headers["Authorization"] = f"Bearer {settings.openai_api_key.get_secret_value()}"
    return httpx.AsyncClient(base_url=str(settings.openai_base_url), headers=headers, timeout=60.0)


class OpenAIProvider:
    provider_name = "openai"

    def __init__(self, *, client: httpx.AsyncClient, registry: ModelCapabilityRegistry) -> None:
        self._client = client
        self._registry = registry

    async def complete(self, request: CompletionRequest) -> CompletionResponse:
        body = build_request_body(request, model_id=request.model_id, stream=False)
        start = time.monotonic()
        data = await post_completion(self._client, CHAT_COMPLETIONS_PATH, body)
        latency = time.monotonic() - start
        return parse_response(
            data,
            provider_name=self.provider_name,
            model_id=request.model_id,
            latency_seconds=latency,
            structured=request.response_format is not None,
        )

    async def stream(self, request: CompletionRequest) -> AsyncIterator[CompletionChunk]:
        body = build_request_body(request, model_id=request.model_id, stream=True)
        async for raw_chunk in stream_completion(self._client, CHAT_COMPLETIONS_PATH, body):
            chunk = parse_stream_chunk(raw_chunk)
            if chunk is not None:
                yield chunk

    async def capabilities(self, model_id: str) -> ModelCapabilities:
        return self._registry.get(model_id)
