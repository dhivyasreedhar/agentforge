from __future__ import annotations

import pytest

from agentforge.evaluation.calibration import brier_score, reliability_bins


def test_brier_score_is_zero_for_perfect_calibration() -> None:
    pairs = [(1.0, True), (0.0, False), (1.0, True), (0.0, False)]
    assert brier_score(pairs) == 0.0


def test_brier_score_is_point_two_five_for_constant_half_guess_on_balanced_set() -> None:
    pairs = [(0.5, True), (0.5, False)]
    assert brier_score(pairs) == pytest.approx(0.25)


def test_brier_score_requires_at_least_one_pair() -> None:
    with pytest.raises(ValueError, match="at least one"):
        brier_score([])


def test_reliability_bins_reports_empty_bins_as_none_not_zero() -> None:
    bins = reliability_bins([(0.95, True)], num_bins=10)
    assert len(bins) == 10
    populated = [b for b in bins if b.count > 0]
    assert len(populated) == 1
    assert populated[0].mean_confidence == pytest.approx(0.95)
    assert populated[0].empirical_accuracy == 1.0
    empty = [b for b in bins if b.count == 0]
    assert all(b.mean_confidence is None and b.empirical_accuracy is None for b in empty)


def test_reliability_bins_last_bin_is_closed_on_both_ends() -> None:
    bins = reliability_bins([(1.0, True)], num_bins=10)
    last_bin = bins[-1]
    assert last_bin.lower == pytest.approx(0.9)
    assert last_bin.upper == 1.0
    assert last_bin.count == 1


def test_reliability_bins_rejects_non_positive_num_bins() -> None:
    with pytest.raises(ValueError, match="positive"):
        reliability_bins([(0.5, True)], num_bins=0)
