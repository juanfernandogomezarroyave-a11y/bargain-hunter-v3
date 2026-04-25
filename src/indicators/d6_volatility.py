"""
D6 — VOLATILIDAD & PERFIL DE RIESGO (10 pts en perfil balanced)

3 indicadores:
    1. Volatilidad 36 meses (anualizada)
    2. Beta
    3. Net Payout Yield (Dividendo + Recompras)

INSPIRACIÓN: Pim van Vliet & David Blitz — Conservative Formula (Robeco 2018).
Datos desde 1929: portfolios low-vol con high payout yield generaron 15.1% CAGR.
La "anomalía de baja volatilidad" contradice CAPM: menos riesgo → más retorno.
"""

from __future__ import annotations

import logging

import numpy as np
import pandas as pd

logger = logging.getLogger(__name__)

TRADING_DAYS_PER_YEAR = 252


def volatility_36m(prices: pd.Series) -> float | None:
    """Volatilidad anualizada de 36 meses (756 días trading).

    Returns:
        Std anualizada de retornos diarios. 0.20 = 20% anual.
    """
    if len(prices) < 500:  # Aceptamos mínimo 2 años en vez de 3 estrictos
        return None
    returns = prices.pct_change().dropna()
    return returns.std() * np.sqrt(TRADING_DAYS_PER_YEAR)


def beta(
    stock_prices: pd.Series, market_prices: pd.Series, window: int = 252
) -> float | None:
    """Beta vs mercado (default SPY, ventana 1 año).

    Beta < 1: menos volátil que mercado (defensivo).
    Beta = 1: se mueve con mercado.
    Beta > 1: más volátil que mercado (agresivo).
    """
    stock_returns = stock_prices.pct_change().dropna().tail(window)
    market_returns = market_prices.pct_change().dropna().tail(window)

    # Alinear fechas
    aligned = pd.concat([stock_returns, market_returns], axis=1, join="inner").dropna()
    if len(aligned) < 50:
        return None

    cov = aligned.iloc[:, 0].cov(aligned.iloc[:, 1])
    var_market = aligned.iloc[:, 1].var()
    if var_market == 0:
        return None
    return cov / var_market


def net_payout_yield(
    dividends_paid: float, share_repurchases: float, market_cap: float
) -> float | None:
    """Total shareholder yield = (Dividendos + Recompras netas) / Market Cap.

    Más robusto que dividend yield solo, porque captura el retorno total al accionista.
    Algunas empresas prefieren recompras (Apple) sobre dividendos.
    """
    if market_cap is None or market_cap <= 0:
        return None
    divs = dividends_paid if dividends_paid else 0
    repurch = share_repurchases if share_repurchases else 0
    total_payout = divs + repurch
    return total_payout / market_cap


def calculate_all(data: dict) -> dict[str, float | None]:
    return {
        "volatility_36m": volatility_36m(data.get("prices", pd.Series())),
        "beta": beta(
            data.get("prices", pd.Series()),
            data.get("market_prices", pd.Series()),
        ),
        "net_payout_yield": net_payout_yield(
            data.get("dividends_paid"),
            data.get("share_repurchases"),
            data.get("market_cap"),
        ),
    }


INDICATOR_WEIGHTS = {
    "volatility_36m": 4,
    "beta": 3,
    "net_payout_yield": 3,
}
