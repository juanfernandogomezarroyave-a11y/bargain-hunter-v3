"""Tests para src/social/nlp/ticker_extractor.py."""

import pytest
from unittest.mock import patch

from src.social.nlp.ticker_extractor import (
    BLACKLIST_TICKERS,
    extract_primary_ticker,
    extract_tickers,
)


# Mock universe para tests determinísticos
MOCK_UNIVERSE = {"NVDA", "AAPL", "MSFT", "AMD", "TSLA", "META", "GOOGL", "BRK", "PLTR"}


class TestCashtagExtraction:
    def test_simple_cashtag(self):
        with patch("src.social.nlp.ticker_extractor._load_universe_tickers",
                   return_value=MOCK_UNIVERSE):
            result = extract_tickers("$NVDA earnings beat!")
            assert ("NVDA", 1.0) in result

    def test_lowercase_cashtag_normalized(self):
        with patch("src.social.nlp.ticker_extractor._load_universe_tickers",
                   return_value=MOCK_UNIVERSE):
            result = extract_tickers("$nvda is up")
            tickers = [t for t, _ in result]
            assert "NVDA" in tickers

    def test_multiple_cashtags(self):
        with patch("src.social.nlp.ticker_extractor._load_universe_tickers",
                   return_value=MOCK_UNIVERSE):
            result = extract_tickers("$AAPL vs $MSFT vs $NVDA")
            tickers = [t for t, _ in result]
            assert "AAPL" in tickers
            assert "MSFT" in tickers
            assert "NVDA" in tickers

    def test_brk_dotted_handled(self):
        with patch("src.social.nlp.ticker_extractor._load_universe_tickers",
                   return_value=MOCK_UNIVERSE):
            result = extract_tickers("$BRK.B is undervalued")
            tickers = [t for t, _ in result]
            assert "BRK" in tickers

    def test_cashtag_validated_high_confidence(self):
        with patch("src.social.nlp.ticker_extractor._load_universe_tickers",
                   return_value=MOCK_UNIVERSE):
            result = extract_tickers("$NVDA bullish")
            assert result[0] == ("NVDA", 1.0)

    def test_cashtag_not_in_universe_lower_confidence(self):
        with patch("src.social.nlp.ticker_extractor._load_universe_tickers",
                   return_value=MOCK_UNIVERSE):
            # XXXX no está en mock universe
            result = extract_tickers("$XXXX is a thing", min_confidence=0.5)
            # Confidence 0.6 < min_confidence 0.5 → debe aparecer
            assert any(t == "XXXX" for t, _ in result)


class TestStandaloneTickerExtraction:
    def test_uppercase_validated_in_universe(self):
        with patch("src.social.nlp.ticker_extractor._load_universe_tickers",
                   return_value=MOCK_UNIVERSE):
            result = extract_tickers("AAPL is going up")
            assert ("AAPL", 0.7) in result

    def test_blacklist_excluded(self):
        with patch("src.social.nlp.ticker_extractor._load_universe_tickers",
                   return_value=MOCK_UNIVERSE):
            result = extract_tickers("AI is the future, USA leads")
            tickers = [t for t, _ in result]
            assert "AI" not in tickers
            assert "USA" not in tickers

    def test_word_boundaries_respected(self):
        with patch("src.social.nlp.ticker_extractor._load_universe_tickers",
                   return_value=MOCK_UNIVERSE):
            # "AAPL" dentro de palabra no debe matchear
            result = extract_tickers("PINEAPPLE is fruit", min_confidence=0.5)
            tickers = [t for t, _ in result]
            assert "AAPL" not in tickers

    def test_blacklist_contains_common_acronyms(self):
        # Sanity check de la blacklist
        critical_blacklisted = {"AI", "USA", "CEO", "GDP", "ETF", "FED", "API"}
        for term in critical_blacklisted:
            assert term in BLACKLIST_TICKERS, f"{term} debe estar en blacklist"


class TestNoUniverse:
    def test_without_universe_cashtags_still_work(self):
        with patch("src.social.nlp.ticker_extractor._load_universe_tickers",
                   return_value=set()):
            result = extract_tickers("$NVDA bullish")
            tickers = [t for t, _ in result]
            assert "NVDA" in tickers

    def test_without_universe_standalone_filtered_out_default(self):
        with patch("src.social.nlp.ticker_extractor._load_universe_tickers",
                   return_value=set()):
            # Standalone uppercase sin universe = confidence 0.4
            # min_confidence default 0.7 → no debe aparecer
            result = extract_tickers("NVDA is bullish")
            tickers = [t for t, _ in result]
            assert "NVDA" not in tickers


class TestPrimaryTicker:
    def test_returns_highest_confidence(self):
        with patch("src.social.nlp.ticker_extractor._load_universe_tickers",
                   return_value=MOCK_UNIVERSE):
            # Cashtag (1.0) gana sobre standalone (0.7)
            primary = extract_primary_ticker("$NVDA is great, AAPL too")
            assert primary == "NVDA"

    def test_returns_none_when_no_match(self):
        with patch("src.social.nlp.ticker_extractor._load_universe_tickers",
                   return_value=MOCK_UNIVERSE):
            primary = extract_primary_ticker("Just a generic post about AI and CEO")
            assert primary is None


class TestEdgeCases:
    def test_empty_text(self):
        assert extract_tickers("") == []

    def test_only_dollar_sign(self):
        result = extract_tickers("$ alone is not a cashtag")
        assert result == []

    def test_too_long_cashtag_ignored(self):
        with patch("src.social.nlp.ticker_extractor._load_universe_tickers",
                   return_value=MOCK_UNIVERSE):
            # Tickers son 1-5 chars
            result = extract_tickers("$LONGERTHAN5CHARS")
            assert result == []
