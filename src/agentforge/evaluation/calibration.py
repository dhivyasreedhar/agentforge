"""Calibration diagnostics for `Verifier.verify`'s self-reported `confidence` —
`docs/RESEARCH_PLAN.md` explicitly warns against trusting this as a calibrated
probability without validation; these two functions are that validation, run once
real `(confidence, actual_correct)` pairs exist from logged execution traces.
"""

from __future__ import annotations

from dataclasses import dataclass


def brier_score(pairs: list[tuple[float, bool]]) -> float:
    """Mean squared error between each reported `confidence` and the actual binary
    outcome — `0.0` is perfect calibration, `0.25` is what a constant `0.5` guess
    gets on a balanced set, `1.0` is confidently wrong every time.
    """
    if not pairs:
        raise ValueError("brier_score requires at least one (confidence, outcome) pair")
    return sum((confidence - float(outcome)) ** 2 for confidence, outcome in pairs) / len(pairs)


@dataclass(frozen=True)
class ReliabilityBin:
    lower: float
    upper: float
    count: int
    mean_confidence: float | None
    empirical_accuracy: float | None
    """`None` for both fields when `count == 0` — a bin with no data reports as
    missing, never as a misleading `0.0`.
    """


def reliability_bins(
    pairs: list[tuple[float, bool]], *, num_bins: int = 10
) -> list[ReliabilityBin]:
    """Buckets `confidence` into `num_bins` equal-width `[lower, upper)` ranges (the
    last bin closed on both ends) and compares each bin's mean reported confidence
    against its actual empirical accuracy — a perfectly calibrated model has
    `mean_confidence == empirical_accuracy` in every bin with any data.
    """
    if num_bins <= 0:
        raise ValueError("num_bins must be positive")
    width = 1.0 / num_bins
    bins: list[ReliabilityBin] = []
    for i in range(num_bins):
        lower = i * width
        upper = 1.0 if i == num_bins - 1 else (i + 1) * width
        in_bin = [
            (confidence, outcome)
            for confidence, outcome in pairs
            if lower <= confidence < upper or (i == num_bins - 1 and confidence == upper)
        ]
        if not in_bin:
            bins.append(ReliabilityBin(lower, upper, 0, None, None))
            continue
        mean_confidence = sum(c for c, _ in in_bin) / len(in_bin)
        empirical_accuracy = sum(1 for _, outcome in in_bin if outcome) / len(in_bin)
        bins.append(ReliabilityBin(lower, upper, len(in_bin), mean_confidence, empirical_accuracy))
    return bins
