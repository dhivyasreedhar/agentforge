"""`/v1/data-sources` — the ingestion pipeline's config + manifests/reports, and
triggering a real (re-)ingest run in the background. Thin wrappers over
`ingestion.config.load_ingestion_config`, `ingestion.manifest.IngestionManifest`,
`ingestion.report.IngestionReport`, and `ingestion.pipeline.IngestionPipeline` —
the same objects `cli.py`'s `ingest list-sources`/`run`/`stats` commands use.
"""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException

from agentforge.api.auth import require_api_key
from agentforge.core.config import Settings, get_settings
from agentforge.core.errors import ConfigurationError
from agentforge.core.logging import get_logger
from agentforge.ingestion.config import IngestionConfig, load_ingestion_config
from agentforge.ingestion.manifest import IngestionManifest
from agentforge.ingestion.pipeline import IngestionPipeline
from agentforge.ingestion.report import IngestionReport

logger = get_logger(__name__)

DEFAULT_INGESTION_CONFIG = Path("configs/ingestion/sources.yaml")

router = APIRouter(
    prefix="/data-sources", tags=["data-sources"], dependencies=[Depends(require_api_key)]
)


def _load_config() -> IngestionConfig:
    try:
        return load_ingestion_config(DEFAULT_INGESTION_CONFIG)
    except ConfigurationError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@router.get("")
def list_data_sources() -> list[dict[str, object]]:
    config = _load_config()
    return [
        {
            "name": source.name,
            "connector_type": source.connector_type,
            "license": source.license,
            "max_items": source.max_items,
            "description": source.description,
        }
        for source in config.sources
    ]


@router.get("/{name}/stats")
def get_data_source_stats(
    name: str, settings: Settings = Depends(get_settings)
) -> dict[str, object]:
    config = _load_config()
    try:
        source = config.get(name)
    except ConfigurationError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    processed_dir = settings.data_dir / "processed" / source.name
    manifest = IngestionManifest.load(processed_dir / "manifest.json", source.name)
    latest_report = IngestionReport.load_latest(processed_dir / "reports")
    all_reports = IngestionReport.load_all(processed_dir / "reports")

    by_type: dict[str, int] = {}
    for entry in manifest.entries.values():
        by_type[entry.document_type] = by_type.get(entry.document_type, 0) + 1

    return {
        "source": source.name,
        "documents_in_manifest": len(manifest.entries),
        "documents_by_type": by_type,
        "total_runs_recorded": len(all_reports),
        "latest_report": latest_report.model_dump(mode="json") if latest_report else None,
    }


async def _run_ingest_in_background(name: str, *, settings: Settings) -> None:
    config = _load_config()
    try:
        source = config.get(name)
    except ConfigurationError:
        logger.exception("ingest_background_run_unknown_source", source_name=name)
        return
    pipeline = IngestionPipeline(source, settings=settings)
    try:
        report = await pipeline.run()
        logger.info(
            "ingest_background_run_completed",
            source_name=name,
            items_failed=report.items_failed,
        )
    except Exception:
        logger.exception("ingest_background_run_failed", source_name=name)
    finally:
        await pipeline.aclose()


@router.post("/{name}/ingest", status_code=202)
def trigger_ingest(
    name: str, background_tasks: BackgroundTasks, settings: Settings = Depends(get_settings)
) -> dict[str, object]:
    config = _load_config()
    try:
        config.get(name)
    except ConfigurationError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    background_tasks.add_task(_run_ingest_in_background, name, settings=settings)
    return {"source": name, "status": "started"}
