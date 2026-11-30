from __future__ import annotations

from datetime import UTC, datetime

from agentforge.core.models import Document, DocumentMetadata
from agentforge.ingestion.chunking.registry import (
    ALL_STRATEGY_NAMES,
    applicable_strategies,
    default_strategy_for,
    get_chunker,
)


def _doc(document_type: str, language: str | None = None) -> Document:
    return Document(
        document_id="d",
        metadata=DocumentMetadata(
            source_name="s",
            source_type="local_directory",
            source_uri="file:///d",
            content_hash="x",
            ingested_at=datetime.now(UTC),
            document_type=document_type,  # type: ignore[arg-type]
            language=language,
        ),
        content="irrelevant",
        byte_size=10,
    )


def test_all_strategy_names_are_registered() -> None:
    for name in ALL_STRATEGY_NAMES:
        assert get_chunker(name).strategy_name == name


def test_default_strategy_for_markdown_and_html() -> None:
    assert default_strategy_for(_doc("markdown")) == "heading_aware"
    assert default_strategy_for(_doc("html")) == "heading_aware"


def test_default_strategy_for_python_vs_other_language() -> None:
    assert default_strategy_for(_doc("source_code", language="python")) == "ast_code"
    assert default_strategy_for(_doc("source_code", language="ruby")) == "heuristic_code"
    assert default_strategy_for(_doc("source_code", language=None)) == "heuristic_code"


def test_default_strategy_for_log_and_tabular_is_recursive() -> None:
    assert default_strategy_for(_doc("log_dataset")) == "recursive"
    assert default_strategy_for(_doc("tabular")) == "recursive"


def test_applicable_strategies_for_markdown_includes_fixed_token_and_heading_aware() -> None:
    strategies = applicable_strategies(_doc("markdown"))
    assert "fixed_token" in strategies
    assert "recursive" in strategies
    assert "heading_aware" in strategies
    assert "parent_child" in strategies
    assert "ast_code" not in strategies
    assert "heuristic_code" not in strategies


def test_applicable_strategies_for_python_includes_ast_and_parent_child() -> None:
    strategies = applicable_strategies(_doc("source_code", language="python"))
    assert "ast_code" in strategies
    assert "parent_child" in strategies
    assert "heuristic_code" not in strategies
    assert "heading_aware" not in strategies


def test_applicable_strategies_for_ruby_excludes_ast_and_parent_child() -> None:
    strategies = applicable_strategies(_doc("source_code", language="ruby"))
    assert "heuristic_code" in strategies
    assert "ast_code" not in strategies
    assert "parent_child" not in strategies
