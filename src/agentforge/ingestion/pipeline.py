"""The ingestion pipeline: discover -> skip-if-unchanged -> fetch (retried,
bounded concurrency) -> parse -> hash/dedup -> persist raw bytes + normalized
Document -> update manifest -> write a structured report. One `IngestionPipeline`
instance handles one configured source.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from pathlib import Path

import httpx

from agentforge.core.config import Settings
from agentforge.core.errors import ConnectorError, ConnectorRateLimitError, ConnectorTransientError
from agentforge.core.logging import get_logger
from agentforge.core.models import Document
from agentforge.ingestion.checkpoint import IngestionCheckpoint
from agentforge.ingestion.config import SourceConfig
from agentforge.ingestion.connectors.base import FetchedItem, SourceItem
from agentforge.ingestion.hashing import Deduplicator, content_hash, document_id_for
from agentforge.ingestion.manifest import IngestionManifest, ManifestEntry
from agentforge.ingestion.registry import build_connector, parser_for
from agentforge.ingestion.report import IngestionReport
from agentforge.ingestion.retry import retry_async

logger = get_logger(__name__)

_RETRYABLE = (ConnectorTransientError, ConnectorRateLimitError, httpx.TransportError)
_MAX_CONCURRENT_FETCHES = 4


class IngestionPipeline:
    def __init__(self, config: SourceConfig, *, settings: Settings) -> None:
        self._config = config
        self._settings = settings
        self._connector = build_connector(config, settings=settings)
        self._raw_dir = settings.data_dir / "raw" / config.name
        self._processed_dir = settings.data_dir / "processed" / config.name
        self._manifest_path = self._processed_dir / "manifest.json"
        self._checkpoint_path = self._processed_dir / "checkpoint.json"
        self._documents_path = self._processed_dir / "documents.jsonl"
        self._reports_dir = self._processed_dir / "reports"

    async def run(self) -> IngestionReport:
        started_at = datetime.now(UTC)
        manifest = IngestionManifest.load(self._manifest_path, self._config.name)
        checkpoint = IngestionCheckpoint.load(self._checkpoint_path, self._config.name)

        dedup = Deduplicator()
        for entry in manifest.entries.values():
            dedup.check(entry.content_hash, entry.document_id)

        stats = {
            "fetched": 0,
            "parsed": 0,
            "skipped_unchanged": 0,
            "deduplicated": 0,
            "failed": 0,
            "bytes": 0,
        }
        errors: list[str] = []
        documents: list[Document] = []
        semaphore = asyncio.Semaphore(_MAX_CONCURRENT_FETCHES)

        try:
            all_items = await retry_async(
                self._connector.list_items, policy=self._config.retry_policy, retryable=_RETRYABLE
            )
        except (ConnectorError, httpx.TransportError) as exc:
            finished_at = datetime.now(UTC)
            checkpoint.last_run_at = finished_at
            checkpoint.last_status = "failed"
            checkpoint.save(self._checkpoint_path)
            report = IngestionReport(
                source_name=self._config.name,
                started_at=started_at,
                finished_at=finished_at,
                duration_seconds=(finished_at - started_at).total_seconds(),
                items_discovered=0,
                items_fetched=0,
                items_parsed=0,
                items_skipped_unchanged=0,
                items_deduplicated=0,
                items_failed=0,
                items_missing_upstream=0,
                bytes_downloaded=0,
                documents_path=str(self._documents_path),
                errors=[f"list_items failed: {exc}"],
            )
            self._save_report(report)
            logger.error("ingestion_list_failed", source=self._config.name, error=str(exc))
            return report

        missing_upstream = manifest.missing_upstream({item.relative_path for item in all_items})
        items = all_items[: self._config.max_items]

        async def process(item: SourceItem) -> None:
            async with semaphore:
                if manifest.matches_change_token(item.relative_path, item.change_token):
                    stats["skipped_unchanged"] += 1
                    return

                async def _fetch() -> FetchedItem:
                    return await self._connector.fetch_item(item)

                try:
                    fetched = await retry_async(
                        _fetch, policy=self._config.retry_policy, retryable=_RETRYABLE
                    )
                except (ConnectorError, httpx.TransportError) as exc:
                    stats["failed"] += 1
                    errors.append(f"{item.relative_path}: fetch failed: {exc}")
                    logger.warning(
                        "ingestion_fetch_failed",
                        source=self._config.name,
                        path=item.relative_path,
                        error=str(exc),
                    )
                    return

                stats["fetched"] += 1
                stats["bytes"] += len(fetched.content)
                digest = content_hash(fetched.content)

                if manifest.matches_content_hash(item.relative_path, digest):
                    stats["skipped_unchanged"] += 1
                    manifest.update(
                        ManifestEntry(
                            relative_path=item.relative_path,
                            content_hash=digest,
                            change_token=item.change_token,
                            revision=item.revision,
                            document_id=document_id_for(self._config.name, item.relative_path),
                            document_type=manifest.entries[item.relative_path].document_type,
                            last_seen_at=datetime.now(UTC),
                        )
                    )
                    return

                try:
                    parser = parser_for(item.relative_path)
                    document = parser.parse(fetched, source_type=self._config.connector_type)
                except Exception as exc:  # a parser bug or malformed document — never silent
                    stats["failed"] += 1
                    errors.append(f"{item.relative_path}: parse failed: {exc}")
                    logger.warning(
                        "ingestion_parse_failed",
                        source=self._config.name,
                        path=item.relative_path,
                        error=str(exc),
                    )
                    return

                dup_of = dedup.check(digest, document.document_id)
                if dup_of is not None:
                    stats["deduplicated"] += 1
                    logger.info(
                        "ingestion_duplicate",
                        source=self._config.name,
                        path=item.relative_path,
                        duplicate_of=dup_of,
                    )

                stats["parsed"] += 1
                documents.append(document)
                manifest.update(
                    ManifestEntry(
                        relative_path=item.relative_path,
                        content_hash=digest,
                        change_token=item.change_token,
                        revision=item.revision,
                        document_id=document.document_id,
                        document_type=document.metadata.document_type,
                        last_seen_at=datetime.now(UTC),
                    )
                )

                raw_path = self._raw_dir / item.relative_path
                raw_path.parent.mkdir(parents=True, exist_ok=True)
                await asyncio.to_thread(raw_path.write_bytes, fetched.content)

        await asyncio.gather(*(process(item) for item in items))

        if documents:
            self._processed_dir.mkdir(parents=True, exist_ok=True)
            with self._documents_path.open("a", encoding="utf-8") as handle:
                for document in documents:
                    handle.write(document.model_dump_json() + "\n")

        manifest.save(self._manifest_path)

        finished_at = datetime.now(UTC)
        checkpoint.last_run_at = finished_at
        checkpoint.last_status = "success" if not errors else "partial"
        checkpoint.save(self._checkpoint_path)

        report = IngestionReport(
            source_name=self._config.name,
            started_at=started_at,
            finished_at=finished_at,
            duration_seconds=(finished_at - started_at).total_seconds(),
            items_discovered=len(all_items),
            items_fetched=stats["fetched"],
            items_parsed=stats["parsed"],
            items_skipped_unchanged=stats["skipped_unchanged"],
            items_deduplicated=stats["deduplicated"],
            items_failed=stats["failed"],
            items_missing_upstream=len(missing_upstream),
            bytes_downloaded=stats["bytes"],
            documents_path=str(self._documents_path),
            errors=errors,
        )
        self._save_report(report)
        logger.info(
            "ingestion_run_complete",
            source=self._config.name,
            discovered=report.items_discovered,
            parsed=report.items_parsed,
            skipped_unchanged=report.items_skipped_unchanged,
            deduplicated=report.items_deduplicated,
            failed=report.items_failed,
            duration_seconds=round(report.duration_seconds, 3),
        )
        return report

    def _save_report(self, report: IngestionReport) -> None:
        timestamp = report.finished_at.strftime("%Y%m%dT%H%M%S%fZ")
        report.save(self._reports_dir / f"{timestamp}.json")

    @property
    def documents_path(self) -> Path:
        return self._documents_path

    @property
    def manifest_path(self) -> Path:
        return self._manifest_path

    @property
    def reports_dir(self) -> Path:
        return self._reports_dir

    async def aclose(self) -> None:
        aclose = getattr(self._connector, "aclose", None)
        if aclose is not None:
            await aclose()
