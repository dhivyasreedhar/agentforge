"""Wraps a plain sync or async Python function as a registered tool. The input
schema is derived from the function's own signature — a developer adding a new tool
never hand-writes a schema (see `docs/TOOLS.md`).
"""

from __future__ import annotations

import asyncio
import inspect
from collections.abc import Callable
from typing import Any

from pydantic import BaseModel

from agentforge.core.models import ToolDefinition, ToolPermission
from agentforge.tools.registry import ToolHandler
from agentforge.tools.schema import schema_from_function, schema_from_type


def build_python_function_tool(
    func: Callable[..., Any],
    *,
    name: str | None = None,
    description: str | None = None,
    permission: ToolPermission | None = None,
    output_model: type[BaseModel] | None = None,
    idempotent: bool = False,
    timeout_seconds: float = 30.0,
    max_retries: int = 2,
    tags: list[str] | None = None,
) -> tuple[ToolDefinition, ToolHandler]:
    input_model, input_schema = schema_from_function(func)
    output_schema = schema_from_type(output_model) if output_model is not None else None

    definition = ToolDefinition(
        name=name or func.__name__,
        description=description
        or (inspect.getdoc(func) or f"{func.__name__}, a Python function tool"),
        source_kind="python_function",
        input_schema=input_schema,
        output_schema=output_schema,
        permission=permission or ToolPermission(level="read_only"),
        idempotent=idempotent,
        timeout_seconds=timeout_seconds,
        max_retries=max_retries,
        tags=list(tags) if tags else [],
    )

    async def handler(arguments: dict[str, Any]) -> dict[str, Any]:
        validated = input_model(**arguments)
        kwargs = validated.model_dump()
        if inspect.iscoroutinefunction(func):
            result = await func(**kwargs)
        else:
            result = await asyncio.to_thread(func, **kwargs)
        if isinstance(result, BaseModel):
            return result.model_dump(mode="json")
        if isinstance(result, dict):
            return result
        return {"result": result}

    return definition, handler
