"""Local structured log queries over the real Linux log sample the ingestion
pipeline already downloaded
(`data/raw/loghub-linux-sample/Linux/Linux_2k.log_structured.csv`) — substring and
structured-field (Level/Component) filters, no network involved.
"""

from __future__ import annotations

import csv
from typing import Any

from agentforge.core.config import Settings
from agentforge.core.models import ToolDefinition, ToolPermission
from agentforge.tools.adapters.python_function import build_python_function_tool
from agentforge.tools.registry import ToolHandler


def build_log_query_tool(settings: Settings) -> tuple[ToolDefinition, ToolHandler]:
    csv_path = (
        settings.data_dir / "raw" / "loghub-linux-sample" / "Linux" / "Linux_2k.log_structured.csv"
    )

    async def log_query(
        contains: str | None = None,
        level: str | None = None,
        component: str | None = None,
        max_results: int = 20,
    ) -> dict[str, Any]:
        if not csv_path.exists():
            raise ValueError(
                f"structured log file not found at {csv_path} — "
                "has loghub-linux-sample been ingested?"
            )
        matches: list[dict[str, Any]] = []
        with csv_path.open(newline="", encoding="utf-8") as handle:
            for row in csv.DictReader(handle):
                if level is not None and row.get("Level") != level:
                    continue
                if component is not None and component not in (row.get("Component") or ""):
                    continue
                if contains is not None and contains not in (row.get("Content") or ""):
                    continue
                matches.append(dict(row))
                if len(matches) >= max_results:
                    break
        return {"matches": matches, "truncated": len(matches) >= max_results}

    return build_python_function_tool(
        log_query,
        name="log_query",
        description=(
            "Filtered query (substring + Level/Component) over the real ingested Linux "
            "structured log sample."
        ),
        permission=ToolPermission(level="read_only"),
        timeout_seconds=10.0,
        tags=["logs", "search"],
    )
