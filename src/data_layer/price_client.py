"""
Price client: datos de precios desde yfinance.

yfinance es apropiado para prices (no tiene los problemas de fundamentales).
Para precios históricos, dividendos y splits es suficiente.

Cache en data/raw/prices/<ticker>.parquet con TTL configurable.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd
import yfinance as yf

logger = logging.getLogger(__name__)


def fetch_prices(
    ticker: str,
    period: str = "2y",
    cache_dir: Path | None = None,
    ttl_hours: int = 24,
) -> pd.DataFrame:
    """Descarga precios históricos con cache.

    Args:
        ticker: Símbolo (e.g., "AAPL").
        period: "1y", "2y", "5y", "10y", "max".
        cache_dir: Directorio de cache. Si None, no cachea.
        ttl_hours: Horas antes de refetch.

    Returns:
        DataFrame con Open, High, Low, Close, Adj Close, Volume, Dividends, Stock Splits.
    """
    if cache_dir is not None:
        cache_path = cache_dir / f"{ticker}_prices.parquet"
        if _is_cache_valid(cache_path, ttl_hours):
            return pd.read_parquet(cache_path)

    try:
        df = yf.Ticker(ticker).history(period=period, auto_adjust=False)
        if df.empty:
            logger.warning(f"{ticker}: sin datos de precios")
            return pd.DataFrame()

        if cache_dir is not None:
            cache_dir.mkdir(parents=True, exist_ok=True)
            df.to_parquet(cache_dir / f"{ticker}_prices.parquet")

        return df
    except Exception as e:
        logger.error(f"{ticker}: error descargando prices: {e}")
        return pd.DataFrame()


def fetch_market_cap_and_info(ticker: str) -> dict:
    """Descarga market cap, sector, industry y otros metadatos.

    Nota: yfinance .info es notoriamente lento y con fields inconsistentes.
    Usar solo para screening inicial (filtros de elegibilidad), no para scoring.
    """
    try:
        info = yf.Ticker(ticker).info
        return {
            "ticker": ticker,
            "market_cap": info.get("marketCap"),
            "sector": info.get("sector"),
            "industry": info.get("industry"),
            "avg_volume": info.get("averageVolume"),
            "price": info.get("currentPrice") or info.get("regularMarketPrice"),
            "beta": info.get("beta"),
            "dividend_yield": info.get("dividendYield"),
            "pb_ratio": info.get("priceToBook"),
            "forward_pe": info.get("forwardPE"),
            "trailing_pe": info.get("trailingPE"),
        }
    except Exception as e:
        logger.error(f"{ticker}: error en fetch info: {e}")
        return {"ticker": ticker}


def _is_cache_valid(path: Path, ttl_hours: int) -> bool:
    if not path.exists():
        return False
    age = datetime.now() - datetime.fromtimestamp(path.stat().st_mtime)
    return age < timedelta(hours=ttl_hours)
