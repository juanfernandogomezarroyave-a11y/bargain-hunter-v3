"""
D1 — VALUACIÓN (25 pts en perfil balanced)

6 indicadores:
    1. Acquirer's Multiple (EV/EBITDA) — Carlisle
    2. Earnings Yield (EBITDA/EV) — Greenblatt Magic Formula
    3. P/B (Price to Book)
    4. P/FCF (Price to Free Cash Flow)
    5. Dividend Yield (señal de precio deprimido)
    6. PEG Ratio

REGLA: Todas las funciones son puras. Reciben dict con fundamentales + price,
       retornan float (valor del indicador). Las conversiones a score las hace
       el scorer.
"""

from __future__ import annotations

import logging

logger = logging.getLogger(__name__)


def acquirers_multiple(enterprise_value: float, ebitda: float) -> float | None:
    """Acquirer's Multiple = EV / EBITDA (Carlisle).

    Más bajo = más barato. Un AM < 5 históricamente superó S&P500 por >10pp/año.

    Returns:
        EV/EBITDA, o None si EBITDA <= 0 (empresa no-earner).
    """
    if ebitda is None or ebitda <= 0 or enterprise_value is None:
        return None
    return enterprise_value / ebitda


def earnings_yield(ebitda: float, enterprise_value: float) -> float | None:
    """Earnings Yield = EBITDA / EV (inverso del Acquirer's Multiple).

    Este es Greenblatt's half-of-magic-formula.
    Más alto = más yield por dólar invertido.

    Returns:
        EBITDA/EV como decimal (0.15 = 15% yield).
    """
    if enterprise_value is None or enterprise_value <= 0:
        return None
    if ebitda is None:
        return None
    return ebitda / enterprise_value


def pb_ratio(market_cap: float, book_value_equity: float) -> float | None:
    """Price to Book = Market Cap / Total Equity."""
    if market_cap is None:
        return None
    if book_value_equity is None or book_value_equity <= 0:
        return None
    return market_cap / book_value_equity


def pfcf_ratio(market_cap: float, free_cash_flow: float) -> float | None:
    """Price to Free Cash Flow.

    Más robusto que P/E porque FCF es más difícil de manipular que net income.
    """
    if market_cap is None:
        return None
    if free_cash_flow is None or free_cash_flow <= 0:
        return None
    return market_cap / free_cash_flow


def dividend_yield_signal(dividend_per_share: float, price: float) -> float | None:
    """Dividend Yield. Yield anormalmente alto → precio deprimido → señal value.

    CUIDADO: un yield >10% suele ser dividend trap (recorte inminente).
    El scorer debe penalizar extremos.
    """
    if price is None or price <= 0 or dividend_per_share is None:
        return 0.0
    return dividend_per_share / price


def peg_ratio(pe_ratio: float, growth_rate: float) -> float | None:
    """PEG = P/E / Growth Rate (en %). Más bajo = más barato ajustado por crecimiento.

    Lynch argumenta que PEG < 1 es atractivo independiente del P/E.
    """
    if pe_ratio is None or pe_ratio <= 0:
        return None
    if growth_rate is None or growth_rate <= 0:
        return None
    return pe_ratio / (growth_rate * 100)


def calculate_all(data: dict) -> dict[str, float | None]:
    """Calcula los 6 indicadores de D1 para un ticker.

    Args:
        data: Dict con claves: enterprise_value, ebitda, market_cap,
              book_value_equity, free_cash_flow, dividend_per_share,
              price, pe_ratio, growth_rate.

    Returns:
        Dict {indicator_name: value}.
    """
    return {
        "acquirers_multiple": acquirers_multiple(
            data.get("enterprise_value"), data.get("ebitda")
        ),
        "earnings_yield": earnings_yield(
            data.get("ebitda"), data.get("enterprise_value")
        ),
        "pb_ratio": pb_ratio(data.get("market_cap"), data.get("book_value_equity")),
        "pfcf_ratio": pfcf_ratio(data.get("market_cap"), data.get("free_cash_flow")),
        "dividend_yield": dividend_yield_signal(
            data.get("dividend_per_share"), data.get("price")
        ),
        "peg_ratio": peg_ratio(data.get("pe_ratio"), data.get("growth_rate")),
    }


# Pesos internos de los 6 indicadores dentro de D1 (del documento del modelo)
INDICATOR_WEIGHTS = {
    "acquirers_multiple": 5,
    "earnings_yield": 5,
    "pb_ratio": 4,
    "pfcf_ratio": 5,
    "dividend_yield": 3,
    "peg_ratio": 3,
}
