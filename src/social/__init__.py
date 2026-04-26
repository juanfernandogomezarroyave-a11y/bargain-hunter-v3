"""
Módulo de inteligencia social para Bargain Hunter v3 — Dimensión D7.

Provee fuentes (Reddit, StockTwits, X), análisis NLP (sentiment, ticker extraction),
y agregación de señales sociales en el score D7.

Uso típico:
    from src.social.sources.reddit import RedditSource
    from src.social.nlp.sentiment import score_sentiment

    source = RedditSource()
    mentions = source.fetch_mentions("NVDA", hours=24)
"""

from src.social.models import Mention, MentionSource, SentimentScore

__all__ = ["Mention", "MentionSource", "SentimentScore"]
