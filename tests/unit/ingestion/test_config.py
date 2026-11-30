from __future__ import annotations

from pathlib import Path

import pytest

from agentforge.core.errors import ConfigurationError
from agentforge.ingestion.config import load_ingestion_config


def test_load_valid_config(tmp_path: Path) -> None:
    config_path = tmp_path / "sources.yaml"
    config_path.write_text(
        """
        sources:
          - name: local-docs
            connector_type: local_directory
            license: MIT
            path: /tmp/does-not-matter
            max_items: 5
        """
    )
    config = load_ingestion_config(config_path)
    assert len(config.sources) == 1
    source = config.get("local-docs")
    assert source.connector_type == "local_directory"
    assert source.max_items == 5


def test_missing_file_raises_configuration_error(tmp_path: Path) -> None:
    with pytest.raises(ConfigurationError, match="not found"):
        load_ingestion_config(tmp_path / "missing.yaml")


def test_non_mapping_yaml_raises_configuration_error(tmp_path: Path) -> None:
    path = tmp_path / "sources.yaml"
    path.write_text("- just\n- a\n- list\n")
    with pytest.raises(ConfigurationError, match="mapping"):
        load_ingestion_config(path)


def test_local_directory_without_path_is_rejected(tmp_path: Path) -> None:
    path = tmp_path / "sources.yaml"
    path.write_text(
        """
        sources:
          - name: broken
            connector_type: local_directory
            license: MIT
        """
    )
    with pytest.raises(ConfigurationError, match="requires 'path'"):
        load_ingestion_config(path)


def test_git_repository_without_repo_url_is_rejected(tmp_path: Path) -> None:
    path = tmp_path / "sources.yaml"
    path.write_text(
        """
        sources:
          - name: broken
            connector_type: git_repository
            license: MIT
        """
    )
    with pytest.raises(ConfigurationError, match="requires 'repo_url'"):
        load_ingestion_config(path)


def test_github_api_without_owner_repo_is_rejected(tmp_path: Path) -> None:
    path = tmp_path / "sources.yaml"
    path.write_text(
        """
        sources:
          - name: broken
            connector_type: github_api
            license: MIT
        """
    )
    with pytest.raises(ConfigurationError, match="requires 'owner' and 'repo'"):
        load_ingestion_config(path)


def test_get_unknown_source_raises(tmp_path: Path) -> None:
    path = tmp_path / "sources.yaml"
    path.write_text(
        """
        sources:
          - name: known
            connector_type: local_directory
            license: MIT
            path: /tmp/x
        """
    )
    config = load_ingestion_config(path)
    with pytest.raises(ConfigurationError, match="no ingestion source named"):
        config.get("unknown")
