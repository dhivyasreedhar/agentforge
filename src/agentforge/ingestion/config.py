"""Config-driven ingestion: `SourceConfig`/`IngestionConfig`, loaded from a YAML
file (see configs/ingestion/sources.yaml). Validation here is what turns a typo'd
config into a clear startup error instead of a confusing connector failure later.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, Field, model_validator

from agentforge.core.errors import ConfigurationError
from agentforge.core.models import SourceType


class RetryPolicy(BaseModel):
    max_attempts: int = Field(default=3, ge=1, le=10)
    base_delay_seconds: float = Field(default=0.5, ge=0)
    max_delay_seconds: float = Field(default=8.0, ge=0)


class SourceConfig(BaseModel):
    """One configured ingestion source. Which fields are required depends on
    `connector_type` — validated in `_check_required_fields` below rather than
    with a discriminated union, since the three connector types share several
    fields (include/exclude globs, max_items, retry policy) and a flat model
    keeps the YAML simple to hand-write.
    """

    name: str
    connector_type: SourceType
    license: str
    description: str = ""
    max_items: int = Field(default=50, ge=1)
    include_globs: list[str] = Field(default_factory=lambda: ["*"])
    exclude_globs: list[str] = Field(default_factory=list)
    retry_policy: RetryPolicy = Field(default_factory=RetryPolicy)

    # local_directory
    path: str | None = None

    # git_repository
    repo_url: str | None = None
    ref: str = "HEAD"
    sparse_paths: list[str] = Field(default_factory=list)

    # github_api
    owner: str | None = None
    repo: str | None = None
    api_path: str = ""

    @model_validator(mode="after")
    def _check_required_fields(self) -> SourceConfig:
        if self.connector_type == "local_directory" and not self.path:
            raise ValueError(f"source {self.name!r}: local_directory requires 'path'")
        if self.connector_type == "git_repository" and not self.repo_url:
            raise ValueError(f"source {self.name!r}: git_repository requires 'repo_url'")
        if self.connector_type == "github_api" and not (self.owner and self.repo):
            raise ValueError(f"source {self.name!r}: github_api requires 'owner' and 'repo'")
        return self


class IngestionConfig(BaseModel):
    sources: list[SourceConfig]

    def get(self, name: str) -> SourceConfig:
        for source in self.sources:
            if source.name == name:
                return source
        raise ConfigurationError(f"no ingestion source named {name!r} in config")


def load_ingestion_config(path: Path) -> IngestionConfig:
    if not path.exists():
        raise ConfigurationError(f"ingestion config not found: {path}")
    raw: Any = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ConfigurationError(f"ingestion config {path} must be a YAML mapping")
    try:
        return IngestionConfig.model_validate(raw)
    except Exception as exc:  # pydantic.ValidationError, re-raised as our own type
        raise ConfigurationError(f"invalid ingestion config {path}: {exc}") from exc
