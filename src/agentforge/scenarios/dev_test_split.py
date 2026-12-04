"""Explicit, fixed dev/held-out-test split of the 5 golden scenarios — adaptive
budget-aware execution's `HeuristicAdaptivePolicy` thresholds and
`LearnedRoutingPolicy`'s training only ever see dev-split traces; final
policy-comparison numbers are computed on the test split, per
`docs/RESEARCH_PLAN.md`'s instruction to keep benchmark test outcomes separate
from policy calibration/training. No category appears in both splits. Never
expanded beyond these 5 scenarios without a documented decision (confirmed with
the user at planning time) — a 2-scenario held-out test set is a very small
sample; confidence intervals on it will be wide, and that is reported as-is in
`docs/RESEARCH_RESULTS.md` rather than hidden.
"""

from __future__ import annotations

DEV_SCENARIO_IDS: list[str] = [
    "failed-requests-cart-failure",
    "resource-pressure-ad-high-cpu",
    "dependency-failure-payment-unreachable",
]

TEST_SCENARIO_IDS: list[str] = [
    "latency-image-slow-load",
    "configuration-error-product-catalog-failure",
]
