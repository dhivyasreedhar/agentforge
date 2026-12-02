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

## OpenTelemetry Demo: investigation-time telemetry sources (design only)

Status for this section only: **design only**, for the eventual investigation agent
(Phase 4+), not yet implemented. Where a specific implementation detail hasn't actually
been verified by standing the demo up, that is flagged explicitly rather than stated as
fact.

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
| **Feature-flag / fault-injection service** | The demo's built-in service for toggling fault-injection flags on specific services | Source of ground-truth golden incidents for the Evaluation Harness (Phase 10) and the research plan (`RESEARCH_PLAN.md`); exposed to AgentForge only as the eval-mode-only tool described in `ARCHITECTURE.md` Section 8, never available during a normal investigation | Service's existence and general purpose — yes, it's a documented part of the demo. The exact set of fault flags it currently ships — **not enumerated here**, confirmed against the live service when Phase 1/Phase 10 need the list |
| **README / runbook-style docs** | Whatever documentation the demo repo itself ships | Ingested (Phase 3) as general service-context material for retrieval | Existence of *some* repo docs — yes. Content/sufficiency as "runbooks" — **not verified**; if the demo's own docs turn out too thin to be useful retrieval material, that gap gets reported when Phase 3 actually ingests them, not assumed away now |
| **OpenTelemetry semantic conventions** | The public OTel semantic-convention specification (attribute naming standards for traces/metrics/logs) | Reference material only — used to ground what a given trace/metric attribute name means when reasoning over ingested telemetry; not ingested as investigation evidence itself | Public spec, stable and versioned upstream — confirmed by definition; the specific version pinned is a Phase 3 ingestion decision |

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

Every claim in this document about the demo's internals that is marked "not verified"
must be either confirmed or corrected — not silently assumed true — by the time the phase
that depends on it (noted in the table) is actually planned. This document will be
updated in place when that happens, not left to quietly drift out of date.
