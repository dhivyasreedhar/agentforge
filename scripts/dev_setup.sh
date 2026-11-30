#!/usr/bin/env bash
# One-time local dev environment bootstrap: installs dependencies (pinned to
# Python 3.12 via uv) and the pre-commit hooks.
set -euo pipefail

cd "$(dirname "$0")/.."

uv sync
uv run pre-commit install

echo "Done. Try: uv run agentforge version"
