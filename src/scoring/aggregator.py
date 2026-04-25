"""
Aggregator: orquestador principal del Bargain Score.

Flujo:
    1. Carga config (pesos del perfil activo, umbrales).
    2. Para cada ticker:
        - Calcula los 28 indicadores (6 módulos de dimensión)
        - Aplica overrides manuales si existen
        - Convierte cada indicador a score 0-100 via scorer
        - Agrega por dimensión (weighted average → puntos absolutos del perfil)
        - Suma dimensiones → Bargain Score 0-100
        - Clasifica (🔥 PREMIUM / 💰 GANGA / etc.)
    3. Retorna DataFrame ranked con toda la información.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

import pandas as pd

from src.config import (
    get_classification,
    get_profile_weights,
    get_threshold,
    load_config,
)
from src.indicators import (
    d1_valuation,
    d2_quality,
    d3_safety,
    d4_momentum,
    d5_catalysts,
    d6_volatility,
)
from src.scoring.scorer import aggregate_dimension, score_indicator

logger = logging.getLogger(__name__)

DIMENSION_MODULES = {
    "d1_valuation": d1_valuation,
    "d2_quality": d2_quality,
    "d3_safety": d3_safety,
    "d4_momentum": d4_momentum,
    "d5_catalysts": d5_catalysts,
    "d6_volatility": d6_volatility,
}


def load_overrides(path: Path | str = "data/overrides.json") -> dict[str, dict]:
    """Carga overrides manuales desde JSON.

    Formato esperado:
        {
          "TICKER": {
            "scores": {"indicator_name": valor_numerico},
            "notes": "Texto libre"
          }
        }
    """
    p = Path(path)
    if not p.exists():
        return {}
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def score_ticker(
    ticker: str,
    enriched_data: dict[str, Any],
    cfg: dict[str, Any] | None = None,
    overrides: dict[str, dict] | None = None,
) -> dict[str, Any]:
    """Calcula el Bargain Score completo para un ticker.

    Args:
        ticker: Símbolo.
        enriched_data: Dict con todos los inputs necesarios para las 6 dimensiones.
            Debe incluir: fundamentales actuales + año anterior, precios (pd.Series),
            market_prices (SPY), insider_transactions, etc.
        cfg: Config (si None, carga default).
        overrides: Dict de overrides manuales.

    Returns:
        Dict con: ticker, bargain_score, classification, d1-d6 scores,
        raw_indicators, applied_overrides.
    """
    if cfg is None:
        cfg = load_config()
    if overrides is None:
        overrides = load_overrides()

    profile_weights = get_profile_weights(cfg)
    ticker_overrides = overrides.get(ticker, {}).get("scores", {})

    # Paso 1: Calcular valores crudos de los 28 indicadores (6 dimensiones)
    raw_indicators: dict[str, float | None] = {}
    for dim_name, module in DIMENSION_MODULES.items():
        dim_data = enriched_data  # Todos los módulos leen del mismo dict
        try:
            dim_raw = module.calculate_all(dim_data)
            raw_indicators.update(dim_raw)
        except Exception as e:
            logger.warning(f"{ticker}: error en {dim_name}: {e}")

    # Paso 2: Aplicar overrides a valores crudos
    applied_overrides = []
    for ind_name, override_val in ticker_overrides.items():
        if ind_name in raw_indicators:
            raw_indicators[ind_name] = override_val
            applied_overrides.append(ind_name)

    # Paso 3: Convertir cada indicador crudo a score 0-100
    indicator_scores = _score_all_indicators(raw_indicators, cfg)

    # Paso 4: Agregar por dimensión (score en puntos absolutos del perfil)
    dimension_scores = {}
    for dim_name, module in DIMENSION_MODULES.items():
        dim_max_points = profile_weights[dim_name]
        dim_indicator_scores = {
            k: indicator_scores[k]
            for k in module.INDICATOR_WEIGHTS
            if k in indicator_scores
        }
        dimension_scores[dim_name] = aggregate_dimension(
            dim_indicator_scores, module.INDICATOR_WEIGHTS, dim_max_points
        )

    # Paso 5: Bargain Score final
    bargain_score = sum(dimension_scores.values())
    classification = get_classification(bargain_score, cfg)

    return {
        "ticker": ticker,
        "bargain_score": round(bargain_score, 2),
        "classification": classification["label"],
        "action": classification["action"],
        **{k: round(v, 2) for k, v in dimension_scores.items()},
        "raw_indicators": raw_indicators,
        "indicator_scores": indicator_scores,
        "applied_overrides": applied_overrides,
        "override_notes": overrides.get(ticker, {}).get("notes", ""),
        "current_price": enriched_data.get("current_price"),
    }


def _score_all_indicators(
    raw: dict[str, float | None], cfg: dict[str, Any]
) -> dict[str, float]:
    """Convierte valores crudos a scores 0-100 usando umbrales de config."""
    scores = {}
    for ind_name, value in raw.items():
        try:
            th = get_threshold(ind_name, cfg)
            scores[ind_name] = score_indicator(
                value=value,
                excellent=th["excellent"],
                good=th["good"],
                ok=th["ok"],
                direction=th["direction"],
            )
        except KeyError:
            logger.debug(f"Indicador {ind_name} sin umbrales, score=0")
            scores[ind_name] = 0.0
    return scores


def screen_universe(
    universe: pd.DataFrame,
    enrichment_fn,
    cfg: dict[str, Any] | None = None,
    top_n: int | None = None,
    progress_callback=None,
) -> pd.DataFrame:
    """Corre el screener sobre todo el universo.

    Args:
        universe: DataFrame con al menos columna 'ticker'.
        enrichment_fn: Función que recibe ticker y retorna dict con datos para scoring.
                       (En Fase 1 será edgar_client + price_client.)
        cfg: Config.
        top_n: Si se indica, retorna solo top N.

    Returns:
        DataFrame con columnas: ticker, bargain_score, classification,
        d1_valuation, ..., d6_volatility.
    """
    if cfg is None:
        cfg = load_config()

    overrides = load_overrides()
    results = []
    total = len(universe)

    for i, (_, row) in enumerate(universe.iterrows(), 1):
        ticker = row["ticker"]
        print(f"[{i:>4}/{total}] {ticker:<6} ...", end="", flush=True)
        try:
            enriched = enrichment_fn(ticker)
            if enriched is None:
                print(" skip", flush=True)
                continue
            result = score_ticker(ticker, enriched, cfg, overrides)
            result["sector"] = row.get("sector")
            result["name"] = row.get("name")
            results.append(result)
            print(f" score={result['bargain_score']:.1f}", flush=True)
        except Exception as e:
            print(f" ERROR: {e}", flush=True)
            logger.warning(f"{ticker}: skip por error: {e}")
        finally:
            if progress_callback:
                progress_callback(ticker, i, total)

    if not results:
        return pd.DataFrame()

    df = pd.DataFrame(results)
    df = df.sort_values("bargain_score", ascending=False).reset_index(drop=True)

    if top_n:
        df = df.head(top_n)

    return df
