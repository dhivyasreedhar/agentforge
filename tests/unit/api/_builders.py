"""Shared test-only `AgentState`/`Budget` builders for `api/v1` router tests —
mirrors `tests/unit/agents/test_react.py`'s pattern.
"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

from fastapi import FastAPI
from pydantic import SecretStr

from agentforge.core.config import Settings, get_settings
from agentforge.core.models import AgentState, Budget, ExecutionPlan

TEST_API_TOKEN = "test-secret-token"


def override_settings(app: FastAPI, **overrides: object) -> None:
    """Forces every `Depends(get_settings)` route (including `require_api_key`)
    to see a `Settings(_env_file=None, ...)` built only from these overrides,
    bypassing whatever real infra this repo's own `.env` points at (see
    `tests/unit/core/test_config.py`'s own `_env_file=None` convention). Always
    includes a valid `api_auth_token` unless the caller explicitly overrides it,
    since every `/v1/*` route requires one.
    """

    overrides.setdefault("api_auth_token", SecretStr(TEST_API_TOKEN))

    def _get_settings() -> Settings:
        return Settings(_env_file=None, **overrides)  # type: ignore[call-arg,arg-type]

    app.dependency_overrides[get_settings] = _get_settings


AUTH_HEADERS = {"Authorization": f"Bearer {TEST_API_TOKEN}"}


def budget(**overrides: object) -> Budget:
    defaults: dict[str, object] = {
        "total_tokens": 100_000,
        "total_usd": Decimal("10.00"),
        "total_seconds": 600.0,
        "max_steps": 20,
    }
    defaults.update(overrides)
    return Budget(**defaults)  # type: ignore[arg-type]


def agent_state(task_id: str = "t1", **overrides: object) -> AgentState:
    now = datetime.now(UTC)
    defaults: dict[str, object] = {
        "task_id": task_id,
        "status": "done",
        "plan": ExecutionPlan(plan_id="p1", goal="investigate"),
        "budget": budget(),
        "strategy": "react",
        "model_id": "fake-model",
        "created_at": now,
        "updated_at": now,
    }
    defaults.update(overrides)
    return AgentState(**defaults)  # type: ignore[arg-type]
