"""
Backtesting básico: simulación histórica de portafolio igual-peso vs SPY.

No re-scoreamos mensualmente. Responde a la pregunta:
"Si hubieras comprado estos tickers en igual peso hace X años y los hubieras
mantenido, ¿qué habría pasado vs el S&P 500?"
"""

from __future__ import annotations

import math
from datetime import datetime, timedelta

import numpy as np
import pandas as pd
import yfinance as yf


def run_basic_backtest(tickers: list[str], lookback_years: int = 2) -> dict:
    """
    Descarga precios históricos y simula portafolio igual-peso vs SPY.

    Returns:
        Dict con 'metrics', 'chart_data' y 'ticker_performance'.
    """
    end_date = datetime.today()
    start_date = end_date - timedelta(days=int(lookback_years * 365.25) + 30)

    all_syms = list(dict.fromkeys(tickers + ["SPY"]))

    raw = yf.download(
        all_syms,
        start=start_date.strftime("%Y-%m-%d"),
        end=end_date.strftime("%Y-%m-%d"),
        auto_adjust=True,
        progress=False,
        threads=True,
    )
    if raw.empty:
        raise ValueError("No se pudieron descargar precios históricos.")

    close = raw["Close"] if isinstance(raw.columns, pd.MultiIndex) else raw
    if isinstance(close, pd.Series):
        close = close.to_frame(name=all_syms[0])

    # Mantener tickers con datos suficientes (≥ 60 % del período)
    min_rows = int(0.6 * len(close))
    close = close.dropna(axis=1, thresh=min_rows)
    valid_tickers = [t for t in tickers if t in close.columns]

    if not valid_tickers:
        raise ValueError("Ningún ticker tiene datos históricos suficientes.")

    spy_series = close["SPY"].dropna()

    # Alinear al rango real del lookback
    actual_start = close.index.max() - pd.DateOffset(years=lookback_years)
    close = close[close.index >= actual_start]
    spy_series = spy_series[spy_series.index >= actual_start]

    port_close = close[valid_tickers].fillna(method="ffill").dropna(how="all")
    common_idx = port_close.index.intersection(spy_series.index)
    port_close = port_close.loc[common_idx]
    spy = spy_series.loc[common_idx]

    port_ret = port_close.pct_change().dropna()
    spy_ret = spy.pct_change().dropna()

    eq_ret = port_ret.mean(axis=1)

    port_cum = (1 + eq_ret).cumprod()
    spy_cum = (1 + spy_ret).cumprod()

    metrics = _calc_metrics(port_cum, spy_cum, eq_ret, spy_ret, lookback_years, valid_tickers)

    ticker_perf = _ticker_performance(port_close, valid_tickers, spy)

    dates = [d.strftime("%Y-%m-%d") for d in port_cum.index]
    port_indexed = (port_cum * 100).round(2).tolist()
    spy_indexed = (spy_cum * 100).round(2).tolist()

    return {
        "metrics": metrics,
        "chart_data": {"dates": dates, "portfolio": port_indexed, "spy": spy_indexed},
        "ticker_performance": ticker_perf,
    }


def _calc_metrics(port_cum, spy_cum, port_ret, spy_ret, years, tickers):
    def cagr(cum):
        if len(cum) < 2:
            return None
        total = float(cum.iloc[-1]) / float(cum.iloc[0]) - 1
        return (1 + total) ** (1 / years) - 1

    def sharpe(daily, rf=0.04):
        excess = daily - rf / 252
        std = float(excess.std())
        if std == 0:
            return 0.0
        return float(excess.mean() / std * math.sqrt(252))

    def sortino(daily, rf=0.04):
        excess = daily - rf / 252
        neg = excess[excess < 0]
        down_std = float(neg.std()) if len(neg) > 1 else 1e-9
        return float(excess.mean() / down_std * math.sqrt(252))

    def max_dd(cum):
        roll_max = cum.cummax()
        dd = (cum - roll_max) / roll_max
        return float(dd.min()) * 100

    port_total = float(port_cum.iloc[-1] - 1) * 100
    spy_total = float(spy_cum.iloc[-1] - 1) * 100
    port_cagr = cagr(port_cum)
    spy_cagr = cagr(spy_cum)
    win_rate = float((port_ret > spy_ret).mean()) * 100

    return {
        "portfolio_total_return": round(port_total, 2),
        "spy_total_return": round(spy_total, 2),
        "alpha_total": round(port_total - spy_total, 2),
        "portfolio_cagr": round(port_cagr * 100, 2) if port_cagr else None,
        "spy_cagr": round(spy_cagr * 100, 2) if spy_cagr else None,
        "portfolio_sharpe": round(sharpe(port_ret), 2),
        "spy_sharpe": round(sharpe(spy_ret), 2),
        "portfolio_sortino": round(sortino(port_ret), 2),
        "portfolio_max_drawdown": round(max_dd(port_cum), 2),
        "spy_max_drawdown": round(max_dd(spy_cum), 2),
        "win_rate_vs_spy": round(win_rate, 1),
        "tickers_analyzed": len(tickers),
        "lookback_years": years,
    }


def _ticker_performance(port_close, valid_tickers, spy):
    spy_total = float(spy.iloc[-1] / spy.iloc[0] - 1) * 100
    result = []
    for t in valid_tickers:
        series = port_close[t].dropna()
        if len(series) < 2:
            continue
        total = float(series.iloc[-1] / series.iloc[0] - 1) * 100
        result.append({
            "ticker": t,
            "return_pct": round(total, 2),
            "vs_spy_pct": round(total - spy_total, 2),
        })
    result.sort(key=lambda x: x["return_pct"], reverse=True)
    return result
