from __future__ import annotations

import pytest

from agentforge.core.config import Settings, get_settings


def test_settings_defaults(unset_infra_env: None) -> None:
    settings = Settings(_env_file=None)
    assert settings.app_env == "local"
    assert settings.log_level == "INFO"
    assert settings.api_port == 8000
    assert settings.database_url is None
    assert settings.redis_url is None
    assert settings.qdrant_url is None


def test_settings_reads_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("LOG_LEVEL", "DEBUG")
    monkeypatch.setenv("DATABASE_URL", "postgresql://user:pass@localhost:5432/agentforge")
    settings = Settings(_env_file=None)
    assert settings.app_env == "test"
    assert settings.log_level == "DEBUG"
    assert settings.database_url is not None
    assert settings.database_url.port == 5432


def test_settings_rejects_invalid_app_env() -> None:
    with pytest.raises(ValueError, match="app_env"):
        Settings(_env_file=None, app_env="staging")  # type: ignore[arg-type]


def test_get_settings_is_cached() -> None:
    first = get_settings()
    second = get_settings()
    assert first is second
