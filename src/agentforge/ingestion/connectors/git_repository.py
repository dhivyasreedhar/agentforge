"""Connector for a git repository, using a shallow (`--depth 1`) + sparse
(`--filter=blob:none` + cone-mode sparse-checkout) clone so only the configured
subset of files is ever actually downloaded — never a full clone, even for a
multi-hundred-megabyte repository. The clone itself lives under
`data/raw/<source>/_repo/`, so it doubles as the connector's own cache: a second
run `git fetch`s (small, incremental) instead of re-cloning.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from pathlib import Path

from agentforge.core.config import Settings
from agentforge.core.errors import ConnectorError, ConnectorTransientError
from agentforge.ingestion.config import SourceConfig
from agentforge.ingestion.connectors.base import FetchedItem, SourceItem, matches_globs


class GitRepositoryConnector:
    def __init__(self, config: SourceConfig, *, settings: Settings) -> None:
        if not config.repo_url:
            raise ConnectorError(f"source {config.name!r}: git_repository requires 'repo_url'")
        self.source_name = config.name
        self._repo_url = config.repo_url
        self._ref = config.ref
        self._sparse_paths = config.sparse_paths
        self._include = config.include_globs
        self._exclude = config.exclude_globs
        self._clone_dir = settings.data_dir / "raw" / config.name / "_repo"

    async def _run_git(self, *args: str, cwd: Path | None = None) -> str:
        proc = await asyncio.create_subprocess_exec(
            "git",
            *args,
            cwd=str(cwd) if cwd else None,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, stderr = await proc.communicate()
        if proc.returncode != 0:
            message = (
                f"git {' '.join(args)} failed (exit {proc.returncode}): "
                f"{stderr.decode(errors='replace').strip()}"
            )
            # clone/fetch are the network-touching commands and the ones worth
            # retrying on a transient failure; everything else (checkout,
            # ls-tree, rev-parse) operates on an already-local clone, so a
            # failure there is a real problem, not a network blip.
            if args and args[0] in ("clone", "fetch"):
                raise ConnectorTransientError(message)
            raise ConnectorError(message)
        return stdout.decode(errors="replace")

    async def _ensure_clone(self) -> None:
        if (self._clone_dir / ".git").exists():
            await self._run_git("fetch", "--depth", "1", "origin", self._ref, cwd=self._clone_dir)
            await self._run_git("checkout", "FETCH_HEAD", cwd=self._clone_dir)
            return

        self._clone_dir.parent.mkdir(parents=True, exist_ok=True)
        clone_args = ["clone", "--filter=blob:none", "--no-checkout", "--depth", "1"]
        if self._ref and self._ref != "HEAD":
            clone_args += ["--branch", self._ref]
        clone_args += [self._repo_url, str(self._clone_dir)]
        await self._run_git(*clone_args)

        await self._run_git("sparse-checkout", "init", "--cone", cwd=self._clone_dir)
        if self._sparse_paths:
            await self._run_git("sparse-checkout", "set", *self._sparse_paths, cwd=self._clone_dir)
        await self._run_git("checkout", self._ref, cwd=self._clone_dir)

    async def _blob_shas(self) -> dict[str, str]:
        """Blob SHAs for files under the sparse paths only — `git ls-tree` with a
        pathspec never touches blob content (already excluded by the partial
        clone's `--filter=blob:none`), just tree metadata for those paths.
        """

        pathspec = self._sparse_paths or ["."]
        output = await self._run_git("ls-tree", "-r", "HEAD", "--", *pathspec, cwd=self._clone_dir)
        shas: dict[str, str] = {}
        for line in output.splitlines():
            meta, _, path = line.partition("\t")
            parts = meta.split()
            if len(parts) == 3:
                shas[path] = parts[2]
        return shas

    async def list_items(self) -> list[SourceItem]:
        await self._ensure_clone()
        revision = (await self._run_git("rev-parse", "HEAD", cwd=self._clone_dir)).strip()
        blob_shas = await self._blob_shas()

        items: list[SourceItem] = []
        for path in sorted(self._clone_dir.rglob("*")):
            if ".git" in path.parts or not path.is_file():
                continue
            relative_path = path.relative_to(self._clone_dir).as_posix()
            if not matches_globs(relative_path, self._include, self._exclude):
                continue
            items.append(
                SourceItem(
                    source_name=self.source_name,
                    relative_path=relative_path,
                    uri=f"{self._repo_url}@{relative_path}",
                    size_bytes=path.stat().st_size,
                    revision=revision,
                    change_token=blob_shas.get(relative_path),
                )
            )
        return items

    async def fetch_item(self, item: SourceItem) -> FetchedItem:
        local_path = self._clone_dir / item.relative_path
        try:
            content = await asyncio.to_thread(local_path.read_bytes)
        except OSError as exc:
            raise ConnectorError(f"failed to read {local_path} from clone: {exc}") from exc
        return FetchedItem(item=item, content=content, fetched_at=datetime.now(UTC))
