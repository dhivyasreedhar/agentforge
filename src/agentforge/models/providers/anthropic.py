"""`AnthropicProvider` — a real Anthropic Messages API client, built against
Anthropic's current official docs (`platform.claude.com/docs/en/api/{messages,
overview,rate-limits}`, the live redirect target of `docs.claude.com/en/api/messages`
as of this writing). **Not exercised against the live API this session** — no
`ANTHROPIC_API_KEY` was configured; see `docs/progress-log.md`. Do not treat this
adapter as verified-live until a real key-gated integration test has actually run.

Real, verified wire-format differences from the OpenAI family (`_openai_wire.py`),
baked in here rather than guessed:
- `max_tokens` is a **required** request field (not optional) — this adapter falls
  back to the capability registry's `max_output_tokens` when the caller didn't set
  one, and raises `ModelProviderError` (never silently invents a number) if neither
  is available.
- No `"system"` role in the `messages` array — a leading run of `system`-role
  messages is pulled into the top-level `system` string field instead.
- Tool schemas use `input_schema` (not `parameters`); `tool_choice` is
  `{"type": "auto"|"any"|"tool"|"none"}`, not OpenAI's string/object shape.
- `stop_reason` (`end_turn`/`max_tokens`/`stop_sequence`/`tool_use`), not
  `finish_reason`; usage is `{input_tokens, output_tokens}`, not `{prompt_tokens,
  completion_tokens}`.
- The docs describe an `output_config` field for native structured outputs, but its
  exact JSON shape wasn't verifiable without a live key/call. Rather than guess, this
  adapter implements structured output the long-established, fully-documented way: a
  single forced tool call whose `input_schema` *is* the requested schema
  (`tool_choice: {"type": "tool", "name": ...}`) — a deliberate choice, not an
  oversight. Combining `response_format` with real `tools` in the same request isn't
  supported (both would need the exclusive `tool_choice` slot) and raises clearly.
"""

from __future__ import annotations

import json
import time
from collections.abc import AsyncIterator
from decimal import Decimal
from typing import Any

import httpx

from agentforge.core.config import Settings
from agentforge.core.errors import ModelProviderError
from agentforge.core.models import (
    CompletionChunk,
    CompletionMessage,
    CompletionRequest,
    CompletionResponse,
    CostEstimate,
    FinishReason,
    ModelCapabilities,
    ModelToolCall,
    ModelToolSpec,
    TokenUsage,
    ToolChoiceMode,
)
from agentforge.models.capability_registry import ModelCapabilityRegistry
from agentforge.models.providers._openai_wire import rate_limit_error_from_response

MESSAGES_PATH = "/v1/messages"

_STOP_REASON_MAP: dict[str, FinishReason] = {
    "end_turn": "stop",
    "max_tokens": "length",
    "stop_sequence": "stop",
    "tool_use": "tool_calls",
}
_TOOL_CHOICE_MAP: dict[ToolChoiceMode, dict[str, str]] = {
    "auto": {"type": "auto"},
    "required": {"type": "any"},
    "none": {"type": "none"},
}


def build_anthropic_client(settings: Settings) -> httpx.AsyncClient:
    headers = {
        "content-type": "application/json",
        "anthropic-version": settings.anthropic_api_version,
    }
    if settings.anthropic_api_key is not None:
        headers["x-api-key"] = settings.anthropic_api_key.get_secret_value()
    return httpx.AsyncClient(
        base_url=str(settings.anthropic_base_url), headers=headers, timeout=60.0
    )


def _split_system(messages: list[CompletionMessage]) -> tuple[str | None, list[CompletionMessage]]:
    system_parts = [m.content for m in messages if m.role == "system"]
    rest = [m for m in messages if m.role != "system"]
    return ("\n\n".join(system_parts) if system_parts else None), rest


def _message_to_anthropic(message: CompletionMessage) -> dict[str, Any]:
    if message.role == "tool":
        return {
            "role": "user",
            "content": [
                {
                    "type": "tool_result",
                    "tool_use_id": message.tool_call_id,
                    "content": message.content,
                }
            ],
        }
    if message.role == "assistant" and message.tool_calls:
        blocks: list[dict[str, Any]] = []
        if message.content:
            blocks.append({"type": "text", "text": message.content})
        blocks.extend(
            {"type": "tool_use", "id": call.id, "name": call.name, "input": call.arguments}
            for call in message.tool_calls
        )
        return {"role": "assistant", "content": blocks}
    return {"role": message.role, "content": message.content}


def _tool_to_anthropic(tool: ModelToolSpec) -> dict[str, Any]:
    return {"name": tool.name, "description": tool.description, "input_schema": tool.parameters}


def build_request_body(
    request: CompletionRequest, *, model_id: str, max_tokens: int, stream: bool
) -> dict[str, Any]:
    system, rest = _split_system(request.messages)
    body: dict[str, Any] = {
        "model": model_id,
        "max_tokens": max_tokens,
        "messages": [_message_to_anthropic(m) for m in rest],
    }
    if system is not None:
        body["system"] = system
    if request.temperature is not None:
        body["temperature"] = request.temperature

    if request.response_format is not None:
        if request.tools:
            raise ModelProviderError(
                "the Anthropic adapter cannot combine response_format with real tools "
                "in one request — both need the exclusive tool_choice slot"
            )
        tool_name = request.response_format.name or "emit_structured_output"
        body["tools"] = [
            {
                "name": tool_name,
                "description": "Emit the requested structured output.",
                "input_schema": request.response_format.json_schema,
            }
        ]
        body["tool_choice"] = {"type": "tool", "name": tool_name}
    elif request.tools:
        body["tools"] = [_tool_to_anthropic(t) for t in request.tools]
        body["tool_choice"] = _TOOL_CHOICE_MAP[request.tool_choice]

    if stream:
        body["stream"] = True
    return body


def parse_response(
    data: dict[str, Any],
    *,
    provider_name: str,
    model_id: str,
    latency_seconds: float,
    structured: bool,
) -> CompletionResponse:
    content = data.get("content") or []
    text = "\n".join(block["text"] for block in content if block.get("type") == "text")
    tool_use_blocks = [block for block in content if block.get("type") == "tool_use"]
    tool_calls = [
        ModelToolCall(id=block["id"], name=block["name"], arguments=block.get("input") or {})
        for block in tool_use_blocks
    ]

    structured_output = None
    if structured and tool_use_blocks:
        structured_output = tool_use_blocks[0].get("input") or {}
        if not text:
            text = json.dumps(structured_output)
        tool_calls = []  # the forced tool call is a structured-output mechanism, not a real call

    finish_reason = _STOP_REASON_MAP.get(data.get("stop_reason") or "end_turn", "stop")
    usage_raw = data.get("usage") or {}
    usage = TokenUsage(
        prompt_tokens=usage_raw.get("input_tokens", 0),
        completion_tokens=usage_raw.get("output_tokens", 0),
    )
    return CompletionResponse(
        text=text,
        tool_calls=tool_calls,
        structured_output=structured_output,
        finish_reason=finish_reason,
        usage=usage,
        cost=CostEstimate(amount_usd=Decimal(0), model_id=model_id),
        latency_seconds=latency_seconds,
        model_id=data.get("model") or model_id,
        provider_name=provider_name,
        provider_metadata={},
    )


def parse_stream_event(event_type: str, data: dict[str, Any]) -> CompletionChunk | None:
    if event_type == "content_block_delta":
        delta = data.get("delta") or {}
        if delta.get("type") == "text_delta":
            return CompletionChunk(delta_text=delta.get("text", ""))
        return None
    if event_type == "message_delta":
        delta = data.get("delta") or {}
        usage_raw = data.get("usage") or {}
        usage = (
            TokenUsage(
                prompt_tokens=usage_raw.get("input_tokens", 0),
                completion_tokens=usage_raw.get("output_tokens", 0),
            )
            if usage_raw
            else None
        )
        stop_reason = delta.get("stop_reason")
        finish_reason = _STOP_REASON_MAP.get(stop_reason, "stop") if stop_reason else None
        if finish_reason is None and usage is None:
            return None
        return CompletionChunk(finish_reason=finish_reason, usage=usage)
    return None


async def _post_messages(client: httpx.AsyncClient, body: dict[str, Any]) -> dict[str, Any]:
    try:
        response = await client.post(MESSAGES_PATH, json=body)
    except httpx.TransportError as exc:
        raise ModelProviderError(f"network error calling {MESSAGES_PATH}: {exc}") from exc

    rate_limit_error = rate_limit_error_from_response(response)
    if rate_limit_error is not None:
        raise rate_limit_error
    if response.status_code >= 400:
        raise ModelProviderError(
            f"HTTP {response.status_code} calling {MESSAGES_PATH}: {response.text[:500]}"
        )
    data: Any = response.json()
    if not isinstance(data, dict):
        raise ModelProviderError(f"unexpected non-object response from {MESSAGES_PATH}")
    return data


async def _stream_messages(
    client: httpx.AsyncClient, body: dict[str, Any]
) -> AsyncIterator[tuple[str, dict[str, Any]]]:
    try:
        async with client.stream("POST", MESSAGES_PATH, json=body) as response:
            rate_limit_error = rate_limit_error_from_response(response)
            if rate_limit_error is not None:
                raise rate_limit_error
            if response.status_code >= 400:
                body_text = (await response.aread()).decode("utf-8", errors="replace")
                raise ModelProviderError(
                    f"HTTP {response.status_code} calling {MESSAGES_PATH}: {body_text[:500]}"
                )
            current_event: str | None = None
            async for line in response.aiter_lines():
                if line.startswith("event:"):
                    current_event = line[len("event:") :].strip()
                elif line.startswith("data:") and current_event is not None:
                    parsed = json.loads(line[len("data:") :].strip())
                    if isinstance(parsed, dict):
                        yield current_event, parsed
                    current_event = None
    except httpx.TransportError as exc:
        raise ModelProviderError(f"network error streaming {MESSAGES_PATH}: {exc}") from exc


class AnthropicProvider:
    provider_name = "anthropic"

    def __init__(self, *, client: httpx.AsyncClient, registry: ModelCapabilityRegistry) -> None:
        self._client = client
        self._registry = registry

    def _resolve_max_tokens(self, request: CompletionRequest) -> int:
        if request.max_tokens is not None:
            return request.max_tokens
        capabilities = self._registry.get(request.model_id)
        if capabilities.max_output_tokens is not None:
            return capabilities.max_output_tokens
        raise ModelProviderError(
            f"max_tokens is required by the Anthropic API and was not set on the request "
            f"or in the capability registry for model {request.model_id!r}"
        )

    async def complete(self, request: CompletionRequest) -> CompletionResponse:
        max_tokens = self._resolve_max_tokens(request)
        body = build_request_body(
            request, model_id=request.model_id, max_tokens=max_tokens, stream=False
        )
        start = time.monotonic()
        data = await _post_messages(self._client, body)
        latency = time.monotonic() - start
        return parse_response(
            data,
            provider_name=self.provider_name,
            model_id=request.model_id,
            latency_seconds=latency,
            structured=request.response_format is not None,
        )

    async def stream(self, request: CompletionRequest) -> AsyncIterator[CompletionChunk]:
        max_tokens = self._resolve_max_tokens(request)
        body = build_request_body(
            request, model_id=request.model_id, max_tokens=max_tokens, stream=True
        )
        async for event_type, data in _stream_messages(self._client, body):
            chunk = parse_stream_event(event_type, data)
            if chunk is not None:
                yield chunk

    async def capabilities(self, model_id: str) -> ModelCapabilities:
        return self._registry.get(model_id)
