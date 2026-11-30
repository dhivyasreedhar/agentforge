"""Wires configured source types to connector classes, and file extensions to
parsers. The one place that needs to know about every concrete connector/parser
— everything else (pipeline.py) depends only on the SourceConnector/
DocumentParser protocols.
"""

from __future__ import annotations

from collections.abc import Callable

from agentforge.core.config import Settings
from agentforge.core.models import SourceType
from agentforge.ingestion.config import SourceConfig
from agentforge.ingestion.connectors.base import SourceConnector
from agentforge.ingestion.connectors.git_repository import GitRepositoryConnector
from agentforge.ingestion.connectors.github_api import GitHubApiConnector
from agentforge.ingestion.connectors.local_directory import LocalDirectoryConnector
from agentforge.ingestion.parsers.base import DocumentParser
from agentforge.ingestion.parsers.html import HtmlParser
from agentforge.ingestion.parsers.markdown import MarkdownParser
from agentforge.ingestion.parsers.source_code import SourceCodeParser, detect_language
from agentforge.ingestion.parsers.structured_log import LogParser, TabularParser
from agentforge.ingestion.parsers.text import TextParser

_CONNECTOR_BUILDERS: dict[SourceType, Callable[[SourceConfig, Settings], SourceConnector]] = {
    "local_directory": lambda config, settings: LocalDirectoryConnector(config, settings=settings),
    "git_repository": lambda config, settings: GitRepositoryConnector(config, settings=settings),
    "github_api": lambda config, settings: GitHubApiConnector(config, settings=settings),
}

# Order matters: the first parser whose `supports()` returns True wins. Specific
# extension-based parsers come before the source-code language map, which comes
# before the catch-all TextParser.
_PARSERS: list[DocumentParser] = [
    MarkdownParser(),
    HtmlParser(),
    LogParser(),
    TabularParser(),
    SourceCodeParser(),
    TextParser(),
]


def build_connector(config: SourceConfig, *, settings: Settings) -> SourceConnector:
    try:
        builder = _CONNECTOR_BUILDERS[config.connector_type]
    except KeyError as exc:
        raise ValueError(f"no connector registered for type {config.connector_type!r}") from exc
    return builder(config, settings)


def parser_for(relative_path: str) -> DocumentParser:
    for parser in _PARSERS:
        if parser.supports(relative_path):
            return parser
    return TextParser()  # unreachable in practice — TextParser.supports is always True


__all__ = ["build_connector", "detect_language", "parser_for"]
