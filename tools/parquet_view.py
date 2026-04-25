"""
Convierte un archivo .parquet a HTML y lo abre en el navegador.

Uso:
    python tools/parquet_view.py data/raw/prices/AAPL_prices.parquet
    python tools/parquet_view.py data/processed/universe.parquet --rows 100
"""

from __future__ import annotations

import argparse
import webbrowser
from pathlib import Path

import pandas as pd


def main() -> None:
    p = argparse.ArgumentParser(description="Ver un .parquet como HTML.")
    p.add_argument("path", type=Path, help="Ruta al archivo .parquet")
    p.add_argument("--rows", type=int, default=None, help="Limitar filas mostradas")
    p.add_argument("--out", type=Path, default=None, help="Ruta HTML de salida (default: al lado del .parquet)")
    p.add_argument("--no-open", action="store_true", help="No abrir en el navegador")
    args = p.parse_args()

    if not args.path.exists():
        raise SystemExit(f"No existe: {args.path}")

    df = pd.read_parquet(args.path)
    print(f"Filas: {len(df):,}  Columnas: {len(df.columns)}")
    print(f"Columnas: {list(df.columns)}")

    if args.rows:
        df = df.head(args.rows)

    out = args.out or args.path.with_suffix(".html")
    html = f"""<!doctype html>
<html><head><meta charset="utf-8"><title>{args.path.name}</title>
<style>
  body {{ font-family: -apple-system, Segoe UI, sans-serif; margin: 20px; }}
  table {{ border-collapse: collapse; font-size: 13px; }}
  th, td {{ border: 1px solid #ddd; padding: 6px 10px; text-align: left; }}
  th {{ background: #f4f4f4; position: sticky; top: 0; }}
  tr:nth-child(even) {{ background: #fafafa; }}
  tr:hover {{ background: #eef6ff; }}
</style></head><body>
<h2>{args.path.name} — {len(df):,} filas x {len(df.columns)} cols</h2>
{df.to_html(index=False)}
</body></html>"""
    out.write_text(html, encoding="utf-8")
    print(f"HTML: {out}")

    if not args.no_open:
        webbrowser.open(out.resolve().as_uri())


if __name__ == "__main__":
    main()
