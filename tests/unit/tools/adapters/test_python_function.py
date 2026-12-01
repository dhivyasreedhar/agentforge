from __future__ import annotations

import pytest
from pydantic import BaseModel

from agentforge.tools.adapters.python_function import build_python_function_tool


def add(a: int, b: int = 1) -> int:
    return a + b


async def async_greet(name: str) -> str:
    return f"hello {name}"


class Echo(BaseModel):
    value: str


def echo_model(value: str) -> Echo:
    return Echo(value=value)


@pytest.mark.asyncio
async def test_sync_function_handler_runs_and_wraps_scalar_result() -> None:
    definition, handler = build_python_function_tool(add)

    assert definition.name == "add"
    assert definition.source_kind == "python_function"
    assert definition.input_schema["required"] == ["a"]

    output = await handler({"a": 2, "b": 5})
    assert output == {"result": 7}


@pytest.mark.asyncio
async def test_async_function_handler_runs() -> None:
    definition, handler = build_python_function_tool(async_greet)
    output = await handler({"name": "world"})
    assert output == {"result": "hello world"}
    assert definition.input_schema["required"] == ["name"]


@pytest.mark.asyncio
async def test_pydantic_model_result_is_dumped_to_a_dict() -> None:
    _, handler = build_python_function_tool(echo_model)
    output = await handler({"value": "abc"})
    assert output == {"value": "abc"}


@pytest.mark.asyncio
async def test_invalid_arguments_raise_before_the_function_body_runs() -> None:
    calls = 0

    def counting(a: int) -> int:
        nonlocal calls
        calls += 1
        return a

    _, handler = build_python_function_tool(counting)
    with pytest.raises(Exception):  # noqa: B017 - pydantic ValidationError, exact type not the point
        await handler({"a": "not an int"})
    assert calls == 0


def test_custom_name_description_and_tags_are_applied() -> None:
    definition, _ = build_python_function_tool(
        add, name="adder", description="adds two numbers", tags=["math"]
    )
    assert definition.name == "adder"
    assert definition.description == "adds two numbers"
    assert definition.tags == ["math"]


def test_output_model_produces_an_output_schema() -> None:
    def typed_add(a: int, b: int) -> int:
        return a + b

    class Result(BaseModel):
        total: int

    definition, _ = build_python_function_tool(typed_add, output_model=Result)
    assert definition.output_schema is not None
    assert definition.output_schema["required"] == ["total"]
