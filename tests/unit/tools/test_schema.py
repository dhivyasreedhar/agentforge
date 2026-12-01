from __future__ import annotations

import pytest
from pydantic import ValidationError

from agentforge.tools.schema import schema_from_function


def greet(name: str, excited: bool = False) -> str:
    return f"hello {name}" + ("!" if excited else "")


async def async_lookup(key: str, limit: int = 10) -> dict[str, object]:
    return {"key": key, "limit": limit}


def test_schema_from_function_marks_defaulted_params_optional() -> None:
    model, schema = schema_from_function(greet)
    assert schema["required"] == ["name"]
    assert "excited" not in schema["required"]
    assert schema["properties"]["name"]["type"] == "string"

    instance = model(name="world")
    assert instance.excited is False  # type: ignore[attr-defined]


def test_schema_from_function_works_for_async_functions_too() -> None:
    model, schema = schema_from_function(async_lookup)
    assert schema["required"] == ["key"]
    instance = model(key="abc")
    assert instance.limit == 10  # type: ignore[attr-defined]


def test_schema_from_function_rejects_missing_required_field() -> None:
    model, _ = schema_from_function(greet)
    with pytest.raises(ValidationError):
        model()
