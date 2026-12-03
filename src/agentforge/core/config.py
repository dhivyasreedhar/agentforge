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

    # Phase 12: the API's own caller auth (distinct from every other *_api_key field
    # below, which authenticate this app's outbound calls to third-party services).
    # `api_auth_token` unset means every /v1/* route fails closed with 503, never a
    # silent "no auth required" fallback — see api/auth.py. `cors_allow_origins`
    # lists the frontend origin(s) allowed to call the API from a browser.
    api_auth_token: SecretStr | None = None
    cors_allow_origins: list[str] = Field(default_factory=list)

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

    # OTel Demo reference application (Phase 5). Defaults match the real upstream
    # demo's own .env at the pinned revision (see scripts/otel_demo.sh) — Jaeger's
    # UI/query API, Prometheus's HTTP API, and OpenSearch's REST API, each only
    # reachable once `scripts/otel_demo.sh up` has actually started the
    # `compose.observability.yaml` overlay.
    #
    # otel_demo_jaeger_url deliberately points at frontend-proxy's own fixed port
    # (8080), not Jaeger's container port (16686) — live verification found that
    # the upstream compose.observability.yaml publishes Jaeger (and OpenSearch, and
    # flagd) with Docker's container-port-only `ports: ["16686"]` syntax, which
    # always maps to a random ephemeral host port on every `up`. Jaeger's query API
    # is reachable at a *stable* address only via frontend-proxy's envoy route
    # (`/jaeger/` -> the jaeger container, confirmed from the upstream's own
    # envoy.tmpl.yaml), which is why `trace_query.py`'s `_API_BASE` is still
    # `/jaeger/ui/api` even though this URL's port changed. OpenSearch and flagd
    # have no such envoy route, so `scripts/otel_demo.sh` instead applies
    # `scripts/otel-demo-port-pins.yml` — a small compose override file we author
    # ourselves (never editing the pinned checkout's own compose files) — to pin
    # their host ports back to the values below.
    otel_demo_jaeger_url: AnyUrl = AnyUrl("http://localhost:8080")
    otel_demo_prometheus_url: AnyUrl = AnyUrl("http://localhost:9090")
    otel_demo_opensearch_url: AnyUrl = AnyUrl("http://localhost:9200")
    otel_demo_flagd_ofrep_url: AnyUrl = AnyUrl("http://localhost:8016")
    #
    # otel_demo_flagd_config_path is the one file the fault-injection harness edits
    # (flagd watches it; never the upstream source). otel_demo_source_path sandboxes
    # the search_source_code tool, same pattern as source_code_search's data_dir
    # sandbox. github_test_repo is required before the (approval-gated)
    # github_issue_create tool registers at all — unset means that tool simply
    # doesn't exist, never a guessable default.
    otel_demo_flagd_config_path: Path = Path(".otel-demo/src/flagd/demo.flagd.json")
    otel_demo_source_path: Path = Path(".otel-demo/src")
    github_test_repo: str | None = None


@lru_cache
def get_settings() -> Settings:
    """Cached settings accessor. Call `get_settings.cache_clear()` in tests that
    need to reload settings after mutating the environment.
    """

    return Settings()
