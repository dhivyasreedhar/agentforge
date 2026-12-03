"""The FastAPI application. Phase 0 scope: `GET /` and `GET /health` (unauthenticated
— no caller existed yet). Phase 12 adds a versioned, API-key-authenticated `/v1/*`
surface (see `api/auth.py`, `api/v1/*`) covering agent tasks, retrieval, data
sources, memory, tools, benchmarks, evaluations, and models — built for the new
Phase 12 dashboard. `/` and `/health` stay open, matching their pre-Phase-12
behavior exactly.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Response
from fastapi.middleware.cors import CORSMiddleware
from qdrant_client import AsyncQdrantClient

from agentforge import __version__
from agentforge.api.v1 import agent_tasks, benchmarks, data_sources, evaluations, memory, models
from agentforge.api.v1 import retrieval as retrieval_router
from agentforge.api.v1 import tools as tools_router
from agentforge.core.config import Settings, get_settings
from agentforge.core.health import check_health
from agentforge.core.logging import configure_logging, get_logger
from agentforge.retrieval.factory import build_retrieval_stack

logger = get_logger(__name__)


@asynccontextmanager
async def _lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    qdrant_client: AsyncQdrantClient | None = None
    if settings.qdrant_url is not None:
        qdrant_client = AsyncQdrantClient(url=str(settings.qdrant_url))
        app.state.retrieval_stack = build_retrieval_stack(client=qdrant_client)
    else:
        app.state.retrieval_stack = None
    try:
        yield
    finally:
        if qdrant_client is not None:
            await qdrant_client.close()


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings)

    app = FastAPI(title="AgentForge", version=__version__, lifespan=_lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_allow_origins,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.get("/")
    def root() -> dict[str, str]:
        return {"name": "agentforge", "version": __version__, "env": settings.app_env}

    @app.get("/health")
    def health(response: Response) -> dict[str, object]:
        report = check_health(settings)
        if report.status != "ok":
            response.status_code = 503
        logger.info("health_check", status=report.status)
        return report.model_dump()

    app.include_router(agent_tasks.router, prefix="/v1")
    app.include_router(retrieval_router.router, prefix="/v1")
    app.include_router(data_sources.router, prefix="/v1")
    app.include_router(memory.router, prefix="/v1")
    app.include_router(tools_router.router, prefix="/v1")
    app.include_router(benchmarks.router, prefix="/v1")
    app.include_router(evaluations.router, prefix="/v1")
    app.include_router(models.router, prefix="/v1")

    return app


app = create_app()
