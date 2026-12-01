from __future__ import annotations

from decimal import Decimal

from agentforge.core.models import ModelCapabilities, TokenUsage
from agentforge.models.pricing import cost_for


def _capabilities(**overrides: object) -> ModelCapabilities:
    defaults: dict[str, object] = {
        "model_id": "m",
        "provider_name": "openai",
        "deployment_type": "hosted_api",
        "context_window_tokens": 1000,
        "supports_tool_calling": False,
        "supports_structured_output": False,
        "supports_streaming": False,
        "input_price_per_1k_tokens": Decimal("1.00"),
        "output_price_per_1k_tokens": Decimal("2.00"),
    }
    defaults.update(overrides)
    return ModelCapabilities.model_validate(defaults)


def test_cost_combines_input_and_output_pricing() -> None:
    usage = TokenUsage(prompt_tokens=1000, completion_tokens=500)
    cost = cost_for(usage, _capabilities())
    assert cost.amount_usd == Decimal("2.00")  # 1.00 (input) + 1.00 (500/1000 * 2.00)


def test_cost_is_zero_when_no_pricing_configured() -> None:
    usage = TokenUsage(prompt_tokens=1000, completion_tokens=500)
    capabilities = _capabilities(
        deployment_type="local", input_price_per_1k_tokens=None, output_price_per_1k_tokens=None
    )
    cost = cost_for(usage, capabilities)
    assert cost.amount_usd == Decimal(0)


def test_cost_amount_is_tagged_with_the_model_id() -> None:
    cost = cost_for(TokenUsage(prompt_tokens=1, completion_tokens=1), _capabilities(model_id="x"))
    assert cost.model_id == "x"
