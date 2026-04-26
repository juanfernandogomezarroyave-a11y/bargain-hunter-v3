"""
Modelos de datos compartidos por todo el módulo social.

Decisión de diseño: dataclasses inmutables (frozen=True) para que las menciones
no puedan mutarse después de pasar por el pipeline (importante para cache).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any


class MentionSource(str, Enum):
    """Fuente de una mención. str-enum para serialización JSON nativa."""
    REDDIT = "reddit"
    STOCKTWITS = "stocktwits"
    X_CURATED = "x_curated"      # Cuenta de la lista curada
    X_GENERAL = "x_general"      # Búsqueda general en X
    X_FAMOUS = "x_famous"        # Inversor famoso (auto-flag)
    X_SHORT_SELLER = "x_short_seller"  # Short seller (D7.5)


class SentimentLabel(str, Enum):
    """Clasificación discreta del sentiment."""
    BULLISH = "bullish"
    NEUTRAL = "neutral"
    BEARISH = "bearish"


@dataclass(frozen=True)
class SentimentScore:
    """Score de sentimiento de una mención individual.

    compound: rango -1.0 (bearish extremo) a +1.0 (bullish extremo).
              Es el output principal de VADER.
    label: clasificación discreta basada en compound.
    confidence: 0.0-1.0, qué tan fuerte es la señal.
    """
    compound: float
    label: SentimentLabel
    confidence: float = 1.0

    def __post_init__(self):
        if not -1.0 <= self.compound <= 1.0:
            raise ValueError(f"compound debe estar en [-1, 1], recibido {self.compound}")
        if not 0.0 <= self.confidence <= 1.0:
            raise ValueError(f"confidence debe estar en [0, 1], recibido {self.confidence}")

    @classmethod
    def from_compound(cls, compound: float, threshold: float = 0.05) -> "SentimentScore":
        """Construye desde solo el compound score, infiriendo label."""
        if compound >= threshold:
            label = SentimentLabel.BULLISH
        elif compound <= -threshold:
            label = SentimentLabel.BEARISH
        else:
            label = SentimentLabel.NEUTRAL
        return cls(compound=compound, label=label, confidence=abs(compound))


@dataclass(frozen=True)
class Mention:
    """Mención individual de un ticker en una red social.

    Atributos:
        ticker: símbolo en MAYÚSCULAS (ej. "NVDA")
        source: de qué red social viene
        author: handle/username del autor
        text: contenido del post (truncado a 1000 chars)
        timestamp: cuándo se publicó (UTC)
        engagement: likes/upvotes/reactions (normalizado)
        url: link al post original (para auditoría)
        sentiment: score de sentiment (None si aún no procesado)
        is_curated: True si autor está en lista curada
        curated_tier: S/A/B si is_curated=True
        curated_weight: peso del autor (1-10) si is_curated=True
        metadata: campos específicos de la fuente (subreddit, retweet_count, etc.)
    """
    ticker: str
    source: MentionSource
    author: str
    text: str
    timestamp: datetime
    engagement: int = 0
    url: str = ""
    sentiment: SentimentScore | None = None
    is_curated: bool = False
    curated_tier: str | None = None
    curated_weight: int = 0
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self):
        # Validaciones leves para detectar bugs temprano
        if not self.ticker.isupper() and self.ticker:
            object.__setattr__(self, "ticker", self.ticker.upper())
        if len(self.text) > 1000:
            object.__setattr__(self, "text", self.text[:1000] + "...")

    @property
    def is_recent(self, hours: int = 24) -> bool:
        """¿La mención es de las últimas N horas?"""
        delta = datetime.utcnow() - self.timestamp.replace(tzinfo=None)
        return delta.total_seconds() / 3600 < hours

    def to_dict(self) -> dict[str, Any]:
        """Serialización JSON-friendly para cache parquet."""
        return {
            "ticker": self.ticker,
            "source": self.source.value,
            "author": self.author,
            "text": self.text,
            "timestamp": self.timestamp.isoformat(),
            "engagement": self.engagement,
            "url": self.url,
            "sentiment_compound": self.sentiment.compound if self.sentiment else None,
            "sentiment_label": self.sentiment.label.value if self.sentiment else None,
            "is_curated": self.is_curated,
            "curated_tier": self.curated_tier,
            "curated_weight": self.curated_weight,
            **{f"meta_{k}": v for k, v in self.metadata.items()},
        }


@dataclass(frozen=True)
class CuratedAccount:
    """Cuenta curada cargada desde curated_accounts.yaml."""
    handle: str
    weight: int
    tier: str
    specialty: list[str]
    language: str
    notes: str = ""

    @property
    def handle_lower(self) -> str:
        """Handle normalizado para comparaciones case-insensitive."""
        return self.handle.lower().lstrip("@")
