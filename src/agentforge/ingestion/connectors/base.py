"""Shared value objects and the SourceConnector protocol. These are
ingestion-internal abstractions: unlike `core.protocols`, nothing outside the
`ingestion` package depends on a `SourceConnector` directly, so they live here
rather than in `core` (which only holds types other subsystems need — see
docs/ARCHITECTURE.md Section 3).
"""

from __future__ import annotations

import fnmatch
from datetime import datetime
from typing import Protocol, runtime_checkable

from pydantic import BaseModel


class SourceItem(BaseModel):
    """A single discoverable item from a source, before its content is fetched.
    `list_items` must be cheap to call for many items — it should never download
    full file content, only enough metadata to decide what to fetch.
    """

    source_name: str
    relative_path: str
    """Path relative to the source's root. The basis for a Document's identity —
    see `hashing.document_id_for`.
    """
    uri: str
    """The fully resolved original location: a local filesystem path, a
    `<repo_url>@<relative_path>` for git, or a GitHub Contents API URL.
    """
    size_bytes: int | None = None
    revision: str | None = None
    """The connector-level source revision (e.g. a git commit SHA) this item was
    listed at — becomes `DocumentMetadata.source_revision`.
    """
    change_token: str | None = None
    """A cheap, connector-native marker that changes whenever the item's content
    changes (a git blob SHA, a local `mtime:size` pair, a GitHub blob `sha`) —
    lets the pipeline skip re-fetching unchanged items without downloading them
    first. None means the connector can't provide one cheaply; the pipeline then
    always fetches and falls back to content-hash comparison.
    """


class FetchedItem(BaseModel):
    """The actual downloaded bytes for one SourceItem."""

    item: SourceItem
    content: bytes
    fetched_at: datetime


@runtime_checkable
class SourceConnector(Protocol):
    """A connector for one configured source. `list_items` discovers what's
    available (cheap); `fetch_item` downloads one item's content (the
    potentially-expensive part — rate-limited and retried by the pipeline).
    """

    source_name: str

    async def list_items(self) -> list[SourceItem]: ...

    async def fetch_item(self, item: SourceItem) -> FetchedItem: ...


def matches_globs(relative_path: str, include: list[str], exclude: list[str]) -> bool:
    """Shared include/exclude glob matching used by every filesystem-shaped
    connector (local directory, git repository).
    """

    if exclude and any(fnmatch.fnmatch(relative_path, pattern) for pattern in exclude):
        return False
    return any(fnmatch.fnmatch(relative_path, pattern) for pattern in include)
