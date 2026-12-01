"""`LocalOpenAICompatibleProvider` — for Ollama or any other local/self-hosted server
that speaks the OpenAI-compatible chat API. Verified live this session against a real
local Ollama server (`http://localhost:11434/v1`, model `llama3.2:3b`): plain chat,
streaming, and structured output all worked; native tool-calling did not reliably
produce a well-formed `tool_calls` array on this specific small model (see
`docs/MODEL_COMPARISON.md`) — a real finding about this deployment, not a bug in this
adapter's translation logic, which is identical to `openai.py`'s (same shared
`_openai_wire` module, since the wire format was verified identical).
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


def build_local_model_client(settings: Settings) -> httpx.AsyncClient:
    headers = {"Content-Type": "application/json"}
    if settings.local_model_api_key is not None:
        headers["Authorization"] = f"Bearer {settings.local_model_api_key.get_secret_value()}"
    return httpx.AsyncClient(
        base_url=str(settings.local_model_base_url), headers=headers, timeout=120.0
    )


class LocalOpenAICompatibleProvider:
    provider_name = "local"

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
