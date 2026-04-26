"""
Fuente Reddit usando PRAW (Python Reddit API Wrapper).

Decisiones de diseño:
- PRAW maneja rate limiting automáticamente (60 req/min).
- Buscamos en múltiples subreddits paralelizados con concurrent.futures.
- Filtrado de calidad por subreddit (upvote threshold).
- Sentiment se calcula AQUÍ, no en el aggregator (evita re-procesar texto).
- Cache: NO en esta clase (responsabilidad del aggregator).

Costo de error: si alguna búsqueda falla, log warning y continúa con otras.
"""

from __future__ import annotations

import logging
import os
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from typing import Any

import praw
import yaml
from praw.exceptions import PRAWException
from prawcore.exceptions import ResponseException

from src.social.base import CredentialsError, SocialSource
from src.social.models import Mention, MentionSource
from src.social.nlp.sentiment import score_sentiment

logger = logging.getLogger(__name__)


class RedditSource(SocialSource):
    """Fuente de menciones desde Reddit usando PRAW."""

    def __init__(
        self,
        config_path: str | None = None,
        client_id: str | None = None,
        client_secret: str | None = None,
        user_agent: str | None = None,
    ):
        """Inicializa el cliente PRAW.

        Args:
            config_path: ruta al config.yaml. Si None, usa default.
            client_id, client_secret, user_agent: si None, lee de env vars.

        Raises:
            CredentialsError: si las credenciales no están configuradas.
        """
        self._client_id = client_id or os.getenv("REDDIT_CLIENT_ID")
        self._client_secret = client_secret or os.getenv("REDDIT_CLIENT_SECRET")
        self._user_agent = user_agent or os.getenv("REDDIT_USER_AGENT")

        if not all([self._client_id, self._client_secret, self._user_agent]):
            raise CredentialsError(
                "Reddit credentials missing. Define REDDIT_CLIENT_ID, "
                "REDDIT_CLIENT_SECRET, REDDIT_USER_AGENT en .env"
            )

        # Cargar config de subreddits desde config.yaml
        self._subreddits_config = self._load_subreddits_config(config_path)

        # Cliente PRAW (lazy: solo se conecta en primera llamada)
        self._reddit: praw.Reddit | None = None

    @property
    def source_name(self) -> str:
        return "reddit"

    @property
    def max_lookback_hours(self) -> int:
        # Reddit no impone límite estricto, pero >7 días los resultados
        # son menos relevantes.
        return 24 * 7

    def _load_subreddits_config(self, config_path: str | None) -> list[dict[str, Any]]:
        """Carga la lista de subreddits desde config.yaml."""
        from src.config import load_config

        cfg = load_config(config_path)
        d7 = cfg.get("d7_sentiment", {})
        sources = d7.get("sources", {})
        reddit_cfg = sources.get("reddit", {})
        subs = reddit_cfg.get("subreddits", [])

        if not subs:
            logger.warning(
                "config.yaml no tiene d7_sentiment.sources.reddit.subreddits. "
                "Usando defaults."
            )
            subs = [
                {"name": "stocks", "weight": 0.7, "min_post_score": 20},
                {"name": "wallstreetbets", "weight": 0.3, "min_post_score": 100},
                {"name": "SecurityAnalysis", "weight": 1.0, "min_post_score": 10},
                {"name": "ValueInvesting", "weight": 1.0, "min_post_score": 10},
                {"name": "investing", "weight": 0.6, "min_post_score": 30},
            ]
        return subs

    def _get_client(self) -> praw.Reddit:
        """Lazy initialization del cliente PRAW."""
        if self._reddit is None:
            self._reddit = praw.Reddit(
                client_id=self._client_id,
                client_secret=self._client_secret,
                user_agent=self._user_agent,
                check_for_async=False,  # Suppress warning si corremos en async
            )
            # Modo read-only (no necesitamos postear)
            self._reddit.read_only = True
        return self._reddit

    def is_available(self) -> bool:
        """Verifica que las credenciales sean válidas haciendo una llamada barata."""
        try:
            client = self._get_client()
            # Llamada minimal: ver si podemos acceder a un sub público
            _ = client.subreddit("stocks").id
            return True
        except ResponseException as e:
            if e.response.status_code == 401:
                logger.error("Reddit 401: credenciales inválidas")
                return False
            logger.error(f"Reddit no disponible: {e}")
            return False
        except Exception as e:
            logger.error(f"Reddit error genérico: {e}")
            return False

    def fetch_mentions(
        self,
        ticker: str,
        hours: int = 24,
        max_results: int = 100,
    ) -> list[Mention]:
        """Busca menciones de un ticker en todos los subreddits configurados.

        Implementación: paraleliza búsqueda por subreddit con ThreadPoolExecutor.
        PRAW es threadsafe en lectura.
        """
        ticker = ticker.upper().strip().lstrip("$")
        hours = self.validate_window(hours)
        cutoff = datetime.now(timezone.utc) - timedelta(hours=hours)

        all_mentions: list[Mention] = []

        # Paralelizar búsqueda por subreddit
        with ThreadPoolExecutor(max_workers=len(self._subreddits_config)) as executor:
            futures = {
                executor.submit(
                    self._search_subreddit,
                    ticker,
                    sub_cfg,
                    cutoff,
                    max_results // len(self._subreddits_config),
                ): sub_cfg["name"]
                for sub_cfg in self._subreddits_config
            }

            for future in as_completed(futures):
                sub_name = futures[future]
                try:
                    mentions = future.result(timeout=30)
                    all_mentions.extend(mentions)
                    logger.debug(f"r/{sub_name}: {len(mentions)} menciones de {ticker}")
                except Exception as e:
                    logger.warning(f"r/{sub_name}: error buscando {ticker}: {e}")

        # Ordenar por timestamp desc, limitar
        all_mentions.sort(key=lambda m: m.timestamp, reverse=True)
        return all_mentions[:max_results]

    def _search_subreddit(
        self,
        ticker: str,
        sub_cfg: dict[str, Any],
        cutoff: datetime,
        max_results: int,
    ) -> list[Mention]:
        """Busca un ticker en un subreddit específico.

        Estrategia de búsqueda:
        - Primer intento: cashtag explícito ($NVDA)
        - Segundo intento: ticker uppercase ($NVDA OR NVDA)
        - PRAW.search() retorna posts del último año por default;
          filtramos por timestamp en post-processing.
        """
        sub_name = sub_cfg["name"]
        min_score = sub_cfg.get("min_post_score", 10)

        client = self._get_client()
        try:
            subreddit = client.subreddit(sub_name)
        except PRAWException as e:
            logger.error(f"No se pudo acceder a r/{sub_name}: {e}")
            return []

        mentions: list[Mention] = []
        # PRAW search query: probamos cashtag Y ticker uppercase
        # Reddit search soporta sintaxis OR
        query = f"${ticker} OR title:{ticker}"

        try:
            results = subreddit.search(
                query,
                sort="new",
                time_filter="week",  # Reddit limita: hour, day, week, month, year
                limit=max_results * 3,  # Buscar más, filtrar después
            )

            for post in results:
                # Filtros de calidad
                if post.score < min_score:
                    continue

                # Filtrar por ventana de tiempo
                post_time = datetime.fromtimestamp(post.created_utc, tz=timezone.utc)
                if post_time < cutoff:
                    continue

                # Construir texto: título + selftext si existe
                text = post.title
                if hasattr(post, "selftext") and post.selftext:
                    text += " — " + post.selftext[:500]

                # Score sentiment
                sentiment = score_sentiment(text)

                mention = Mention(
                    ticker=ticker,
                    source=MentionSource.REDDIT,
                    author=str(post.author) if post.author else "[deleted]",
                    text=text[:1000],
                    timestamp=post_time,
                    engagement=post.score,
                    url=f"https://reddit.com{post.permalink}",
                    sentiment=sentiment,
                    is_curated=False,  # Reddit no tiene cuentas curadas en MVP
                    metadata={
                        "subreddit": sub_name,
                        "subreddit_weight": sub_cfg.get("weight", 1.0),
                        "num_comments": post.num_comments,
                        "upvote_ratio": getattr(post, "upvote_ratio", None),
                    },
                )
                mentions.append(mention)

        except PRAWException as e:
            logger.warning(f"PRAW error en r/{sub_name} para {ticker}: {e}")
        except Exception as e:
            logger.warning(f"Error genérico en r/{sub_name} para {ticker}: {e}")

        return mentions

    def get_subreddit_summary(self) -> dict[str, Any]:
        """Resumen de configuración para CLI --validate-credentials."""
        return {
            "subreddits": [
                {"name": s["name"], "weight": s.get("weight", 1.0)}
                for s in self._subreddits_config
            ],
            "total_subs": len(self._subreddits_config),
        }
