"""The FastAPI application. Phase 0 scope only: `GET /` and `GET /health`."""

from __future__ import annotations

from fastapi import FastAPI, Response

from agentforge import __version__
from agentforge.core.config import get_settings
from agentforge.core.health import check_health
from agentforge.core.logging import configure_logging, get_logger

logger = get_logger(__name__)


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(settings)

    app = FastAPI(title="AgentForge", version=__version__)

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

    return app


app = create_app()
