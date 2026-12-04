"""Config-driven model capability registry: `ModelRegistryConfig`, loaded from a YAML
file (see `configs/models/registry.yaml`) — same load pattern as
`ingestion.config.load_ingestion_config`. Every `model_id` AgentForge knows about comes
from here, never hardcoded in adapter code (see `docs/MODEL_PROVIDERS.md`).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, Field

from agentforge.core.errors import ConfigurationError
from agentforge.core.models import ModelCapabilities, RoutingPolicy


class ModelRegistryConfig(BaseModel):
    models: list[ModelCapabilities]
    routes: list[RoutingPolicy] = Field(default_factory=list)
    tiers: dict[str, str] = Field(default_factory=dict)
    """Tier name (`"cheap"`/`"mid"`/`"capable"`) -> a real `model_id` above. The
    model-tier axis the adaptive budget-aware execution policies'
    `evaluation.policies.BudgetController` implementations resolve against, so
    routing decisions name a tier rather than a hardcoded model_id.
    """


def load_model_registry_config(path: Path) -> ModelRegistryConfig:
    if not path.exists():
        raise ConfigurationError(f"model registry config not found: {path}")
    raw: Any = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ConfigurationError(f"model registry config {path} must be a YAML mapping")
    try:
        return ModelRegistryConfig.model_validate(raw)
    except Exception as exc:  # pydantic.ValidationError, re-raised as our own type
        raise ConfigurationError(f"invalid model registry config {path}: {exc}") from exc
