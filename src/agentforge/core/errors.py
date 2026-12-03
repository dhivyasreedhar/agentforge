"""Exception hierarchy. See docs/ARCHITECTURE.md Section 2 and Section 7 for the
recovery policy each category maps to — this module defines the hierarchy only; recovery
policy lives with the subsystem that catches each error, once that subsystem exists.
"""

from __future__ import annotations


class AgentForgeError(Exception):
    """Base class for every exception raised intentionally by AgentForge code."""


class ModelProviderError(AgentForgeError):
    """A model provider call failed."""


class RateLimitError(ModelProviderError):
    """A model provider rejected a call due to rate limiting, or a client-side
    bounded-retry policy gave up on repeated rate limiting.
    """

    def __init__(self, message: str, *, retry_after_seconds: float | None = None) -> None:
        super().__init__(message)
        self.retry_after_seconds = retry_after_seconds


class ContextLengthExceededError(ModelProviderError):
    """A prompt exceeded a model's context window — raised either by the Model
    Gateway's own pre-flight estimate (see `models/token_counting.py`) before ever
    calling the provider, or because the provider itself rejected the call.
    """


class ModelCapabilityError(ModelProviderError):
    """A request asked for a capability (tool calling, structured output) that the
    target model's registered `ModelCapabilities` says it doesn't support.
    """


class ModelNotFoundError(ModelProviderError):
    """`model_id` is not in the model capability registry."""


class AllRoutesExhaustedError(ModelProviderError):
    """Every model_id in a `RoutingPolicy`'s fallback chain failed."""


class StructuredOutputValidationError(ModelProviderError):
    """A model's structured-output response did not validate against the requested
    JSON Schema.
    """


class ToolExecutionError(AgentForgeError):
    """A tool call failed."""


class ToolTimeoutError(ToolExecutionError):
    """A tool call did not complete within its allotted time."""


class ToolValidationError(ToolExecutionError):
    """A tool call's arguments or result did not match its declared JSON Schema."""


class ToolPermissionError(ToolExecutionError):
    """A tool call was rejected by permission enforcement (wrong level, disallowed
    network access, host not on the allow-list).
    """


class ToolApprovalRequiredError(ToolExecutionError):
    """A write/admin-level tool call needs human approval and none was given."""


class ToolRateLimitError(ToolExecutionError):
    """A tool call was rejected by rate limiting, either the tool's own upstream
    service or AgentForge's own throttling of it.
    """

    def __init__(self, message: str, *, retry_after_seconds: float | None = None) -> None:
        super().__init__(message)
        self.retry_after_seconds = retry_after_seconds


class ToolNotFoundError(ToolExecutionError):
    """No tool is registered under the requested name."""


class ToolDependencyError(ToolExecutionError):
    """A tool invocation's argument references could not be satisfied."""


class GroundingViolationError(ToolDependencyError):
    """An argument's `$ref` did not resolve to a real, already-recorded prior
    invocation output. This is the anti-fabrication check: a value is only ever
    treated as coming from a previous tool call when it is an explicit `$ref` marker
    that resolves to something that actually happened — never inferred from a literal
    that merely looks like a prior output (e.g. a string shaped like a commit SHA).
    """


class RetrievalError(AgentForgeError):
    """A retrieval step failed."""


class RetrievalTimeoutError(RetrievalError):
    """A retrieval call did not complete within its configured timeout."""


class PlanningError(AgentForgeError):
    """The planner could not produce or revise a valid plan."""


class BudgetExhaustedError(AgentForgeError):
    """The run's budget was exhausted. Terminal — never retried."""


class PersistenceError(AgentForgeError):
    """A read or write to the system of record failed. Never silently swallowed."""


class MemoryWriteRejectedError(AgentForgeError):
    """A semantic/procedural memory write was rejected by `MemoryWritePolicy` — the
    candidate record's `confidence` was below threshold, or it carried no
    `source_refs`. This is the anti-fabrication boundary for persistent memory: a
    model's bare, ungrounded assertion is never silently promoted to a long-lived
    fact (see `agentforge.memory.write_policy`).
    """


class IncidentReportRejectedError(AgentForgeError):
    """A `generate_incident_report` call was rejected because it carried no
    `observations` or no `affected_services` — the anti-fabrication boundary for
    incident reports: a root-cause narrative with zero supporting evidence is never
    silently accepted (see `agentforge.integrations.otel_demo.incident_report`).
    """


class FaultInjectionError(AgentForgeError):
    """`FaultInjector.activate` wrote a flag variant but flagd never reported that
    variant live within its confirmation timeout — the fault cannot be assumed
    active, so the investigation it would otherwise gate must not proceed (see
    `agentforge.scenarios.fault_injector`).
    """


class ConfigurationError(AgentForgeError):
    """Application configuration is missing or invalid."""


class IngestionError(AgentForgeError):
    """Base class for ingestion-pipeline failures. A separate hierarchy from the
    agent-execution errors above — ingestion and agent execution are different
    domains with different recovery policies.
    """


class ConnectorError(IngestionError):
    """A source connector failed to list or fetch content."""


class ConnectorTransientError(ConnectorError):
    """A connector failure judged likely transient (a 5xx response, a network
    blip during a git fetch) — the one ConnectorError subtype the pipeline's
    retry policy actually retries. Deliberately distinct from the plain
    `ConnectorError` raised for non-transient problems (decode failures, bad
    config), so retrying a 404 or a malformed response is never attempted by
    accident via broad exception-subclass matching.
    """


class ConnectorAuthError(ConnectorError):
    """A source connector was rejected for lacking (or having invalid) credentials."""


class ConnectorRateLimitError(ConnectorError):
    """A source connector was rate-limited by the upstream service."""

    def __init__(self, message: str, *, retry_after_seconds: float | None = None) -> None:
        super().__init__(message)
        self.retry_after_seconds = retry_after_seconds


class ConnectorNotFoundError(ConnectorError):
    """The requested source item does not exist (e.g. a 404 from an API, or a
    missing local path).
    """


class DocumentParsingError(IngestionError):
    """A fetched item could not be parsed into a Document."""


class ChunkingError(AgentForgeError):
    """Base class for chunking-subsystem failures. Deliberately small — chunking
    is deterministic local processing of already-ingested content, with none of
    ingestion's network-shaped failure modes (no retries, no rate limits).
    """


class UnsupportedDocumentTypeError(ChunkingError):
    """No configured chunker (including fallbacks) can handle this document."""
