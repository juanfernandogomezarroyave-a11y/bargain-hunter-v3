"""
D4 — MOMENTUM & TIMING (15 pts en perfil balanced)

5 indicadores:
    1. 12-1M Price Momentum (Jegadeesh & Titman 1993)
    2. Price vs SMA 200 (tendencia largo plazo)
    3. RSI (14) (Wilder 1978)
    4. MACD Crossover
    5. Drawdown desde máximo 52 semanas

FILOSOFÍA: Value + Momentum > Value solo (AQR research, Asness et al.).
El momentum evita el clásico "falling knife" del pure value investor.
"""

from __future__ import annotations

import logging

import numpy as np
import pandas as pd

logger = logging.getLogger(__name__)


def momentum_12_1m(prices: pd.Series) -> float | None:
    """Retorno 12 meses excluyendo último mes (Jegadeesh-Titman).

    Se excluye el último mes para evitar reversion de corto plazo.
    """
    if len(prices) < 252:
        return None
    # t-252 días (12 meses) a t-21 días (1 mes)
    start = prices.iloc[-252]
    end = prices.iloc[-21]
    if start <= 0:
        return None
    return (end / start) - 1


def price_vs_sma200(prices: pd.Series) -> float | None:
    """% diferencia entre precio actual y SMA 200.

    Sweet spot contrarian: -5% a -20% debajo = oportunidad sin distress.
    """
    if len(prices) < 200:
        return None
    sma_200 = prices.tail(200).mean()
    current = prices.iloc[-1]
    if sma_200 <= 0:
        return None
    return (current / sma_200) - 1


def rsi_14(prices: pd.Series) -> float | None:
    """RSI de 14 períodos (Wilder).

    < 30 oversold, < 40 interesante para value, > 70 overbought.
    """
    if len(prices) < 15:
        return None
    delta = prices.diff().dropna()
    gain = delta.where(delta > 0, 0)
    loss = -delta.where(delta < 0, 0)
    avg_gain = gain.rolling(14).mean().iloc[-1]
    avg_loss = loss.rolling(14).mean().iloc[-1]
    if avg_loss == 0:
        return 100.0
    rs = avg_gain / avg_loss
    return 100 - (100 / (1 + rs))


def macd_crossover(prices: pd.Series, days_lookback: int = 5) -> float | None:
    """Detecta crossover alcista de MACD en los últimos N días.

    Returns:
        1.0 si hubo crossover alcista en los últimos 5 días,
        0.5 si MACD > signal pero sin crossover reciente,
        0.0 si bajista.
    """
    if len(prices) < 35:
        return None
    ema_12 = prices.ewm(span=12, adjust=False).mean()
    ema_26 = prices.ewm(span=26, adjust=False).mean()
    macd = ema_12 - ema_26
    signal = macd.ewm(span=9, adjust=False).mean()

    recent = macd.tail(days_lookback + 1)
    recent_signal = signal.tail(days_lookback + 1)

    # Detectar cruce alcista: macd cruzó de abajo a arriba
    for i in range(1, len(recent)):
        if recent.iloc[i - 1] <= recent_signal.iloc[i - 1] and recent.iloc[i] > recent_signal.iloc[i]:
            return 1.0

    if macd.iloc[-1] > signal.iloc[-1]:
        return 0.5
    return 0.0


def drawdown_52w(prices: pd.Series) -> float | None:
    """Drawdown desde máximo 52 semanas.

    Returns:
        Decimal negativo (e.g., -0.35 = 35% debajo del máximo).
        Sweet spot: -30% a -50% (oportunidad sin distress total).
    """
    if len(prices) < 252:
        return None
    window = prices.tail(252)
    max_52w = window.max()
    current = prices.iloc[-1]
    if max_52w <= 0:
        return None
    return (current / max_52w) - 1


def calculate_all(data: dict) -> dict[str, float | None]:
    """Calcula los 5 indicadores de D4.

    Args:
        data: Dict con clave 'prices' (pd.Series de al menos 252 días).
    """
    prices = data.get("prices", pd.Series(dtype=float))
    if not isinstance(prices, pd.Series) or prices.empty:
        return {
            "momentum_12_1m": None,
            "price_vs_sma200": None,
            "rsi_14": None,
            "macd_crossover": None,
            "drawdown_52w": None,
        }
    return {
        "momentum_12_1m": momentum_12_1m(prices),
        "price_vs_sma200": price_vs_sma200(prices),
        "rsi_14": rsi_14(prices),
        "macd_crossover": macd_crossover(prices),
        "drawdown_52w": drawdown_52w(prices),
    }


INDICATOR_WEIGHTS = {
    "momentum_12_1m": 4,
    "price_vs_sma200": 3,
    "rsi_14": 3,
    "macd_crossover": 2,
    "drawdown_52w": 3,
}
