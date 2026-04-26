"""
Extracción de tickers de texto libre.

Estrategia:
1. Cashtags explícitos ($NVDA) — alta confianza
2. Tickers en mayúsculas mencionados sin $ — confianza media,
   solo si pasan validación contra universo conocido
3. Mentions tipo "Apple stock" — fuera de scope para Fase D7.0 (NER)

Diseño defensivo: NUNCA confiamos en mayúsculas sin validar.
"AI" o "USA" no son tickers aunque parezcan.
"""

from __future__ import annotations

import logging
import re
from functools import lru_cache
from pathlib import Path

import pandas as pd

logger = logging.getLogger(__name__)

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent.parent

# Cashtag pattern: $NVDA, $brk.b, $aapl (case-insensitive en captura)
CASHTAG_PATTERN = re.compile(r"\$([A-Za-z]{1,5}(?:\.[A-Z])?)\b")

# Standalone ticker (UPPERCASE only, 2-5 chars, word boundaries)
# Más estricto que cashtag: requiere mayúsculas para evitar palabras comunes
STANDALONE_TICKER_PATTERN = re.compile(r"\b([A-Z]{2,5})\b")

# Palabras comunes en mayúsculas que NUNCA son tickers (false positives típicos)
BLACKLIST_TICKERS: set[str] = {
    # Acrónimos comunes
    "USA", "UK", "EU", "USD", "EUR", "GBP", "CEO", "CFO", "COO", "CTO",
    "AI", "ML", "API", "SDK", "GPU", "CPU", "RAM", "SSD", "HQ", "IPO",
    "Q1", "Q2", "Q3", "Q4", "FY", "YTD", "MTD", "QTD", "YOY", "MOM",
    "WSB", "DD", "TLDR", "TL", "DR", "FYI", "BTW", "IMO", "IMHO",
    "FAQ", "RSS", "URL", "PDF", "JPEG", "PNG", "HTML", "CSS", "JS",
    "SEC", "FED", "FOMC", "ECB", "GDP", "CPI", "PPI",

    # Términos financieros mal-interpretados
    "EPS", "PEG", "PE", "PB", "EV", "EBITDA", "ROIC", "ROCE", "FCF",
    "ETF", "MF", "CD", "REIT", "PIPE", "SPAC", "MOIC", "AUM", "NAV",

    # Días, meses
    "MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN",
    "JAN", "FEB", "MAR", "APR", "MAY", "JUN",
    "JUL", "AUG", "SEP", "OCT", "NOV", "DEC",

    # Reddit/social slang
    "OP", "MOD", "EDIT", "TIL", "ELI5", "AMA", "AMD",  # AMD es ticker pero
    # ... lo manejamos con cashtag explícito $AMD
    "LMAO", "LOL", "WTF", "FTW", "AF", "TBH",

    # Inglés común
    "OK", "NO", "YES", "GO", "UP", "DOWN", "IN", "OUT", "ALL", "NEW",
    "OLD", "BIG", "SMALL", "BUY", "SELL", "HOLD", "WAIT", "NOW",
}

# Excepción: AMD es un ticker real Y un acrónimo común. Solo lo aceptamos
# si viene como cashtag $AMD o si está en universo validado.


@lru_cache(maxsize=1)
def _load_universe_tickers() -> set[str]:
    """Carga la lista de tickers válidos del universo Bargain Hunter.

    Lee data/processed/universe.parquet generado por build_universe().
    Si no existe, retorna set vacío y deshabilita validación estricta.
    """
    universe_path = PROJECT_ROOT / "data" / "processed" / "universe.parquet"
    if not universe_path.exists():
        logger.warning(
            f"Universe no cacheado en {universe_path}. "
            "Validación de tickers deshabilitada. "
            "Corre `bargain-hunter universe` primero."
        )
        return set()

    try:
        df = pd.read_parquet(universe_path)
        tickers = set(df["ticker"].str.upper().tolist())
        logger.debug(f"Universe cargado: {len(tickers)} tickers válidos")
        return tickers
    except Exception as e:
        logger.warning(f"Error leyendo universe.parquet: {e}")
        return set()


def extract_tickers(
    text: str,
    validate_against_universe: bool = True,
    min_confidence: float = 0.7,
) -> list[tuple[str, float]]:
    """Extrae tickers de un texto con su nivel de confianza.

    Args:
        text: contenido del post.
        validate_against_universe: si True, filtra tickers que no están en
            el universo Bargain Hunter (data/processed/universe.parquet).
        min_confidence: umbral mínimo de confianza para retornar.

    Returns:
        Lista de tuplas (ticker, confidence) ordenadas por confidence desc.
        Confidence:
        - 1.0: cashtag explícito + validado en universo
        - 0.9: cashtag explícito sin validación
        - 0.7: standalone uppercase + validado en universo
        - 0.4: standalone uppercase sin validación (bajo umbral default)

    Ejemplos:
        >>> extract_tickers("$NVDA earnings beat!")
        [('NVDA', 1.0)]

        >>> extract_tickers("AAPL is going up vs MSFT")
        [('AAPL', 0.7), ('MSFT', 0.7)]

        >>> extract_tickers("AI is the future")
        []  # AI está en blacklist
    """
    if not text:
        return []

    universe = _load_universe_tickers() if validate_against_universe else set()
    has_universe = len(universe) > 0

    found: dict[str, float] = {}

    # 1) Cashtags ($NVDA) — alta confianza
    for match in CASHTAG_PATTERN.finditer(text):
        ticker = match.group(1).upper().split(".")[0]  # $BRK.B → BRK
        if len(ticker) < 1 or len(ticker) > 5:
            continue
        if has_universe and ticker in universe:
            found[ticker] = 1.0
        elif not has_universe:
            found[ticker] = 0.9
        else:
            # Cashtag no validado → confianza media
            found[ticker] = 0.6

    # 2) Standalone uppercase — confianza media, solo si validado
    if has_universe:
        for match in STANDALONE_TICKER_PATTERN.finditer(text):
            ticker = match.group(1).upper()
            if ticker in BLACKLIST_TICKERS:
                continue
            if ticker not in universe:
                continue
            # Si ya lo encontramos como cashtag, no degradar confianza
            if ticker not in found:
                found[ticker] = 0.7
    else:
        # Sin universe: standalone uppercase es muy ruidoso. Bajamos confianza
        # y solo retornamos si pasa min_confidence (default 0.7 los excluye).
        for match in STANDALONE_TICKER_PATTERN.finditer(text):
            ticker = match.group(1).upper()
            if ticker in BLACKLIST_TICKERS:
                continue
            if ticker not in found:
                found[ticker] = 0.4

    # Filtrar por umbral y ordenar
    result = [(t, c) for t, c in found.items() if c >= min_confidence]
    result.sort(key=lambda x: -x[1])
    return result


def extract_primary_ticker(text: str, **kwargs) -> str | None:
    """Retorna SOLO el ticker más probable. None si no hay match confiable."""
    tickers = extract_tickers(text, **kwargs)
    return tickers[0][0] if tickers else None
