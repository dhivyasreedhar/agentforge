"""The model capability registry: what each configured `model_id` supports (context
window, tool calling, structured output, streaming, deployment type) and what it
costs. Backed by `configs/models/registry.yaml` via `config.py` — this is the only
object anything else should ask "does this model support X" or "what does this model
cost" through.
"""

from __future__ import annotations

from pathlib import Path

from agentforge.core.errors import ConfigurationError, ModelNotFoundError
from agentforge.core.models import ModelCapabilities, RoutingPolicy
from agentforge.models.config import ModelRegistryConfig, load_model_registry_config


class ModelCapabilityRegistry:
    def __init__(self, config: ModelRegistryConfig) -> None:
        self._models = {entry.model_id: entry for entry in config.models}
        self._routes = {route.name: route for route in config.routes}
        self._tiers = dict(config.tiers)

    @classmethod
    def from_yaml(cls, path: Path) -> ModelCapabilityRegistry:
        return cls(load_model_registry_config(path))

    def get(self, model_id: str) -> ModelCapabilities:
        capabilities = self._models.get(model_id)
        if capabilities is None:
            raise ModelNotFoundError(f"model_id {model_id!r} is not in the capability registry")
        return capabilities

    def list_models(self) -> list[ModelCapabilities]:
        return list(self._models.values())

    def get_route(self, name: str) -> RoutingPolicy:
        route = self._routes.get(name)
        if route is None:
            raise ConfigurationError(f"no routing policy named {name!r} in the model registry")
        return route

    def list_routes(self) -> list[RoutingPolicy]:
        return list(self._routes.values())

    def list_tiers(self) -> dict[str, str]:
        """The `/v1/models` route's read-only view of the tier→model_id map, for
        the dashboard's model-tier/pricing table.
        """
        return dict(self._tiers)

    def tier_model_id(self, tier: str) -> str:
        """Resolves a model-tier name (`"cheap"`/`"mid"`/`"capable"`) to a real
        `model_id`. Only `evaluation.policies.BudgetController` implementations
        (the adaptive budget-aware execution policies) call this — `agents` never
        does (see `ARCHITECTURE.md` Section 3).
        """
        model_id = self._tiers.get(tier)
        if model_id is None:
            raise ConfigurationError(f"no model tier named {tier!r} in the model registry")
        return model_id
