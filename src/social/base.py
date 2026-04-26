"""
Contrato común para todas las fuentes sociales.

Cualquier fuente nueva (Reddit, StockTwits, X, Discord futuro) DEBE implementar
esta interfaz. Esto garantiza que el aggregator pueda combinarlas sin
conocer detalles de cada plataforma.

Patrón: Strategy Pattern. Cambiar el backend de X (snscrape vs api_basic vs
disabled) es solo cambiar la implementación concreta de SocialSource.
"""

from __future__ import annotations

import logging
from abc import ABC, abstractmethod
from datetime import datetime, timedelta
from typing import Iterator

from src.social.models import Mention

logger = logging.getLogger(__name__)


class SocialSource(ABC):
    """Interfaz que TODAS las fuentes sociales deben implementar.

    Subclases concretas:
        - RedditSource (PRAW)
        - StockTwitsSource (REST)
        - XSourceDisabled (stub)
        - XSourceSnscrape (futuro)
        - XSourceApiBasic (futuro)
    """

    @property
    @abstractmethod
    def source_name(self) -> str:
        """Nombre identificador único de la fuente (ej. 'reddit')."""

    @abstractmethod
    def is_available(self) -> bool:
        """¿La fuente está configurada y accesible?

        Debe verificar credenciales SIN hacer llamadas costosas.
        Si retorna False, la fuente se ignora silenciosamente en el aggregator.
        """

    @abstractmethod
    def fetch_mentions(
        self,
        ticker: str,
        hours: int = 24,
        max_results: int = 100,
    ) -> list[Mention]:
        """Busca menciones de un ticker en la fuente.

        Args:
            ticker: símbolo en mayúsculas (ej. "NVDA"). Sin $.
            hours: ventana de búsqueda hacia atrás.
            max_results: límite de resultados retornados.

        Returns:
            Lista de Mention (puede estar vacía).
            NUNCA debe lanzar excepciones por errores de red — debe loggear
            y retornar lista vacía. Solo lanza si hay error de configuración.
        """

    def fetch_mentions_batch(
        self,
        tickers: list[str],
        hours: int = 24,
        max_per_ticker: int = 50,
    ) -> dict[str, list[Mention]]:
        """Busca menciones para múltiples tickers.

        Implementación default es serial. Subclases pueden sobreescribir
        para paralelizar (ej. async batch en StockTwits).
        """
        results = {}
        for ticker in tickers:
            try:
                mentions = self.fetch_mentions(ticker, hours, max_per_ticker)
                results[ticker] = mentions
                logger.debug(f"{self.source_name}: {ticker} → {len(mentions)} menciones")
            except Exception as e:
                logger.warning(f"{self.source_name}: error fetcheando {ticker}: {e}")
                results[ticker] = []
        return results

    def validate_window(self, hours: int) -> int:
        """Valida y normaliza la ventana de tiempo.

        Cada fuente puede tener un máximo (ej. Reddit free no permite >7 días).
        """
        if hours < 1:
            raise ValueError(f"hours debe ser >= 1, recibido {hours}")
        return min(hours, self.max_lookback_hours)

    @property
    def max_lookback_hours(self) -> int:
        """Ventana máxima soportada. Default 7 días, subclases pueden cambiar."""
        return 24 * 7


class CredentialsError(Exception):
    """Error de credenciales de una fuente (401, 403, missing env vars)."""


class RateLimitError(Exception):
    """Rate limit excedido. Debe reintentarse después con backoff."""

    def __init__(self, source: str, retry_after_seconds: int = 60):
        self.source = source
        self.retry_after_seconds = retry_after_seconds
        super().__init__(f"{source}: rate limit, retry en {retry_after_seconds}s")
