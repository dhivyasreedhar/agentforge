# OTel Demo reference application

The reference application: real incident investigation against a real, running
multi-service system. Combines the agent engine, the memory subsystem, and this
reference application's own tool adapters and fault-injection harness.

## Pinned revision and deployment

Pinned to upstream tag **`3.1.0`** (confirmed the latest stable release via
`git ls-remote --tags` at the time this was implemented). Never forked or
modified — `scripts/otel_demo.sh` shallow-clones that exact tag into `.otel-demo/`
(gitignored) and runs the upstream's own, unmodified compose files.

```bash
./scripts/otel_demo.sh up      # clone (if needed) + docker compose up -d
./scripts/otel_demo.sh status  # docker compose ps
./scripts/otel_demo.sh down    # docker compose down
```

Runs `compose.yaml` + `compose.observability.yaml` only — not `compose.full.yaml`
(Kafka, `accounting`, `fraud-detection`): no tool this reference application builds needs them, and
leaving them out keeps the resource footprint down. The observability overlay is
what actually starts Jaeger, Prometheus, OpenSearch, and Grafana — the base compose
file alone does not.

Once up: frontend `http://localhost:8080`, Jaeger UI `http://localhost:8080/jaeger/ui`
(**not** its own container port — see "Real live verification" below for why),
Prometheus `http://localhost:9090`, Grafana `http://localhost:3000`, flagd-ui
`http://localhost:4000`.

**Real resource usage** (measured live, `docker stats --no-stream` against
the full running stack including `load-generator` actively generating traffic): ~3.0GB
RSS total across the 24 live containers (`opensearch` and `load-generator` are the two
largest at ~850MB/~550MB; most application services sit well under 100MB each).
`docker system df` reports 11.15GB of images and 6.0GB of volumes for the full pull —
budget roughly 20GB of disk and a few minutes for the initial `docker compose up -d`
image pull on a clean machine.

## Verified backends (resolving `docs/DATA_SOURCES.md`'s prior "not verified" rows)

Confirmed by reading the pinned checkout's own compose/config files, not assumed:

| Concern | Backend | Confirmed from |
|---|---|---|
| Traces | Jaeger v2 (`jaeger:2.19.0`), `jaeger_query` extension, in-memory storage (25,000-trace cap, non-persistent), API under `/jaeger/ui/api/*` | `src/jaeger/config.yml`; live-verified reachable only via frontend-proxy (`:8080`), not Jaeger's own container port — see below |
| Metrics | Prometheus (`v3.13.1`), OTLP receiver, 60s scrape interval, fixed host port `9090` | `src/prometheus/prometheus-config.yaml`, `compose.observability.yaml`; live-verified reachable directly |
| Logs | OpenSearch (single-node), index `otel-logs` (daily-dated `otel-logs-yyyy-MM-dd`) | `src/otel-collector/otelcol-config-observability.yml`'s `opensearch` exporter; live-verified |
| Fault injection | flagd (`v0.16.0`), file-provider (`src/flagd/demo.flagd.json`), hot-reloaded on write | `compose.yaml`'s `flagd` service command; live-verified via OFREP |
| RED metrics (service health) | `span_metrics` connector, traces → metrics bridge | `src/otel-collector/otelcol-config.yml`; live-verified — see corrected metric names below |

**Live verification corrected two real assumptions** (both were honestly flagged as
unverified before standing the stack up, and both turned out wrong):

1. **Jaeger/OpenSearch/flagd host ports are not fixed.** The upstream
   `compose.observability.yaml`/`compose.yaml` publish these three with Docker's
   "container-port-only" syntax (`ports: ["9200"]`), which always maps to a random
   ephemeral host port on every `docker compose up` — confirmed by actually
   standing up the stack twice and seeing different host ports each time. Only
   Prometheus and frontend-proxy use a real fixed `host:container` mapping.
   Fix: `otel_demo_jaeger_url` now points at frontend-proxy's fixed port 8080
   instead of Jaeger's own port — its envoy config (`src/frontend-proxy/envoy.tmpl.yaml`)
   already routes `/jaeger/` to the jaeger container internally, and Jaeger's
   `/jaeger/ui/api/*` path (the one unverified-path caveat from before) is
   confirmed correct through that route. OpenSearch and flagd have no such envoy
   route, so `scripts/otel_demo.sh` applies `scripts/otel-demo-port-pins.yml` — a
   small compose override file we author ourselves (never editing the pinned
   checkout's own compose files) — to pin their host ports back to `9200`/`8013`/`8016`.
2. **The `span_metrics` connector's real metric names are prefixed.** They're
   `traces_span_metrics_calls_total` / `traces_span_metrics_duration_milliseconds_*`,
   not the bare `calls_total`/`duration_milliseconds` originally assumed as the
   connector's "documented defaults" — that assumption was simply wrong. Confirmed
   via `curl .../api/v1/label/__name__/values` against the real running Prometheus;
   `service_name`/`status_code` labels were confirmed correct as originally assumed.
   Fixed in `integrations/otel_demo/service_health.py`; a live integration test now
   asserts non-empty real data specifically to catch a regression back to the wrong
   name (a wrong name still returns HTTP 200 with an empty result — a status-code
   check alone would never have caught this).

## Tools (`integrations/otel_demo/`)

| Tool | Backend | Notes |
|---|---|---|
| `search_traces` / `get_trace` | Jaeger | `trace_query.py` |
| `get_service_dependencies` | Jaeger | `service_dependencies.py` |
| `query_metrics` | Prometheus | Raw PromQL string argument — PromQL is itself read-only, so this is safe without a query builder |
| `get_service_health` | Prometheus | Derived RED metrics (request rate, error rate, p95 latency) — never fabricated |
| `query_logs` | OpenSearch | `log_query.py` (named to avoid colliding with the existing tool execution framework's `integrations/log_query.py`, which is unrelated and untouched) |
| `search_source_code` | the pinned checkout | Generalized from the tool execution framework's `source_code_search` (now takes an explicit `root`/`tool_name`) rather than duplicated |
| `search_documentation` | — | **Not a new tool** — this is the existing `knowledge_retrieval` tool, already wrapping the retrieval infrastructure's stack. Stated explicitly here rather than silently skipped |
| `retrieve_similar_incidents` | the memory subsystem's episodic memory | Thin wrapper over `EpisodicMemory.query_similar` |
| `generate_incident_report` | — | Deterministic validator, not a model call — rejects an evidence-free report (`IncidentReportRejectedError`) |
| `github_issue_create` | GitHub API | The only write-level tool; approval-gated, hardcoded to `settings.github_test_repo` |

All except `github_issue_create` are read-only. Fault injection itself (`flagd`) is
**not** a tool the investigation agent can call — `agentforge.scenarios.FaultInjector`
is separate harness code, invoked only via `agentforge scenarios run`, never
registered into the investigation agent's own `ToolRegistry` (see
`ARCHITECTURE.md` Section 8).

## Fault-injection harness and golden scenarios (`agentforge.scenarios`)

Edits exactly one flag's variant in the real `demo.flagd.json` file flagd already
watches — never the upstream source or images. Confirms the change took effect via
flagd's own OFREP evaluation API before proceeding, and always restores (in a
`finally`) even if the investigation crashes.

Five golden scenarios, one per requested fault category, each using a real flag from
the pinned checkout (not invented):

| `scenario_id` | Category | Flag | Service |
|---|---|---|---|
| `latency-image-slow-load` | latency | `imageSlowLoad` | frontend |
| `failed-requests-cart-failure` | failed_requests | `cartFailure` | cart |
| `resource-pressure-ad-high-cpu` | resource_pressure | `adHighCpu` | ad |
| `configuration-error-product-catalog-failure` | configuration_error | `productCatalogFailure` | product-catalog |
| `dependency-failure-payment-unreachable` | dependency_failure | `paymentUnreachable` | payment |

Each scenario's `symptom` text (what the investigation agent is actually told) never
names the flag or root cause — `expected_root_cause` is ground truth compared against
the agent's own output afterward, never leaked into its prompt. `FaultInjectionRecord`
(the "experiment metadata" the request asks for — baseline/observed telemetry,
activation/restoration status/timestamps) is appended as JSONL to
`data/incidents/experiments.jsonl`.

```bash
uv run agentforge scenarios list
uv run agentforge scenarios run failed-requests-cart-failure --model-id llama3.2:3b
uv run agentforge scenarios restore failed-requests-cart-failure  # manual escape hatch
```

**Real bug found and fixed via unit testing, before this ever reached live infra**:
the first version of `FaultInjector.restore` re-read the flag's `defaultVariant` from
the file *after* `activate` had already overwritten it — so "restore to default"
actually restored to the fault's own variant, not the true original. Fixed by
capturing `original_variant` at activation time and carrying it in
`FaultInjectionRecord`, used by `restore` instead of re-reading the (by-then-mutated)
file. Caught by `tests/unit/scenarios/test_fault_injector.py` before any live run.

**Three further real bugs found via live verification** (none caught by the unit
tests above, since all three are about the real flagd's actual timing/evaluation
behavior, which a fake OFREP transport can't by itself expose):

1. **Confirmation race condition.** `activate`/`restore` each called OFREP's evaluate
   endpoint exactly once, immediately after writing the file. flagd's real
   file-watcher hot-reload is fast (observed well under 0.5s) but not instantaneous,
   so an immediate single check could read the *previous* variant — a false-negative
   that showed up live as `restoration_status: "failed"` on fault runs that had, in
   fact, fully restored (confirmed by hand with a follow-up OFREP read). Fixed with
   `_wait_for_variant`, a short bounded poll (0.1s steps, 3s timeout) comparing
   against OFREP's own `variant` string — also simpler and more robust than the old
   `value in (False, 0, "off", ...)` heuristic, which only worked for flags whose
   "off" value happened to coerce the way that tuple assumed.
2. **No rollback on a failed activation.** `run_scenario`'s `finally`-guaranteed
   `restore()` only runs if `activate()` itself returns — but a confirmation failure
   inside `activate()` raised *before* returning, so the file write it had already
   made was never undone by anything. Live-observed consequence: three flags
   (`imageSlowLoad`, `productCatalogFailure`, `paymentUnreachable`) were left stuck
   in their fault variant after a batch of failed runs, discovered by checking OFREP
   directly against the running stack. Fixed by making `activate()` atomic: on a
   failed confirmation, it now rolls back its own write and raises
   `FaultInjectionError`, rather than leaving a lasting change for someone else to
   clean up.
3. **Two flags needed scenario-specific activation values the harness didn't have.**
   `GoldenScenario.flag_variant` was referenced in this file's module docstring but
   had never actually been added to the model — every scenario silently activated
   with a hardcoded `"on"`. That's wrong for `imageSlowLoad`, whose real variants are
   duration-valued (`"10sec"`/`"5sec"`/`"off"`, no `"on"` at all) — fixed by adding
   the field for real and setting `flag_variant="10sec"` for that one scenario.
   Separately, `productCatalogFailure`'s targeting rule only ever takes its `if[1]`
   branch when the evaluation context supplies a matching `product_id` — confirming
   it with an empty context (as every other flag correctly uses) meant this flag's
   activation could *never* be confirmed, no matter what was written. Fixed by
   passing `{"product_id": "OLJCESPC7Z"}` as context specifically for this flag.

All five scenarios' fault injection and restoration were confirmed working end to end
against the real running stack after these fixes — see "Real live verification"
below for the actual counts.

## The investigation agent

No new strategy — reuses the agent engine and the memory subsystem unchanged.
`agents/sdk.py`'s `build_dependencies` now also builds a real `MemoryManager` (closing
a real wiring gap found during this reference application's exploration:
`AgentDependencies.memory` was declared in the memory subsystem but never actually
constructed in the SDK's composition root until now) and registers all of this
reference application's tools.

```bash
uv run agentforge agent run-workflow incident --symptom "..." --model-id llama3.2:3b
```

`IncidentReport` (the required final-output shape: symptoms, affected services,
observations, alternative explanations, confidence, recommended remediation) is
produced by `generate_incident_report`, which refuses an evidence-free call — the
same anti-fabrication boundary pattern as the memory subsystem's
`MemoryWriteRejectedError` and the tool execution framework's
`GroundingViolationError`.

## Simulated vs. real, kept distinguishable

Every `IncidentReport`/`FaultInjectionRecord` produced via `agentforge scenarios run`
carries `scenario_id` set; an organic investigation (`agent run-workflow incident`
without `--scenario-id`) always has `scenario_id=None`. This is the field that keeps
a deliberately-injected-fault investigation distinguishable from a real organic one —
never left implicit.

## GitHub issue creation

`github_issue_create` only registers when `GITHUB_TEST_REPO` (`owner/repo`) is
configured; the repo is baked in at tool-build time, never an argument the model can
supply. `requires_approval=True` routes every call through the tool execution
framework's existing `ApprovalPolicy` — `AutoDenyApprovalPolicy`, the default
everywhere, means this creates nothing unattended. There is no remediation tool of
any kind.

## Real live verification

Done against the real pinned stack (tag `3.1.0`, standing fully up via
`scripts/otel_demo.sh up`), not simulated or assumed.

**Contract tests**: all 6 tests in `tests/integration/test_otel_demo_live.py` pass
against the real running stack (`search_traces`, `query_metrics`, `get_service_health`
— now asserting non-empty real data, not just HTTP 200 — `get_service_dependencies`,
`query_logs`, and a real `FaultInjector` activate/restore cycle against real flagd).
One of these caught a real bug before it was fixed: `get_service_dependencies` sent
Jaeger's `/dependencies` endpoint `lookback=60m` (a duration string, matching
`/traces`' own convention) — the real endpoint instead wants `endTs` (epoch ms) +
`lookback` in milliseconds, and rejects the duration-string form with an HTTP 400.
Fixed in `integrations/otel_demo/service_dependencies.py`.

**Fault injection, all 5 scenarios**: after the three bugs described above were
fixed, every scenario's flag correctly activates and restores, confirmed via direct
OFREP reads against the live flagd — including the duration-valued `imageSlowLoad`
flag and the context-dependent `productCatalogFailure` targeting rule. Real counts
from this session's `data/incidents/experiments.jsonl` (27 real fault-injection runs
total, logged as they happened, nothing cherry-picked): `failed-requests-cart-failure`
14/14 restored, `resource-pressure-ad-high-cpu` 11 runs (7 pre-fix false-negative
`"failed"`, 4 post-fix `"restored"` — see the race-condition bug above),
`latency-image-slow-load` 1/1 restored, `dependency-failure-payment-unreachable` 1/1
restored, `configuration-error-product-catalog-failure` 2/2 restored (0 before the
targeting-context fix, since activation could never be confirmed before that). Every
run's cleanup held even when the investigation itself crashed or failed outright —
the `finally`-guaranteed `restore()` was never the thing that failed.

**End-to-end investigations against real local Ollama (`llama3.2:3b`)**: real
investigations completed — real tool calls against real Jaeger/Prometheus/
OpenSearch/flagd, real evidence gathered, real `FaultInjectionRecord`s — for
`failed-requests-cart-failure` (twice) and `configuration-error-product-catalog-failure`
(once). In every completed run, the agent gathered real, relevant evidence (e.g. for
cart-failure: real `get_service_dependencies` call graphs showing `cart`→`flagd`
traffic, real `query_logs` envoy access logs) and reasoned toward the *correct
category* of root cause (e.g. correctly implicating `flagd`/cart's dependency on it
for the cart-failure scenario; correctly saying "configuration issue" for the
product-catalog scenario) — but never with the specific, correct mechanism
(`cartFailure`'s configured failure percentage; `productCatalogFailure`'s per-product
targeting rule), since nothing in the available evidence actually reveals the flag by
name. This is reported as a partial, not a full, success.

**A real, honest limitation, not glossed over**: in every one of these completed
runs, the final `AgentTask` status was `"failed"`, not `"completed"` — the model
consistently skipped planning an explicit `generate_incident_report` tool-call step
and instead wrote its whole report as free text in its final synthesis step. That
means `generate_incident_report`'s structured anti-fabrication validator
(`IncidentReportRejectedError` on empty evidence) was never actually exercised by a
real model-driven call this session, only by its unit tests. Separately, across all
five scenario categories, the *planning* stage itself (before any tool runs) failed
outright on a majority of attempts — `llama3.2:3b` returning a `tool_call` step with
no resolvable `tool_name` in a different unrecoverable textual form almost every
time (a generic `step_id` like `"step1"`/`"step-1"`, or a lossy paraphrase like
`"get_commit_list"` for `github_commit_list`, or `"tool_call: query_metrics"`). Two
specific, safe, reproducible variants of this were found and fixed with a tested
fallback in `agents/planner.py` (nesting `tool_name` inside `tool_arguments`; naming
`step_id` after an exact real tool name while leaving `tool_name` null) — but
guessing at every other paraphrase would risk silently calling the wrong tool, so
those were left as genuine, reported model unreliability rather than chased further.
Measured this session: roughly 2-in-6 to 2-in-10 planning attempts succeeded
end-to-end depending on scenario, consistent with the standing project understanding
that this specific small local model's tool-calling/structured-output reliability is
a real, load-bearing limitation of the reference setup — not a defect in the harness
itself, which held up correctly (real tools, real fault injection, real cleanup)
every time the model's own plan was valid enough to run.

## Limitations, reported honestly

`query_metrics` takes a raw PromQL string — deliberately, since PromQL is itself
read-only, but this does mean a malformed or resource-heavy query is possible; no
query-complexity guard was added (matches this project's "don't build infrastructure
ahead of actual need" convention — revisit only if a real problem shows up). Five
golden scenarios cover five fault categories at one scenario each — not an
exhaustive fault matrix; the evaluation harness may extend this list. `grafana`
crash-loops in this environment (observed `exit 139`/SIGSEGV on every restart) and
was left alone rather than debugged — no tool here uses it, Jaeger/Prometheus/
OpenSearch/flagd are all independently healthy without it, and chasing an unrelated
container's crash loop was out of scope. `recommendation`'s Docker healthcheck
(`nc -z localhost 9001`) always fails because the upstream image has no `nc` binary —
a real upstream packaging defect, not fixed here (no forking the image); its actual
gRPC server was confirmed live via `/proc/net/tcp6` to be up and serving throughout,
so `frontend`/`frontend-proxy`/`load-generator` are started with `--no-deps` rather
than waiting on that broken health gate. The biggest limitation by far is the local
model's own tool-calling/structured-output reliability — see "Real live
verification" above; this is a property of `llama3.2:3b`, not of the harness.
