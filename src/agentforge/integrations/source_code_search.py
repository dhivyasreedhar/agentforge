"""Source code search over a sandboxed local directory tree. Deterministic
substring or regex search — explicitly not LLM-based. Two real registrations share
this walk/regex logic: `build_source_code_search_tool` (over the ingestion
pipeline's `data/raw/<source>/`, sandboxed so a `source` argument can never escape
that directory) and `build_search_source_code_tool` (over the OTel Demo's own
pinned checkout, a single fixed root with no `source` sub-argument since there's
nothing to escape to).
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from agentforge.core.config import Settings
from agentforge.core.models import ToolDefinition, ToolPermission
from agentforge.tools.adapters.python_function import build_python_function_tool
from agentforge.tools.registry import ToolHandler


class SourceMatch(BaseModel):
    path: str
    line: int
    text: str


class SourceCodeSearchOutput(BaseModel):
    """Real top-level shape shared by `source_code_search` and
    `search_source_code`'s output (both built from `_search_tree` below),
    declared so the planner can build a correct `$ref` path into it instead of
    guessing.
    """

    matches: list[SourceMatch]
    truncated: bool


def _search_tree(root: Path, pattern: str, regex: bool, max_results: int) -> dict[str, Any]:
    matcher = re.compile(pattern) if regex else None
    matches: list[dict[str, Any]] = []
    for path in sorted(p for p in root.rglob("*") if p.is_file()):
        if len(matches) >= max_results:
            break
        try:
            text = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        for lineno, line in enumerate(text.splitlines(), start=1):
            found = bool(matcher.search(line)) if matcher else pattern in line
            if found:
                matches.append(
                    {
                        "path": str(path.relative_to(root)),
                        "line": lineno,
                        "text": line.strip()[:300],
                    }
                )
                if len(matches) >= max_results:
                    break
    return {"matches": matches, "truncated": len(matches) >= max_results}


def build_source_code_search_tool(settings: Settings) -> tuple[ToolDefinition, ToolHandler]:
    raw_root = (settings.data_dir / "raw").resolve()

    async def source_code_search(
        pattern: str, source: str, regex: bool = False, max_results: int = 20
    ) -> dict[str, Any]:
        root = (raw_root / source).resolve()
        if not root.is_relative_to(raw_root):
            raise ValueError(f"source {source!r} escapes the sandboxed data directory")
        if not root.is_dir():
            raise ValueError(f"no ingested source directory found at data/raw/{source}")
        return _search_tree(root, pattern, regex, max_results)

    return build_python_function_tool(
        source_code_search,
        name="source_code_search",
        description=(
            "Deterministic substring/regex search over real ingested source files under "
            "data/raw/<source>/, sandboxed to the data directory."
        ),
        permission=ToolPermission(level="read_only"),
        output_model=SourceCodeSearchOutput,
        timeout_seconds=15.0,
        tags=["search", "source_code"],
    )


def build_search_source_code_tool(otel_demo_root: Path) -> tuple[ToolDefinition, ToolHandler]:
    fixed_root = otel_demo_root.resolve()

    async def search_source_code(
        pattern: str, regex: bool = False, max_results: int = 20
    ) -> dict[str, Any]:
        if not fixed_root.is_dir():
            raise ValueError(
                f"no OTel Demo checkout found at {fixed_root} — has "
                "`scripts/otel_demo.sh up` been run?"
            )
        return _search_tree(fixed_root, pattern, regex, max_results)

    return build_python_function_tool(
        search_source_code,
        name="search_source_code",
        description=(
            "Deterministic substring/regex search over the OTel Demo's own pinned source checkout."
        ),
        permission=ToolPermission(level="read_only"),
        output_model=SourceCodeSearchOutput,
        timeout_seconds=15.0,
        tags=["otel_demo", "search", "source_code"],
    )
