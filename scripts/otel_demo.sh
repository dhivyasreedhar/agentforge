#!/usr/bin/env bash
# Stand up / tear down the real OpenTelemetry Demo (Phase 5), pinned to a specific
# upstream revision — see docs/OTEL_DEMO.md for why this tag and this exact compose
# invocation. This script never forks or modifies the upstream repo: it shallow-
# clones the pinned tag into .otel-demo/ (gitignored) if not already present, then
# runs the upstream's own docker-compose files unmodified.
set -euo pipefail

DEMO_TAG="3.1.0"
DEMO_REPO="https://github.com/open-telemetry/opentelemetry-demo.git"
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
CHECKOUT_DIR="${REPO_ROOT}/.otel-demo"
PORT_PINS="${REPO_ROOT}/scripts/otel-demo-port-pins.yml"

usage() {
  echo "usage: $(basename "$0") {up|down|status}" >&2
  exit 1
}

ensure_checkout() {
  if [ ! -d "${CHECKOUT_DIR}/.git" ]; then
    echo "Cloning open-telemetry/opentelemetry-demo@${DEMO_TAG} into ${CHECKOUT_DIR}..."
    git clone --depth 1 --branch "${DEMO_TAG}" "${DEMO_REPO}" "${CHECKOUT_DIR}"
  fi
}

case "${1:-}" in
  up)
    ensure_checkout
    cd "${CHECKOUT_DIR}"
    docker compose -f compose.yaml -f compose.observability.yaml -f "${PORT_PINS}" up -d
    echo "OTel Demo is starting. Frontend: http://localhost:8080  Jaeger (via frontend-proxy): http://localhost:8080/jaeger/ui  Prometheus: http://localhost:9090  Grafana: http://localhost:3000  flagd-ui: http://localhost:4000"
    ;;
  down)
    if [ -d "${CHECKOUT_DIR}/.git" ]; then
      cd "${CHECKOUT_DIR}"
      docker compose -f compose.yaml -f compose.observability.yaml -f "${PORT_PINS}" down
    else
      echo "No checkout found at ${CHECKOUT_DIR} — nothing to tear down."
    fi
    ;;
  status)
    if [ -d "${CHECKOUT_DIR}/.git" ]; then
      cd "${CHECKOUT_DIR}"
      docker compose -f compose.yaml -f compose.observability.yaml -f "${PORT_PINS}" ps
    else
      echo "No checkout found at ${CHECKOUT_DIR}."
    fi
    ;;
  *)
    usage
    ;;
esac
