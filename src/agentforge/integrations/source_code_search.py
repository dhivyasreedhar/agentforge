"""Source code search over whatever Phase 1 ingestion already downloaded to
`data/raw/<source>/`. Deterministic substring or regex search — explicitly not
LLM-based — sandboxed so a `source` argument can never escape the data directory.
"""

from __future__ import annotations

import re
from typing import Any

from agentforge.core.config import Settings
from agentforge.core.models import ToolDefinition, ToolPermission
from agentforge.tools.adapters.python_function import build_python_function_tool
from agentforge.tools.registry import ToolHandler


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
                            "path": str(path.relative_to(raw_root)),
                            "line": lineno,
                            "text": line.strip()[:300],
                        }
                    )
                    if len(matches) >= max_results:
                        break
        return {"matches": matches, "truncated": len(matches) >= max_results}

    return build_python_function_tool(
        source_code_search,
        name="source_code_search",
        description=(
            "Deterministic substring/regex search over real ingested source files under "
            "data/raw/<source>/, sandboxed to the data directory."
        ),
        permission=ToolPermission(level="read_only"),
        timeout_seconds=15.0,
        tags=["search", "source_code"],
    )
