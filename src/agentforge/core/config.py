"""Environment-based, typed application configuration.

Only settings something in this codebase actually reads belong here.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import AnyUrl, Field, SecretStr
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

    # Ingestion (Phase 1). data_dir holds raw/ and processed/ subtrees — see
    # docs/ARCHITECTURE.md's "keep raw separate from processed" requirement and
    # ingestion/pipeline.py. github_token is optional: unauthenticated GitHub API
    # access works but is rate-limited to 60 requests/hour; set it to raise that
    # limit. Never logged — SecretStr redacts it from reprs and structlog output.
    data_dir: Path = Path("data")
    github_token: SecretStr | None = None

    # Retrieval (Phase 7). hosted_embedding_* are optional — a local open-weight
    # model (fastembed) is the default and requires neither; set both only to use
    # an OpenAI-Embeddings-API-compatible hosted provider instead.
    hosted_embedding_base_url: AnyUrl | None = None
    hosted_embedding_api_key: SecretStr | None = None

    # Model Gateway (Phase 3). API keys are optional — an adapter whose key is unset
    # simply can't be called (ModelProviderError), reported honestly rather than
    # guessed around. Base URLs default to each provider's real public endpoint but
    # are overridable (an OpenAI-compatible proxy, Azure OpenAI, etc.).
    # local_model_base_url defaults to Ollama's own documented OpenAI-compatible
    # endpoint; point it at any other OpenAI-compatible local/self-hosted server.
    openai_api_key: SecretStr | None = None
    openai_base_url: AnyUrl = AnyUrl("https://api.openai.com/v1")
    anthropic_api_key: SecretStr | None = None
    anthropic_base_url: AnyUrl = AnyUrl("https://api.anthropic.com")
    anthropic_api_version: str = "2023-06-01"
    local_model_base_url: AnyUrl = AnyUrl("http://localhost:11434/v1")
    local_model_api_key: SecretStr | None = None


@lru_cache
def get_settings() -> Settings:
    """Cached settings accessor. Call `get_settings.cache_clear()` in tests that
    need to reload settings after mutating the environment.
    """

    return Settings()
