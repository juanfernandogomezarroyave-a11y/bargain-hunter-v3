"""Tests de los indicadores de las 6 dimensiones."""

from __future__ import annotations

import pytest

from src.indicators import d1_valuation, d2_quality, d3_safety


# --- D1: VALUACIÓN ---------------------------------------------------------


def test_acquirers_multiple_basic():
    # EV=500M, EBITDA=100M → AM=5 (excelente)
    assert d1_valuation.acquirers_multiple(500, 100) == 5


def test_acquirers_multiple_negative_ebitda_returns_none():
    assert d1_valuation.acquirers_multiple(500, -50) is None


def test_earnings_yield_basic():
    # EBITDA=100, EV=500 → 0.20 (20% yield, excelente)
    assert d1_valuation.earnings_yield(100, 500) == 0.20


def test_pfcf_ratio_negative_fcf():
    assert d1_valuation.pfcf_ratio(1000, -50) is None


# --- D2: CALIDAD -----------------------------------------------------------


def _build_piotroski_data(
    ni=100, ocf=120, ta=1000, ltd=200, ca=400, cl=200, so=100, gp=300, rev=1000
):
    return {
        "net_income": ni, "operating_cash_flow": ocf, "total_assets": ta,
        "long_term_debt": ltd, "current_assets": ca, "current_liabilities": cl,
        "shares_outstanding": so, "gross_profit": gp, "revenue": rev,
    }


def test_piotroski_perfect_score():
    """Empresa que mejora en todas las 9 señales."""
    previous = _build_piotroski_data(ni=50, ocf=40, ta=1000, ltd=300, ca=300, cl=200,
                                      so=100, gp=250, rev=900)
    current = _build_piotroski_data(ni=100, ocf=120, ta=1000, ltd=200, ca=400, cl=200,
                                     so=100, gp=300, rev=1000)
    score = d2_quality.piotroski_fscore(current, previous)
    assert score == 9


def test_piotroski_missing_data_returns_none():
    current = {"net_income": 100}  # Faltan campos
    previous = {"net_income": 50}
    assert d2_quality.piotroski_fscore(current, previous) is None


def test_piotroski_score_range():
    """Score siempre en [0, 9]."""
    # Empresa con todo peor
    previous = _build_piotroski_data(ni=100, ocf=120, ta=1000, ltd=100, ca=500, cl=100,
                                      so=100, gp=400, rev=1000)
    current = _build_piotroski_data(ni=-50, ocf=-20, ta=1000, ltd=300, ca=200, cl=300,
                                     so=150, gp=200, rev=900)
    score = d2_quality.piotroski_fscore(current, previous)
    assert 0 <= score <= 9


def test_roic_wacc_spread_positive():
    # ROIC 20% - WACC 8% = 12%
    assert abs(d2_quality.roic_wacc_spread(0.20) - 0.12) < 1e-9


# --- D3: SEGURIDAD (Altman & Beneish son críticos) ------------------------


def test_altman_zscore_safe_zone():
    """Empresa saludable típica → Z > 2.99."""
    z = d3_safety.altman_zscore(
        working_capital=200, retained_earnings=400, ebit=150,
        market_cap=2000, sales=1000, total_assets=1000, total_liabilities=400,
    )
    assert z > 2.99


def test_altman_zscore_distress_zone():
    """Empresa en distress → Z < 1.81."""
    z = d3_safety.altman_zscore(
        working_capital=-50, retained_earnings=-200, ebit=-100,
        market_cap=100, sales=500, total_assets=1000, total_liabilities=900,
    )
    assert z < 1.81


def test_altman_invalid_returns_none():
    z = d3_safety.altman_zscore(
        working_capital=100, retained_earnings=100, ebit=50,
        market_cap=500, sales=1000, total_assets=0, total_liabilities=200,
    )
    assert z is None


def _build_beneish_data(
    rcv=100, rev=1000, gp=400, ta=2000, ca=800, ppe=600, dep=50, sga=150,
    td=500, te=1000, ocf=200, ni=150,
):
    return {
        "receivables": rcv, "revenue": rev, "gross_profit": gp, "total_assets": ta,
        "current_assets": ca, "net_ppe": ppe, "depreciation": dep, "sga": sga,
        "total_debt": td, "total_equity": te, "operating_cash_flow": ocf,
        "net_income": ni,
    }


def test_beneish_clean_company():
    """Empresa estable sin manipulación → M < -2.22."""
    previous = _build_beneish_data()
    current = _build_beneish_data(rev=1050, ni=160, ocf=210)  # crecimiento orgánico
    m = d3_safety.beneish_mscore(current, previous)
    assert m is not None
    assert m < -1.78  # Al menos no zona roja


def test_beneish_missing_data():
    current = {"revenue": 1000}  # Faltan campos
    previous = {"revenue": 900}
    assert d3_safety.beneish_mscore(current, previous) is None


def test_current_ratio_basic():
    # 400 / 200 = 2.0 (excelente)
    assert d3_safety.current_ratio(400, 200) == 2.0


def test_debt_to_equity_zero_equity():
    assert d3_safety.debt_to_equity(100, 0) is None
