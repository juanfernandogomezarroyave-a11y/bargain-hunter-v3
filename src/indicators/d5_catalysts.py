"""
D5 — CATALIZADORES (15 pts en perfil balanced)

4 indicadores:
    1. Insider Buying (Form 4 SEC)
    2. Institutional Accumulation (Form 13F)
    3. Short Interest
    4. Analyst Consensus + Upside al target price

Esta dimensión responde: "¿qué va a mover el precio en los próximos 3-12 meses?"
Una acción puede estar barata años sin catalizador.

Catalizadores cualitativos (vía overrides manuales):
    - Nuevo CEO con track record
    - Spin-off / split
    - Entrada de activista
    - Recompra agresiva anunciada
    - M&A target lógico
"""

from __future__ import annotations

import logging

logger = logging.getLogger(__name__)


def insider_buying_score(insider_transactions: list[dict]) -> float | None:
    """Score basado en net buying de insiders últimos 180 días.

    Args:
        insider_transactions: Lista de dicts con 'type' ('buy'|'sell') y 'shares'.

    Returns:
        Score crudo: número neto de compras recientes (positive = buys, negative = sells).
        >3 = señal fuerte, >1 = moderada, <0 = negativa.
    """
    if not insider_transactions:
        return 0.0
    buys = sum(1 for t in insider_transactions if t.get("type") == "buy")
    sells = sum(1 for t in insider_transactions if t.get("type") == "sell")
    return float(buys - sells)


def institutional_ownership(pct_held_by_institutions: float) -> float | None:
    """% de free float en manos de instituciones.

    Sweet spot: 60-80% (institutional interest sin overcrowding).
    <30% = ignorada por instituciones (podría ser oportunidad o red flag).
    >90% = muy popular, poco upside.
    """
    if pct_held_by_institutions is None:
        return None
    return pct_held_by_institutions


def short_interest_signal(short_interest_pct_float: float) -> float | None:
    """% del float en posición corta.

    Sweet spot: 5-15% (tensión alcista posible squeeze).
    <2% = poco interés bajista (bueno pero no catalizador).
    >20% = distress serio, el mercado apuesta a bancarrota.
    """
    if short_interest_pct_float is None:
        return None
    return short_interest_pct_float


def analyst_upside(target_price: float, current_price: float) -> float | None:
    """% upside al consensus target price.

    >30% = analistas muy bullish (señal fuerte si + recommendation < 2.0).
    0-10% = mercado eficientemente valorado.
    <0 = analistas ven downside.
    """
    if target_price is None or current_price is None or current_price <= 0:
        return None
    return (target_price / current_price) - 1


def calculate_all(data: dict) -> dict[str, float | None]:
    return {
        "insider_buying": insider_buying_score(data.get("insider_transactions", [])),
        "institutional_own": institutional_ownership(
            data.get("pct_held_by_institutions")
        ),
        "short_interest": short_interest_signal(
            data.get("short_interest_pct_float")
        ),
        "analyst_upside": analyst_upside(
            data.get("target_price"), data.get("current_price")
        ),
    }


INDICATOR_WEIGHTS = {
    "insider_buying": 4,
    "institutional_own": 4,
    "short_interest": 3,
    "analyst_upside": 4,
}
