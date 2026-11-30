from __future__ import annotations

from pathlib import Path

import pytest

from agentforge.core.config import Settings
from agentforge.core.errors import ConnectorNotFoundError
from agentforge.ingestion.config import SourceConfig
from agentforge.ingestion.connectors.local_directory import LocalDirectoryConnector


def _config(path: Path, **overrides: object) -> SourceConfig:
    defaults: dict[str, object] = {
        "name": "local-test",
        "connector_type": "local_directory",
        "license": "MIT",
        "path": str(path),
    }
    defaults.update(overrides)
    return SourceConfig.model_validate(defaults)


@pytest.mark.asyncio
async def test_list_items_finds_matching_files(tmp_path: Path, settings: Settings) -> None:
    (tmp_path / "a.md").write_text("# A")
    (tmp_path / "b.txt").write_text("not markdown")
    sub = tmp_path / "sub"
    sub.mkdir()
    (sub / "c.md").write_text("# C")

    connector = LocalDirectoryConnector(
        _config(tmp_path, include_globs=["*.md"]), settings=settings
    )
    items = await connector.list_items()

    paths = {item.relative_path for item in items}
    assert paths == {"a.md", "sub/c.md"}


@pytest.mark.asyncio
async def test_exclude_globs_take_precedence(tmp_path: Path, settings: Settings) -> None:
    (tmp_path / "keep.md").write_text("keep")
    (tmp_path / "draft.md").write_text("draft")

    config = _config(tmp_path, include_globs=["*.md"], exclude_globs=["draft.*"])
    connector = LocalDirectoryConnector(config, settings=settings)
    items = await connector.list_items()

    assert {item.relative_path for item in items} == {"keep.md"}


@pytest.mark.asyncio
async def test_missing_directory_raises_connector_not_found(
    tmp_path: Path, settings: Settings
) -> None:
    connector = LocalDirectoryConnector(_config(tmp_path / "does-not-exist"), settings=settings)
    with pytest.raises(ConnectorNotFoundError):
        await connector.list_items()


@pytest.mark.asyncio
async def test_change_token_reflects_mtime_and_size(tmp_path: Path, settings: Settings) -> None:
    file_path = tmp_path / "a.md"
    file_path.write_text("version one")
    connector = LocalDirectoryConnector(
        _config(tmp_path, include_globs=["*.md"]), settings=settings
    )
    [item_v1] = await connector.list_items()

    file_path.write_text("version two, much longer content than before")
    [item_v2] = await connector.list_items()

    assert item_v1.change_token != item_v2.change_token


@pytest.mark.asyncio
async def test_fetch_item_reads_file_bytes(tmp_path: Path, settings: Settings) -> None:
    (tmp_path / "a.md").write_text("hello")
    connector = LocalDirectoryConnector(
        _config(tmp_path, include_globs=["*.md"]), settings=settings
    )
    [item] = await connector.list_items()

    fetched = await connector.fetch_item(item)
    assert fetched.content == b"hello"
