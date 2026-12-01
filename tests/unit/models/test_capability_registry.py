from __future__ import annotations

import pytest

from agentforge.core.errors import ConfigurationError, ModelNotFoundError
from agentforge.models.capability_registry import ModelCapabilityRegistry
from agentforge.models.config import ModelRegistryConfig


def _registry() -> ModelCapabilityRegistry:
    config = ModelRegistryConfig.model_validate(
        {
            "models": [
                {
                    "model_id": "m1",
                    "provider_name": "fake",
                    "deployment_type": "local",
                    "context_window_tokens": 4096,
                    "supports_tool_calling": False,
                    "supports_structured_output": False,
                    "supports_streaming": True,
                }
            ],
            "routes": [{"name": "r1", "model_ids": ["m1"]}],
        }
    )
    return ModelCapabilityRegistry(config)


def test_get_known_model() -> None:
    assert _registry().get("m1").provider_name == "fake"


def test_get_unknown_model_raises() -> None:
    with pytest.raises(ModelNotFoundError):
        _registry().get("nope")


def test_get_known_route() -> None:
    assert _registry().get_route("r1").model_ids == ["m1"]


def test_get_unknown_route_raises_configuration_error() -> None:
    with pytest.raises(ConfigurationError):
        _registry().get_route("nope")


def test_list_models_and_routes() -> None:
    registry = _registry()
    assert [m.model_id for m in registry.list_models()] == ["m1"]
    assert [r.name for r in registry.list_routes()] == ["r1"]
