"""
Factor Analysis: validación estadística de los 28 indicadores via alphalens.

POR QUÉ ES CRÍTICO
------------------
El insight del stack analysis: probablemente 8-12 de los 28 indicadores cargan
el 90% del alpha. Los otros 16-20 añaden ruido y overhead computacional.

alphalens responde para cada indicador:
    - Information Coefficient (IC): correlación entre ranking del factor
      y retornos forward. IC > 0.05 sostenido = factor tiene edge real.
    - IC Statistics: mean, std, skew, kurtosis, IC-IR (Sharpe del IC)
    - Quantile returns: retornos del Q1 vs Q5 (top vs bottom del factor)
    - Turnover: qué tan volátil es el ranking (afecta costos de trading)
    - Factor autocorrelation: persistencia del factor

DECISIÓN QUE HABILITA
---------------------
Este módulo te permite cortar los indicadores ruidosos. Después de correr esto:
    - Indicadores con IC > 0.03 y p-value < 0.05 → mantener
    - Indicadores con IC ~ 0 → eliminar del modelo
    - Indicadores con IC negativo → INVERTIR la lógica

Esto es lo que ningún retail quant hace. Es la diferencia entre astrología
con 28 señales y un modelo con evidencia estadística de los 8-12 que sirven.

TODO Fase 3:
    - fetch histórico 10 años de los N tickers del universo
    - calcular cada indicador panel (tickers × fechas)
    - get_clean_factor_and_forward_returns()
    - create_full_tear_sheet()
    - extraer IC ranking → guardar en data/processed/ic_ranking.csv
"""

from __future__ import annotations

import logging
from pathlib import Path

import pandas as pd

logger = logging.getLogger(__name__)


def compute_factor_ic(
    factor_values: pd.DataFrame,
    forward_returns: pd.DataFrame,
    periods: list[int] = [1, 5, 10, 21, 63],
) -> pd.DataFrame:
    """Computa Information Coefficient (Spearman) de un factor en múltiples períodos.

    Args:
        factor_values: MultiIndex (date, ticker) → valor del factor.
        forward_returns: MultiIndex (date, ticker) → retornos forward.
        periods: Horizontes a evaluar (días).

    Returns:
        DataFrame con IC mean, std, IR por período.

    TODO Fase 3:
        Implementar con alphalens.utils.get_clean_factor_and_forward_returns()
        + alphalens.performance.factor_information_coefficient()
    """
    raise NotImplementedError("Implementar en Fase 3")


def rank_all_indicators(
    panel_data: pd.DataFrame,
    output_path: Path | None = None,
) -> pd.DataFrame:
    """Corre análisis IC para los 28 indicadores del modelo.

    Returns:
        DataFrame ranked por IC-IR con: indicator_name, ic_mean, ic_std,
        ic_ir, quantile_spread, p_value, recommendation.

    TODO Fase 3: loop sobre los 28 indicadores, llamar compute_factor_ic,
                 recomendar keep/drop/invert basado en thresholds.
    """
    raise NotImplementedError("Implementar en Fase 3")
