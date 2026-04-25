"""
D2 — CALIDAD DEL NEGOCIO (20 pts en perfil balanced)

5 indicadores:
    1. Return on Capital (EBIT/Capital Invertido) — Greenblatt
    2. Piotroski F-Score (9 señales binarias)
    3. Gross Margin Stability
    4. FCF / Net Income Ratio (calidad de ganancias)
    5. ROIC - WACC Spread (creación de valor real)

PIOTROSKI F-SCORE — LAS 9 SEÑALES:
    Rentabilidad (4):
        1. Net income positivo
        2. Operating cash flow positivo
        3. ROA mejorando año a año
        4. Operating cash flow > net income (no manipulación)
    Apalancamiento (3):
        5. Deuda largo plazo decreciente
        6. Current ratio mejorando
        7. No emisión de nuevas acciones
    Eficiencia (2):
        8. Gross margin mejorando
        9. Asset turnover mejorando
"""

from __future__ import annotations

import logging

logger = logging.getLogger(__name__)


def return_on_capital(ebit: float, invested_capital: float) -> float | None:
    """ROC = EBIT / (Net Working Capital + Net Fixed Assets).

    Definición de Greenblatt (no usar ROE que tiene ruido de apalancamiento).
    """
    if invested_capital is None or invested_capital <= 0 or ebit is None:
        return None
    return ebit / invested_capital


def piotroski_fscore(current: dict, previous: dict) -> int | None:
    """F-Score de 0-9 sumando 9 señales binarias.

    Args:
        current: Fundamentales año actual.
        previous: Fundamentales año anterior.

    Returns:
        Entero 0-9. None si faltan datos críticos.
    """
    required_fields = [
        "net_income", "operating_cash_flow", "total_assets",
        "long_term_debt", "current_assets", "current_liabilities",
        "shares_outstanding", "gross_profit", "revenue",
    ]
    if not all(current.get(f) is not None for f in required_fields):
        return None
    if not all(previous.get(f) is not None for f in required_fields):
        return None

    score = 0

    # 1. Net income positivo
    if current["net_income"] > 0:
        score += 1

    # 2. Operating cash flow positivo
    if current["operating_cash_flow"] > 0:
        score += 1

    # 3. ROA mejorando
    roa_curr = current["net_income"] / current["total_assets"]
    roa_prev = previous["net_income"] / previous["total_assets"]
    if roa_curr > roa_prev:
        score += 1

    # 4. OCF > Net Income (quality of earnings)
    if current["operating_cash_flow"] > current["net_income"]:
        score += 1

    # 5. Long-term debt decreciendo
    if current["long_term_debt"] < previous["long_term_debt"]:
        score += 1

    # 6. Current ratio mejorando
    cr_curr = current["current_assets"] / current["current_liabilities"]
    cr_prev = previous["current_assets"] / previous["current_liabilities"]
    if cr_curr > cr_prev:
        score += 1

    # 7. No emisión de nuevas acciones
    if current["shares_outstanding"] <= previous["shares_outstanding"]:
        score += 1

    # 8. Gross margin mejorando
    gm_curr = current["gross_profit"] / current["revenue"]
    gm_prev = previous["gross_profit"] / previous["revenue"]
    if gm_curr > gm_prev:
        score += 1

    # 9. Asset turnover mejorando
    at_curr = current["revenue"] / current["total_assets"]
    at_prev = previous["revenue"] / previous["total_assets"]
    if at_curr > at_prev:
        score += 1

    return score


def gross_margin(gross_profit: float, revenue: float) -> float | None:
    """Gross Margin = Gross Profit / Revenue. Proxy de pricing power / moat."""
    if revenue is None or revenue <= 0 or gross_profit is None:
        return None
    return gross_profit / revenue


def fcf_to_ni_ratio(free_cash_flow: float, net_income: float) -> float | None:
    """FCF / Net Income. Ratio > 1 = ganancias respaldadas por cash.

    Ratio < 0.5 sostenido = red flag (ganancias contables sin cash real).
    """
    if net_income is None or net_income <= 0 or free_cash_flow is None:
        return None
    return free_cash_flow / net_income


def roic_wacc_spread(roic: float, wacc: float = 0.08) -> float | None:
    """Spread ROIC - WACC. Si > 0, crea valor; si < 0, destruye valor.

    WACC default = 8% (assumption razonable para USA blue chips).
    """
    if roic is None:
        return None
    return roic - wacc


def calculate_all(data: dict) -> dict[str, float | None]:
    """Calcula los 5 indicadores de D2."""
    return {
        "return_on_capital": return_on_capital(
            data.get("ebit"), data.get("invested_capital")
        ),
        "piotroski_fscore": piotroski_fscore(
            data.get("current_year_data", {}), data.get("previous_year_data", {})
        ),
        "gross_margin": gross_margin(
            data.get("gross_profit"), data.get("revenue")
        ),
        "fcf_to_ni_ratio": fcf_to_ni_ratio(
            data.get("free_cash_flow"), data.get("net_income")
        ),
        "roic_wacc_spread": roic_wacc_spread(data.get("roic")),
    }


INDICATOR_WEIGHTS = {
    "return_on_capital": 5,
    "piotroski_fscore": 4,
    "gross_margin": 3,
    "fcf_to_ni_ratio": 4,
    "roic_wacc_spread": 4,
}
