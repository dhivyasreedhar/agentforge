# Pinned base image — bump deliberately, not by floating on a tag like "slim".
FROM python:3.12.7-slim-bookworm

# Pinned uv version, installed via its official static binary (no extra package manager).
COPY --from=ghcr.io/astral-sh/uv:0.5.4 /uv /uvx /usr/local/bin/

WORKDIR /app

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    PYTHONUNBUFFERED=1

COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

COPY src ./src
COPY README.md ./
RUN uv sync --frozen --no-dev

ENV PATH="/app/.venv/bin:${PATH}"

EXPOSE 8000

# Phase 0 scope: serves the health/info API only. Investigation endpoints land in
# Phase 1 — see docs/ROADMAP.md.
CMD ["uvicorn", "agentforge.api.app:app", "--host", "0.0.0.0", "--port", "8000"]
