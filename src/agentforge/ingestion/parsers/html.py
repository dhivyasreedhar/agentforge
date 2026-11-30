"""HTML parser: extracts <title> and visible text using the stdlib
`html.parser` (no new dependency — this is a well-justified use of something
already in Python, not a reason to add a heavier HTML library for Phase 1).
"""

from __future__ import annotations

from html.parser import HTMLParser

from agentforge.core.errors import DocumentParsingError
from agentforge.core.models import Document, SourceType
from agentforge.ingestion.connectors.base import FetchedItem
from agentforge.ingestion.parsers.base import make_document

_SKIPPED_TAGS = {"script", "style"}


class _TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.title_parts: list[str] = []
        self.text_parts: list[str] = []
        self.lang: str | None = None
        self._in_title = False
        self._skip_depth = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "html":
            for name, value in attrs:
                if name == "lang" and value:
                    self.lang = value
        if tag in _SKIPPED_TAGS:
            self._skip_depth += 1
        if tag == "title":
            self._in_title = True

    def handle_endtag(self, tag: str) -> None:
        if tag in _SKIPPED_TAGS and self._skip_depth > 0:
            self._skip_depth -= 1
        if tag == "title":
            self._in_title = False

    def handle_data(self, data: str) -> None:
        if self._skip_depth:
            return
        if self._in_title:
            self.title_parts.append(data)
            return
        stripped = data.strip()
        if stripped:
            self.text_parts.append(stripped)


class HtmlParser:
    def supports(self, relative_path: str) -> bool:
        return relative_path.lower().endswith((".html", ".htm"))

    def parse(self, fetched: FetchedItem, *, source_type: SourceType) -> Document:
        try:
            text = fetched.content.decode("utf-8", errors="strict")
        except UnicodeDecodeError:
            text = fetched.content.decode("utf-8", errors="replace")

        extractor = _TextExtractor()
        try:
            extractor.feed(text)
        except Exception as exc:  # malformed HTML — html.parser is already lenient,
            # but a pathological document shouldn't take the whole pipeline down
            raise DocumentParsingError(
                f"{fetched.item.relative_path}: HTML parse failed: {exc}"
            ) from exc

        title = "".join(extractor.title_parts).strip() or None
        content = "\n".join(extractor.text_parts)

        return make_document(
            fetched,
            source_type=source_type,
            document_type="html",
            content=content,
            title=title,
            language=extractor.lang,
        )
