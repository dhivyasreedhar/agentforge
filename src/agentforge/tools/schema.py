"""JSON Schema generation. Python-function tools get their input schema from their
signature (via a synthesized Pydantic model); every other adapter kind already carries
a real schema from its source (an OpenAPI operation, an MCP tool's `inputSchema`) and
uses that directly instead of going through this module.
"""

from __future__ import annotations

import inspect
from collections.abc import Callable
from typing import Any, get_type_hints

from pydantic import BaseModel, create_model


def schema_from_function(func: Callable[..., Any]) -> tuple[type[BaseModel], dict[str, Any]]:
    """Builds a Pydantic model (and its JSON Schema) from `func`'s signature. Every
    parameter becomes a required field unless it has a default; `self`/`cls` and
    `*args`/`**kwargs` are skipped. Returns the model (used to validate/parse real
    calls) alongside the schema (used for discovery/registration/introspection).
    """

    signature = inspect.signature(func)
    try:
        hints = get_type_hints(func)
    except NameError:
        hints = {}

    fields: dict[str, Any] = {}
    for name, param in signature.parameters.items():
        if name in ("self", "cls") or param.kind in (
            inspect.Parameter.VAR_POSITIONAL,
            inspect.Parameter.VAR_KEYWORD,
        ):
            continue
        annotation = hints.get(name, Any)
        default = ... if param.default is inspect.Parameter.empty else param.default
        fields[name] = (annotation, default)

    model_name = f"{_to_pascal_case(func.__name__)}Input"
    model: type[BaseModel] = create_model(model_name, **fields)
    return model, model.model_json_schema()


def schema_from_type(model: type[BaseModel]) -> dict[str, Any]:
    """The JSON Schema for an already-defined Pydantic model (e.g. a tool's declared
    output type), so callers never hand-write a schema for something already typed.
    """

    return model.model_json_schema()


def _to_pascal_case(name: str) -> str:
    return "".join(part.capitalize() for part in name.split("_") if part)
