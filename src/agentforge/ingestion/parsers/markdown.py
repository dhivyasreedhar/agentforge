"""Markdown parser: extracts YAML frontmatter (if any) and a title, keeps the
body as-is (no markdown-to-plaintext rendering — that's a real dependency the
ingestion pipeline doesn't need; the markdown source itself is perfectly
usable content for every later subsystem that reads it).
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import yaml

from agentforge.core.errors import DocumentParsingError
from agentforge.core.models import Document, SourceType
from agentforge.ingestion.connectors.base import FetchedItem
from agentforge.ingestion.parsers.base import make_document

_FRONTMATTER_RE = re.compile(r"^---\s*\n(.*?)\n---\s*\n?", re.DOTALL)
_HEADING_RE = re.compile(r"^#\s+(.+?)\s*$", re.MULTILINE)


class MarkdownParser:
    def supports(self, relative_path: str) -> bool:
        return relative_path.lower().endswith((".md", ".markdown"))

    def parse(self, fetched: FetchedItem, *, source_type: SourceType) -> Document:
        try:
            text = fetched.content.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise DocumentParsingError(
                f"{fetched.item.relative_path}: not valid UTF-8: {exc}"
            ) from exc

        frontmatter: dict[str, Any] = {}
        body = text
        match = _FRONTMATTER_RE.match(text)
        if match:
            body = text[match.end() :]
            try:
                loaded = yaml.safe_load(match.group(1))
                if isinstance(loaded, dict):
                    frontmatter = loaded
            except yaml.YAMLError as exc:
                # Malformed frontmatter doesn't fail ingestion — the document is
                # still real, readable content; we just can't trust its
                # metadata block, so we record that and fall back to the body.
                frontmatter = {"_frontmatter_parse_error": str(exc)}

        title = frontmatter.get("title") if isinstance(frontmatter.get("title"), str) else None
        if not title:
            heading = _HEADING_RE.search(body)
            title = heading.group(1).strip() if heading else Path(fetched.item.relative_path).stem

        language = frontmatter.get("lang") if isinstance(frontmatter.get("lang"), str) else None

        return make_document(
            fetched,
            source_type=source_type,
            document_type="markdown",
            content=body,
            title=title,
            language=language,
            extra={"frontmatter": frontmatter} if frontmatter else {},
        )
