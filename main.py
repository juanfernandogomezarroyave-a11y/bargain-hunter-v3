#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
BARGAIN TRACKER v2.0 — Backtesting Animation
Compara el rendimiento del portafolio Bargain Tracker vs S&P 500 (2022-2026)
"""

import sys
import os
import warnings
warnings.filterwarnings("ignore")

# Forzar encoding UTF-8 en Windows para que los emojis no causen error
if sys.platform == "win32":
    import io
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
    os.environ["PYTHONIOENCODING"] = "utf-8"

# ── Banner ──
print("\n" + "=" * 65)
print("  📊  BARGAIN TRACKER v2.0 — Backtesting Animation")
print("  Portafolio Bargain Tracker vs S&P 500 | 2022 → 2026")
print("=" * 65)

# ── Verificar dependencias ──
try:
    import matplotlib
    import yfinance
    import pandas
    import numpy
except ImportError as e:
    print(f"\n  ❌ Dependencia faltante: {e}")
    print("  Ejecuta: pip install matplotlib yfinance pandas numpy")
    sys.exit(1)

from config import TICKER_UNIVERSE, SPY_TICKER, BACKTEST_START, BACKTEST_END
from data_downloader import download_all_price_data, download_fundamental_data, download_insider_data
from backtester import run_backtest
from animation import BacktestAnimation


def main():
    # ── Paso 1: Descargar precios ──
    print("\n[1/3] Descargando datos de precios...")
    price_data = download_all_price_data(
        tickers=TICKER_UNIVERSE,
        start=BACKTEST_START,
        end=BACKTEST_END,
    )

    if not price_data:
        print("  ❌ No se pudieron descargar datos de precios. Verifica tu conexión.")
        sys.exit(1)

    if SPY_TICKER not in price_data:
        print(f"  ⚠️  SPY no disponible. Intentando descargar por separado...")
        spy_data = download_all_price_data([SPY_TICKER], BACKTEST_START, BACKTEST_END)
        price_data.update(spy_data)

    # ── Paso 2: Descargar fundamentales ──
    print("\n[2/3] Descargando datos fundamentales...")
    fundamental_data = download_fundamental_data(TICKER_UNIVERSE)
    insider_data = download_insider_data(TICKER_UNIVERSE)

    # ── Paso 3: Ejecutar backtest ──
    print("\n[3/3] Ejecutando simulación de backtesting...")
    result = run_backtest(price_data, fundamental_data, insider_data)

    print(f"\n{'='*65}")
    print(f"  Backtest completado: {len(result.purchases)} compras realizadas")
    print(f"  Portafolio final:    ${result.final_portfolio_value:,.2f}")
    print(f"  SPY equivalente:     ${result.final_spy_value:,.2f}")
    if result.total_invested > 0:
        port_ret = (result.final_portfolio_value / result.total_invested - 1) * 100
        spy_ret = (result.final_spy_value / result.total_invested - 1) * 100
        print(f"  Retorno portafolio:  {port_ret:+.1f}%")
        print(f"  Retorno SPY:         {spy_ret:+.1f}%")
        print(f"  Alpha generado:      {port_ret - spy_ret:+.1f}%")
    print(f"{'='*65}")
    print("\n  Iniciando animación... (cierra la ventana para salir)\n")

    # ── Animación ──
    anim = BacktestAnimation(result)
    anim.run()


if __name__ == "__main__":
    main()
