"""
D3 — SEGURIDAD / ANTI-FRAUDE (15 pts en perfil balanced)

4 indicadores:
    1. Altman Z-Score — predicción de bancarrota
    2. Beneish M-Score — detección de manipulación de ganancias
    3. Debt/Equity
    4. Current Ratio

EVIDENCIA EMPÍRICA (LSEG 2010-2025):
    Beneish + Altman combinados → +862 bps/año sobre S&P 500.
    Esta es la dimensión con mejor backing académico del modelo.
    alphalens va a confirmar (o no) cuáles de los 4 cargan el alpha.
"""

from __future__ import annotations

import logging

logger = logging.getLogger(__name__)


def altman_zscore(
    working_capital: float,
    retained_earnings: float,
    ebit: float,
    market_cap: float,
    sales: float,
    total_assets: float,
    total_liabilities: float,
) -> float | None:
    """Altman Z-Score (1968) para empresas públicas manufactureras.

    Z = 1.2*A + 1.4*B + 3.3*C + 0.6*D + 1.0*E
        A = Working Capital / Total Assets
        B = Retained Earnings / Total Assets
        C = EBIT / Total Assets
        D = Market Cap / Total Liabilities
        E = Sales / Total Assets

    Interpretación:
        Z > 2.99    → SAFE zone
        1.81-2.99   → GREY zone
        Z < 1.81    → DISTRESS zone (alta probabilidad bancarrota 2-3 años)
    """
    try:
        if total_assets <= 0 or total_liabilities <= 0:
            return None
        a = working_capital / total_assets
        b = retained_earnings / total_assets
        c = ebit / total_assets
        d = market_cap / total_liabilities
        e = sales / total_assets
        return 1.2 * a + 1.4 * b + 3.3 * c + 0.6 * d + 1.0 * e
    except (TypeError, ZeroDivisionError):
        return None


def beneish_mscore(current: dict, previous: dict) -> float | None:
    """Beneish M-Score (1999) — probabilidad de manipulación de ganancias.

    M = -4.84 + 0.92*DSRI + 0.528*GMI + 0.404*AQI + 0.892*SGI
        + 0.115*DEPI - 0.172*SGAI + 4.679*TATA - 0.327*LVGI

    Interpretación:
        M < -2.22  → No manipulador probable
        M > -1.78  → Manipulador probable (WorldCom, Enron scored > -1.78)

    Requiere 8 ratios cross-year. Si falta data crítica → None.
    """
    required = [
        "receivables", "revenue", "gross_profit", "total_assets",
        "current_assets", "net_ppe", "depreciation", "sga",
        "total_debt", "total_equity", "operating_cash_flow", "net_income",
    ]
    if not all(current.get(f) is not None for f in required):
        return None
    if not all(previous.get(f) is not None for f in required):
        return None

    try:
        # DSRI: Days Sales in Receivables Index
        dsri = (
            (current["receivables"] / current["revenue"])
            / (previous["receivables"] / previous["revenue"])
        )

        # GMI: Gross Margin Index (previous/current → deterioro)
        gm_curr = current["gross_profit"] / current["revenue"]
        gm_prev = previous["gross_profit"] / previous["revenue"]
        gmi = gm_prev / gm_curr

        # AQI: Asset Quality Index
        non_ca_ppe_curr = (
            current["total_assets"] - current["current_assets"] - current["net_ppe"]
        ) / current["total_assets"]
        non_ca_ppe_prev = (
            previous["total_assets"] - previous["current_assets"] - previous["net_ppe"]
        ) / previous["total_assets"]
        aqi = non_ca_ppe_curr / non_ca_ppe_prev

        # SGI: Sales Growth Index
        sgi = current["revenue"] / previous["revenue"]

        # DEPI: Depreciation Index
        dep_rate_prev = previous["depreciation"] / (
            previous["depreciation"] + previous["net_ppe"]
        )
        dep_rate_curr = current["depreciation"] / (
            current["depreciation"] + current["net_ppe"]
        )
        depi = dep_rate_prev / dep_rate_curr

        # SGAI: SG&A Index
        sgai = (current["sga"] / current["revenue"]) / (
            previous["sga"] / previous["revenue"]
        )

        # TATA: Total Accruals to Total Assets
        tata = (
            current["net_income"] - current["operating_cash_flow"]
        ) / current["total_assets"]

        # LVGI: Leverage Index
        lvgi = (
            (current["total_debt"] / current["total_assets"])
            / (previous["total_debt"] / previous["total_assets"])
        )

        m = (
            -4.84
            + 0.92 * dsri
            + 0.528 * gmi
            + 0.404 * aqi
            + 0.892 * sgi
            + 0.115 * depi
            - 0.172 * sgai
            + 4.679 * tata
            - 0.327 * lvgi
        )
        return m
    except (TypeError, ZeroDivisionError, KeyError):
        return None


def debt_to_equity(total_debt: float, total_equity: float) -> float | None:
    """D/E Ratio. Apalancamiento financiero."""
    if total_equity is None or total_equity <= 0 or total_debt is None:
        return None
    return total_debt / total_equity


def current_ratio(current_assets: float, current_liabilities: float) -> float | None:
    """Current Ratio. Liquidez de corto plazo."""
    if current_liabilities is None or current_liabilities <= 0:
        return None
    if current_assets is None:
        return None
    return current_assets / current_liabilities


def calculate_all(data: dict) -> dict[str, float | None]:
    return {
        "altman_zscore": altman_zscore(
            data.get("working_capital"), data.get("retained_earnings"),
            data.get("ebit"), data.get("market_cap"), data.get("revenue"),
            data.get("total_assets"), data.get("total_liabilities"),
        ),
        "beneish_mscore": beneish_mscore(
            data.get("current_year_data", {}), data.get("previous_year_data", {})
        ),
        "debt_to_equity": debt_to_equity(
            data.get("total_debt"), data.get("total_equity")
        ),
        "current_ratio": current_ratio(
            data.get("current_assets"), data.get("current_liabilities")
        ),
    }


INDICATOR_WEIGHTS = {
    "altman_zscore": 5,
    "beneish_mscore": 4,
    "debt_to_equity": 3,
    "current_ratio": 3,
}
