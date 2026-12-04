"""Shared value objects. Pydantic models, matching docs/ARCHITECTURE.md Section 2.

These are the only concrete classes in `core` beyond exceptions — everything else in
`core` is a `Protocol` (see protocols.py). Fields mirror the architecture doc. The
completion/capability models (`CompletionRequest`/`CompletionResponse`/
`ModelCapabilities`/etc.) are real, backing the model inference gateway — their
cost/token/latency contract is needed by every later subsystem built on top of it,
including adaptive budget-aware execution's research contribution.
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, Field, NonNegativeFloat, NonNegativeInt


class TokenUsage(BaseModel):
    """Token counts for a single model call."""

    prompt_tokens: NonNegativeInt
    completion_tokens: NonNegativeInt

    @property
    def total_tokens(self) -> int:
        return self.prompt_tokens + self.completion_tokens


class CostEstimate(BaseModel):
    """The cost of a single model call, in USD."""

    amount_usd: Decimal = Field(ge=0)
    model_id: str


class Budget(BaseModel):
    """A run's resource budget and what has been spent against it so far. Covers all
    four dimensions an agent task's execution budget must respect — steps, elapsed
    time, tokens, and money — not just the three originally sketched.
    """

    total_tokens: NonNegativeInt
    total_usd: Decimal = Field(ge=0)
    total_seconds: NonNegativeFloat
    max_steps: NonNegativeInt
    spent_tokens: NonNegativeInt = 0
    spent_usd: Decimal = Field(default=Decimal(0), ge=0)
    spent_seconds: NonNegativeFloat = 0.0
    spent_steps: NonNegativeInt = 0

    @property
    def remaining_tokens(self) -> int:
        return self.total_tokens - self.spent_tokens

    @property
    def remaining_usd(self) -> Decimal:
        return self.total_usd - self.spent_usd

    @property
    def remaining_seconds(self) -> float:
        return self.total_seconds - self.spent_seconds

    @property
    def remaining_steps(self) -> int:
        return self.max_steps - self.spent_steps

    @property
    def is_exhausted(self) -> bool:
        return (
            self.spent_tokens >= self.total_tokens
            or self.spent_usd >= self.total_usd
            or self.spent_seconds >= self.total_seconds
            or self.spent_steps >= self.max_steps
        )


RetrievalStrategy = Literal[
    "dense",
    "sparse",
    "hybrid_rrf",
    "filtered",
    "reranked",
    "parent_child",
    "query_decomposition",
    "multi_hop",
]


class RetrievalResult(BaseModel):
    """A single piece of evidence returned by retrieval, with full provenance and
    whatever scores the strategy that produced it actually computed. Replaces the
    original design sketch `RetrievedChunk` (never implemented) now that retrieval
    is real — see docs/ROADMAP.md's retrieval infrastructure section and ADR 0001.
    """

    chunk_id: str
    document_id: str
    content: str
    source_location: str
    source_revision: str | None = None
    document_type: DocumentType
    heading_context: list[str] = Field(default_factory=list)
    dense_score: float | None = None
    sparse_score: float | None = None
    fused_score: float | None = None
    rerank_score: float | None = None
    retrieval_rank: NonNegativeInt
    strategy: RetrievalStrategy
    hop: NonNegativeInt = 0
    """0 for the first retrieval hop; >0 for follow-up hops in multi-hop retrieval."""
    parent_chunk_id: str | None = None
    """Set when this result's underlying chunk has a parent (parent-child chunking)."""
    expanded_from_child_id: str | None = None
    """Set by `ParentChildRetriever` when the matched child's *parent* was returned
    instead of the child itself — the child id that actually matched the query.
    """


ToolPermissionLevel = Literal["read_only", "write", "admin"]
NetworkAccessPolicy = Literal["none", "allow_list", "unrestricted"]
ToolSourceKind = Literal["python_function", "rest_api", "openapi", "mcp_server", "database_query"]
ToolErrorCode = Literal[
    "validation",
    "permission_denied",
    "approval_required",
    "not_found",
    "timeout",
    "rate_limited",
    "upstream_error",
    "dependency_violation",
    "internal",
]
ToolExecutionStatus = Literal[
    "success", "failed", "timeout", "retrying", "awaiting_approval", "denied"
]


class ToolPermission(BaseModel):
    """What a tool is allowed to do, and under what human oversight."""

    level: ToolPermissionLevel
    requires_approval: bool = False
    network_access: NetworkAccessPolicy = "none"
    allowed_hosts: list[str] = Field(default_factory=list)


class ToolDefinition(BaseModel):
    """A registered tool's full, typed shape: how to validate calls to it, what it's
    allowed to do, and the execution policy (timeout/retries) it runs under.
    """

    name: str
    description: str
    source_kind: ToolSourceKind
    input_schema: dict[str, Any]
    """A JSON Schema (draft 2020-12), auto-generated from a Python function's
    signature, lifted from an OpenAPI operation, or taken from an MCP tool's
    `inputSchema` — never hand-maintained separately from the thing it describes.
    """
    output_schema: dict[str, Any] | None = None
    permission: ToolPermission
    idempotent: bool = False
    timeout_seconds: float = 30.0
    max_retries: int = 2
    tags: list[str] = Field(default_factory=list)


class ToolInvocation(BaseModel):
    """A single requested call to a registered tool. An argument value is either a
    literal, or an explicit `{"$ref": "invocation:<id>.output.<field path>"}` marker
    naming a prior invocation's output field — the only mechanism by which one tool
    call's output ever feeds another's input. A literal is never silently reinterpreted
    as a reference, however plausible it looks (see `GroundingViolationError`).
    """

    invocation_id: str
    tool_name: str
    arguments: dict[str, Any]
    idempotency_key: str | None = None
    pre_approved: bool = False
    requested_at: datetime


class ToolError(BaseModel):
    """A structured tool failure, carrying enough information for a caller to decide
    whether retrying makes sense.
    """

    code: ToolErrorCode
    message: str
    retryable: bool
    details: dict[str, Any] = Field(default_factory=dict)


class ToolResult(BaseModel):
    """The outcome of a single tool call, including its provenance (which `$ref`
    arguments resolved to which prior invocations) and execution bookkeeping.
    """

    invocation_id: str
    tool_name: str
    ok: bool
    output: dict[str, Any] = Field(default_factory=dict)
    error: ToolError | None = None
    latency_seconds: NonNegativeFloat
    attempt: NonNegativeInt = 1
    idempotent_hit: bool = False
    resolved_refs: dict[str, str] = Field(default_factory=dict)
    """Maps an argument path (e.g. `"repo"`) to the `$ref` string it was resolved
    from, for every argument that was a reference rather than a literal.
    """


class ToolExecutionTrace(BaseModel):
    """An audit record of one invocation attempt. `redacted_arguments` has already
    had secret-shaped values stripped (see `tools.redaction`) before this is ever
    constructed — nothing upstream of this model ever sees unredacted secrets logged.
    """

    invocation_id: str
    tool_name: str
    status: ToolExecutionStatus
    started_at: datetime
    finished_at: datetime | None = None
    attempt: NonNegativeInt
    redacted_arguments: dict[str, Any]
    error: ToolError | None = None


AgentStrategy = Literal["react", "plan_and_execute", "planner_executor_verifier"]
PlanStepStatus = Literal[
    "pending", "ready", "running", "done", "failed", "skipped", "awaiting_approval"
]
PlanStepKind = Literal["tool_call", "model_call"]
AgentRunStatus = Literal[
    "running", "awaiting_approval", "done", "failed", "budget_exhausted", "cancelled"
]
EvidenceSourceKind = Literal["tool_result", "retrieval_result"]


class StepDependency(BaseModel):
    """An explicit DAG edge: `step_id` cannot start until `depends_on_step_id` is
    `done`. Edges are listed separately from `ExecutionPlan.steps` rather than as a
    `depends_on` field on each step, so the plan's graph structure is a first-class,
    independently-validatable object (cycle detection, dependency-existence checks)
    rather than scattered across node fields.
    """

    step_id: str
    depends_on_step_id: str


class PlanStep(BaseModel):
    """A single node in an `ExecutionPlan`'s DAG. `description` is the only required
    explanation of what this step does and why — a concise, human-readable summary,
    never a dumped model chain-of-thought.
    """

    step_id: str
    description: str
    kind: PlanStepKind
    tool_name: str | None = None
    tool_arguments: dict[str, Any] | None = None
    """May contain the tool execution framework's `{"$ref":
    "step:<id>.output.<path>"}` markers pointing at a prior step's real recorded
    output — see `agents/grounding.py`. A literal value is never silently
    reinterpreted as a reference, the same anti-fabrication guarantee the tool
    execution framework's own tool `$ref`s give.
    """
    status: PlanStepStatus = "pending"


class ExecutionPlan(BaseModel):
    """A directed acyclic graph of `PlanStep`s, edges given by `dependencies` —
    produced by a `Planner` and revised in place (`version` incremented) on replan.
    Carries its own `goal` so a plan is self-contained: a `Planner.replan` call, a
    `Verifier`, and an event/UI rendering all need "what is this plan for," not just
    "what are its steps."
    """

    plan_id: str
    goal: str
    steps: list[PlanStep] = Field(default_factory=list)
    dependencies: list[StepDependency] = Field(default_factory=list)
    version: NonNegativeInt = 1


class EvidenceReference(BaseModel):
    """A single piece of evidence gathered during execution, with explicit
    provenance back to the step that produced it — content a `Verifier` reasons
    over, never an unverified model claim.
    """

    evidence_id: str
    source_step_id: str
    source_kind: EvidenceSourceKind
    content: str
    citation: str


class AgentTask(BaseModel):
    """A user-submitted goal for the agent to pursue — the entry point for every
    execution strategy.
    """

    task_id: str
    goal: str
    strategy: AgentStrategy
    budget: Budget
    model_id: str
    max_replan_rounds: NonNegativeInt = 3
    """Bounded recovery: how many replan rounds `planner_executor_verifier` (and the
    single failure-triggered replan `plan_and_execute` allows) may use — separate
    from a tool's own per-call retry budget (the tool execution framework's
    `ToolDefinition.max_retries`).
    """
    created_at: datetime


class AgentState(BaseModel):
    """The full resumable state of one `AgentTask` run — what gets checkpointed and
    what a resume reads back (ARCHITECTURE.md Section 6's dual event-log + state-
    snapshot design; `ExecutionEvent`s are the event log, this is the snapshot).

    Carries `strategy`/`model_id`/`max_replan_rounds`/`created_at` — the rest of
    `AgentTask`'s fields, beyond `goal` (on `plan.goal`) and `budget` (here) — so a
    fresh orchestrator process holding nothing but a `task_id` and a `CheckpointStore`
    can reconstruct the full original `AgentTask` and actually resume. Without these,
    "resumable" would secretly depend on the caller still holding the original
    in-memory `AgentTask`, which a real crash-and-restart cannot assume.
    """

    task_id: str
    status: AgentRunStatus
    plan: ExecutionPlan
    budget: Budget
    strategy: AgentStrategy
    model_id: str
    max_replan_rounds: NonNegativeInt = 3
    created_at: datetime
    evidence: list[EvidenceReference] = Field(default_factory=list)
    step_results: dict[str, dict[str, Any]] = Field(default_factory=dict)
    """`step_id` -> that step's raw output, the grounding source for later steps'
    `$ref`s (see `PlanStep.tool_arguments`).
    """
    replan_rounds_used: NonNegativeInt = 0
    updated_at: datetime


ExecutionEventType = Literal[
    "task_started",
    "plan_created",
    "plan_revised",
    "step_started",
    "step_succeeded",
    "step_failed",
    "step_awaiting_approval",
    "approval_granted",
    "approval_denied",
    "verification_completed",
    "budget_exhausted",
    "early_stop",
    "task_completed",
    "task_failed",
    "task_cancelled",
]


class ExecutionEvent(BaseModel):
    """A single structured execution event — suitable for observability streaming
    and frontend visualization. `summary` is always a concise, human-readable
    sentence, never a model's raw internal chain-of-thought.
    """

    event_id: str
    task_id: str
    event_type: ExecutionEventType
    occurred_at: datetime
    step_id: str | None = None
    summary: str
    data: dict[str, Any] = Field(default_factory=dict)


class ExecutionResult(BaseModel):
    """The final, user-facing outcome of an `AgentTask` run."""

    task_id: str
    status: AgentRunStatus
    summary: str
    evidence: list[EvidenceReference] = Field(default_factory=list)
    gaps: list[str] = Field(default_factory=list)
    """Every failed/skipped step or budget shortfall, named explicitly — the
    architectural enforcement of "never let a model fill in missing evidence"
    (`ARCHITECTURE.md` Section 7): gaps are always visible here, never silently
    dropped from the result.
    """
    budget_spent: Budget


class ModelToolCall(BaseModel):
    """A single tool invocation a model requested, normalized across providers."""

    id: str
    name: str
    arguments: dict[str, Any]


class CompletionMessage(BaseModel):
    """A single message in a model call's prompt."""

    role: Literal["system", "user", "assistant", "tool"]
    content: str
    tool_call_id: str | None = None
    """Set on a `"tool"`-role message: which prior `ModelToolCall.id` this is the
    result for.
    """
    tool_calls: list[ModelToolCall] | None = None
    """Set on an `"assistant"`-role message that requested tool calls, so a later
    turn can replay the full conversation (required by Anthropic's content-block
    format and useful for audit on every provider).
    """


class ModelToolSpec(BaseModel):
    """A tool description passed to a model so it can choose to call it. Deliberately
    decoupled from `tools.ToolDefinition` — `core` must never depend on a subpackage.
    Building one from a registered `ToolDefinition` is integration glue that belongs
    to the agent engine, which wires the tool registry into an agent loop; it is
    not this module's job.
    """

    name: str
    description: str
    parameters: dict[str, Any]
    """A JSON Schema object describing the tool's arguments."""


ToolChoiceMode = Literal["auto", "none", "required"]
FinishReason = Literal["stop", "tool_calls", "length", "content_filter"]
DeploymentType = Literal["hosted_api", "local"]


class StructuredOutputSpec(BaseModel):
    """Requests that a completion's text be replaced by JSON conforming to
    `json_schema`.
    """

    name: str = "response"
    json_schema: dict[str, Any]
    strict: bool = True


class CompletionRequest(BaseModel):
    """A request to a ModelProvider."""

    messages: list[CompletionMessage]
    model_id: str
    max_tokens: NonNegativeInt | None = None
    temperature: float | None = None
    tools: list[ModelToolSpec] = Field(default_factory=list)
    tool_choice: ToolChoiceMode = "auto"
    response_format: StructuredOutputSpec | None = None


class CompletionResponse(BaseModel):
    """A ModelProvider's response. Usage, cost, and latency are required on every
    response, not optional — see protocols.py's ModelProvider docstring for why.
    `cost` is a zero placeholder on a bare adapter call; only `ModelGateway` computes
    a real cost, from the capability registry's configurable pricing (see
    `models/pricing.py`) — calling an adapter directly bypasses cost accounting.
    """

    text: str
    tool_calls: list[ModelToolCall] = Field(default_factory=list)
    structured_output: dict[str, Any] | None = None
    finish_reason: FinishReason
    usage: TokenUsage
    cost: CostEstimate
    latency_seconds: NonNegativeFloat
    model_id: str
    provider_name: str
    provider_metadata: dict[str, Any] = Field(default_factory=dict)
    """Opaque, provider-specific extra telemetry (e.g. Ollama's `timings` object) —
    never part of the portable contract other code should rely on.
    """


class CompletionChunk(BaseModel):
    """A single streamed piece of a completion."""

    delta_text: str = ""
    tool_call_deltas: list[ModelToolCall] = Field(default_factory=list)
    finish_reason: FinishReason | None = None
    usage: TokenUsage | None = None
    """Populated only on the final chunk, and only when the provider reports it."""


class ModelCapabilities(BaseModel):
    """What a registered model_id actually supports, and what it costs — the model
    capability registry's record shape (see `models/capability_registry.py`). Backed
    by config (`configs/models/registry.yaml`), never hardcoded in adapter code.
    """

    model_id: str
    provider_name: str
    deployment_type: DeploymentType
    context_window_tokens: NonNegativeInt
    max_output_tokens: NonNegativeInt | None = None
    supports_tool_calling: bool
    supports_structured_output: bool
    supports_streaming: bool
    input_price_per_1k_tokens: Decimal | None = None
    """None for a local model — there is no per-token hosted price; see
    `docs/MODEL_COMPARISON.md` for how local inference cost is reported instead
    (hardware + throughput, not a dollar figure).
    """
    output_price_per_1k_tokens: Decimal | None = None


class RoutingPolicy(BaseModel):
    """A simple, configurable fallback chain — explicitly not the adaptive, learned
    router that is adaptive budget-aware execution's research contribution.
    `model_ids` are tried in order; the first one that completes successfully wins.
    """

    name: str
    model_ids: list[str]


MemoryKind = Literal["working", "session", "episodic", "semantic", "procedural"]
MemoryRecordStatus = Literal["active", "superseded", "expired", "deleted"]


class MemoryRecord(BaseModel):
    """A single persisted memory record, uniform across all five memory kinds
    (`MemoryKind`) — kind-specific behavior (scoring, dedup, expiration, write
    validation) is layered on top in `agentforge.memory`, not baked into this shape,
    the same way `agents/budget.py` layers policy on top of the plain `Budget` model.

    `task_id`/`session_id`/`tenant_id` are the isolation axes: a query is only ever
    scoped by the caller's own task/session/tenant, never leaking across them (see
    `MemoryStore` in protocols.py). `source_refs` is this model's provenance trail —
    e.g. `"step:s1"`, `"tool:search"` — the same anti-fabrication posture the agent
    engine's `EvidenceReference` takes: a semantic/procedural record with no
    `source_refs` is rejected by `MemoryWritePolicy` before it is ever written (see
    `agentforge.memory.write_policy`), so a model's bare, ungrounded assertion is
    never silently promoted to a persistent fact.
    """

    record_id: str
    kind: MemoryKind
    task_id: str | None = None
    session_id: str | None = None
    tenant_id: str | None = None
    content: str
    metadata: dict[str, Any] = Field(default_factory=dict)
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)
    source_refs: list[str] = Field(default_factory=list)
    status: MemoryRecordStatus = "active"
    version: NonNegativeInt = 1
    supersedes_record_id: str | None = None
    """Set when this record was written to replace a contradicted prior record —
    the prior record is marked `superseded`, not deleted, so the contradiction's
    history stays inspectable rather than silently overwritten.
    """
    created_at: datetime
    updated_at: datetime
    expires_at: datetime | None = None


class MemoryQuery(BaseModel):
    """A query against a `MemoryStore`. `text`, when set, requests similarity
    ranking (only meaningful for kinds with an embedding — semantic/episodic/
    procedural); otherwise `query()` returns plain filtered matches.
    """

    kind: MemoryKind | None = None
    task_id: str | None = None
    session_id: str | None = None
    tenant_id: str | None = None
    text: str | None = None
    k: NonNegativeInt = 10
    min_confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    include_expired: bool = False


class StepBudget(BaseModel):
    """What a BudgetController allocates to a single plan node."""

    model_tier: str
    retrieval_k: NonNegativeInt
    use_rerank: bool
    use_multi_hop: bool
    max_tokens: NonNegativeInt


FaultCategory = Literal[
    "latency",
    "failed_requests",
    "resource_pressure",
    "configuration_error",
    "dependency_failure",
]


class GoldenScenario(BaseModel):
    """A ground-truth evaluation scenario, manufactured via fault injection.
    See docs/RESEARCH_PLAN.md, docs/DATA_SOURCES.md, and docs/OTEL_DEMO.md.
    """

    scenario_id: str
    category: FaultCategory
    injected_fault: str
    flag_variant: str = "on"
    """The variant `FaultInjector.activate` writes for `injected_fault` — not
    always literally `"on"`: live verification against the OTel Demo reference
    application found at least one real flag (`imageSlowLoad`) whose variants are
    duration-valued (`"10sec"`/`"5sec"`/`"off"`), with no `"on"` variant at all.
    `flagd`'s own `defaultVariant` is
    always `"off"` for every flag used here — that's what `FaultInjector.restore`
    reverts to, a separate thing from this field.
    """
    expected_service: str
    expected_root_cause: str
    root_cause_keywords: list[str] = Field(default_factory=list)
    """The evaluation harness's `RootCauseKeywordMatch` metric scoring vocabulary: explicit,
    human-authored terms that should appear in a *correct* report's observations or
    remediation. Stated directly here rather than parsed out of
    `expected_root_cause` with NLP — deterministic scoring needs ground truth that
    is asserted, not inferred, the same posture this project already takes
    everywhere else (e.g. `flag_variant` above).
    """
    symptom: str
    """What an operator would observe, phrased without naming the injected fault or
    root cause — the actual goal text handed to a blind investigation (see
    `agents.workflows.build_incident_investigation_task`). Keeping this separate
    from `expected_root_cause` is what keeps the investigation honest: the
    ground truth is never leaked into the agent's own prompt.
    """


class IncidentReport(BaseModel):
    """The required shape of an investigation's final output: every field
    is evidence-backed, never a bare model assertion. `generate_incident_report`
    (the tool that constructs this) rejects a call with no `observations` or no
    `affected_services` via `IncidentReportRejectedError` — see
    `agentforge.integrations.otel_demo.incident_report`.
    """

    symptoms: list[str]
    affected_services: list[str]
    observations: list[str]
    """Each entry is expected to carry its own citation back to a tool result,
    same spirit as `EvidenceReference.citation` — a free-floating claim with no
    citation is still accepted at the type level (this model doesn't parse
    citation syntax) but the investigation workflow's goal text directs the agent
    to always include one.
    """
    alternative_explanations: list[str] = Field(default_factory=list)
    confidence: float = Field(ge=0.0, le=1.0)
    recommended_remediation: str
    scenario_id: str | None = None
    """Set only when this report investigates a deliberately injected
    `GoldenScenario` fault — `None` for an organic, non-simulated investigation.
    This is the field that keeps simulated scenarios and real observed telemetry
    distinguishable (see docs/OTEL_DEMO.md).
    """
    generated_at: datetime


class MetricResult(BaseModel):
    """The score an EvaluationMetric assigns to a run against a GoldenScenario."""

    metric_name: str
    value: float
    passed: bool | None = None


class ScoringContext(BaseModel):
    """Everything the evaluation harness's `EvaluationMetric` needs about one
    completed run — `EvaluationMetric.score`'s original design sketch took just
    `ExecutionResult`, which turns out too narrow once actually implemented (same
    lesson `MemoryStore` and `BudgetController` each already taught about their
    own original design sketches): accuracy scoring needs the structured `IncidentReport`
    (not part of `ExecutionResult` — it's a tool-call output specific to the
    incident-investigation workflow, not every workflow), and latency needs the
    real event timestamps, not an estimate.
    """

    result: ExecutionResult
    events: list[ExecutionEvent] = Field(default_factory=list)
    report: IncidentReport | None = None
    """`None` when the run never produced one — e.g. it failed or hit budget
    exhaustion before `generate_incident_report` was called, or the task wasn't an
    incident investigation at all.
    """


DocumentType = Literal["markdown", "html", "source_code", "log_dataset", "tabular", "text"]
SourceType = Literal["local_directory", "git_repository", "github_api"]


class DocumentMetadata(BaseModel):
    """Everything about where a Document came from and how it got here. Every field
    the ingestion pipeline's original request named explicitly is here: original
    source URL/path,
    source revision, content hash, ingestion timestamp, document type, and
    source-specific metadata (`extra`).
    """

    source_name: str
    source_type: SourceType
    source_uri: str
    """The document's original location: a local filesystem path, a
    `git@`/`https://` repo URL + relative path, or a GitHub API contents URL —
    always resolvable back to where this content actually came from.
    """
    source_revision: str | None = None
    """A git commit SHA when known; None for connectors with no natural revision
    concept (e.g. a plain local directory with no git history).
    """
    content_hash: str
    """sha256 of the raw bytes, hex-encoded. The basis for deduplication and for
    incremental sync's unchanged/changed detection (see `ingestion/manifest.py`).
    """
    ingested_at: datetime
    document_type: DocumentType
    title: str | None = None
    language: str | None = None
    """Natural language (for docs) or programming language (for source code), when
    detected; None when not applicable or not detected.
    """
    extra: dict[str, Any] = Field(default_factory=dict)
    """Connector/parser-specific metadata that doesn't earn its own field: e.g.
    frontmatter for markdown, line/byte counts for logs, CSV column names for
    tabular files.
    """


class Document(BaseModel):
    """A single normalized, ingested unit of content."""

    document_id: str
    """Deterministic: derived from (source_name, relative path) — stable across
    re-ingestion runs so the same logical document always gets the same id.
    """
    metadata: DocumentMetadata
    content: str
    byte_size: NonNegativeInt


ChunkingStrategy = Literal[
    "fixed_token",
    "recursive",
    "heading_aware",
    "ast_code",
    "heuristic_code",
    "parent_child",
]


class ChunkMetadata(BaseModel):
    """Everything about where a Chunk came from and how it relates to its parent
    document and (for hierarchical strategies) its parent chunk. Mirrors
    `DocumentMetadata`'s shape deliberately.
    """

    parent_document_id: str
    source_location: str
    """The parent document's source URI/path plus a locator within it — a line
    range (`#L12-L34`) or a heading anchor — so a chunk's origin is always
    traceable back to an exact spot, not just "somewhere in this document."
    """
    source_revision: str | None = None
    """Copied from the parent document's `DocumentMetadata.source_revision`."""
    heading_context: list[str] = Field(default_factory=list)
    """A breadcrumb: markdown/HTML heading titles leading to this chunk's
    section, or a code symbol's qualified name (e.g. `["CartService", "add_item"]`)
    for AST/heuristic code chunking. Empty for strategies with no natural
    structural context (e.g. plain fixed-token chunking of a log file).
    """
    token_count: NonNegativeInt
    chunk_index: NonNegativeInt
    """Position of this chunk within its parent document, under the strategy
    that produced it (chunk indices are not comparable across strategies).
    """
    content_hash: str
    parent_chunk_id: str | None = None
    """Set only by hierarchical strategies (`parent_child`) for child chunks;
    None for every top-level/non-hierarchical chunk. This *is* the parent-child
    relationship — a chunk's children are found by grouping on this field, no
    separate child-id list is maintained.
    """
    strategy: ChunkingStrategy
    document_type: DocumentType


class Chunk(BaseModel):
    """A single retrieval-sized unit of content produced from a `Document`."""

    chunk_id: str
    """Deterministic: derived from (parent_document_id, strategy, chunk_index) —
    stable across re-runs of the same strategy against unchanged content.
    """
    metadata: ChunkMetadata
    content: str
