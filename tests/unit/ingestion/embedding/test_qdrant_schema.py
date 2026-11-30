from __future__ import annotations

from pathlib import Path

import pytest

from agentforge.core.config import Settings
from agentforge.core.errors import ConfigurationError
from agentforge.ingestion.embedding.qdrant_schema import (
    get_async_qdrant_client,
    get_qdrant_client,
    point_id_for,
)


def test_point_id_for_is_deterministic() -> None:
    assert point_id_for("chunk-abc") == point_id_for("chunk-abc")


def test_point_id_for_differs_across_chunk_ids() -> None:
    assert point_id_for("chunk-abc") != point_id_for("chunk-def")


def test_point_id_for_is_a_valid_uuid_string() -> None:
    import uuid

    uuid.UUID(point_id_for("chunk-abc"))  # raises if malformed


def test_get_qdrant_client_requires_configuration() -> None:
    settings = Settings(_env_file=None)
    with pytest.raises(ConfigurationError):
        get_qdrant_client(settings)


def test_get_qdrant_client_with_local_path_works(tmp_path: Path) -> None:
    settings = Settings(_env_file=None)
    client = get_qdrant_client(settings, local_path=str(tmp_path / "qdrant"))
    assert client.collection_exists("does-not-exist") is False
    client.close()


def test_get_async_qdrant_client_requires_configuration() -> None:
    settings = Settings(_env_file=None)
    with pytest.raises(ConfigurationError):
        get_async_qdrant_client(settings)
