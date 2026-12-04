"""`/v1/memory` — read/delete over the memory subsystem's store. Thin wrappers over
`memory.manager.MemoryManager` (`store.query`, `get`, `delete`), built per request
via `memory.factory.build_memory_manager`, the same resource lifecycle every
`agentforge memory *` CLI command already uses.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from agentforge.api.auth import require_api_key
from agentforge.core.config import Settings, get_settings
from agentforge.core.models import MemoryKind, MemoryQuery
from agentforge.memory.factory import build_memory_manager

router = APIRouter(prefix="/memory", tags=["memory"], dependencies=[Depends(require_api_key)])


@router.get("")
async def list_memory(
    settings: Settings = Depends(get_settings),
    kind: MemoryKind | None = None,
    task_id: str | None = None,
    session_id: str | None = None,
    tenant_id: str | None = None,
    text: str | None = None,
    k: int = 10,
) -> list[dict[str, object]]:
    query = MemoryQuery(
        kind=kind, task_id=task_id, session_id=session_id, tenant_id=tenant_id, text=text, k=k
    )
    async with build_memory_manager(settings) as manager:
        records = await manager.store.query(query)
    return [r.model_dump(mode="json") for r in records]


@router.get("/{record_id}")
async def get_memory_record(
    record_id: str, settings: Settings = Depends(get_settings), tenant_id: str | None = None
) -> dict[str, object]:
    async with build_memory_manager(settings) as manager:
        record = await manager.get(record_id, tenant_id=tenant_id)
    if record is None:
        raise HTTPException(status_code=404, detail=f"no memory record {record_id!r}")
    return record.model_dump(mode="json")


@router.delete("/{record_id}")
async def delete_memory_record(
    record_id: str, settings: Settings = Depends(get_settings), tenant_id: str | None = None
) -> dict[str, object]:
    async with build_memory_manager(settings) as manager:
        record = await manager.delete(record_id, tenant_id=tenant_id)
    if record is None:
        raise HTTPException(status_code=404, detail=f"no memory record {record_id!r}")
    return record.model_dump(mode="json")
