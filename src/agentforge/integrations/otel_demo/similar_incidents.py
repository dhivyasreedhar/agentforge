"""`retrieve_similar_incidents` — a thin tool wrapper over the memory subsystem's
`memory.episodic.EpisodicMemory.query_similar`, the same "wrap an existing real
subsystem as a tool" pattern as `knowledge_retrieval` wraps the retrieval stack.
Lets the planner/investigation agent explicitly pull up a relevant past
investigation rather than relying on memory being silently injected into context.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel

from agentforge.core.models import ToolDefinition, ToolPermission
from agentforge.memory.episodic import EpisodicMemory
from agentforge.tools.adapters.python_function import build_python_function_tool
from agentforge.tools.registry import ToolHandler


class SimilarIncident(BaseModel):
    task_id: str
    summary: str
    status: Any = None
    goal: Any = None
    created_at: str


class RetrieveSimilarIncidentsOutput(BaseModel):
    """Real top-level shape of `retrieve_similar_incidents`'s output, declared so
    the planner can build a correct `$ref` path into it instead of guessing.
    """

    incidents: list[SimilarIncident]


def build_retrieve_similar_incidents_tool(
    episodic: EpisodicMemory, *, tenant_id: str | None = None
) -> tuple[ToolDefinition, ToolHandler]:
    async def retrieve_similar_incidents(goal: str, k: int = 5) -> dict[str, Any]:
        records = await episodic.query_similar(goal, tenant_id=tenant_id, k=k)
        return {
            "incidents": [
                {
                    "task_id": record.task_id,
                    "summary": record.content,
                    "status": record.metadata.get("status"),
                    "goal": record.metadata.get("goal"),
                    "created_at": record.created_at.isoformat(),
                }
                for record in records
            ]
        }

    return build_python_function_tool(
        retrieve_similar_incidents,
        name="retrieve_similar_incidents",
        description="Find past investigations whose goal was similar to this one.",
        permission=ToolPermission(level="read_only"),
        output_model=RetrieveSimilarIncidentsOutput,
        timeout_seconds=15.0,
        tags=["otel_demo", "memory", "incidents"],
    )
