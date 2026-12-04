"""`StructuredVerifier` — asks a `ModelProvider` whether the evidence gathered so far
actually satisfies the goal, returning `(sufficient, confidence, summary)` per the
`Verifier` protocol. `summary` is a concise rationale a user or an event log can show
directly; it is never raw chain-of-thought, matching every other decision-summary
field the agent engine emits.
"""

from __future__ import annotations

from typing import Any

from agentforge.core.errors import StructuredOutputValidationError
from agentforge.core.models import (
    CompletionMessage,
    CompletionRequest,
    EvidenceReference,
    StructuredOutputSpec,
)
from agentforge.core.protocols import ModelProvider

_VERIFICATION_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "sufficient": {"type": "boolean"},
        "confidence": {"type": "number", "minimum": 0.0, "maximum": 1.0},
        "summary": {"type": "string"},
    },
    "required": ["sufficient", "confidence", "summary"],
}

_SYSTEM_PROMPT = (
    "You are a verification assistant for an autonomous investigation agent. Given a "
    "goal and the evidence gathered so far, decide whether the evidence is sufficient "
    "to answer the goal with confidence. Be skeptical of gaps, contradictions, or "
    "evidence that doesn't actually address the goal. Return `sufficient` (true only "
    "if no further investigation is needed), a `confidence` score between 0 and 1, "
    "and a concise one- or two-sentence `summary` of your rationale — never your raw "
    "step-by-step reasoning."
)


class StructuredVerifier:
    def __init__(self, *, model: ModelProvider, model_id: str) -> None:
        self._model = model
        self._model_id = model_id

    async def verify(self, goal: str, evidence: list[EvidenceReference]) -> tuple[bool, float, str]:
        evidence_block = (
            "\n".join(f"- [{e.citation}] {e.content[:500]}" for e in evidence)
            or "(no evidence gathered)"
        )
        request = CompletionRequest(
            messages=[
                CompletionMessage(role="system", content=_SYSTEM_PROMPT),
                CompletionMessage(
                    role="user", content=f"Goal: {goal}\n\nEvidence:\n{evidence_block}"
                ),
            ],
            model_id=self._model_id,
            response_format=StructuredOutputSpec(json_schema=_VERIFICATION_SCHEMA),
        )
        response = await self._model.complete(request)
        if response.structured_output is None:
            raise StructuredOutputValidationError(
                "the verifier model did not return structured output"
            )

        output = response.structured_output
        sufficient = output.get("sufficient")
        confidence = output.get("confidence")
        summary = output.get("summary")
        if not isinstance(sufficient, bool):
            raise StructuredOutputValidationError(
                f"the verifier model returned a non-boolean `sufficient`: {output!r}"
            )
        if not isinstance(confidence, int | float):
            raise StructuredOutputValidationError(
                f"the verifier model returned a non-numeric `confidence`: {output!r}"
            )
        if not isinstance(summary, str) or not summary:
            raise StructuredOutputValidationError(
                f"the verifier model returned an empty `summary`: {output!r}"
            )

        return sufficient, max(0.0, min(1.0, float(confidence))), summary
