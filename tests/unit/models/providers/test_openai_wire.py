"""Pure translation-function tests against hand-built request/response shapes —
hand-built from OpenAI's real, current Chat Completions docs (fetched live during
implementation; see docs/progress-log.md), not fabricated.
"""

from __future__ import annotations

from agentforge.core.models import (
    CompletionMessage,
    CompletionRequest,
    ModelToolCall,
    ModelToolSpec,
    StructuredOutputSpec,
)
from agentforge.models.providers._openai_wire import (
    build_request_body,
    parse_response,
    parse_stream_chunk,
)


def test_build_request_body_includes_core_fields() -> None:
    request = CompletionRequest(
        messages=[CompletionMessage(role="user", content="hi")],
        model_id="ignored",
        max_tokens=10,
        temperature=0.5,
    )
    body = build_request_body(request, model_id="gpt-5.4-mini", stream=False)
    assert body["model"] == "gpt-5.4-mini"
    assert body["messages"] == [{"role": "user", "content": "hi"}]
    assert body["max_tokens"] == 10
    assert body["temperature"] == 0.5
    assert "stream" not in body


def test_build_request_body_default_max_tokens_field_is_max_tokens() -> None:
    """`max_tokens_field` defaults to plain `max_tokens` — verified live, a real
    local Ollama server silently ignores `max_completion_tokens` but honors
    `max_tokens`. `local_openai_compatible.py` relies on this default unchanged;
    real hosted OpenAI diverges and must pass `max_tokens_field="max_completion_tokens"`
    explicitly (see `test_build_request_body_honors_max_tokens_field_override` below
    and `openai.py`).
    """

    request = CompletionRequest(messages=[], model_id="m", max_tokens=5)
    body = build_request_body(request, model_id="m", stream=False)
    assert body["max_tokens"] == 5
    assert "max_completion_tokens" not in body


def test_build_request_body_honors_max_tokens_field_override() -> None:
    """Real hosted OpenAI (confirmed live against `gpt-5.4-mini`) rejects
    `max_tokens` with HTTP 400 and requires `max_completion_tokens` instead —
    `openai.py` passes this override explicitly.
    """

    request = CompletionRequest(messages=[], model_id="m", max_tokens=5)
    body = build_request_body(
        request, model_id="m", stream=False, max_tokens_field="max_completion_tokens"
    )
    assert body["max_completion_tokens"] == 5
    assert "max_tokens" not in body


def test_build_request_body_sets_stream_options_include_usage_when_streaming() -> None:
    request = CompletionRequest(messages=[], model_id="m")
    body = build_request_body(request, model_id="m", stream=True)
    assert body["stream"] is True
    assert body["stream_options"] == {"include_usage": True}


def test_build_request_body_translates_tools_and_tool_choice() -> None:
    request = CompletionRequest(
        messages=[],
        model_id="m",
        tools=[ModelToolSpec(name="get_weather", description="d", parameters={"type": "object"})],
        tool_choice="required",
    )
    body = build_request_body(request, model_id="m", stream=False)
    assert body["tools"] == [
        {
            "type": "function",
            "function": {
                "name": "get_weather",
                "description": "d",
                "parameters": {"type": "object"},
            },
        }
    ]
    assert body["tool_choice"] == "required"


def test_build_request_body_replays_prior_assistant_tool_calls() -> None:
    request = CompletionRequest(
        messages=[
            CompletionMessage(
                role="assistant",
                content="",
                tool_calls=[ModelToolCall(id="call_1", name="f", arguments={"x": 1})],
            ),
            CompletionMessage(role="tool", content="result", tool_call_id="call_1"),
        ],
        model_id="m",
    )
    body = build_request_body(request, model_id="m", stream=False)
    assert body["messages"][0]["tool_calls"] == [
        {"id": "call_1", "type": "function", "function": {"name": "f", "arguments": '{"x": 1}'}}
    ]
    assert body["messages"][1] == {"role": "tool", "content": "result", "tool_call_id": "call_1"}


def test_build_request_body_translates_response_format() -> None:
    request = CompletionRequest(
        messages=[],
        model_id="m",
        response_format=StructuredOutputSpec(name="person", json_schema={"type": "object"}),
    )
    body = build_request_body(request, model_id="m", stream=False)
    assert body["response_format"] == {
        "type": "json_schema",
        "json_schema": {"name": "person", "schema": {"type": "object"}, "strict": True},
    }


def test_parse_response_extracts_text_usage_and_finish_reason() -> None:
    data = {
        "id": "chatcmpl-1",
        "model": "gpt-6.2-astra",
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": "hi there"},
                "finish_reason": "stop",
            }
        ],
        "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
    }
    response = parse_response(
        data, provider_name="openai", model_id="m", latency_seconds=0.1, structured=False
    )
    assert response.text == "hi there"
    assert response.finish_reason == "stop"
    assert response.usage.prompt_tokens == 10
    assert response.usage.completion_tokens == 5
    assert response.model_id == "gpt-6.2-astra"  # echoed back by the API, not the requested id
    assert response.provider_name == "openai"


def test_parse_response_extracts_tool_calls() -> None:
    data = {
        "model": "m",
        "choices": [
            {
                "message": {
                    "role": "assistant",
                    "content": None,
                    "tool_calls": [
                        {
                            "id": "call_1",
                            "type": "function",
                            "function": {"name": "get_weather", "arguments": '{"city": "Boston"}'},
                        }
                    ],
                },
                "finish_reason": "tool_calls",
            }
        ],
        "usage": {"prompt_tokens": 1, "completion_tokens": 1},
    }
    response = parse_response(
        data, provider_name="openai", model_id="m", latency_seconds=0.1, structured=False
    )
    assert response.finish_reason == "tool_calls"
    assert len(response.tool_calls) == 1
    assert response.tool_calls[0].name == "get_weather"
    assert response.tool_calls[0].arguments == {"city": "Boston"}


def test_parse_response_parses_structured_output_json() -> None:
    data = {
        "model": "m",
        "choices": [
            {
                "message": {"role": "assistant", "content": '{"name": "Alice", "age": 30}'},
                "finish_reason": "stop",
            }
        ],
        "usage": {"prompt_tokens": 1, "completion_tokens": 1},
    }
    response = parse_response(
        data, provider_name="openai", model_id="m", latency_seconds=0.1, structured=True
    )
    assert response.structured_output == {"name": "Alice", "age": 30}


def test_parse_response_carries_provider_specific_timings_as_metadata() -> None:
    data = {
        "model": "m",
        "choices": [{"message": {"role": "assistant", "content": "hi"}, "finish_reason": "stop"}],
        "usage": {"prompt_tokens": 1, "completion_tokens": 1},
        "timings": {"predicted_per_second": 42.0},
    }
    response = parse_response(
        data, provider_name="local", model_id="m", latency_seconds=0.1, structured=False
    )
    assert response.provider_metadata["timings"]["predicted_per_second"] == 42.0


def test_parse_stream_chunk_extracts_delta_text() -> None:
    data = {"choices": [{"delta": {"content": "Hel"}, "finish_reason": None}]}
    chunk = parse_stream_chunk(data)
    assert chunk is not None
    assert chunk.delta_text == "Hel"
    assert chunk.finish_reason is None


def test_parse_stream_chunk_extracts_the_final_usage_only_chunk() -> None:
    data = {"choices": [], "usage": {"prompt_tokens": 10, "completion_tokens": 5}}
    chunk = parse_stream_chunk(data)
    assert chunk is not None
    assert chunk.usage is not None
    assert chunk.usage.completion_tokens == 5
    assert chunk.delta_text == ""


def test_parse_stream_chunk_returns_none_for_an_empty_heartbeat() -> None:
    assert parse_stream_chunk({"choices": []}) is None
