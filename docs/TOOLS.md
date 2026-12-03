# Tool Execution Framework

See `docs/ROADMAP.md` for build history. A reusable, typed, asynchronous engine for
registering and invoking tools of any kind, with permission enforcement, approval for
write operations, idempotency, auditing, and explicit, grounded dependencies between
tool calls. This document covers how to register a new tool, and the honesty caveats
around the "semantic" dependency graph.

## Package layout

```
src/agentforge/tools/            # the generic, tool-agnostic engine
├── schema.py                    # JSON Schema generation for Python-function tools
├── redaction.py                 # strips secret-shaped argument values before tracing
├── invocation_store.py          # in-memory (invocation, result, trace) store
├── approval.py                  # ApprovalPolicy protocol + Auto{Deny,Approve}/CliPrompt
├── dependency_graph.py          # deterministic output→input field compatibility
├── executor.py                  # ToolExecutor: the only place execution logic lives
├── registry.py                  # ToolRegistry: register/get/list/discover
└── adapters/                    # one builder function per ToolSourceKind
    ├── python_function.py
    ├── rest_api.py
    ├── openapi.py
    ├── mcp_server.py
    └── database_query.py

src/agentforge/integrations/     # concrete, pre-registered tools built on the adapters
├── knowledge_retrieval.py       # wraps the retrieval infrastructure's stack
├── github_search.py / github_issues.py / github_commits.py
├── postgres_query.py
├── source_code_search.py
├── log_query.py
└── registry_setup.py            # build_default_registry() — every integration, wired up
```

## Registering a new tool, without touching the execution engine

`ToolExecutor` and `ToolRegistry` never import a specific adapter or integration — they
only know about `ToolDefinition` + a plain handler function
(`Callable[[dict[str, Any]], Awaitable[dict[str, Any]]]`). Adding a tool is exactly two
steps:

**1. Build a `(ToolDefinition, handler)` pair**, using whichever adapter fits:

```python
# A Python function — the schema is derived from the signature, you never write one by hand.
from agentforge.tools.adapters.python_function import build_python_function_tool


async def disk_usage(path: str) -> dict[str, int]: ...


definition, handler = build_python_function_tool(
    disk_usage,
    name="disk_usage",
    description="Reports disk usage for a path.",
    tags=["ops"],
)
```

Or any of the other four adapters — `build_rest_api_tool` (one REST endpoint),
`build_tools_from_openapi` (every GET operation in a spec, one call), `discover_mcp_tools`
(every tool a real MCP server advertises), `build_database_query_tool` (one read-only SQL
template, rejected at build time unless it's a single `SELECT`/`WITH` with no write-shaped
keywords, and enforced again for real via `START TRANSACTION READ ONLY`).

**2. Register it** — either directly:

```python
from agentforge.tools.registry import ToolRegistry

registry = ToolRegistry()
registry.register(definition, handler)
```

or, to make it part of the one shared registry the CLI and everything else uses, add one
line to `integrations/registry_setup.py::build_default_registry`:

```python
registry.register(*build_disk_usage_tool(settings))
```

That's the entire integration surface. `executor.py` has no knowledge of `disk_usage`,
GitHub, Postgres, or anything else — it only ever calls `registered.handler(arguments)`
and validates against `registered.definition`'s schemas.

## CLI

```bash
uv run agentforge tools list                     # every registered tool, as JSON
uv run agentforge tools inspect <name>            # one tool's full definition + schemas
uv run agentforge tools run <name> --args '{...}' [--idempotency-key K] [--approve]
```

## The `$ref` mechanism — explicit, grounded dependencies

A `ToolInvocation.arguments` value is either a literal, or an explicit
`{"$ref": "invocation:<id>.output.<field path>"}` marker naming a prior invocation's
output field (dict keys and list indices both navigable, e.g.
`invocation:list-1.output.commits.0.sha`). This is the **only** way one tool call's
output ever feeds another's input:

- A literal string is *never* silently reinterpreted as a reference, no matter how much
  it looks like one (a plausible commit SHA, an id-shaped string, the literal text
  `"invocation:x.output.y"` typed by a human) — it is passed through exactly as given.
- A `$ref` that doesn't resolve to a real, already-recorded, successful invocation output
  raises `GroundingViolationError` (a `ToolDependencyError`) — the call never runs. This
  is the project's anti-fabrication guarantee: nothing can claim to have "used tool A's
  real output" unless tool A actually ran and actually produced that value.

`ToolExecutor.invoke_many()` takes a batch of invocations, builds a dependency graph from
their `$ref`s (not from the tools' schemas — see below), topologically sorts it into
levels, and runs each level's invocations concurrently via `asyncio.gather` — independent
invocations overlap in time; dependent ones wait for the invocation they reference.

## The tool dependency graph — honestly, what "semantic" means here

`dependency_graph.build_dependency_graph()` looks at every registered tool's
`output_schema` and every other tool's `input_schema` and proposes an edge wherever a
producer's output field and a consumer's input field have the **same JSON type** and
**the same name, or a name on a small fixed alias list** (e.g. `sha`/`commit_sha`/`commit`).

This is explicitly **not** LLM- or embedding-based semantic matching. It is deterministic
structural compatibility — the same honesty convention the project uses elsewhere (see
the retrieval infrastructure's rule-based query decomposition in `docs/RETRIEVAL_ANALYSIS.md`): a real,
useful technique with a real ceiling. It will miss a genuine match between two
differently-named fields that mean the same thing (`repo_name` vs. `repository`, unless
added to the alias list), and it will never *invent* a connection you didn't ask for — the
graph is informational (useful for "what could feed what" discovery), it never
auto-wires a `$ref` into an invocation on its own. Only an explicit `$ref` moves data
between tool calls.

## Permissions, approval, and idempotency

- `ToolPermission.level` (`read_only`/`write`/`admin`) and `network_access`
  (`none`/`allow_list`/`unrestricted`, with `allowed_hosts`) describe what a tool is
  allowed to do; every integration shipped so far is `read_only` with the real host it
  talks to on its `allowed_hosts` list.
- `ToolPermission.requires_approval=True` means the executor calls an `ApprovalPolicy`
  before running the tool, unless the invocation was already `pre_approved`.
  `AutoDenyApprovalPolicy` (the default) denies everything — a write tool simply doesn't
  run unattended. `CliPromptApprovalPolicy` asks a real human on stdin/stdout.
  `AutoApproveApprovalPolicy` exists for tests only.
- `ToolDefinition.idempotent=True` plus a matching `ToolInvocation.idempotency_key`
  across two invocations means the second is served from the in-memory
  `InvocationStore` without re-running the handler — `ToolResult.idempotent_hit` says
  which happened.

## Auditing and secret redaction

Every attempt (including retries) is recorded as a `ToolExecutionTrace` in the
`InvocationStore`, with `redacted_arguments` — secret-shaped keys (anything matching
`token`/`password`/`api[_-]?key`/`authorization`/`credential`/`private[_-]?key`,
case-insensitive, recursively through nested dicts/lists) are replaced with
`"[REDACTED]"` before the trace is ever constructed. No code path logs or traces
unredacted arguments.
