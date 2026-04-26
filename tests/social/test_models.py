"""Tests para src/social/models.py."""

from datetime import datetime, timezone

import pytest

from src.social.models import (
    CuratedAccount,
    Mention,
    MentionSource,
    SentimentLabel,
    SentimentScore,
)


class TestSentimentScore:
    def test_valid_construction(self):
        s = SentimentScore(compound=0.5, label=SentimentLabel.BULLISH, confidence=0.5)
        assert s.compound == 0.5
        assert s.label == SentimentLabel.BULLISH

    def test_compound_validation(self):
        with pytest.raises(ValueError):
            SentimentScore(compound=2.0, label=SentimentLabel.BULLISH)
        with pytest.raises(ValueError):
            SentimentScore(compound=-1.5, label=SentimentLabel.BEARISH)

    def test_confidence_validation(self):
        with pytest.raises(ValueError):
            SentimentScore(compound=0.5, label=SentimentLabel.BULLISH, confidence=2.0)

    def test_immutable(self):
        s = SentimentScore(compound=0.5, label=SentimentLabel.BULLISH)
        with pytest.raises(Exception):  # frozen=True → FrozenInstanceError
            s.compound = 0.8

    def test_from_compound_factory(self):
        bullish = SentimentScore.from_compound(0.5)
        assert bullish.label == SentimentLabel.BULLISH

        bearish = SentimentScore.from_compound(-0.6)
        assert bearish.label == SentimentLabel.BEARISH

        neutral = SentimentScore.from_compound(0.01)
        assert neutral.label == SentimentLabel.NEUTRAL


class TestMention:
    @pytest.fixture
    def basic_mention(self) -> Mention:
        return Mention(
            ticker="NVDA",
            source=MentionSource.REDDIT,
            author="testuser",
            text="$NVDA is undervalued",
            timestamp=datetime.now(timezone.utc),
            engagement=42,
            url="https://reddit.com/r/stocks/abc",
        )

    def test_basic_construction(self, basic_mention: Mention):
        assert basic_mention.ticker == "NVDA"
        assert basic_mention.source == MentionSource.REDDIT
        assert basic_mention.engagement == 42

    def test_ticker_uppercased_post_init(self):
        m = Mention(
            ticker="nvda",  # minúsculas
            source=MentionSource.REDDIT,
            author="test",
            text="test",
            timestamp=datetime.now(timezone.utc),
        )
        assert m.ticker == "NVDA"

    def test_long_text_truncated(self):
        long_text = "x" * 2000
        m = Mention(
            ticker="NVDA",
            source=MentionSource.REDDIT,
            author="test",
            text=long_text,
            timestamp=datetime.now(timezone.utc),
        )
        assert len(m.text) <= 1003  # 1000 + "..."
        assert m.text.endswith("...")

    def test_to_dict_serialization(self, basic_mention: Mention):
        d = basic_mention.to_dict()
        assert d["ticker"] == "NVDA"
        assert d["source"] == "reddit"
        assert d["engagement"] == 42
        assert "timestamp" in d
        # Timestamp se serializa como string ISO
        assert isinstance(d["timestamp"], str)

    def test_to_dict_with_sentiment(self):
        m = Mention(
            ticker="NVDA",
            source=MentionSource.REDDIT,
            author="t",
            text="t",
            timestamp=datetime.now(timezone.utc),
            sentiment=SentimentScore(
                compound=0.6,
                label=SentimentLabel.BULLISH,
                confidence=0.6,
            ),
        )
        d = m.to_dict()
        assert d["sentiment_compound"] == 0.6
        assert d["sentiment_label"] == "bullish"

    def test_to_dict_metadata_prefixed(self):
        m = Mention(
            ticker="NVDA",
            source=MentionSource.REDDIT,
            author="t",
            text="t",
            timestamp=datetime.now(timezone.utc),
            metadata={"subreddit": "stocks", "upvotes": 100},
        )
        d = m.to_dict()
        assert d["meta_subreddit"] == "stocks"
        assert d["meta_upvotes"] == 100

    def test_immutable(self, basic_mention: Mention):
        with pytest.raises(Exception):
            basic_mention.ticker = "AAPL"


class TestCuratedAccount:
    def test_basic(self):
        acc = CuratedAccount(
            handle="oguzerkan",
            weight=10,
            tier="S",
            specialty=["quality"],
            language="en",
        )
        assert acc.handle == "oguzerkan"

    def test_handle_lower_normalization(self):
        acc1 = CuratedAccount(handle="@OguzErkan", weight=10, tier="S", specialty=[], language="en")
        acc2 = CuratedAccount(handle="oguzerkan", weight=10, tier="S", specialty=[], language="en")
        assert acc1.handle_lower == acc2.handle_lower == "oguzerkan"

    def test_handle_lower_strips_at(self):
        acc = CuratedAccount(handle="@user", weight=5, tier="A", specialty=[], language="en")
        assert acc.handle_lower == "user"


class TestMentionSourceEnum:
    def test_string_values(self):
        # Para serialización JSON
        assert MentionSource.REDDIT.value == "reddit"
        assert MentionSource.STOCKTWITS.value == "stocktwits"
        assert MentionSource.X_CURATED.value == "x_curated"

    def test_short_seller_distinction(self):
        # X_SHORT_SELLER existe para D7.5
        assert MentionSource.X_SHORT_SELLER.value == "x_short_seller"
