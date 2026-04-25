"""
EDGAR Client: fundamentales limpios desde SEC XBRL (point-in-time).

POR QUÉ ESTE MÓDULO
-------------------
yfinance tiene 3 problemas críticos para el Bargain Hunter:
  1. Valores faltantes inconsistentes (field null en ~15-30% de tickers)
  2. Revisiones post-hoc (lee el último 10-K, pierde historia)
  3. Errores en ratios calculados (ROIC a veces invertido, FCF mal definido)

edgartools lee directo del XBRL oficial de SEC con point-in-time correcto.
Esto es crítico para D2 (Piotroski requiere comparar año vs año anterior) y
D3 (Altman requiere balance sheet exacto, Beneish requiere 8 ratios).

SETUP
-----
edgartools requiere un User-Agent con email (requerimiento SEC):
    set_identity("tu_nombre tu_email@dominio.com")

Documentación: https://github.com/dgunning/edgartools
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from typing import Any

logger = logging.getLogger(__name__)

# La importación lazy evita crash si aún no está instalado
_edgar = None


def _ensure_edgar():
    global _edgar
    if _edgar is None:
        try:
            import edgar
            _edgar = edgar
            identity = os.getenv("EDGAR_IDENTITY")
            if not identity:
                raise EnvironmentError(
                    "Falta EDGAR_IDENTITY en .env. SEC requiere identificación.\n"
                    "Ejemplo: EDGAR_IDENTITY='Diana Ramirez diana@dominio.com'"
                )
            _edgar.set_identity(identity)
        except ImportError:
            raise ImportError(
                "edgartools no instalado. Correr: uv add edgartools"
            )
    return _edgar


@dataclass
class FundamentalSnapshot:
    """Snapshot de fundamentales de un ticker en una fecha."""
    ticker: str
    fiscal_year: int
    fiscal_period: str  # FY, Q1, Q2, Q3, Q4

    # Income statement
    revenue: float | None = None
    gross_profit: float | None = None
    operating_income: float | None = None   # EBIT
    ebitda: float | None = None
    net_income: float | None = None

    # Balance sheet
    total_assets: float | None = None
    current_assets: float | None = None
    current_liabilities: float | None = None
    total_debt: float | None = None
    total_equity: float | None = None
    cash_and_equivalents: float | None = None
    inventory: float | None = None
    receivables: float | None = None

    # Cash flow
    operating_cash_flow: float | None = None
    capex: float | None = None
    free_cash_flow: float | None = None
    dividends_paid: float | None = None
    share_repurchases: float | None = None

    # Derivados
    shares_outstanding: float | None = None
    market_cap: float | None = None
    enterprise_value: float | None = None


def fetch_fundamentals(
    ticker: str,
    years: int = 5,
) -> list[FundamentalSnapshot]:
    """Descarga fundamentales anuales (10-K) de los últimos N años.

    TODO Fase 1:
        - Implementar con edgartools: Company(ticker).financials()
        - Mapear XBRL concepts → campos de FundamentalSnapshot
        - Cachear en data/raw/edgar/<ticker>_<date>.parquet
    """
    _ensure_edgar()
    raise NotImplementedError("Implementar en Fase 1")


def fetch_insider_trading(ticker: str, lookback_days: int = 180) -> Any:
    """Descarga Form 4 filings (insider buys/sells).

    Clave para D5: insider_buying indicator.

    TODO Fase 1:
        - Implementar con Company(ticker).insiders()
        - Filtrar últimos N días
        - Agregar: num_buys, num_sells, net_shares_bought
    """
    _ensure_edgar()
    raise NotImplementedError("Implementar en Fase 1")
