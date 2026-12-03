"""`/v1/tools` — the real tool registry (`tools.registry.ToolRegistry`) plus an
ad-hoc "try it now" invoke (`tools.executor.ToolExecutor.execute`), built per
request via `integrations.registry_setup.build_default_registry`, the same
composition `cli.py`'s `tools list`/`tools inspect`/`tools run` commands already
use. **Documented limitation** (see `docs/ARCHITECTURE.md`): invocation history is
in-memory/per-process only (`tools.invocation_store.InvocationStore` has no
persisted backing and no "list all" method) — this route can only report the
traces of an invocation it just made itself, never browse history across tasks.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from uuid import uuid4

import httpx
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from agentforge.api.auth import require_api_key
from agentforge.core.config import Settings, get_settings
from agentforge.core.errors import ToolNotFoundError
from agentforge.core.models import ToolInvocation
from agentforge.integrations.github_common import build_github_client
from agentforge.integrations.registry_setup import build_default_registry
from agentforge.tools.executor import ToolExecutor
from agentforge.tools.registry import ToolRegistry

router = APIRouter(prefix="/tools", tags=["tools"], dependencies=[Depends(require_api_key)])


@asynccontextmanager
async def _default_registry(settings: Settings) -> AsyncIterator[ToolRegistry]:
    """`build_default_registry` builds its own internal httpx clients for
    whichever of github/jaeger/prometheus/opensearch aren't passed explicitly —
    fine for a one-shot CLI invocation (the process exits right after), but a real
    leak in a long-lived API server if never closed. Passing every client
    explicitly here, and closing them all on the way out, is what keeps this
    route's registry construction from accumulating open sockets per request.
    """

    github = build_github_client(settings)
    jaeger = httpx.AsyncClient(base_url=str(settings.otel_demo_jaeger_url), timeout=15.0)
    prometheus = httpx.AsyncClient(base_url=str(settings.otel_demo_prometheus_url), timeout=15.0)
    opensearch = httpx.AsyncClient(base_url=str(settings.otel_demo_opensearch_url), timeout=15.0)
    try:
        yield build_default_registry(
            settings,
            github_client=github,
            jaeger_client=jaeger,
            prometheus_client=prometheus,
            opensearch_client=opensearch,
        )
    finally:
        for client in (github, jaeger, prometheus, opensearch):
            await client.aclose()


@router.get("")
async def list_tools(settings: Settings = Depends(get_settings)) -> list[dict[str, object]]:
    async with _default_registry(settings) as registry:
        definitions = sorted(registry.list_definitions(), key=lambda d: d.name)
        return [d.model_dump(mode="json") for d in definitions]


@router.get("/{name}")
async def get_tool(name: str, settings: Settings = Depends(get_settings)) -> dict[str, object]:
    async with _default_registry(settings) as registry:
        try:
            definition = registry.get(name).definition
        except ToolNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return definition.model_dump(mode="json")


class ToolInvokeRequest(BaseModel):
    arguments: dict[str, object] = {}
    idempotency_key: str | None = None
    approve: bool = False


@router.post("/{name}/invoke")
async def invoke_tool(
    name: str, body: ToolInvokeRequest, settings: Settings = Depends(get_settings)
) -> dict[str, object]:
    async with _default_registry(settings) as registry:
        try:
            registry.get(name)
        except ToolNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

        executor = ToolExecutor(registry)
        invocation = ToolInvocation(
            invocation_id=str(uuid4()),
            tool_name=name,
            arguments=body.arguments,
            idempotency_key=body.idempotency_key,
            pre_approved=body.approve,
            requested_at=datetime.now(UTC),
        )
        result = await executor.execute(invocation)
        traces = executor.store.get_traces(invocation.invocation_id)
        return {
            "result": result.model_dump(mode="json"),
            "traces": [t.model_dump(mode="json") for t in traces],
        }
