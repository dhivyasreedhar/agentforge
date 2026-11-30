from __future__ import annotations

import pytest

from agentforge.core.errors import (
    AgentForgeError,
    BudgetExhaustedError,
    ConfigurationError,
    ContextLengthExceededError,
    ModelProviderError,
    PersistenceError,
    PlanningError,
    RateLimitError,
    RetrievalError,
    ToolExecutionError,
    ToolTimeoutError,
)


@pytest.mark.parametrize(
    ("exc_type", "expected_base"),
    [
        (ModelProviderError, AgentForgeError),
        (RateLimitError, ModelProviderError),
        (ContextLengthExceededError, ModelProviderError),
        (ToolExecutionError, AgentForgeError),
        (ToolTimeoutError, ToolExecutionError),
        (RetrievalError, AgentForgeError),
        (PlanningError, AgentForgeError),
        (BudgetExhaustedError, AgentForgeError),
        (PersistenceError, AgentForgeError),
        (ConfigurationError, AgentForgeError),
    ],
)
def test_exception_hierarchy(
    exc_type: type[AgentForgeError], expected_base: type[AgentForgeError]
) -> None:
    assert issubclass(exc_type, expected_base)
    assert issubclass(exc_type, AgentForgeError)
    assert issubclass(exc_type, Exception)


def test_exceptions_carry_a_message() -> None:
    with pytest.raises(AgentForgeError, match="budget exhausted"):
        raise BudgetExhaustedError("budget exhausted for run abc123")
