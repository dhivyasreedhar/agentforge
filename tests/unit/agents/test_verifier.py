from __future__ import annotations

from decimal import Decimal

import pytest

from agentforge.agents.verifier import StructuredVerifier
from agentforge.core.errors import StructuredOutputValidationError
from agentforge.core.models import CompletionResponse, CostEstimate, EvidenceReference, TokenUsage
from tests.fakes import FakeModelProvider


def _response(structured_output: dict[str, object] | None) -> CompletionResponse:
    return CompletionResponse(
        text="",
        structured_output=structured_output,
        finish_reason="stop",
        usage=TokenUsage(prompt_tokens=10, completion_tokens=5),
        cost=CostEstimate(amount_usd=Decimal("0.001"), model_id="fake-model"),
        latency_seconds=0.01,
        model_id="fake-model",
        provider_name="fake",
    )


def _evidence() -> list[EvidenceReference]:
    return [
        EvidenceReference(
            evidence_id="e1",
            source_step_id="s1",
            source_kind="tool_result",
            content="the root cause is a null pointer",
            citation="tool:search",
        )
    ]


async def test_verify_returns_sufficient_confidence_and_summary() -> None:
    model = FakeModelProvider(
        responses=[
            _response({"sufficient": True, "confidence": 0.9, "summary": "root cause confirmed"})
        ]
    )
    verifier = StructuredVerifier(model=model, model_id="fake-model")

    sufficient, confidence, summary = await verifier.verify("find the bug", _evidence())

    assert sufficient is True
    assert confidence == 0.9
    assert summary == "root cause confirmed"


async def test_verify_clamps_confidence_into_zero_one_range() -> None:
    model = FakeModelProvider(
        responses=[_response({"sufficient": False, "confidence": 1.7, "summary": "needs more"})]
    )
    verifier = StructuredVerifier(model=model, model_id="fake-model")

    _, confidence, _ = await verifier.verify("find the bug", [])

    assert confidence == 1.0


async def test_verify_raises_when_model_returns_no_structured_output() -> None:
    model = FakeModelProvider(responses=[_response(None)])
    verifier = StructuredVerifier(model=model, model_id="fake-model")

    with pytest.raises(StructuredOutputValidationError):
        await verifier.verify("find the bug", [])


async def test_verify_raises_on_malformed_sufficient_field() -> None:
    model = FakeModelProvider(
        responses=[_response({"sufficient": "yes", "confidence": 0.5, "summary": "x"})]
    )
    verifier = StructuredVerifier(model=model, model_id="fake-model")

    with pytest.raises(StructuredOutputValidationError, match="non-boolean"):
        await verifier.verify("find the bug", [])
