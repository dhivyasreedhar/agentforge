from __future__ import annotations

from pathlib import Path

import pytest

from agentforge.integrations.source_code_search import build_search_source_code_tool


@pytest.mark.asyncio
async def test_search_source_code_finds_a_match_under_the_fixed_root(tmp_path: Path) -> None:
    (tmp_path / "service.py").write_text("def handle():\n    raise ValueError('boom')\n")

    _, handler = build_search_source_code_tool(tmp_path)
    result = await handler({"pattern": "boom"})

    assert result["matches"][0]["path"] == "service.py"
    assert "boom" in result["matches"][0]["text"]


@pytest.mark.asyncio
async def test_search_source_code_raises_when_checkout_missing(tmp_path: Path) -> None:
    _, handler = build_search_source_code_tool(tmp_path / "does-not-exist")

    with pytest.raises(ValueError, match="no OTel Demo checkout found"):
        await handler({"pattern": "anything"})
