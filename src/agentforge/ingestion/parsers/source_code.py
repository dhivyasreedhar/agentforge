"""Source code parser: the whole file, as-is, with a detected language from its
extension (or exact filename, for extensionless files like `Dockerfile`). No
AST parsing, no symbol extraction — that's analysis, not ingestion.
"""

from __future__ import annotations

from pathlib import Path

from agentforge.core.errors import DocumentParsingError
from agentforge.core.models import Document, SourceType
from agentforge.ingestion.connectors.base import FetchedItem
from agentforge.ingestion.parsers.base import make_document

LANGUAGE_BY_EXTENSION: dict[str, str] = {
    ".py": "python",
    ".go": "go",
    ".js": "javascript",
    ".jsx": "javascript",
    ".ts": "typescript",
    ".tsx": "typescript",
    ".java": "java",
    ".rs": "rust",
    ".c": "c",
    ".h": "c",
    ".cpp": "cpp",
    ".hpp": "cpp",
    ".rb": "ruby",
    ".cs": "csharp",
    ".proto": "protobuf",
    ".sh": "shell",
    ".sql": "sql",
    ".tf": "terraform",
}

LANGUAGE_BY_FILENAME: dict[str, str] = {
    "Dockerfile": "dockerfile",
    "Makefile": "makefile",
    "Gemfile": "ruby",
}


def detect_language(relative_path: str) -> str | None:
    name = Path(relative_path).name
    if name in LANGUAGE_BY_FILENAME:
        return LANGUAGE_BY_FILENAME[name]
    return LANGUAGE_BY_EXTENSION.get(Path(relative_path).suffix.lower())


class SourceCodeParser:
    def supports(self, relative_path: str) -> bool:
        return detect_language(relative_path) is not None

    def parse(self, fetched: FetchedItem, *, source_type: SourceType) -> Document:
        try:
            text = fetched.content.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise DocumentParsingError(
                f"{fetched.item.relative_path}: not valid UTF-8 (likely binary): {exc}"
            ) from exc

        relative_path = fetched.item.relative_path
        return make_document(
            fetched,
            source_type=source_type,
            document_type="source_code",
            content=text,
            title=Path(relative_path).name,
            language=detect_language(relative_path),
            extra={"line_count": len(text.splitlines())},
        )
