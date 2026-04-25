"""
Backtest: validación de la estrategia completa vía PyBroker walk-forward.

POR QUÉ PYBROKER (NO BACKTRADER, NO VECTORBT)
---------------------------------------------
    - Walk-forward nativo con múltiples ventanas (evita overfit)
    - Bootstrap nativo para intervalos de confianza
    - Ranking/rotational multi-asset (perfecto para top-N del screener)
    - Ingesta directa de pandas DataFrames
    - Mantenimiento activo 2024-2026

FLUJO DEL BACKTEST
------------------
    1. Universe histórico: tickers + prices + fundamentales POINT-IN-TIME
       (crítico: sin look-ahead bias).
    2. @pybroker.indicator para cada uno de los 28 indicadores.
    3. exec_fn: función ejecutada en cada rebalance mensual:
        - Computa el Bargain Score para todos los tickers en ese momento
        - Selecciona top-N (configurable, default 20)
        - Asigna pesos igual-peso o via HRP (del módulo portfolio)
    4. strategy.walkforward(windows=5, train_size=0.7):
        - 5 ventanas independientes out-of-sample
        - Bootstrap 1000 muestras para CI
    5. Output → QuantStats tear-sheet HTML.

OUTPUT ESPERADO
---------------
    - CAGR vs SPY
    - Sharpe, Sortino, Calmar
    - Max drawdown + duración
    - Win rate, profit factor
    - Turnover (implica costos de trading)
    - Intervalos de confianza 95% (bootstrap)

TODO Fase 4 (después de Fase 3):
    - Usar solo los indicadores que Fase 3 validó con IC positivo
    - Implementar PointInTimeDataLoader que lee de data/raw/edgar
    - @pybroker.indicator decorators para cada factor
    - strategy.walkforward con configuración de validation.backtest
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import date

import pandas as pd

logger = logging.getLogger(__name__)


@dataclass
class BacktestResult:
    """Resultado de backtest."""
    equity_curve: pd.Series
    returns: pd.Series
    metrics: dict[str, float]  # CAGR, Sharpe, Sortino, MaxDD, etc.
    ci_95: tuple[float, float]  # Bootstrap CI del CAGR
    trades: pd.DataFrame


def run_backtest(
    start_date: date,
    end_date: date,
    rebalance_frequency: str = "monthly",
    top_n: int = 20,
    walk_forward_windows: int = 5,
    bootstrap_samples: int = 1000,
) -> BacktestResult:
    """Corre backtest walk-forward de la estrategia Bargain Hunter.

    TODO Fase 4: implementar con PyBroker.
    """
    raise NotImplementedError("Implementar en Fase 4")
