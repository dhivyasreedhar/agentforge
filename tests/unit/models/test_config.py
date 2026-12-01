from __future__ import annotations

from pathlib import Path

import pytest

from agentforge.core.errors import ConfigurationError
from agentforge.models.config import load_model_registry_config


def test_loads_the_real_shipped_registry() -> None:
    config = load_model_registry_config(Path("configs/models/registry.yaml"))
    assert len(config.models) >= 1
    assert any(route.name == "default" for route in config.routes)


def test_missing_file_raises_configuration_error(tmp_path: Path) -> None:
    with pytest.raises(ConfigurationError):
        load_model_registry_config(tmp_path / "does_not_exist.yaml")


def test_non_mapping_yaml_raises_configuration_error(tmp_path: Path) -> None:
    path = tmp_path / "bad.yaml"
    path.write_text("- just\n- a\n- list\n")
    with pytest.raises(ConfigurationError):
        load_model_registry_config(path)


def test_invalid_schema_raises_configuration_error(tmp_path: Path) -> None:
    path = tmp_path / "bad.yaml"
    # missing required fields
    path.write_text("models:\n  - model_id: m\n    provider_name: openai\n")
    with pytest.raises(ConfigurationError):
        load_model_registry_config(path)
