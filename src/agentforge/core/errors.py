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
    """A model provider rejected a call due to rate limiting."""


class ContextLengthExceededError(ModelProviderError):
    """A model provider rejected a call because the prompt exceeded its context window."""


class ToolExecutionError(AgentForgeError):
    """A tool call failed."""


class ToolTimeoutError(ToolExecutionError):
    """A tool call did not complete within its allotted time."""


class RetrievalError(AgentForgeError):
    """A retrieval step failed."""


class PlanningError(AgentForgeError):
    """The planner could not produce or revise a valid plan."""


class BudgetExhaustedError(AgentForgeError):
    """The run's budget was exhausted. Terminal — never retried."""


class PersistenceError(AgentForgeError):
    """A read or write to the system of record failed. Never silently swallowed."""


class ConfigurationError(AgentForgeError):
    """Application configuration is missing or invalid."""
