"""Tests del scorer (lógica de interpolación 0-100)."""

from __future__ import annotations

import math

import pytest

from src.scoring.scorer import (
    aggregate_bargain_score,
    aggregate_dimension,
    score_indicator,
)


class TestScoreIndicatorHigherIsBetter:
    """Earnings Yield (más alto = mejor). excellent=0.15, good=0.10, ok=0.06."""

    def test_at_excellent_returns_100(self):
        assert score_indicator(0.15, 0.15, 0.10, 0.06, "higher_is_better") == 100

    def test_above_excellent_returns_100(self):
        assert score_indicator(0.25, 0.15, 0.10, 0.06, "higher_is_better") == 100

    def test_at_good_returns_66(self):
        assert math.isclose(
            score_indicator(0.10, 0.15, 0.10, 0.06, "higher_is_better"), 66, rel_tol=0.01
        )

    def test_at_ok_returns_33(self):
        assert math.isclose(
            score_indicator(0.06, 0.15, 0.10, 0.06, "higher_is_better"), 33, rel_tol=0.01
        )

    def test_below_ok_returns_less_than_33(self):
        assert score_indicator(0.03, 0.15, 0.10, 0.06, "higher_is_better") < 33

    def test_zero_returns_zero(self):
        assert score_indicator(0, 0.15, 0.10, 0.06, "higher_is_better") == 0

    def test_none_returns_zero(self):
        assert score_indicator(None, 0.15, 0.10, 0.06, "higher_is_better") == 0


class TestScoreIndicatorLowerIsBetter:
    """Acquirer's Multiple (más bajo = mejor). excellent=5, good=8, ok=12."""

    def test_at_excellent_returns_100(self):
        assert score_indicator(5, 5, 8, 12, "lower_is_better") == 100

    def test_below_excellent_returns_100(self):
        assert score_indicator(3, 5, 8, 12, "lower_is_better") == 100

    def test_at_good_returns_66(self):
        assert math.isclose(score_indicator(8, 5, 8, 12, "lower_is_better"), 66, rel_tol=0.01)

    def test_at_ok_returns_33(self):
        assert math.isclose(score_indicator(12, 5, 8, 12, "lower_is_better"), 33, rel_tol=0.01)

    def test_way_above_ok_returns_low(self):
        assert score_indicator(25, 5, 8, 12, "lower_is_better") < 10


class TestScoreIndicatorSweetSpot:
    """Drawdown 52w sweet spot en -35%. near=-20%, far=-10%."""

    def test_at_sweet_returns_100(self):
        assert score_indicator(-0.35, -0.35, -0.20, -0.10, "sweet_spot") == 100

    def test_far_from_sweet_lower(self):
        assert score_indicator(-0.05, -0.35, -0.20, -0.10, "sweet_spot") < 66


class TestAggregateDimension:
    def test_perfect_scores(self):
        scores = {"a": 100, "b": 100, "c": 100}
        weights = {"a": 5, "b": 5, "c": 3}
        result = aggregate_dimension(scores, weights, dimension_max_points=25)
        assert result == 25

    def test_zero_scores(self):
        scores = {"a": 0, "b": 0}
        weights = {"a": 5, "b": 3}
        assert aggregate_dimension(scores, weights, 25) == 0

    def test_weighted_mix(self):
        scores = {"a": 100, "b": 0}
        weights = {"a": 3, "b": 7}
        result = aggregate_dimension(scores, weights, dimension_max_points=10)
        assert math.isclose(result, 3, rel_tol=0.01)


class TestAggregateBargainScore:
    def test_sums_dimensions(self):
        dims = {"d1": 20, "d2": 15, "d3": 10, "d4": 12, "d5": 8, "d6": 5}
        weights = {"d1": 25, "d2": 20, "d3": 15, "d4": 15, "d5": 15, "d6": 10}
        assert aggregate_bargain_score(dims, weights) == 70
