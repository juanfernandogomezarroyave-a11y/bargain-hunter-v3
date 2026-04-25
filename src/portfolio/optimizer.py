"""
Portfolio Optimizer: del ranking del screener al portafolio ejecutable.

Usa PyPortfolioOpt para:
    1. Construir matriz de covarianza robusta (Ledoit-Wolf shrinkage)
    2. Optimizar pesos (HRP por default, más robusto que Max Sharpe)
    3. DiscreteAllocation: convertir pesos % → número exacto de acciones
       según capital disponible (directamente ejecutable en Schwab)

MÉTODOS DISPONIBLES:
    - hrp (Hierarchical Risk Parity, López de Prado) — RECOMENDADO
    - max_sharpe (clásico Markowitz, sensible a errores de input)
    - min_variance
    - risk_parity

TODO Fase 2:
    - Implementar fetch de precios 1 año para top_n tickers
    - Calcular expected returns (mean historical o CAPM)
    - Correr optimización según método de config
    - Retornar tanto pesos continuos como discretos (#acciones)
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

import pandas as pd

logger = logging.getLogger(__name__)


@dataclass
class PortfolioAllocation:
    """Resultado de optimización."""
    weights: dict[str, float]           # Pesos continuos (suman 1)
    discrete: dict[str, int]             # Número de acciones a comprar
    leftover_cash: float                 # Capital sin asignar
    expected_return: float | None
    volatility: float | None
    sharpe_ratio: float | None
    method: str


def optimize_portfolio(
    top_tickers: list[str],
    capital_usd: float,
    method: str = "hrp",
    max_weight: float = 0.10,
    min_weight: float = 0.02,
    lookback_years: int = 1,
) -> PortfolioAllocation:
    """Optimiza pesos del portafolio.

    Args:
        top_tickers: Lista de tickers del top-N del screener.
        capital_usd: Capital disponible.
        method: 'hrp' | 'max_sharpe' | 'min_variance' | 'risk_parity'.
        max_weight: Límite superior por posición.
        min_weight: Límite inferior por posición.
        lookback_years: Años de histórico para covarianza.

    Returns:
        PortfolioAllocation con pesos continuos y discretos.

    TODO Fase 2:
        - fetch prices vía price_client
        - expected_returns.mean_historical_return
        - risk_models.CovarianceShrinkage().ledoit_wolf()
        - HRPOpt o EfficientFrontier según método
        - DiscreteAllocation(weights, latest_prices, total_portfolio_value=capital_usd)
    """
    raise NotImplementedError("Implementar en Fase 2")
