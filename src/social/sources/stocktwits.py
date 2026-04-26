"""
Fuente StockTwits via REST API pública.

Ventajas únicas de StockTwits:
- Sentiment YA etiquetado por usuarios (Bullish/Bearish tags)
- API pública gratis, ~200 req/h
- Timeline por ticker directo (no hay que buscar)
- Foco 100% financiero (sin ruido de Reddit)

Limitaciones:
- Volumen menor que Reddit/X (~100K usuarios activos)
- Sesgo a day-traders (menos señal long-term)

Decisión: combinamos sentiment de usuarios (cuando lo declaran) con VADER
para los que no lo declararon. Pesamos 70% user-tagged + 30% VADER.
"""

from __future__ import annotations

import logging
import os
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx
from tenacity import (
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

from src.social.base import RateLimitError, SocialSource
from src.social.models import Mention, MentionSource, SentimentLabel, SentimentScore
from src.social.nlp.sentiment import score_sentiment

logger = logging.getLogger(__name__)

STOCKTWITS_BASE_URL = "https://api.stocktwits.com/api/2"
DEFAULT_TIMEOUT = 10.0


class StockTwitsSource(SocialSource):
    """Fuente de menciones desde StockTwits."""

    def __init__(
        self,
        access_token: str | None = None,
        base_url: str = STOCKTWITS_BASE_URL,
        timeout: float = DEFAULT_TIMEOUT,
    ):
        """Inicializa el cliente.

        Args:
            access_token: opcional. Sin token, usa rate limit público (~200/h).
                         Con token, ~600/h.
            base_url: endpoint base (configurable para testing).
            timeout: timeout en segundos.
        """
        self._access_token = access_token or os.getenv("STOCKTWITS_ACCESS_TOKEN") or None
        self._base_url = base_url
        self._timeout = timeout
        self._client: httpx.Client | None = None

    @property
    def source_name(self) -> str:
        return "stocktwits"

    @property
    def max_lookback_hours(self) -> int:
        # StockTwits API retorna hasta 30 mensajes recientes por endpoint estándar
        return 24 * 7

    def _get_client(self) -> httpx.Client:
        """Lazy initialization del cliente HTTP."""
        if self._client is None:
            headers = {
                "Accept": "application/json",
                "User-Agent": "BargainHunter/3.0",
            }
            if self._access_token:
                headers["Authorization"] = f"OAuth {self._access_token}"

            self._client = httpx.Client(
                base_url=self._base_url,
                headers=headers,
                timeout=self._timeout,
            )
        return self._client

    def is_available(self) -> bool:
        """Verifica que la API responde."""
        try:
            client = self._get_client()
            # Endpoint mínimo: traer messages de un ticker conocido
            response = client.get("/streams/symbol/AAPL.json", params={"limit": 1})
            return response.status_code == 200
        except Exception as e:
            logger.error(f"StockTwits no disponible: {e}")
            return False

    @retry(
        retry=retry_if_exception_type(RateLimitError),
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=2, min=2, max=30),
    )
    def _fetch_stream(self, ticker: str, limit: int = 30) -> dict[str, Any]:
        """Llama al endpoint /streams/symbol/{ticker}.json con retry."""
        client = self._get_client()
        response = client.get(
            f"/streams/symbol/{ticker}.json",
            params={"limit": min(limit, 30)},  # API limita a 30 por request
        )

        if response.status_code == 429:
            retry_after = int(response.headers.get("Retry-After", "60"))
            raise RateLimitError("stocktwits", retry_after_seconds=retry_after)

        if response.status_code == 404:
            logger.debug(f"StockTwits: ticker {ticker} no encontrado")
            return {"messages": []}

        response.raise_for_status()
        return response.json()

    def fetch_mentions(
        self,
        ticker: str,
        hours: int = 24,
        max_results: int = 100,
    ) -> list[Mention]:
        """Busca menciones de un ticker en StockTwits."""
        ticker = ticker.upper().strip().lstrip("$")
        hours = self.validate_window(hours)
        cutoff = datetime.now(timezone.utc) - timedelta(hours=hours)

        try:
            data = self._fetch_stream(ticker, limit=max_results)
        except RateLimitError as e:
            logger.warning(f"StockTwits rate limit excedido para {ticker}: {e}")
            return []
        except Exception as e:
            logger.warning(f"StockTwits error para {ticker}: {e}")
            return []

        messages = data.get("messages", [])
        mentions: list[Mention] = []

        for msg in messages:
            mention = self._parse_message(msg, ticker, cutoff)
            if mention:
                mentions.append(mention)

        return mentions[:max_results]

    def _parse_message(
        self,
        msg: dict[str, Any],
        ticker: str,
        cutoff: datetime,
    ) -> Mention | None:
        """Convierte un message JSON de StockTwits a Mention."""
        try:
            # Timestamp
            created_at = datetime.fromisoformat(msg["created_at"].replace("Z", "+00:00"))
            if created_at < cutoff:
                return None

            # Sentiment: combinar user-tagged + VADER
            sentiment = self._compute_sentiment(msg)

            # Engagement: StockTwits tiene "likes" + "reshares"
            likes = msg.get("likes", {}).get("total", 0) if isinstance(msg.get("likes"), dict) else 0
            reshares = msg.get("reshares", {}).get("reshared_count", 0) if isinstance(msg.get("reshares"), dict) else 0
            engagement = likes + (reshares * 2)  # Reshares pesan más

            # Author
            user = msg.get("user", {})
            author = user.get("username", "[unknown]")

            # Otros símbolos mencionados (multi-ticker posts)
            symbols = msg.get("symbols", [])
            symbol_list = [s.get("symbol", "") for s in symbols if s.get("symbol")]

            return Mention(
                ticker=ticker,
                source=MentionSource.STOCKTWITS,
                author=author,
                text=msg.get("body", "")[:1000],
                timestamp=created_at,
                engagement=engagement,
                url=f"https://stocktwits.com/{author}/message/{msg.get('id', '')}",
                sentiment=sentiment,
                is_curated=False,
                metadata={
                    "user_followers": user.get("followers", 0),
                    "user_ideas_count": user.get("ideas", 0),
                    "user_self_tagged_sentiment": self._extract_user_sentiment(msg),
                    "co_mentioned_symbols": symbol_list,
                },
            )
        except (KeyError, ValueError, TypeError) as e:
            logger.debug(f"Error parseando mensaje StockTwits: {e}")
            return None

    def _extract_user_sentiment(self, msg: dict[str, Any]) -> str | None:
        """Extrae el sentiment auto-declarado por el usuario en StockTwits.

        StockTwits permite a usuarios marcar Bullish o Bearish explícitamente.
        Esto es señal MUY fuerte porque representa intención declarada.
        """
        entities = msg.get("entities", {})
        sentiment_obj = entities.get("sentiment")
        if isinstance(sentiment_obj, dict):
            basic = sentiment_obj.get("basic")
            if basic in ("Bullish", "Bearish"):
                return basic
        return None

    def _compute_sentiment(self, msg: dict[str, Any]) -> SentimentScore:
        """Combina user-tagged sentiment (70%) + VADER (30%).

        Si el usuario declaró Bullish/Bearish, su voto es la señal dominante.
        Si no, fallback a VADER.
        """
        user_tag = self._extract_user_sentiment(msg)
        text = msg.get("body", "")
        vader_score = score_sentiment(text)

        if user_tag is None:
            # Sin tag explícito, solo VADER
            return vader_score

        # Tag explícito: pesamos 70% user + 30% VADER
        user_compound = 0.7 if user_tag == "Bullish" else -0.7
        blended = (user_compound * 0.7) + (vader_score.compound * 0.3)

        return SentimentScore.from_compound(blended)

    def __del__(self):
        """Cleanup del cliente HTTP."""
        if self._client is not None:
            try:
                self._client.close()
            except Exception:
                pass
