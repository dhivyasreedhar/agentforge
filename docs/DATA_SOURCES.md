# Data Sources

Status: **design only**. This document names every data source the reference application
(autonomous incident investigation) draws on, where it comes from, and what role it plays.
Where a specific implementation detail of the [OpenTelemetry
Demo](https://github.com/open-telemetry/opentelemetry-demo) hasn't actually been verified
by standing the demo up, that is flagged explicitly rather than stated as fact — this
document would otherwise be exactly the kind of place a fabricated detail quietly creeps
in.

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
| **Service source repository** | The demo's own codebase: per-service source (multiple languages across services), Dockerfiles, and the protobuf/IDL definitions of inter-service boundaries | Ingested (Phase 3) for retrieval; read directly by the source-reader tool (Phase 1) during an investigation | Repo existence and general shape — yes (well-known public project). Exact current file layout — **not yet verified**, confirmed when Phase 1 actually checks out the repo |
| **Trace backend (Jaeger)** | Distributed traces across the demo's services, as exported by the OpenTelemetry Collector | Queried by the trace-query tool (Phase 1); historical traces ingested for retrieval (Phase 3) | Jaeger is the demo's documented default trace backend — **treated as confirmed at the design level**, but the exact query API/version used gets pinned when Phase 1 stands up the compose stack, not guessed here |
| **Metrics backend (Prometheus)** | Service and infrastructure metrics exported by the Collector | Queried by the metric-query tool (Phase 1) | Same status as traces: documented default, exact query details pinned at Phase 1 |
| **Log backend** | Service logs exported by the Collector | Queried by the log-query tool (Phase 1); ingested for retrieval (Phase 3) | **Not verified — intentionally left open.** The demo's exact log-storage/query backend is confirmed when the compose stack is actually stood up in Phase 1. This document does not assert a specific product here to avoid stating something about the demo's internals that hasn't been checked |
| **Feature-flag / fault-injection service** | The demo's built-in service for toggling fault-injection flags on specific services | Source of ground-truth golden incidents for the Evaluation Harness (Phase 8) and the research plan (`RESEARCH_PLAN.md`); exposed to AgentForge only as the eval-mode-only tool described in `ARCHITECTURE.md` Section 8, never available during a normal investigation | Service's existence and general purpose — yes, it's a documented part of the demo. The exact set of fault flags it currently ships — **not enumerated here**, confirmed against the live service when Phase 1/Phase 8 need the list |
| **README / runbook-style docs** | Whatever documentation the demo repo itself ships | Ingested (Phase 3) as general service-context material for retrieval | Existence of *some* repo docs — yes. Content/sufficiency as "runbooks" — **not verified**; if the demo's own docs turn out too thin to be useful retrieval material, that gap gets reported when Phase 3 actually ingests them, not assumed away now |
| **OpenTelemetry semantic conventions** | The public OTel semantic-convention specification (attribute naming standards for traces/metrics/logs) | Reference material only — used to ground what a given trace/metric attribute name means when reasoning over ingested telemetry; not ingested as investigation evidence itself | Public spec, stable and versioned upstream — confirmed by definition; the specific version pinned is a Phase 3 ingestion decision |

## What is explicitly out of scope as a data source

- **Synthetic/hand-authored incidents** are not used as the primary evaluation set — the
  fault-injection service is preferred because it produces faults in a real running system
  rather than a hand-crafted narrative. Hand-authored scenarios may supplement the set
  later if fault-injection coverage turns out too narrow, but that's a Phase 8 decision,
  not assumed here.
- **Any data source outside the OTel Demo's own repo/telemetry/docs** (e.g. unrelated
  production systems, other demo apps) is out of scope for this project as currently
  defined.

## Standing commitment

Every claim in this document about the demo's internals that is marked "not verified"
must be either confirmed or corrected — not silently assumed true — by the time the phase
that depends on it (noted in the table) is actually planned. This document will be
updated in place when that happens, not left to quietly drift out of date.
