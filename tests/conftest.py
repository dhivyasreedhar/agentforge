from __future__ import annotations

import os
from collections.abc import Iterator

import pytest

from agentforge.core.config import Settings, get_settings


@pytest.fixture(autouse=True)
def _clean_settings_cache() -> Iterator[None]:
    """Every test gets a fresh Settings cache so env mutations in one test can't
    leak into another.
    """

    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture
def settings() -> Settings:
    return Settings(app_env="test", log_level="DEBUG")


@pytest.fixture
def unset_infra_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for var in ("DATABASE_URL", "REDIS_URL", "QDRANT_URL"):
        monkeypatch.delenv(var, raising=False)
    assert "DATABASE_URL" not in os.environ
