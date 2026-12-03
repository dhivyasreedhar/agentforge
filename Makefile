.PHONY: install lint format typecheck test check run cli compose-up compose-down precommit-install otel-demo-up otel-demo-down otel-demo-status

install:
	uv sync

lint:
	uv run ruff check .

format:
	uv run ruff format .

format-check:
	uv run ruff format --check .

typecheck:
	uv run mypy src

test:
	uv run pytest

check: lint format-check typecheck test

run:
	uv run uvicorn agentforge.api.app:app --host 0.0.0.0 --port 8000 --reload

cli:
	uv run agentforge $(ARGS)

precommit-install:
	uv run pre-commit install

compose-up:
	docker compose --profile infra up -d

compose-down:
	docker compose --profile infra down

otel-demo-up:
	./scripts/otel_demo.sh up

otel-demo-down:
	./scripts/otel_demo.sh down

otel-demo-status:
	./scripts/otel_demo.sh status
