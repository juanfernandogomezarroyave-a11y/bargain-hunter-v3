"""
Scorer: convierte valores crudos de indicadores en scores 0-100.

Soporta 3 direcciones:
  - higher_is_better: más alto = mejor (e.g., Earnings Yield)
  - lower_is_better:  más bajo = mejor (e.g., P/B, Acquirer's Multiple)
  - sweet_spot: hay un rango óptimo (e.g., drawdown entre -30% y -50%)

Este módulo es *puro*: solo matemáticas, sin I/O ni side effects.
"""

from __future__ import annotations

import numpy as np


def score_indicator(
    value: float | None,
    excellent: float,
    good: float,
    ok: float,
    direction: str = "higher_is_better",
    max_score: float = 100.0,
) -> float:
    """Convierte un valor crudo de indicador en score 0-max_score.

    Interpolación lineal entre umbrales:
        - value >= excellent → max_score (100%)
        - value == good      → max_score * 0.66
        - value == ok        → max_score * 0.33
        - value <  fail      → 0

    Args:
        value: Valor crudo del indicador (puede ser None/NaN → score 0).
        excellent: Umbral de excelencia.
        good: Umbral bueno.
        ok: Umbral mínimo aceptable.
        direction: "higher_is_better" | "lower_is_better" | "sweet_spot".
        max_score: Puntaje máximo (default 100).

    Returns:
        Score entre 0 y max_score.
    """
    if value is None or (isinstance(value, float) and np.isnan(value)):
        return 0.0

    if direction == "higher_is_better":
        return _score_higher_is_better(value, excellent, good, ok, max_score)
    elif direction == "lower_is_better":
        return _score_lower_is_better(value, excellent, good, ok, max_score)
    elif direction == "sweet_spot":
        return _score_sweet_spot(value, excellent, good, ok, max_score)
    else:
        raise ValueError(f"Dirección desconocida: '{direction}'")


def _score_higher_is_better(
    value: float, excellent: float, good: float, ok: float, max_score: float
) -> float:
    if value >= excellent:
        return max_score
    if value >= good:
        # Interpolar entre good (0.66) y excellent (1.0)
        frac = (value - good) / (excellent - good)
        return max_score * (0.66 + frac * 0.34)
    if value >= ok:
        frac = (value - ok) / (good - ok)
        return max_score * (0.33 + frac * 0.33)
    # Debajo de ok: decaimiento lineal hacia 0
    if value > 0:
        return max_score * 0.33 * (value / ok)
    return 0.0


def _score_lower_is_better(
    value: float, excellent: float, good: float, ok: float, max_score: float
) -> float:
    if value <= excellent:
        return max_score
    if value <= good:
        frac = (good - value) / (good - excellent)
        return max_score * (0.66 + frac * 0.34)
    if value <= ok:
        frac = (ok - value) / (ok - good)
        return max_score * (0.33 + frac * 0.33)
    # Encima de ok: decae hacia 0 con una cola razonable
    overshoot = (value - ok) / ok
    penalty = min(1.0, overshoot)
    return max_score * 0.33 * (1 - penalty)


def _score_sweet_spot(
    value: float, sweet: float, near: float, far: float, max_score: float
) -> float:
    """Sweet spot: 'sweet' = ideal, 'near' y 'far' marcan distancia aceptable."""
    distance = abs(value - sweet)
    near_distance = abs(near - sweet)
    far_distance = abs(far - sweet)

    if distance <= near_distance:
        frac = 1 - (distance / near_distance) if near_distance > 0 else 1
        return max_score * (0.66 + frac * 0.34)
    if distance <= far_distance:
        frac = 1 - ((distance - near_distance) / (far_distance - near_distance))
        return max_score * (0.33 + frac * 0.33)
    return max(0.0, max_score * 0.33 * (1 - (distance - far_distance) / far_distance))


def aggregate_dimension(
    indicator_scores: dict[str, float],
    indicator_weights: dict[str, float],
    dimension_max_points: float,
) -> float:
    """Combina scores individuales de indicadores en score de dimensión.

    Args:
        indicator_scores: {indicator_name: score_0_100}
        indicator_weights: {indicator_name: weight} (pesos relativos)
        dimension_max_points: Máximo de puntos que aporta esta dimensión (del perfil).

    Returns:
        Score de la dimensión en su escala (0 a dimension_max_points).
    """
    if not indicator_scores:
        return 0.0

    total_weight = sum(indicator_weights.get(k, 1) for k in indicator_scores)
    if total_weight == 0:
        return 0.0

    weighted_sum = sum(
        indicator_scores[k] * indicator_weights.get(k, 1)
        for k in indicator_scores
    )
    normalized_0_100 = weighted_sum / total_weight  # 0-100
    return (normalized_0_100 / 100) * dimension_max_points


def aggregate_bargain_score(
    dimension_scores: dict[str, float],
    profile_weights: dict[str, int],
) -> float:
    """Suma final de dimensiones para obtener Bargain Score 0-100.

    Args:
        dimension_scores: {d1_valuation: 20.5, d2_quality: 18.3, ...}
                          (cada valor en su escala absoluta según el perfil)
        profile_weights: {d1_valuation: 25, d2_quality: 20, ...}
                         (pesos del perfil, deben sumar 100)

    Returns:
        Bargain Score 0-100.
    """
    # dimension_scores ya vienen en su escala absoluta (e.g., D1 aporta 0-25)
    # así que solo las sumamos
    return sum(dimension_scores.values())
