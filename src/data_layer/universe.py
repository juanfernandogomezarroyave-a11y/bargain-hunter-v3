"""
Universe loader: construye el universo de tickers a escanear.

Fuentes:
    - sp500:           S&P 500 (vía Wikipedia)
    - sp400_midcap:    S&P MidCap 400
    - sp600_smallcap:  S&P SmallCap 600
    - growth:          Lista curada de 40 growth stocks (ver GROWTH_UNIVERSE).
                       Mismo universo del backtest Growth vs S&P 500 que
                       demostró mejor alpha; se mantiene aquí para que el
                       scanner no dependa de archivos fuera del paquete.

Aplica filtros de elegibilidad (market cap, volumen, precio, sectores excluidos).
Cachea resultados en data/processed/universe_<fecha>.parquet.
"""

from __future__ import annotations

import logging
from datetime import date
from pathlib import Path
from typing import Any

from io import StringIO

import pandas as pd
import requests

logger = logging.getLogger(__name__)

# Fuentes públicas confiables
SOURCES = {
    "sp500": "https://en.wikipedia.org/wiki/List_of_S%26P_500_companies",
    "sp400_midcap": "https://en.wikipedia.org/wiki/List_of_S%26P_400_companies",
    "sp600_smallcap": "https://en.wikipedia.org/wiki/List_of_S%26P_600_companies",
}

_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    )
}


def _read_wiki_table(url: str) -> list:
    """Descarga HTML de Wikipedia con User-Agent y lo parsea con pd.read_html."""
    resp = requests.get(url, headers=_HEADERS, timeout=30)
    resp.raise_for_status()
    return pd.read_html(StringIO(resp.text))


def fetch_sp500_tickers() -> pd.DataFrame:
    """Lista oficial S&P 500 desde Wikipedia. Retorna DataFrame con Symbol, Security, Sector."""
    tables = _read_wiki_table(SOURCES["sp500"])
    df = tables[0][["Symbol", "Security", "GICS Sector"]].copy()
    df.columns = ["ticker", "name", "sector"]
    # Wikipedia usa '.' en algunos tickers (BRK.B) pero yfinance usa '-' (BRK-B)
    df["ticker"] = df["ticker"].str.replace(".", "-", regex=False)
    df["index_membership"] = "sp500"
    return df


def fetch_sp400_tickers() -> pd.DataFrame:
    """S&P MidCap 400 desde Wikipedia."""
    tables = _read_wiki_table(SOURCES["sp400_midcap"])
    df = tables[0][["Symbol", "Security", "GICS Sector"]].copy()
    df.columns = ["ticker", "name", "sector"]
    df["ticker"] = df["ticker"].str.replace(".", "-", regex=False)
    df["index_membership"] = "sp400"
    return df


def fetch_sp600_tickers() -> pd.DataFrame:
    """S&P SmallCap 600 desde Wikipedia."""
    tables = _read_wiki_table(SOURCES["sp600_smallcap"])
    df = tables[0][["Symbol", "Security", "GICS Sector"]].copy()
    df.columns = ["ticker", "name", "sector"]
    df["ticker"] = df["ticker"].str.replace(".", "-", regex=False)
    df["index_membership"] = "sp600"
    return df


# Universo curado de growth stocks (40). Mismo set usado por el backtest
# en `config_growth.py` del proyecto padre; el sector es aproximado (GICS)
# y sirve como fallback — enrichment lo puede refinar vía yfinance.
GROWTH_UNIVERSE: list[tuple[str, str]] = [
    # Mega-cap tech
    ("AAPL", "Information Technology"),
    ("MSFT", "Information Technology"),
    ("GOOGL", "Communication Services"),
    ("AMZN", "Consumer Discretionary"),
    ("META", "Communication Services"),
    ("NVDA", "Information Technology"),
    ("TSLA", "Consumer Discretionary"),
    # Enterprise SaaS
    ("CRM", "Information Technology"),
    ("NOW", "Information Technology"),
    ("WDAY", "Information Technology"),
    ("ADBE", "Information Technology"),
    ("INTU", "Information Technology"),
    ("HUBS", "Information Technology"),
    # Cloud / Cybersecurity
    ("NET", "Information Technology"),
    ("DDOG", "Information Technology"),
    ("CRWD", "Information Technology"),
    ("ZS", "Information Technology"),
    ("PANW", "Information Technology"),
    ("S", "Information Technology"),
    # Datos / AI
    ("SNOW", "Information Technology"),
    ("MDB", "Information Technology"),
    ("PLTR", "Information Technology"),
    # Fintech
    ("SQ", "Financials"),
    ("PYPL", "Financials"),
    ("COIN", "Financials"),
    ("AFRM", "Financials"),
    # E-commerce / Consumer
    ("SHOP", "Information Technology"),
    ("MELI", "Consumer Discretionary"),
    ("UBER", "Industrials"),
    ("ABNB", "Consumer Discretionary"),
    ("RBLX", "Communication Services"),
    # Health tech / Biotech
    ("ISRG", "Health Care"),
    ("MRNA", "Health Care"),
    ("BNTX", "Health Care"),
    ("VEEV", "Health Care"),
    # Clean energy
    ("ENPH", "Information Technology"),
    ("FSLR", "Information Technology"),
    ("PLUG", "Industrials"),
    # Otros growth
    ("DASH", "Consumer Discretionary"),
    ("SE", "Communication Services"),
]


def fetch_growth_tickers() -> pd.DataFrame:
    """Universo curado de 40 growth stocks (mismo que el backtest growth)."""
    df = pd.DataFrame(GROWTH_UNIVERSE, columns=["ticker", "sector"])
    df["name"] = ""
    df["index_membership"] = "growth"
    return df[["ticker", "name", "sector", "index_membership"]]


def build_universe(cfg: dict[str, Any]) -> pd.DataFrame:
    """Construye el universo completo según config.yaml.

    Args:
        cfg: Config completa (de src.config.load_config).

    Returns:
        DataFrame con columnas: ticker, name, sector, index_membership.
        Ya deduplicado y con exclusiones aplicadas (sin filtros de market cap
        que requieren data adicional — esos se aplican en enrichment).
    """
    universe_cfg = cfg["universe"]
    sources = universe_cfg["sources"]
    exclusions = set(universe_cfg.get("exclusions", []))
    excluded_sectors = set(universe_cfg["filters"].get("exclude_sectors", []))

    fetchers = {
        "sp500": fetch_sp500_tickers,
        "sp400_midcap": fetch_sp400_tickers,
        "sp600_smallcap": fetch_sp600_tickers,
        "growth": fetch_growth_tickers,
    }

    dfs = []
    for source in sources:
        if source not in fetchers:
            logger.warning(f"Fuente desconocida: {source}, skip.")
            continue
        try:
            logger.info(f"Descargando universo: {source}...")
            dfs.append(fetchers[source]())
        except Exception as e:
            logger.error(f"Error descargando {source}: {e}")

    if not dfs:
        raise RuntimeError("No se pudo descargar ningún universo.")

    universe = pd.concat(dfs, ignore_index=True)

    # Deduplicar (prioriza membresía en índice más grande)
    priority = {"sp500": 0, "sp400": 1, "sp600": 2, "growth": 3}
    universe["_priority"] = universe["index_membership"].map(priority)
    universe = (
        universe.sort_values("_priority")
        .drop_duplicates(subset=["ticker"], keep="first")
        .drop(columns=["_priority"])
    )

    # Aplicar exclusiones
    before = len(universe)
    universe = universe[~universe["ticker"].isin(exclusions)]
    if excluded_sectors:
        universe = universe[~universe["sector"].isin(excluded_sectors)]
    logger.info(f"Universo: {before} → {len(universe)} tickers tras exclusiones")

    return universe.reset_index(drop=True)


def save_universe(universe: pd.DataFrame, output_dir: Path) -> Path:
    """Guarda universo en parquet con fecha en el nombre."""
    output_dir.mkdir(parents=True, exist_ok=True)
    path = output_dir / f"universe_{date.today().isoformat()}.parquet"
    universe.to_parquet(path, index=False)
    logger.info(f"Universo guardado en {path} ({len(universe)} tickers)")
    return path


def load_cached_universe(output_dir: Path) -> pd.DataFrame | None:
    """Carga universo cacheado de hoy si existe."""
    path = output_dir / f"universe_{date.today().isoformat()}.parquet"
    if path.exists():
        logger.info(f"Cargando universo cacheado: {path}")
        return pd.read_parquet(path)
    return None
