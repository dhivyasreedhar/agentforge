"""Shared test-only `ModelCapabilityRegistry` builder for the policy tests —
real tier names mapped to fake model_ids, no YAML file needed.
"""

from __future__ import annotations

from agentforge.core.models import ModelCapabilities
from agentforge.models.capability_registry import ModelCapabilityRegistry
from agentforge.models.config import ModelRegistryConfig

_TIER_MODEL_IDS = {"cheap": "fake-cheap", "mid": "fake-mid", "capable": "fake-capable"}


def fake_registry() -> ModelCapabilityRegistry:
    models = [
        ModelCapabilities(
            model_id=model_id,
            provider_name="fake",
            deployment_type="local",
            context_window_tokens=8192,
            supports_tool_calling=True,
            supports_structured_output=True,
            supports_streaming=False,
        )
        for model_id in _TIER_MODEL_IDS.values()
    ]
    config = ModelRegistryConfig(models=models, tiers=dict(_TIER_MODEL_IDS))
    return ModelCapabilityRegistry(config)
