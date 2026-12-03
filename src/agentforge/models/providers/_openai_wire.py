"""Shared OpenAI wire-format translation and transport, used by both `openai.py`
(the real OpenAI API) and `local_openai_compatible.py` (Ollama or any other
OpenAI-compatible server) — verified live against a real local Ollama server to speak
the identical format for chat, streaming, structured output, and tool-call *requests*
(see `docs/progress-log.md` for exactly what was verified live vs. only against
OpenAI's docs, since no `OPENAI_API_KEY` was available this session).

Two real, verified quirks baked in here rather than left to each caller to discover:
- The max-output-tokens field name genuinely differs by deployment, confirmed live
  against both: a real local Ollama server silently ignored `max_completion_tokens`
  but honored plain `max_tokens`; the real hosted OpenAI API (confirmed live this
  session against `gpt-5.4-mini`, once a real `OPENAI_API_KEY` existed) rejects
  `max_tokens` outright with HTTP 400 ("Unsupported parameter... Use
  'max_completion_tokens' instead") and requires `max_completion_tokens`. This is
  real divergence between the two deployments, not one "OpenAI wire format" —
  `build_request_body`'s `max_tokens_field` parameter lets each caller specify which
  field name its real deployment actually needs; `local_openai_compatible.py` keeps
  the original `"max_tokens"` default, `openai.py` passes `"max_completion_tokens"`
  explicitly.
- `stream_options: {include_usage: true}` is always sent on a streamed request, so the
  final chunk carries real usage (verified against a real local Ollama server).
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator, Mapping
from decimal import Decimal
from typing import Any

import httpx

from agentforge.core.errors import ModelProviderError, RateLimitError
from agentforge.core.models import (
    CompletionChunk,
    CompletionMessage,
    CompletionRequest,
    CompletionResponse,
    CostEstimate,
    FinishReason,
    ModelToolCall,
    ModelToolSpec,
    TokenUsage,
)

_FINISH_REASON_MAP: dict[str, FinishReason] = {
    "stop": "stop",
    "length": "length",
    "tool_calls": "tool_calls",
    "content_filter": "content_filter",
    "function_call": "tool_calls",  # deprecated alias
}


def build_request_body(
    request: CompletionRequest,
    *,
    model_id: str,
    stream: bool,
    max_tokens_field: str = "max_tokens",
) -> dict[str, Any]:
    body: dict[str, Any] = {
        "model": model_id,
        "messages": [_message_to_wire(m) for m in request.messages],
    }
    if request.max_tokens is not None:
        body[max_tokens_field] = request.max_tokens
    if request.temperature is not None:
        body["temperature"] = request.temperature
    if request.tools:
        body["tools"] = [_tool_to_wire(t) for t in request.tools]
        body["tool_choice"] = request.tool_choice
    if request.response_format is not None:
        body["response_format"] = {
            "type": "json_schema",
            "json_schema": {
                "name": request.response_format.name,
                "schema": request.response_format.json_schema,
                "strict": request.response_format.strict,
            },
        }
    if stream:
        body["stream"] = True
        body["stream_options"] = {"include_usage": True}
    return body


def _message_to_wire(message: CompletionMessage) -> dict[str, Any]:
    out: dict[str, Any] = {"role": message.role, "content": message.content}
    if message.tool_call_id is not None:
        out["tool_call_id"] = message.tool_call_id
    if message.tool_calls:
        out["tool_calls"] = [
            {
                "id": call.id,
                "type": "function",
                "function": {"name": call.name, "arguments": json.dumps(call.arguments)},
            }
            for call in message.tool_calls
        ]
    return out


def _tool_to_wire(tool: ModelToolSpec) -> dict[str, Any]:
    return {
        "type": "function",
        "function": {
            "name": tool.name,
            "description": tool.description,
            "parameters": tool.parameters,
        },
    }


def parse_response(
    data: dict[str, Any],
    *,
    provider_name: str,
    model_id: str,
    latency_seconds: float,
    structured: bool,
) -> CompletionResponse:
    choice = data["choices"][0]
    message = choice["message"]
    finish_reason = _FINISH_REASON_MAP.get(choice.get("finish_reason") or "stop", "stop")
    tool_calls = [
        ModelToolCall(
            id=call["id"],
            name=call["function"]["name"],
            arguments=_parse_tool_arguments(call["function"]["arguments"]),
        )
        for call in message.get("tool_calls") or []
    ]
    text = message.get("content") or ""
    structured_output = _parse_json_object(text) if structured and text else None

    usage_raw = data.get("usage") or {}
    usage = TokenUsage(
        prompt_tokens=usage_raw.get("prompt_tokens", 0),
        completion_tokens=usage_raw.get("completion_tokens", 0),
    )
    provider_metadata: dict[str, Any] = {}
    if "timings" in data:
        provider_metadata["timings"] = data["timings"]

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
        provider_metadata=provider_metadata,
    )


def parse_stream_chunk(data: dict[str, Any]) -> CompletionChunk | None:
    """Text and finish_reason/usage deltas only — a real local server was verified to
    stream tool-call *arguments* as raw string fragments across many chunks, not one
    JSON object per chunk, so accumulating a `ModelToolCall` mid-stream would require
    fragile partial-JSON parsing. Not implemented this phase: a streamed response that
    requested tool calls will report them (fully formed) in the final non-streaming
    `complete()` call instead; `tool_call_deltas` stays empty from this parser.
    """

    choices = data.get("choices") or []
    usage_raw = data.get("usage")
    usage = (
        TokenUsage(
            prompt_tokens=usage_raw["prompt_tokens"],
            completion_tokens=usage_raw["completion_tokens"],
        )
        if usage_raw
        else None
    )
    if not choices:
        return CompletionChunk(usage=usage) if usage is not None else None

    choice = choices[0]
    delta = choice.get("delta") or {}
    raw_finish = choice.get("finish_reason")
    finish_reason = _FINISH_REASON_MAP.get(raw_finish, "stop") if raw_finish else None
    return CompletionChunk(
        delta_text=delta.get("content") or "", finish_reason=finish_reason, usage=usage
    )


def _parse_tool_arguments(raw: str) -> dict[str, Any]:
    parsed = _parse_json_object(raw)
    if parsed is None:
        raise ModelProviderError(f"model returned invalid tool-call arguments JSON: {raw[:200]!r}")
    return parsed


def _parse_json_object(text: str) -> dict[str, Any] | None:
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        return None
    return parsed if isinstance(parsed, dict) else None


def rate_limit_error_from_response(response: httpx.Response) -> RateLimitError | None:
    if response.status_code != 429:
        return None
    return RateLimitError(
        f"rate limited: {response.text[:200]}",
        retry_after_seconds=_parse_retry_after(response.headers),
    )


def _parse_retry_after(headers: Mapping[str, str]) -> float | None:
    value = headers.get("retry-after")
    if value is None:
        return None
    try:
        return float(value)
    except ValueError:
        return None


async def post_completion(
    client: httpx.AsyncClient, path: str, body: dict[str, Any]
) -> dict[str, Any]:
    try:
        response = await client.post(path, json=body)
    except httpx.TransportError as exc:
        raise ModelProviderError(f"network error calling {path}: {exc}") from exc

    rate_limit_error = rate_limit_error_from_response(response)
    if rate_limit_error is not None:
        raise rate_limit_error
    if response.status_code >= 400:
        raise ModelProviderError(
            f"HTTP {response.status_code} calling {path}: {response.text[:500]}"
        )
    data: Any = response.json()
    if not isinstance(data, dict):
        raise ModelProviderError(f"unexpected non-object response from {path}")
    return data


async def stream_completion(
    client: httpx.AsyncClient, path: str, body: dict[str, Any]
) -> AsyncIterator[dict[str, Any]]:
    try:
        async with client.stream("POST", path, json=body) as response:
            rate_limit_error = rate_limit_error_from_response(response)
            if rate_limit_error is not None:
                raise rate_limit_error
            if response.status_code >= 400:
                body_text = (await response.aread()).decode("utf-8", errors="replace")
                raise ModelProviderError(
                    f"HTTP {response.status_code} calling {path}: {body_text[:500]}"
                )
            async for line in response.aiter_lines():
                if not line.startswith("data:"):
                    continue
                payload = line[len("data:") :].strip()
                if payload == "[DONE]":
                    return
                parsed = json.loads(payload)
                if isinstance(parsed, dict):
                    yield parsed
    except httpx.TransportError as exc:
        raise ModelProviderError(f"network error streaming {path}: {exc}") from exc
