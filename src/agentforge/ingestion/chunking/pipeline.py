"""The chunking pipeline: reads a source's ingested `documents.jsonl`, chunks
every document with one strategy (or, in compare mode, every strategy
applicable to each document), applies a second, cross-document deduplication
pass (catching e.g. an identical license header repeated across many files —
something no single document's own chunker call could ever see), and writes
`chunks.jsonl` + a `ChunkingReport` per `(source, strategy)`.

No incremental sync here, unlike `ingestion.pipeline`: chunking is a pure
local transform of already-ingested content (no network), so re-running it is
cheap and the output is simply regenerated in full — see
docs/CHUNKING_ANALYSIS.md for why that's the right tradeoff at this phase.
"""

from __future__ import annotations

import time
from datetime import UTC, datetime
from pathlib import Path

from agentforge.core.config import Settings
from agentforge.core.models import Chunk, ChunkingStrategy, Document
from agentforge.ingestion.chunking.config import ChunkingConfig
from agentforge.ingestion.chunking.registry import (
    ALL_STRATEGY_NAMES,
    applicable_strategies,
    default_strategy_for,
    get_chunker,
)
from agentforge.ingestion.chunking.report import ChunkingReport
from agentforge.ingestion.hashing import Deduplicator


def _load_documents(documents_path: Path) -> list[Document]:
    if not documents_path.exists():
        return []
    documents: dict[str, Document] = {}
    with documents_path.open(encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            document = Document.model_validate_json(line)
            documents[document.document_id] = (
                document  # last-wins, matches ingestion's append-only convention
            )
    return list(documents.values())


class ChunkingPipeline:
    def __init__(self, source_name: str, *, settings: Settings) -> None:
        self._source_name = source_name
        self._settings = settings
        self._processed_dir = settings.data_dir / "processed" / source_name
        self._documents_path = self._processed_dir / "documents.jsonl"

    def chunks_dir(self, strategy: ChunkingStrategy) -> Path:
        return self._processed_dir / "chunks" / strategy

    def run(
        self, *, strategy: ChunkingStrategy, config_overrides: dict[str, object] | None = None
    ) -> ChunkingReport:
        config = ChunkingConfig.model_validate(config_overrides or {})
        documents = _load_documents(self._documents_path)
        chunker = get_chunker(strategy)

        started = time.monotonic()
        started_at = datetime.now(UTC)
        errors: list[str] = []
        all_chunks: list[Chunk] = []
        processed = 0
        skipped = 0

        for document in documents:
            if not chunker.supports(document):
                skipped += 1
                continue
            try:
                chunks = chunker.chunk(document, config)
            except Exception as exc:  # a chunker bug on one document shouldn't kill the whole run
                errors.append(f"{document.document_id}: {exc}")
                continue
            all_chunks.extend(chunks)
            processed += 1

        before_cross_dedup = len(all_chunks)
        if config.deduplicate:
            dedup = Deduplicator()
            all_chunks = [
                c for c in all_chunks if dedup.check(c.metadata.content_hash, c.chunk_id) is None
            ]
        cross_doc_duplicates = before_cross_dedup - len(all_chunks)

        chunks_dir = self.chunks_dir(strategy)
        chunks_dir.mkdir(parents=True, exist_ok=True)
        chunks_path = chunks_dir / "chunks.jsonl"
        with chunks_path.open("w", encoding="utf-8") as handle:
            for chunk in all_chunks:
                handle.write(chunk.model_dump_json() + "\n")

        finished_at = datetime.now(UTC)
        report = ChunkingReport(
            source_name=self._source_name,
            strategy=strategy,
            started_at_iso=started_at.isoformat(),
            finished_at_iso=finished_at.isoformat(),
            duration_seconds=time.monotonic() - started,
            documents_processed=processed,
            documents_skipped_unsupported=skipped,
            chunks_produced=len(all_chunks),
            chunks_deduplicated=cross_doc_duplicates,
            chunks_filtered=0,
            total_tokens=sum(c.metadata.token_count for c in all_chunks),
            bytes_written=chunks_path.stat().st_size,
            chunks_path=str(chunks_path),
            errors=errors,
        )
        report.save(chunks_dir / "report.json")
        return report

    def run_compare(
        self, config_overrides: dict[str, object] | None = None
    ) -> dict[ChunkingStrategy, ChunkingReport]:
        """Runs every strategy applicable to *any* document in this source,
        so the comparison is real and side-by-side, not just the default.
        """

        documents = _load_documents(self._documents_path)
        strategies: set[ChunkingStrategy] = set()
        for document in documents:
            strategies.update(applicable_strategies(document))
        if not strategies:
            strategies = set(ALL_STRATEGY_NAMES)

        return {
            s: self.run(strategy=s, config_overrides=config_overrides) for s in sorted(strategies)
        }

    def run_default(
        self, config_overrides: dict[str, object] | None = None
    ) -> dict[ChunkingStrategy, ChunkingReport]:
        """Runs only each document's default strategy — what a normal
        (non-compare) pipeline invocation does. Multiple strategies can still
        appear in the output if the source mixes document types (e.g. both
        markdown and Python).
        """

        documents = _load_documents(self._documents_path)
        strategies = {default_strategy_for(d) for d in documents}
        if not strategies:
            return {}
        return {
            s: self.run(strategy=s, config_overrides=config_overrides) for s in sorted(strategies)
        }
