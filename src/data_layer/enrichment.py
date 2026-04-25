"""
Enrichment: ensambla todos los inputs necesarios para score_ticker().

Orquesta:
    - price_client: precios históricos + market cap / info
    - yfinance: fundamentales anuales (income stmt, balance sheet, cash flow)
    - yfinance: insider transactions, institutional ownership, short interest

Returns un dict 'enriched_data' listo para pasar a score_ticker() / screen_universe().
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

import pandas as pd
import yfinance as yf

from src.data_layer.price_client import fetch_market_cap_and_info, fetch_prices

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Helpers de extracción de DataFrames de yfinance
# ---------------------------------------------------------------------------

def _get(df: pd.DataFrame, candidates: list[str], col: int = 0) -> float | None:
    """Busca la primera fila que coincida con algún nombre candidato."""
    if df is None or df.empty:
        return None
    for name in candidates:
        if name in df.index:
            try:
                val = df.loc[name].iloc[col]
                return None if pd.isna(val) else float(val)
            except Exception:
                continue
    return None


def _build_year_snapshot(fin: pd.DataFrame, bs: pd.DataFrame, cf: pd.DataFrame, col: int) -> dict:
    """Extrae un snapshot anual de los estados financieros de yfinance."""
    return {
        # Income statement
        "revenue":            _get(fin, ["Total Revenue", "Revenue"], col),
        "gross_profit":       _get(fin, ["Gross Profit"], col),
        "ebit":               _get(fin, ["EBIT", "Operating Income"], col),
        "net_income":         _get(fin, ["Net Income", "Net Income Common Stockholders"], col),
        "sga":                _get(fin, ["Selling General Administrative", "Selling General And Administration"], col),
        "depreciation":       _get(fin, ["Reconciled Depreciation", "Depreciation And Amortization In Income Statement",
                                         "Depreciation Amortization Depletion"], col),
        # Balance sheet
        "total_assets":       _get(bs, ["Total Assets"], col),
        "current_assets":     _get(bs, ["Current Assets"], col),
        "current_liabilities":_get(bs, ["Current Liabilities"], col),
        "total_debt":         _get(bs, ["Total Debt"], col),
        "long_term_debt":     _get(bs, ["Long Term Debt"], col),
        "total_equity":       _get(bs, ["Stockholders Equity", "Total Equity Gross Minority Interest"], col),
        "receivables":        _get(bs, ["Receivables", "Accounts Receivable", "Net Receivables"], col),
        "inventory":          _get(bs, ["Inventory"], col),
        "net_ppe":            _get(bs, ["Net PPE"], col),
        "retained_earnings":  _get(bs, ["Retained Earnings"], col),
        "shares_outstanding": _get(bs, ["Ordinary Shares Number", "Share Issued"], col),
        # Cash flow
        "operating_cash_flow":_get(cf, ["Operating Cash Flow", "Cash From Operations"], col),
        "capex":              _get(cf, ["Capital Expenditure"], col),
        "free_cash_flow":     _get(cf, ["Free Cash Flow"], col),
        "dividends_paid":     _get(cf, ["Common Stock Dividend Paid", "Dividends Paid",
                                        "Payment Of Dividends", "Cash Dividends Paid"], col),
        "share_repurchases":  _get(cf, ["Repurchase Of Capital Stock", "Common Stock Repurchase",
                                        "Repurchase Of Common Stock"], col),
    }


def _fetch_insider_transactions_yf(ticker: str) -> list[dict]:
    """Descarga transacciones de insiders desde yfinance."""
    try:
        df = yf.Ticker(ticker).insider_transactions
        if df is None or df.empty:
            return []
        results = []
        for _, row in df.iterrows():
            tx = str(row.get("Transaction", "")).lower()
            if any(k in tx for k in ("purchase", "buy", "acquisition")):
                kind = "buy"
            elif any(k in tx for k in ("sale", "sell", "disposition")):
                kind = "sell"
            else:
                continue
            shares = row.get("Shares") or 0
            results.append({"type": kind, "shares": float(shares)})
        return results
    except Exception as e:
        logger.debug(f"insider_transactions error {ticker}: {e}")
        return []


# ---------------------------------------------------------------------------
# Función principal
# ---------------------------------------------------------------------------

def build_enriched_data(
    ticker: str,
    spy_prices: pd.Series,
    cache_dir: Path | None = None,
) -> dict[str, Any] | None:
    """Ensambla todos los inputs necesarios para score_ticker().

    Args:
        ticker:     Símbolo (e.g., "AAPL").
        spy_prices: Serie de precios de cierre del SPY (para beta y D6).
        cache_dir:  Directorio de cache de precios.

    Returns:
        Dict listo para score_ticker(), o None si no hay datos suficientes.
    """
    cache_dir = cache_dir or Path("data/raw/prices")

    # 1. Precios históricos
    price_df = fetch_prices(ticker, period="3y", cache_dir=cache_dir)
    if price_df.empty:
        logger.warning(f"{ticker}: sin datos de precio")
        return None
    prices = price_df["Close"].squeeze()

    # 2. Info básica (market cap, PE, target price, etc.)
    info_dict = fetch_market_cap_and_info(ticker)
    market_cap = info_dict.get("market_cap")
    price = info_dict.get("price") or (float(prices.iloc[-1]) if not prices.empty else None)

    # 3. Fundamentales anuales desde yfinance
    try:
        yft = yf.Ticker(ticker)
        fin = yft.financials       # income statement (cols = fechas anuales)
        bs  = yft.balance_sheet    # balance sheet
        cf  = yft.cashflow         # cash flow statement
    except Exception as e:
        logger.warning(f"{ticker}: error descargando financials: {e}")
        return None

    if fin is None or fin.empty or bs is None or bs.empty:
        logger.warning(f"{ticker}: financials vacíos")
        return None

    curr = _build_year_snapshot(fin, bs, cf, col=0)
    prev = _build_year_snapshot(fin, bs, cf, col=1) if fin.shape[1] > 1 else {}

    # 4. Derivados calculados
    ebit           = curr.get("ebit")
    ebitda_row     = _get(fin, ["EBITDA"], 0)
    depreciation   = curr.get("depreciation") or 0
    ebitda         = ebitda_row or ((ebit or 0) + depreciation or None)

    total_assets        = curr.get("total_assets")
    total_equity        = curr.get("total_equity")
    total_debt          = curr.get("total_debt") or 0
    current_assets      = curr.get("current_assets")
    current_liabilities = curr.get("current_liabilities")
    retained_earnings   = curr.get("retained_earnings")

    cash = _get(bs, ["Cash And Cash Equivalents",
                      "Cash Cash Equivalents And Short Term Investments",
                      "Cash And Cash Equivalents And Short Term Investments"], 0) or 0

    enterprise_value = None
    if market_cap:
        enterprise_value = market_cap + total_debt - cash

    working_capital = None
    if current_assets is not None and current_liabilities is not None:
        working_capital = current_assets - current_liabilities

    total_liabilities = None
    if total_assets is not None and total_equity is not None:
        total_liabilities = total_assets - total_equity

    invested_capital = None
    if total_equity is not None:
        invested_capital = total_equity + total_debt - cash

    roic = None
    if ebit and invested_capital and invested_capital > 0:
        roic = ebit / invested_capital

    # 5. Catalizadores desde yfinance .info
    try:
        yf_info        = yft.info
        pct_inst       = yf_info.get("heldPercentInstitutions")
        short_pct      = yf_info.get("shortPercentOfFloat")
        target_price   = yf_info.get("targetMeanPrice")
        dividend_rate  = yf_info.get("dividendRate") or 0
        pe_ratio       = yf_info.get("trailingPE") or yf_info.get("forwardPE")
        growth_rate    = yf_info.get("earningsGrowth") or yf_info.get("revenueGrowth")
    except Exception:
        pct_inst = short_pct = target_price = pe_ratio = growth_rate = None
        dividend_rate = 0

    dividend_per_share = dividend_rate  # anualizado

    # 6. Insider transactions
    insider_txs = _fetch_insider_transactions_yf(ticker)

    # 7. Normalizar flujos de efectivo (yfinance a veces los da negativos)
    dividends_paid    = curr.get("dividends_paid") or 0
    share_repurchases = curr.get("share_repurchases") or 0
    dividends_paid    = abs(dividends_paid)
    share_repurchases = abs(share_repurchases)

    return {
        # Precios
        "prices":         prices,
        "market_prices":  spy_prices,
        "current_price":  price,
        # D1 — Valuación
        "enterprise_value":   enterprise_value,
        "ebitda":             ebitda,
        "market_cap":         market_cap,
        "book_value_equity":  total_equity,
        "free_cash_flow":     curr.get("free_cash_flow"),
        "dividend_per_share": dividend_per_share,
        "price":              price,
        "pe_ratio":           pe_ratio,
        "growth_rate":        growth_rate,
        # D2 — Calidad
        "ebit":               ebit,
        "invested_capital":   invested_capital,
        "gross_profit":       curr.get("gross_profit"),
        "revenue":            curr.get("revenue"),
        "net_income":         curr.get("net_income"),
        "roic":               roic,
        "current_year_data":  curr,
        "previous_year_data": prev,
        # D3 — Seguridad
        "working_capital":    working_capital,
        "retained_earnings":  retained_earnings,
        "total_assets":       total_assets,
        "total_liabilities":  total_liabilities,
        "total_debt":         total_debt,
        "total_equity":       total_equity,
        "current_assets":     current_assets,
        "current_liabilities":current_liabilities,
        # D5 — Catalizadores
        "insider_transactions":      insider_txs,
        "pct_held_by_institutions":  pct_inst,
        "short_interest_pct_float":  short_pct,
        "target_price":              target_price,
        # D6 — Volatilidad / Payout
        "dividends_paid":     dividends_paid,
        "share_repurchases":  share_repurchases,
    }
