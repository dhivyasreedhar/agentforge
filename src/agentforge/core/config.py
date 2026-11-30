"""Environment-based, typed application configuration.

Only settings something in this codebase actually reads belong here. Model-provider
API keys, for instance, are deliberately absent until Phase 1 has a ModelProvider
implementation that needs them — adding unused config now would be exactly the kind
of speculative scaffolding this phase is meant to avoid.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import AnyUrl, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Loaded from environment variables and, if present, a `.env` file. See
    `.env.example` for the full list of recognized variables.
    """

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_env: Literal["local", "test", "ci", "production"] = "local"
    log_level: str = "INFO"

    api_host: str = "0.0.0.0"
    api_port: int = Field(default=8000, ge=1, le=65535)

    # Optional local infrastructure (docker-compose). None of these are required for
    # Phase 0 — nothing in the codebase queries them yet. When set, the health check
    # reports their TCP reachability; when unset, they're reported as "not configured".
    database_url: AnyUrl | None = None
    redis_url: AnyUrl | None = None
    qdrant_url: AnyUrl | None = None


@lru_cache
def get_settings() -> Settings:
    """Cached settings accessor. Call `get_settings.cache_clear()` in tests that
    need to reload settings after mutating the environment.
    """

    return Settings()
