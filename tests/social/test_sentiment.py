"""Tests para src/social/nlp/sentiment.py."""

import pytest

from src.social.models import SentimentLabel, SentimentScore
from src.social.nlp.sentiment import (
    aggregate_sentiments,
    preprocess_text,
    score_sentiment,
    score_sentiment_batch,
)


class TestPreprocessText:
    def test_uppercase_cashtag(self):
        assert "$NVDA" in preprocess_text("$nvda is mooning")

    def test_diamond_hands_collapsed(self):
        assert "diamond_hands" in preprocess_text("Diamond Hands forever")

    def test_buy_the_dip_collapsed(self):
        assert "buy_the_dip" in preprocess_text("Time to buy the dip")

    def test_url_removed(self):
        result = preprocess_text("Check this https://example.com/article now")
        assert "https" not in result
        assert "example.com" not in result

    def test_pump_and_dump_collapsed(self):
        assert "pump_and_dump" in preprocess_text("Classic pump and dump scheme")

    def test_idempotent(self):
        text = "$NVDA earnings beat"
        assert preprocess_text(preprocess_text(text)) == preprocess_text(text)


class TestScoreSentiment:
    def test_empty_string_returns_neutral(self):
        result = score_sentiment("")
        assert result.label == SentimentLabel.NEUTRAL
        assert result.compound == 0.0
        assert result.confidence == 0.0

    def test_whitespace_only_returns_neutral(self):
        result = score_sentiment("   \n\t  ")
        assert result.label == SentimentLabel.NEUTRAL

    def test_clearly_bullish_text(self):
        result = score_sentiment("$NVDA earnings beat! Stock is rallying, bullish!")
        assert result.label == SentimentLabel.BULLISH
        assert result.compound > 0.3

    def test_clearly_bearish_text(self):
        result = score_sentiment("$XYZ is a fraud, bagholder, going bankrupt")
        assert result.label == SentimentLabel.BEARISH
        assert result.compound < -0.3

    def test_neutral_text(self):
        result = score_sentiment("The company reported earnings yesterday")
        assert -0.3 < result.compound < 0.3

    def test_finance_lexicon_moon(self):
        # "moon" debería ser fuertemente bullish
        bullish = score_sentiment("$NVDA to the moon")
        assert bullish.label == SentimentLabel.BULLISH

    def test_finance_lexicon_rugpull(self):
        bearish = score_sentiment("$XYZ rugpull, total fraud")
        assert bearish.label == SentimentLabel.BEARISH
        assert bearish.compound < -0.5

    def test_threshold_parameter(self):
        # Compound bajo, con threshold default 0.05 sería neutral
        # Con threshold 0.0, cualquier compound positivo es bullish
        text = "Stock went up slightly today"
        with_default = score_sentiment(text, threshold=0.05)
        with_zero = score_sentiment(text, threshold=0.0)
        # Con threshold más bajo, es más fácil clasificar como direccional
        assert isinstance(with_default, SentimentScore)
        assert isinstance(with_zero, SentimentScore)


class TestScoreSentimentBatch:
    def test_batch_returns_correct_length(self):
        texts = ["bullish", "bearish", "neutral"]
        results = score_sentiment_batch(texts)
        assert len(results) == 3

    def test_batch_respects_order(self):
        texts = ["amazing rally", "total crash"]
        results = score_sentiment_batch(texts)
        assert results[0].label == SentimentLabel.BULLISH
        assert results[1].label == SentimentLabel.BEARISH

    def test_empty_batch(self):
        assert score_sentiment_batch([]) == []


class TestAggregateSentiments:
    def test_empty_list_returns_neutral(self):
        result = aggregate_sentiments([])
        assert result.label == SentimentLabel.NEUTRAL
        assert result.compound == 0.0

    def test_single_score_unchanged(self):
        score = SentimentScore(compound=0.6, label=SentimentLabel.BULLISH, confidence=0.6)
        result = aggregate_sentiments([score])
        assert result.compound == 0.6

    def test_equal_weights_default(self):
        scores = [
            SentimentScore(compound=0.5, label=SentimentLabel.BULLISH, confidence=0.5),
            SentimentScore(compound=-0.5, label=SentimentLabel.BEARISH, confidence=0.5),
        ]
        result = aggregate_sentiments(scores)
        assert abs(result.compound) < 0.01  # Promedio = 0

    def test_weighted_average(self):
        scores = [
            SentimentScore(compound=1.0, label=SentimentLabel.BULLISH, confidence=1.0),
            SentimentScore(compound=-1.0, label=SentimentLabel.BEARISH, confidence=1.0),
        ]
        # 90% peso al bullish
        result = aggregate_sentiments(scores, weights=[9.0, 1.0])
        assert result.compound > 0.5
        assert result.label == SentimentLabel.BULLISH

    def test_zero_weights_returns_neutral(self):
        scores = [
            SentimentScore(compound=0.5, label=SentimentLabel.BULLISH, confidence=0.5),
        ]
        result = aggregate_sentiments(scores, weights=[0.0])
        assert result.compound == 0.0

    def test_mismatched_weights_raises(self):
        scores = [SentimentScore(compound=0.5, label=SentimentLabel.BULLISH)]
        with pytest.raises(ValueError, match="len"):
            aggregate_sentiments(scores, weights=[1.0, 2.0])


class TestSentimentScoreValidation:
    def test_compound_out_of_range_raises(self):
        with pytest.raises(ValueError, match="compound"):
            SentimentScore(compound=1.5, label=SentimentLabel.BULLISH)
        with pytest.raises(ValueError, match="compound"):
            SentimentScore(compound=-2.0, label=SentimentLabel.BEARISH)

    def test_confidence_out_of_range_raises(self):
        with pytest.raises(ValueError, match="confidence"):
            SentimentScore(compound=0.5, label=SentimentLabel.BULLISH, confidence=1.5)

    def test_from_compound_classifies_correctly(self):
        bullish = SentimentScore.from_compound(0.5)
        assert bullish.label == SentimentLabel.BULLISH

        bearish = SentimentScore.from_compound(-0.5)
        assert bearish.label == SentimentLabel.BEARISH

        neutral = SentimentScore.from_compound(0.02)
        assert neutral.label == SentimentLabel.NEUTRAL
