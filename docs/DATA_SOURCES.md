# Data Sources

This document names every data source AgentForge draws on, where it comes from, what role
it plays, and — for anything not yet verified by actually touching the live source — says
so explicitly rather than stating it as fact. Two groups of sources: the five ingestion
sources Phase 1 actually ingests from (below), and the OpenTelemetry Demo's own telemetry
surfaces that the eventual investigation agent queries directly (still design-only,
further down).

## Phase 1: Ingestion Pipeline Sources

Every row below was verified for real this phase — license, repository size, and
structure checked via the GitHub API and raw file fetches before any connector was
written or any byte downloaded, per the "verify before downloading or redistributing"
requirement. Full reproduction instructions are in `README.md`; the exact subset
definitions are in `configs/ingestion/sources.yaml`.

| Source | License (verified) | Full repo size | Subset actually ingested | Actually downloaded |
|---|---|---|---|---|
| [open-telemetry/opentelemetry.io](https://github.com/open-telemetry/opentelemetry.io) | CC-BY-4.0 (content license; a separate `LICENSE-CODE` covers the site's code) | 133MB | `content/en/docs/concepts/` via sparse git checkout, capped at 20 files | 20 markdown documents, 4.6MB on disk |
| [open-telemetry/opentelemetry-demo](https://github.com/open-telemetry/opentelemetry-demo) | Apache-2.0 | 62MB | Root docs + `src/email/` (verified live to be a **Ruby** service — not Python, an initial assumption this session corrected after checking the actual file listing) via sparse git checkout | 10 documents (5 markdown + 1 Ruby source file + 1 Dockerfile + 2 text), 884KB on disk |
| [kubernetes/website](https://github.com/kubernetes/website) | CC-BY-4.0 | 579MB | `content/en/docs/concepts/overview/` via sparse git checkout, capped at 20 files | 20 markdown documents, 3.9MB on disk |
| [danluu/post-mortems](https://github.com/danluu/post-mortems) | **None declared** — no LICENSE file. It's a curated list of links to *external* postmortems with short original summaries. Treated as internal-indexing-only in this project: ingested for local use, not redistributed as a standalone copy. | 96KB (single `README.md`) | The one `README.md`, fetched via the GitHub Contents API (no clone needed) | 1 document, 96KB on disk |
| [logpai/loghub](https://github.com/logpai/loghub) | Custom in-repo `LICENSE`: free for research/academic use, conditioned on attributing the repo and citing the loghub paper | 7MB repo (the actual multi-GB-per-dataset log archives are hosted externally on Zenodo and are **not** part of this repo or this ingestion) | The maintainer-shipped `Linux/` "2k" reproducible sample (`Linux_2k.log` + its `_structured.csv`/`_templates.csv` companions + `README.md`) via the GitHub Contents API | 4 documents, 548KB on disk |

**Totals from the actual run this session**: 55 documents, ~11MB on disk across all five
sources (`data/raw/` + `data/processed/`), zero failures, zero fabricated counts — every
number above is read directly from a real `IngestionReport`/manifest produced by running
`agentforge ingest run --all`, not estimated. See `docs/progress-log.md` for the full
run log including timings and the incremental-sync (second-run) results.

**Correction made during implementation**: the `opentelemetry-demo` source's config
originally assumed the `email` service was Python and used a literal (non-recursive)
`Dockerfile` glob; both were wrong — checking the live repo showed the service is Ruby,
and the glob needed a `*` prefix to match a nested path. Fixed in
`configs/ingestion/sources.yaml` before the final run; see the progress log entry for
what the first (wrong) run actually produced versus the corrected one.

## OpenTelemetry Demo: investigation-time telemetry sources

Status for this section: **verified as of Phase 5** — standing up the pinned demo
(tag `3.1.0`) and reading its own compose/config files resolved every row this section
previously marked "not verified." See `docs/OTEL_DEMO.md` for the full Phase 5 writeup
(deployment commands, real resource usage, tool-to-backend mapping, golden scenarios).

## Why the OpenTelemetry Demo

It's a realistic, multi-service (microservices) e-commerce application, already
instrumented end-to-end with OpenTelemetry (traces, metrics, and logs), with source code
available, and — critically for building an evaluation set — a built-in feature-flag
service that can inject specific faults into specific services on demand. That combination
(real multi-service complexity + built-in fault injection + an open-source, inspectable
codebase) is why it's the reference app rather than a synthetic or hand-built fixture.

## Sources and their role

| Source | What it is | Role in AgentForge | Verified? |
|---|---|---|---|
| **Service source repository** | The demo's own codebase: per-service source (multiple languages across services), Dockerfiles, and the protobuf/IDL definitions of inter-service boundaries | Ingested (Phase 1) for retrieval; read directly by `search_source_code` (Phase 5) during an investigation | **Verified** — pinned at tag `3.1.0`, ~30 top-level services under `src/`, confirmed via a real shallow clone this phase |
| **Trace backend (Jaeger)** | Distributed traces across the demo's services, as exported by the OpenTelemetry Collector | Queried by `search_traces`/`get_trace`/`get_service_dependencies` (Phase 5) | **Verified** — Jaeger v2 (`quay.io/jaegertracing/jaeger:2.19.0`), `jaeger_query` extension, in-memory trace storage (`MEMORY_MAX_TRACES=25000`, non-persistent), UI/API under `base_path: /jaeger/ui`. Only started by the `compose.observability.yaml` overlay, not the base compose file |
| **Metrics backend (Prometheus)** | Service, infrastructure, and span-derived RED metrics exported by the Collector | Queried by `query_metrics`/`get_service_health` (Phase 5) | **Verified** — Prometheus (`quay.io/prometheus/prometheus:v3.13.1`), OTLP receiver enabled (`--web.enable-otlp-receiver`), 60s scrape interval, also receives the `span_metrics` connector's RED metrics via OTLP |
| **Log backend (OpenSearch)** | Service logs exported by the Collector | Queried by `query_logs` (Phase 5) | **Verified** — previously the one row this document left intentionally open. Confirmed from `otelcol-config-observability.yml`'s `opensearch` exporter: single-node OpenSearch, index `otel-logs`, daily-dated `otel-logs-yyyy-MM-dd` |
| **Feature-flag / fault-injection service (flagd)** | The demo's built-in service for toggling fault-injection flags on specific services | Source of ground-truth golden incidents, built and run by `agentforge.scenarios` (Phase 5) — not a tool the investigation agent can call itself (see `ARCHITECTURE.md` Section 8); Phase 10 scores against these same scenarios | **Verified** — `flagd` (`ghcr.io/open-feature/flagd:v0.16.0`), file-provider (`src/flagd/demo.flagd.json`, hot-reloaded on write), 19 real flags enumerated this phase, 5 used in `agentforge.scenarios.definitions` (one per requested fault category) |
| **README / runbook-style docs** | Whatever documentation the demo repo itself ships | Ingested (Phase 1) as general service-context material for retrieval | Existence of *some* repo docs — yes, confirmed in the Phase 1 ingestion run. Content/sufficiency as "runbooks" was not specifically assessed — not revisited this phase |
| **OpenTelemetry semantic conventions** | The public OTel semantic-convention specification (attribute naming standards for traces/metrics/logs) | Reference material only — used to ground what a given trace/metric attribute name means when reasoning over ingested telemetry; not ingested as investigation evidence itself | Public spec, stable and versioned upstream — confirmed by definition |

## What is explicitly out of scope as a data source

- **Synthetic/hand-authored incidents** are not used as the primary evaluation set — the
  fault-injection service is preferred because it produces faults in a real running system
  rather than a hand-crafted narrative. Hand-authored scenarios may supplement the set
  later if fault-injection coverage turns out too narrow, but that's a Phase 10 decision,
  not assumed here.
- **Any data source outside the OTel Demo's own repo/telemetry/docs** (e.g. unrelated
  production systems, other demo apps) is out of scope for this project as currently
  defined.

## Standing commitment

This document's prior "design only"/"not verified" status for the OTel Demo section was
resolved in Phase 5, per the commitment below — kept here, unchanged, for whatever
Phase 10 or later still leaves open (e.g. runbook-doc sufficiency, above).

Every claim in this document about the demo's internals that is marked "not verified"
must be either confirmed or corrected — not silently assumed true — by the time the phase
that depends on it (noted in the table) is actually planned. This document will be
updated in place when that happens, not left to quietly drift out of date.
