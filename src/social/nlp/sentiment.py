"""
Sentiment scoring usando VADER + lexicon financiero custom.

Por qué VADER (no FinBERT) para Fase D7.0:
- Sin dependencia de modelos grandes (FinBERT pesa ~440MB)
- Inferencia en milisegundos (vs 50-200ms FinBERT en CPU)
- Suficiente para Fase D7.0 (validar pipeline end-to-end)
- Fácil de extender con lexicon financiero custom

Migración a FinBERT en Fase D7.4+ si validación empírica muestra que VADER
miss-clasifica >20% en muestras anotadas manualmente.

Referencias:
- VADER: Hutto & Gilbert (2014), "VADER: A Parsimonious Rule-based Model
  for Sentiment Analysis of Social Media Text"
- Loughran-McDonald financial lexicon: bonus para términos financieros
"""

from __future__ import annotations

import logging
import re
from functools import lru_cache

from vaderSentiment.vaderSentiment import SentimentIntensityAnalyzer

from src.social.models import SentimentLabel, SentimentScore

logger = logging.getLogger(__name__)


# ─── LEXICON FINANCIERO CUSTOM ────────────────────────────────────────────
# Palabras que VADER no calibra bien en contexto financiero. Estos boost/penalty
# se SUMAN al lexicon default de VADER. Rango VADER típico: -4.0 a +4.0.

FINANCE_LEXICON: dict[str, float] = {
    # Bullish strong (+3.0 a +4.0)
    "moon": 3.5,
    "moonshot": 3.5,
    "rocket": 3.0,
    "tendies": 3.0,
    "bagger": 3.5,
    "10-bagger": 4.0,
    "multibagger": 3.5,
    "buy_the_dip": 3.0,
    "btd": 3.0,
    "yolo": 2.5,
    "diamond_hands": 3.0,
    "🚀": 3.5,
    "💎": 2.5,
    "🌙": 2.0,

    # Bullish moderate (+1.5 a +3.0)
    "long": 2.0,
    "bullish": 3.0,
    "calls": 1.5,
    "breakout": 2.5,
    "rally": 2.5,
    "surge": 2.5,
    "outperform": 2.5,
    "upgrade": 2.0,
    "beat": 2.0,
    "beats": 2.0,
    "raise_guidance": 2.5,
    "buyback": 2.0,
    "undervalued": 2.5,
    "compounder": 2.0,
    "moat": 1.5,

    # Bearish strong (-3.0 a -4.0)
    "dump": -3.0,
    "puts": -1.5,
    "short": -2.0,
    "shorting": -2.5,
    "bagholder": -3.0,
    "rugpull": -4.0,
    "fraud": -4.0,
    "scam": -4.0,
    "bankrupt": -4.0,
    "delisted": -3.5,
    "collapse": -3.5,
    "tanking": -3.0,
    "🐻": -2.5,
    "💀": -3.0,

    # Bearish moderate (-1.5 a -3.0)
    "bearish": -3.0,
    "downgrade": -2.0,
    "miss": -2.0,
    "misses": -2.0,
    "cut_guidance": -2.5,
    "overvalued": -2.5,
    "bubble": -2.5,
    "pump_and_dump": -3.5,
    "value_trap": -2.5,
    "dilution": -2.0,
    "selloff": -2.5,
    "plunge": -3.0,

    # Eventos (neutros pero relevantes — el contexto los califica)
    "earnings": 0.0,
    "fda": 0.0,
    "merger": 1.0,        # Generalmente positivo
    "acquisition": 0.5,
    "spinoff": 0.5,
    "lawsuit": -1.5,
    "investigation": -2.0,
    "sec_inquiry": -2.5,
}


@lru_cache(maxsize=1)
def _get_analyzer() -> SentimentIntensityAnalyzer:
    """Crea el analizador VADER con lexicon financiero inyectado.

    Cache: la creación es costosa (~100ms), reutilizamos.
    """
    analyzer = SentimentIntensityAnalyzer()
    # Inyectar lexicon financiero al lexicon default de VADER
    for word, score in FINANCE_LEXICON.items():
        # VADER usa su propio lexicon dict; lo extendemos
        analyzer.lexicon[word] = score
    logger.info(f"VADER analyzer inicializado con {len(FINANCE_LEXICON)} términos financieros")
    return analyzer


# ─── PRE-PROCESSING ───────────────────────────────────────────────────────

# Normalizar variaciones comunes ANTES de pasar a VADER
PREPROCESSING_RULES: list[tuple[re.Pattern, str]] = [
    # Cashtags → uppercase (VADER ignora cashtags pero los queremos visibles)
    (re.compile(r"\$([a-z]{1,5})\b"), lambda m: f"${m.group(1).upper()}"),

    # "to the moon" / "to the moon!!!" → moon (intensifier no aporta más)
    (re.compile(r"to\s+the\s+moon", re.IGNORECASE), "moon"),

    # "diamond hands" → "diamond_hands" (un solo token)
    (re.compile(r"diamond\s+hands", re.IGNORECASE), "diamond_hands"),

    # "buy the dip" → "buy_the_dip"
    (re.compile(r"buy\s+the\s+dip", re.IGNORECASE), "buy_the_dip"),

    # "pump and dump" → "pump_and_dump"
    (re.compile(r"pump\s+(and|&)\s+dump", re.IGNORECASE), "pump_and_dump"),

    # "value trap" → "value_trap"
    (re.compile(r"value\s+trap", re.IGNORECASE), "value_trap"),

    # "raise/cut guidance"
    (re.compile(r"raise[ds]?\s+guidance", re.IGNORECASE), "raise_guidance"),
    (re.compile(r"cut[s]?\s+guidance", re.IGNORECASE), "cut_guidance"),
]


def preprocess_text(text: str) -> str:
    """Normaliza el texto antes de scoring (idempotente)."""
    # Reemplazar URLs (no aportan sentiment)
    text = re.sub(r"https?://\S+", "", text)
    # Aplicar reglas custom
    for pattern, replacement in PREPROCESSING_RULES:
        if callable(replacement):
            text = pattern.sub(replacement, text)
        else:
            text = pattern.sub(replacement, text)
    return text.strip()


# ─── API PÚBLICA ──────────────────────────────────────────────────────────

def score_sentiment(text: str, threshold: float = 0.05) -> SentimentScore:
    """Calcula el sentiment score de un texto.

    Args:
        text: contenido del post/tweet/comment.
        threshold: umbral compound para clasificar bullish/bearish.
                  VADER recomienda 0.05 para social media.

    Returns:
        SentimentScore con compound, label y confidence.

    Edge cases:
        - Texto vacío → neutral con confidence 0
        - Solo emojis → puede ser muy informativo, depende del lexicon
        - Múltiples idiomas → VADER solo soporta inglés bien;
          textos en español dan compound bajo (esperado, no es bug)
    """
    if not text or not text.strip():
        return SentimentScore(compound=0.0, label=SentimentLabel.NEUTRAL, confidence=0.0)

    cleaned = preprocess_text(text)
    if not cleaned:
        return SentimentScore(compound=0.0, label=SentimentLabel.NEUTRAL, confidence=0.0)

    analyzer = _get_analyzer()
    scores = analyzer.polarity_scores(cleaned)
    compound = scores["compound"]

    return SentimentScore.from_compound(compound, threshold=threshold)


def score_sentiment_batch(texts: list[str], threshold: float = 0.05) -> list[SentimentScore]:
    """Versión batch para múltiples textos. Reutiliza el analyzer."""
    return [score_sentiment(t, threshold) for t in texts]


def aggregate_sentiments(
    scores: list[SentimentScore],
    weights: list[float] | None = None,
) -> SentimentScore:
    """Combina múltiples sentiment scores en uno agregado.

    Args:
        scores: lista de scores individuales.
        weights: pesos por mención (ej. engagement). Si None, igual peso.

    Returns:
        SentimentScore agregado (weighted average de compound).
    """
    if not scores:
        return SentimentScore(compound=0.0, label=SentimentLabel.NEUTRAL, confidence=0.0)

    if weights is None:
        weights = [1.0] * len(scores)
    if len(weights) != len(scores):
        raise ValueError(f"len(weights)={len(weights)} != len(scores)={len(scores)}")

    total_weight = sum(weights)
    if total_weight == 0:
        return SentimentScore(compound=0.0, label=SentimentLabel.NEUTRAL, confidence=0.0)

    weighted_compound = sum(s.compound * w for s, w in zip(scores, weights)) / total_weight
    avg_confidence = sum(s.confidence * w for s, w in zip(scores, weights)) / total_weight

    return SentimentScore(
        compound=round(weighted_compound, 4),
        label=SentimentScore.from_compound(weighted_compound).label,
        confidence=round(avg_confidence, 4),
    )
