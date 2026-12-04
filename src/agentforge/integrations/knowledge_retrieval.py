"""Wraps the retrieval infrastructure's real hybrid retrieval stack
(`retrieval.factory.build_retrieval_stack`) as a registered tool. The stack (Qdrant
client + embedding models) is only actually constructed on first real call, not at
registration time, so `agentforge tools list`/`inspect` stay cheap even when nothing
has queried this tool yet.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel

from agentforge.core.config import Settings
from agentforge.core.models import ToolDefinition, ToolPermission
from agentforge.core.protocols import Retriever
from agentforge.ingestion.embedding.qdrant_schema import get_async_qdrant_client
from agentforge.retrieval.factory import RetrievalStack, build_retrieval_stack
from agentforge.tools.adapters.python_function import build_python_function_tool
from agentforge.tools.registry import ToolHandler


class KnowledgeRetrievalOutput(BaseModel):
    """Real top-level shape of `knowledge_retrieval`'s output, declared so the
    planner can build a correct `$ref` path into it instead of guessing.
    """

    results: list[dict[str, Any]]


def build_knowledge_retrieval_tool(settings: Settings) -> tuple[ToolDefinition, ToolHandler]:
    stack_holder: dict[str, RetrievalStack] = {}

    async def _get_stack() -> RetrievalStack:
        stack = stack_holder.get("stack")
        if stack is None:
            client = get_async_qdrant_client(settings)
            stack = build_retrieval_stack(client=client)
            stack_holder["stack"] = stack
        return stack

    async def knowledge_retrieval(
        query: str, k: int = 5, use_rerank: bool = False, use_multi_hop: bool = False
    ) -> dict[str, Any]:
        """`use_rerank`/`use_multi_hop` select a deeper retriever than the default
        plain hybrid search — this is the real knob `evaluation.policies`' adaptive
        retrieval-depth decision controls (see
        `agents.strategies.plan_and_execute._run_step`). Both default `False` so a
        model-driven call with neither argument reproduces the behavior from before
        adaptive retrieval-depth selection was added, exactly.
        """
        stack = await _get_stack()
        retriever: Retriever
        if use_multi_hop:
            retriever = stack.multi_hop
        elif use_rerank:
            retriever = stack.reranked
        else:
            retriever = stack.hybrid
        results = await retriever.retrieve(query, k)
        return {"results": [r.model_dump(mode="json") for r in results]}

    return build_python_function_tool(
        knowledge_retrieval,
        name="knowledge_retrieval",
        description="Hybrid dense+sparse retrieval over AgentForge's ingested knowledge base.",
        permission=ToolPermission(level="read_only"),
        output_model=KnowledgeRetrievalOutput,
        timeout_seconds=30.0,
        tags=["retrieval", "knowledge"],
    )
