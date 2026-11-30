"""Connector for a local directory tree. No revision concept (plain filesystem,
no git history) — `change_token` is a cheap `mtime:size` pair so unchanged files
are skipped without being re-read.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from pathlib import Path

from agentforge.core.config import Settings
from agentforge.core.errors import ConnectorError, ConnectorNotFoundError
from agentforge.ingestion.config import SourceConfig
from agentforge.ingestion.connectors.base import FetchedItem, SourceItem, matches_globs


class LocalDirectoryConnector:
    def __init__(self, config: SourceConfig, *, settings: Settings) -> None:
        if not config.path:
            raise ConnectorError(f"source {config.name!r}: local_directory requires 'path'")
        self.source_name = config.name
        self._root = Path(config.path).expanduser().resolve()
        self._include = config.include_globs
        self._exclude = config.exclude_globs

    async def list_items(self) -> list[SourceItem]:
        if not self._root.exists():
            raise ConnectorNotFoundError(f"local directory not found: {self._root}")
        if not self._root.is_dir():
            raise ConnectorError(f"not a directory: {self._root}")

        items: list[SourceItem] = []
        for path in sorted(await asyncio.to_thread(lambda: list(self._root.rglob("*")))):
            if not path.is_file():
                continue
            relative_path = path.relative_to(self._root).as_posix()
            if not matches_globs(relative_path, self._include, self._exclude):
                continue
            stat = path.stat()
            items.append(
                SourceItem(
                    source_name=self.source_name,
                    relative_path=relative_path,
                    uri=str(path),
                    size_bytes=stat.st_size,
                    revision=None,
                    change_token=f"{stat.st_mtime_ns}:{stat.st_size}",
                )
            )
        return items

    async def fetch_item(self, item: SourceItem) -> FetchedItem:
        path = Path(item.uri)
        try:
            content = await asyncio.to_thread(path.read_bytes)
        except OSError as exc:
            raise ConnectorError(f"failed to read {path}: {exc}") from exc
        return FetchedItem(item=item, content=content, fetched_at=datetime.now(UTC))
