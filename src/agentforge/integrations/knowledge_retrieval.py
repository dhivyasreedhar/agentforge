"""Wraps Phase 5's real hybrid retrieval stack (`retrieval.factory.build_retrieval_stack`)
as a registered tool. The stack (Qdrant client + embedding models) is only actually
constructed on first real call, not at registration time, so `agentforge tools list`/
`inspect` stay cheap even when nothing has queried this tool yet.
"""

from __future__ import annotations

from typing import Any

from agentforge.core.config import Settings
from agentforge.core.models import ToolDefinition, ToolPermission
from agentforge.ingestion.embedding.qdrant_schema import get_async_qdrant_client
from agentforge.retrieval.factory import RetrievalStack, build_retrieval_stack
from agentforge.tools.adapters.python_function import build_python_function_tool
from agentforge.tools.registry import ToolHandler


def build_knowledge_retrieval_tool(settings: Settings) -> tuple[ToolDefinition, ToolHandler]:
    stack_holder: dict[str, RetrievalStack] = {}

    async def _get_stack() -> RetrievalStack:
        stack = stack_holder.get("stack")
        if stack is None:
            client = get_async_qdrant_client(settings)
            stack = build_retrieval_stack(client=client)
            stack_holder["stack"] = stack
        return stack

    async def knowledge_retrieval(query: str, k: int = 5) -> dict[str, Any]:
        stack = await _get_stack()
        results = await stack.hybrid.retrieve(query, k)
        return {"results": [r.model_dump(mode="json") for r in results]}

    return build_python_function_tool(
        knowledge_retrieval,
        name="knowledge_retrieval",
        description="Hybrid dense+sparse retrieval over AgentForge's ingested knowledge base.",
        permission=ToolPermission(level="read_only"),
        timeout_seconds=30.0,
        tags=["retrieval", "knowledge"],
    )
