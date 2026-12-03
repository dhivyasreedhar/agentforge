"""Policy family 3 — a calibrated routing policy trained on development-split
execution traces (`scenarios.dev_test_split`), per the research design's own
instruction to build this "if sufficient data exists." `MIN_TRAINING_EXAMPLES` is
that check, made explicit rather than silently assumed: given only 5 golden
scenarios total, this threshold is very likely NOT met in practice, and
`sufficient_data` is reported plainly in `docs/RESEARCH_RESULTS.md` either way —
`LearnedRoutingPolicy` degrading to `HeuristicAdaptivePolicy`'s decisions below that
threshold is the expected, honestly-reported outcome, not a bug to route around.

Only the model-tier/retrieval-depth routing decision (`allocate`) is actually
learned here — `should_verify`/`should_stop` delegate to the heuristic fallback
unconditionally, since training a separate classifier for either from the same
small trace count would need far more examples than routing already does; this is a
deliberate scope decision, not an oversight.
"""

from __future__ import annotations

from collections.abc import Sequence

from sklearn.isotonic import IsotonicRegression
from sklearn.linear_model import LogisticRegression

from agentforge.core.models import AgentState, AgentTask, PlanStep, StepBudget, TokenUsage
from agentforge.evaluation.features import StepFeatures, compute_features
from agentforge.evaluation.policies.heuristic import HeuristicAdaptivePolicy
from agentforge.models.capability_registry import ModelCapabilityRegistry

_LOW_SUCCESS_PROBABILITY = 0.5
_HIGH_SUCCESS_PROBABILITY = 0.8


def _feature_vector(features: StepFeatures) -> list[float]:
    """`retrieval_score_spread`'s `None` case gets an explicit presence flag
    (`0.0`/`1.0`) rather than being silently filled with a numeric default — the
    whole point of `StepFeatures` carrying `None` instead of `0.0` was to keep "no
    retrieval evidence yet" distinguishable from "retrieval ran and was unambiguous."
    """
    retrieval_spread = features.retrieval_score_spread
    return [
        float(features.plan_length),
        float(features.tool_dependency_count),
        features.evidence_coverage,
        float(features.prior_tool_failures),
        features.remaining_tokens_fraction,
        features.remaining_usd_fraction,
        features.remaining_seconds_fraction,
        features.remaining_steps_fraction,
        1.0 if retrieval_spread is not None else 0.0,
        retrieval_spread if retrieval_spread is not None else 0.0,
    ]


def _fit(
    examples: Sequence[tuple[StepFeatures, bool]],
) -> tuple[LogisticRegression, IsotonicRegression]:
    inputs = [_feature_vector(features) for features, _ in examples]
    labels = [1 if success else 0 for _, success in examples]
    model = LogisticRegression(max_iter=1000)
    model.fit(inputs, labels)
    raw_scores = model.predict_proba(inputs)[:, 1]
    calibrator = IsotonicRegression(out_of_bounds="clip")
    calibrator.fit(raw_scores, labels)
    return model, calibrator


class LearnedRoutingPolicy:
    MIN_TRAINING_EXAMPLES = 30

    def __init__(
        self,
        registry: ModelCapabilityRegistry,
        training_examples: Sequence[tuple[StepFeatures, bool]],
    ) -> None:
        self._registry = registry
        self._fallback = HeuristicAdaptivePolicy(registry)
        self.sufficient_data = len(training_examples) >= self.MIN_TRAINING_EXAMPLES
        self._model: LogisticRegression | None = None
        self._calibrator: IsotonicRegression | None = None
        if self.sufficient_data:
            self._model, self._calibrator = _fit(training_examples)

    def _predicted_success_probability(self, features: StepFeatures) -> float:
        assert self._model is not None and self._calibrator is not None
        raw = self._model.predict_proba([_feature_vector(features)])[0][1]
        calibrated = self._calibrator.predict([raw])[0]
        return float(calibrated)

    async def allocate(self, task: AgentTask, state: AgentState, step: PlanStep) -> StepBudget:
        if not self.sufficient_data:
            return await self._fallback.allocate(task, state, step)

        features = compute_features(state, step)
        predicted_success = self._predicted_success_probability(features)
        if predicted_success < _LOW_SUCCESS_PROBABILITY:
            tier = "capable"
        elif predicted_success < _HIGH_SUCCESS_PROBABILITY:
            tier = "mid"
        else:
            tier = "cheap"

        retrieval_k, use_rerank, use_multi_hop = 5, False, False
        if features.retrieval_score_spread is not None and features.retrieval_score_spread < 0.1:
            retrieval_k, use_rerank, use_multi_hop = 10, True, True

        max_tokens = {"cheap": 512, "mid": 1024, "capable": 2048}[tier]
        return StepBudget(
            model_tier=self._registry.tier_model_id(tier),
            retrieval_k=retrieval_k,
            use_rerank=use_rerank,
            use_multi_hop=use_multi_hop,
            max_tokens=max_tokens,
        )

    async def record_spend(
        self,
        task_id: str,
        step_id: str,
        usage: TokenUsage,
        cost_usd: float,
        seconds: float,
    ) -> None:
        return None

    async def should_verify(self, task: AgentTask, state: AgentState) -> bool:
        return await self._fallback.should_verify(task, state)

    async def should_stop(self, task: AgentTask, state: AgentState) -> tuple[bool, str]:
        return await self._fallback.should_stop(task, state)
