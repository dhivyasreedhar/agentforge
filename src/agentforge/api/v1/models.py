"""`/v1/models` — the real model capability registry (tiers, routes, pricing) for
the dashboard's model-usage/cost-analytics page. Per-task cost/usage itself is
already returned by `/v1/agent-tasks/{id}` (`ExecutionResult.budget_spent`) —
this route is only the static registry view, not a cross-task ledger (none
exists server-side; see `docs/ARCHITECTURE.md`).
"""

from __future__ import annotations

from fastapi import APIRouter, Depends

from agentforge.agents.sdk import DEFAULT_MODEL_REGISTRY_CONFIG
from agentforge.api.auth import require_api_key
from agentforge.models.capability_registry import ModelCapabilityRegistry

router = APIRouter(prefix="/models", tags=["models"], dependencies=[Depends(require_api_key)])


@router.get("")
def list_models() -> dict[str, object]:
    registry = ModelCapabilityRegistry.from_yaml(DEFAULT_MODEL_REGISTRY_CONFIG)
    return {
        "models": [m.model_dump(mode="json") for m in registry.list_models()],
        "routes": [r.model_dump(mode="json") for r in registry.list_routes()],
        "tiers": registry.list_tiers(),
    }
