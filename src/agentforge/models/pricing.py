"""The one place a `TokenUsage` turns into a dollar figure. Pricing is configurable
data (`configs/models/registry.yaml`'s `input_price_per_1k_tokens`/
`output_price_per_1k_tokens`), never hardcoded in adapter code — see
`capability_registry.py`.
"""

from __future__ import annotations

from decimal import Decimal

from agentforge.core.models import CostEstimate, ModelCapabilities, TokenUsage

_PER_1K = Decimal(1000)


def cost_for(usage: TokenUsage, capabilities: ModelCapabilities) -> CostEstimate:
    """Zero for a local model with no configured hosted price — real local inference
    cost is hardware/throughput, reported separately (see `docs/MODEL_COMPARISON.md`),
    not invented as a dollar figure here.
    """

    input_price = capabilities.input_price_per_1k_tokens
    output_price = capabilities.output_price_per_1k_tokens
    amount = Decimal(0)
    if input_price is not None:
        amount += (Decimal(usage.prompt_tokens) / _PER_1K) * input_price
    if output_price is not None:
        amount += (Decimal(usage.completion_tokens) / _PER_1K) * output_price
    return CostEstimate(amount_usd=amount, model_id=capabilities.model_id)
