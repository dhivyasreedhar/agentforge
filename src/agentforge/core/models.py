"""Shared value objects. Pydantic models, matching docs/ARCHITECTURE.md Section 2.

These are the only concrete classes in `core` beyond exceptions — everything else in
`core` is a `Protocol` (see protocols.py). Fields mirror the architecture doc. The
completion/capability models (`CompletionRequest`/`CompletionResponse`/
`ModelCapabilities`/etc.) are real as of Phase 3's Model Gateway — their cost/token/
latency contract is needed by every later phase, including the Phase 12 research
contribution.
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
    """A run's resource budget and what has been spent against it so far."""

    total_tokens: NonNegativeInt
    total_usd: Decimal = Field(ge=0)
    total_seconds: NonNegativeFloat
    spent_tokens: NonNegativeInt = 0
    spent_usd: Decimal = Field(default=Decimal(0), ge=0)
    spent_seconds: NonNegativeFloat = 0.0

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
    def is_exhausted(self) -> bool:
        return (
            self.spent_tokens >= self.total_tokens
            or self.spent_usd >= self.total_usd
            or self.spent_seconds >= self.total_seconds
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
    Phase 0 design sketch `RetrievedChunk` (never implemented) now that retrieval is
    real — see docs/ROADMAP.md Phase 5 and ADR 0001.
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


PlanNodeStatus = Literal["pending", "running", "done", "failed", "skipped"]


class PlanNode(BaseModel):
    """A single node in an investigation's plan DAG."""

    node_id: str
    goal: str
    depends_on: list[str] = Field(default_factory=list)
    status: PlanNodeStatus = "pending"


class Plan(BaseModel):
    """An investigation plan: a DAG of PlanNodes, edges given by depends_on."""

    nodes: list[PlanNode] = Field(default_factory=list)


RunStatus = Literal["running", "done", "failed", "budget_exhausted"]


class InvestigationRun(BaseModel):
    """The aggregate root for a single incident investigation. See
    docs/ARCHITECTURE.md Section 6 for the checkpointing strategy this is persisted
    under, once an orchestration subsystem exists to persist it (Phase 1+).
    """

    run_id: str
    status: RunStatus = "running"
    plan: Plan
    budget: Budget
    created_at: datetime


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
    Building one from a registered `ToolDefinition` is integration glue for whichever
    future phase wires the tool registry into an agent loop, not this phase's job.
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
    router that is Phase 12's research contribution. `model_ids` are tried in order;
    the first one that completes successfully wins.
    """

    name: str
    model_ids: list[str]


class SemanticFact(BaseModel):
    """A distilled, long-lived fact written to semantic memory."""

    fact_id: str
    text: str
    source: str
    created_at: datetime


class StepBudget(BaseModel):
    """What a BudgetController allocates to a single plan node."""

    model_tier: str
    retrieval_k: NonNegativeInt
    use_rerank: bool
    use_multi_hop: bool
    max_tokens: NonNegativeInt


class GoldenScenario(BaseModel):
    """A ground-truth evaluation scenario, manufactured via fault injection.
    See docs/RESEARCH_PLAN.md and docs/DATA_SOURCES.md.
    """

    scenario_id: str
    injected_fault: str
    expected_service: str
    expected_root_cause: str


class MetricResult(BaseModel):
    """The score an EvaluationMetric assigns to a run against a GoldenScenario."""

    metric_name: str
    value: float
    passed: bool | None = None


DocumentType = Literal["markdown", "html", "source_code", "log_dataset", "tabular", "text"]
SourceType = Literal["local_directory", "git_repository", "github_api"]


class DocumentMetadata(BaseModel):
    """Everything about where a Document came from and how it got here. Every field
    the user's Phase 1 request named explicitly is here: original source URL/path,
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
