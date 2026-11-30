"""Exercises GitRepositoryConnector against a real local git repository (created
via `git init`/`commit` in a tmp dir) — no network involved, but the exact same
`git clone`/`fetch`/`sparse-checkout`/`ls-tree` code path used against a real
remote.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from agentforge.core.config import Settings
from agentforge.core.errors import ConnectorTransientError
from agentforge.ingestion.config import SourceConfig
from agentforge.ingestion.connectors.git_repository import GitRepositoryConnector


def _git(*args: str, cwd: Path) -> None:
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True)


def _make_origin_repo(root: Path) -> Path:
    origin = root / "origin"
    origin.mkdir()
    _git("init", "-q", "-b", "main", cwd=origin)
    _git("config", "user.email", "test@example.com", cwd=origin)
    _git("config", "user.name", "Test", cwd=origin)

    (origin / "README.md").write_text("# Root readme\n")
    docs = origin / "docs"
    docs.mkdir()
    (docs / "guide.md").write_text("# Guide\n")
    other = origin / "other"
    other.mkdir()
    (other / "ignored.md").write_text("# Not in sparse paths\n")

    _git("add", "-A", cwd=origin)
    _git("commit", "-q", "-m", "initial commit", cwd=origin)
    return origin


def _config(origin: Path, **overrides: object) -> SourceConfig:
    defaults: dict[str, object] = {
        "name": "git-test",
        "connector_type": "git_repository",
        "license": "MIT",
        "repo_url": str(origin),
        "ref": "HEAD",
        "sparse_paths": ["docs"],
        "include_globs": ["*.md"],
    }
    defaults.update(overrides)
    return SourceConfig.model_validate(defaults)


@pytest.fixture
def git_settings(tmp_path: Path) -> Settings:
    return Settings(app_env="test", data_dir=tmp_path / "data")


@pytest.mark.asyncio
async def test_list_items_respects_sparse_checkout(tmp_path: Path, git_settings: Settings) -> None:
    origin = _make_origin_repo(tmp_path)
    connector = GitRepositoryConnector(_config(origin), settings=git_settings)

    items = await connector.list_items()
    paths = {item.relative_path for item in items}

    # cone mode includes top-level loose files for free; "other/" was never
    # listed in sparse_paths, so it must not appear.
    assert paths == {"README.md", "docs/guide.md"}
    assert all(item.revision for item in items)


@pytest.mark.asyncio
async def test_fetch_item_reads_checked_out_content(tmp_path: Path, git_settings: Settings) -> None:
    origin = _make_origin_repo(tmp_path)
    connector = GitRepositoryConnector(_config(origin), settings=git_settings)
    items = await connector.list_items()
    guide = next(i for i in items if i.relative_path == "docs/guide.md")

    fetched = await connector.fetch_item(guide)
    assert fetched.content == b"# Guide\n"


@pytest.mark.asyncio
async def test_change_token_updates_when_file_content_changes(
    tmp_path: Path, git_settings: Settings
) -> None:
    origin = _make_origin_repo(tmp_path)
    connector = GitRepositoryConnector(_config(origin), settings=git_settings)
    first_items = {i.relative_path: i for i in await connector.list_items()}

    (origin / "docs" / "guide.md").write_text("# Guide, revised\n")
    _git("add", "-A", cwd=origin)
    _git("commit", "-q", "-m", "revise guide", cwd=origin)

    # a second connector instance simulates a fresh pipeline run re-using the
    # same clone directory (incremental sync), exactly as `ingestion.pipeline`
    # does across runs.
    connector_2 = GitRepositoryConnector(_config(origin), settings=git_settings)
    second_items = {i.relative_path: i for i in await connector_2.list_items()}

    assert first_items["docs/guide.md"].change_token != second_items["docs/guide.md"].change_token
    assert first_items["docs/guide.md"].revision != second_items["docs/guide.md"].revision
    # unchanged file keeps the same change token across runs
    assert first_items["README.md"].change_token == second_items["README.md"].change_token


@pytest.mark.asyncio
async def test_invalid_repo_url_raises_connector_transient_error(
    tmp_path: Path, git_settings: Settings
) -> None:
    connector = GitRepositoryConnector(
        _config(tmp_path / "does-not-exist-as-a-repo"), settings=git_settings
    )
    with pytest.raises(ConnectorTransientError):
        await connector.list_items()
