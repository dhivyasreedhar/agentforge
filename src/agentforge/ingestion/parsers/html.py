"""HTML parser: extracts <title> and visible text using the stdlib
`html.parser` (no new dependency — this is a well-justified use of something
already in Python, not a reason to add a heavier HTML library to the
ingestion pipeline).

Headings (`<h1>`-`<h6>`) are emitted as markdown-style `#`/`##`/... markers in
the extracted content, not just flattened into plain text. This was added for
the chunking subsystem's `HeadingAwareChunker`, which needs heading
structure to work the same way for HTML as it does for markdown — without
this, HTML documents would have no heading context at all, since the original
tag structure is gone once the Document is normalized to plain content.
"""

from __future__ import annotations

from html.parser import HTMLParser

from agentforge.core.errors import DocumentParsingError
from agentforge.core.models import Document, SourceType
from agentforge.ingestion.connectors.base import FetchedItem
from agentforge.ingestion.parsers.base import make_document

_SKIPPED_TAGS = {"script", "style"}
_HEADING_TAGS = {f"h{i}": i for i in range(1, 7)}


class _TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.title_parts: list[str] = []
        self.text_parts: list[str] = []
        self.lang: str | None = None
        self._in_title = False
        self._skip_depth = 0
        self._heading_level: int | None = None
        self._heading_buffer: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "html":
            for name, value in attrs:
                if name == "lang" and value:
                    self.lang = value
        if tag in _SKIPPED_TAGS:
            self._skip_depth += 1
        if tag == "title":
            self._in_title = True
        if tag in _HEADING_TAGS:
            self._heading_level = _HEADING_TAGS[tag]
            self._heading_buffer = []

    def handle_endtag(self, tag: str) -> None:
        if tag in _SKIPPED_TAGS and self._skip_depth > 0:
            self._skip_depth -= 1
        if tag == "title":
            self._in_title = False
        if tag in _HEADING_TAGS and self._heading_level is not None:
            heading_text = "".join(self._heading_buffer).strip()
            if heading_text:
                self.text_parts.append(f"{'#' * self._heading_level} {heading_text}")
            self._heading_level = None
            self._heading_buffer = []

    def handle_data(self, data: str) -> None:
        if self._skip_depth:
            return
        if self._in_title:
            self.title_parts.append(data)
            return
        if self._heading_level is not None:
            self._heading_buffer.append(data)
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
        content = "\n\n".join(extractor.text_parts)

        return make_document(
            fetched,
            source_type=source_type,
            document_type="html",
            content=content,
            title=title,
            language=extractor.lang,
        )
