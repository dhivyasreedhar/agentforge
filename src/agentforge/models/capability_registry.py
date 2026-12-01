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
