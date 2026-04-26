"""
CLI entry point del Bargain Hunter v3.0.

Uso:
    bargain-hunter scan                           # Scan completo con perfil activo
    bargain-hunter scan --profile defensive       # Perfil distinto
    bargain-hunter scan --top 30                  # Top 30
    bargain-hunter scan --tickers AAPL MSFT META  # Solo estos tickers
    bargain-hunter scan --quick                   # Solo S&P 500 (más rápido)
    bargain-hunter explain AAPL                   # Desglose completo de un ticker
    bargain-hunter universe                       # Ver universo actual
    bargain-hunter validate                       # Correr validación (Fase 3)
    bargain-hunter backtest                       # Correr backtest (Fase 4)
"""

from __future__ import annotations

import logging
import sys
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FuturesTimeout
from datetime import datetime, timezone
from pathlib import Path

import click
import pandas as pd

# Forzar line buffering en stdout/stderr para que los prints y logs salgan
# inmediatamente en terminales de VSCode / Windows (evita "parece pegado").
try:
    sys.stdout.reconfigure(line_buffering=True)
    sys.stderr.reconfigure(line_buffering=True)
except AttributeError:
    pass
from rich.console import Console
from rich.logging import RichHandler
from rich.table import Table

from src.config import load_config
from src.data_layer.enrichment import build_enriched_data
from src.data_layer.price_client import fetch_market_cap_and_info, fetch_prices
from src.data_layer.universe import build_universe, load_cached_universe, save_universe
from src.scoring.aggregator import screen_universe, score_ticker
from src.social.base import CredentialsError
from src.social.curated_loader import get_curated_accounts
from src.social.models import Mention
from src.social.nlp.sentiment import aggregate_sentiments
from src.social.sources.reddit import RedditSource
from src.social.sources.stocktwits import StockTwitsSource

console = Console()

# Logging con rich
logging.basicConfig(
    level=logging.INFO,
    format="%(message)s",
    handlers=[RichHandler(console=console, rich_tracebacks=True, show_path=False)],
)
logger = logging.getLogger("bargain_hunter")


@click.group()
@click.option("--config", "config_path", default=None, help="Ruta a config.yaml alternativo")
@click.pass_context
def cli(ctx, config_path):
    """Bargain Hunter v3.0 — Screener multi-dimensional de gangas bursátiles."""
    ctx.ensure_object(dict)
    ctx.obj["cfg"] = load_config(config_path) if config_path else load_config()


@cli.command()
@click.argument("ticker_args", nargs=-1, metavar="[TICKERS]...")
@click.option("--profile", help="Override del perfil (balanced/defensive/growth/dividend/deep_value)")
@click.option("--top", type=int, default=30, help="Top N resultados a mostrar")
@click.option("--tickers", multiple=True, help="Solo analizar estos tickers (repetible)")
@click.option("--quick", is_flag=True, help="Solo S&P 500 (~500 tickers, más rápido)")
@click.option("--limit", type=int, default=None, help="Recorta el universo a los primeros N tickers (para pruebas)")
@click.option("--export", type=click.Choice(["csv", "json", "html"]), help="Exportar resultados")
@click.option("--min-score", type=float, default=0, help="Filtrar scores debajo de este umbral")
@click.pass_context
def scan(ctx, ticker_args, profile, top, tickers, quick, limit, export, min_score):
    """Ejecutar screener sobre el universo configurado."""
    cfg = ctx.obj["cfg"]

    if profile:
        if profile not in cfg["profiles"]:
            console.print(f"[red]Perfil '{profile}' no existe.[/red]")
            sys.exit(1)
        cfg["active_profile"] = profile
        console.print(f"[cyan]Override: usando perfil '{profile}'[/cyan]")

    # Combinar tickers de --tickers y argumentos posicionales
    tickers = tuple(t.upper() for t in (*tickers, *ticker_args))

    # Construir universo
    console.print("\n[bold cyan]━━━ Construyendo universo ━━━[/bold cyan]")
    if tickers:
        universe = pd.DataFrame({"ticker": list(tickers), "name": "", "sector": ""})
        console.print(f"[yellow]Modo tickers específicos: {len(universe)} tickers[/yellow]")
    else:
        if quick:
            cfg["universe"]["sources"] = ["sp500"]
        universe = load_cached_universe(Path("data/processed"))
        if universe is None:
            universe = build_universe(cfg)
            save_universe(universe, Path("data/processed"))
        console.print(f"[green]Universo: {len(universe)} tickers[/green]")

    if limit:
        universe = universe.head(limit).reset_index(drop=True)
        console.print(f"[yellow]Limitando a primeros {limit} tickers para prueba[/yellow]")

    # Cargar SPY una sola vez (necesario para beta y momentum)
    console.print("[dim]Cargando precios SPY...[/dim]")
    spy_df = fetch_prices("SPY", period="3y", cache_dir=Path("data/raw/prices"))
    spy_prices = spy_df["Close"].squeeze() if not spy_df.empty else pd.Series(dtype=float)

    # Enrichment real: fundamentales yfinance + scoring completo
    console.print(f"\n[bold cyan]━━━ Scoring (perfil: {cfg['active_profile']}) ━━━[/bold cyan]")

    # yfinance a veces cuelga sin timeout -> envolvemos cada ticker en un worker
    # con deadline de 30s. Si expira, se salta el ticker.
    enrichment_executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="enrichment")

    def enrichment_fn(ticker: str):
        future = enrichment_executor.submit(
            build_enriched_data, ticker, spy_prices, Path("data/raw/prices")
        )
        try:
            return future.result(timeout=30)
        except FuturesTimeout:
            logger.warning(f"{ticker}: timeout yfinance (>30s), saltando")
            return None
        except Exception as e:
            logger.warning(f"{ticker}: error enrichment: {e}")
            return None

    try:
        results_df = screen_universe(universe, enrichment_fn, cfg=cfg, top_n=None)
    finally:
        enrichment_executor.shutdown(wait=False)

    if results_df.empty:
        console.print("[red]Sin resultados.[/red]")
        return

    # Extraer indicadores útiles para la tabla
    if "raw_indicators" in results_df.columns:
        results_df["rsi_14"] = results_df["raw_indicators"].apply(
            lambda r: r.get("rsi_14") if isinstance(r, dict) else None
        )
        results_df["drawdown_52w"] = results_df["raw_indicators"].apply(
            lambda r: r.get("drawdown_52w") if isinstance(r, dict) else None
        )
        results_df["price_vs_sma200"] = results_df["raw_indicators"].apply(
            lambda r: r.get("price_vs_sma200") if isinstance(r, dict) else None
        )

    results_df["suggested_entry"] = results_df.apply(
        lambda row: _calc_suggested_entry(
            row.get("current_price"),
            row.get("rsi_14"),
            row.get("price_vs_sma200"),
        ),
        axis=1,
    )

    results_df = results_df[results_df["bargain_score"] >= min_score]
    _print_results_table(results_df.head(top), cfg["active_profile"])

    if export:
        _export_results(results_df.drop(columns=["raw_indicators", "indicator_scores",
                                                   "applied_overrides", "override_notes"],
                                         errors="ignore"), export)

    # Snapshot del top-10 del scan en hoja fechada (siempre, aún en no-interactivo).
    from src.reporting.forward_tracker import save_scan_snapshot, update_snapshot
    xlsx_path = Path("data/forward_test.xlsx")
    save_scan_snapshot(
        results_df,
        xlsx_path=xlsx_path,
        profile=cfg["active_profile"],
        top_n=10,
    )

    # Refrescar portafolio virtual SIEMPRE (aunque el usuario no agregue nada
    # hoy). Esto actualiza precios, price_history y summary de posiciones
    # existentes, para poder evidenciar si las gangas siguen dando retorno o
    # son cuchillos cayendo.
    if xlsx_path.exists():
        console.print("\n[dim]Actualizando portafolio virtual con precios de hoy...[/dim]")
        update_snapshot(xlsx_path)

    # Prompt para agregar nuevas posiciones al portafolio virtual (opcional,
    # se salta en no-interactivo).
    if sys.stdin.isatty():
        from src.reporting.forward_tracker import prompt_and_track
        prompt_and_track(
            results_df,
            profile=cfg["active_profile"],
            xlsx_path=xlsx_path,
            top_shown=top,
        )


@cli.command()
@click.argument("ticker")
@click.option("--profile", help="Override del perfil")
@click.pass_context
def explain(ctx, ticker, profile):
    """Desglose completo del Bargain Score de un ticker."""
    cfg = ctx.obj["cfg"]
    ticker = ticker.upper()

    if profile:
        if profile not in cfg["profiles"]:
            console.print(f"[red]Perfil '{profile}' no existe.[/red]")
            sys.exit(1)
        cfg["active_profile"] = profile

    console.print(f"\n[bold cyan]━━━ {ticker} — Desglose completo (perfil: {cfg['active_profile']}) ━━━[/bold cyan]\n")

    spy_df = fetch_prices("SPY", period="3y", cache_dir=Path("data/raw/prices"))
    spy_prices = spy_df["Close"].squeeze() if not spy_df.empty else pd.Series(dtype=float)

    with console.status(f"[cyan]Descargando datos de {ticker}..."):
        enriched = build_enriched_data(ticker, spy_prices, cache_dir=Path("data/raw/prices"))

    if enriched is None:
        console.print(f"[red]No se pudieron obtener datos para {ticker}.[/red]")
        return

    result = score_ticker(ticker, enriched, cfg)

    # Score final y clasificación
    score = result["bargain_score"]
    cls   = result["classification"]
    console.print(f"  [bold]Bargain Score:[/bold] [green bold]{score:.1f}[/green bold] / 100")
    console.print(f"  [bold]Clasificación:[/bold] {cls}\n")

    # Breakdown por dimensión
    dim_labels = {
        "d1_valuation": "D1 Valuación",
        "d2_quality":   "D2 Calidad",
        "d3_safety":    "D3 Seguridad",
        "d4_momentum":  "D4 Momentum",
        "d5_catalysts": "D5 Catalizadores",
        "d6_volatility":"D6 Volatilidad",
    }
    from src.config import get_profile_weights
    weights = get_profile_weights(cfg)

    dim_table = Table(show_header=True, header_style="bold magenta")
    dim_table.add_column("Dimensión", style="cyan")
    dim_table.add_column("Score", justify="right", style="green bold")
    dim_table.add_column("Max", justify="right", style="dim")
    dim_table.add_column("Barra", min_width=20)

    for dim, label in dim_labels.items():
        val = result.get(dim, 0) or 0
        mx  = weights.get(dim, 0)
        pct = int((val / mx * 20)) if mx > 0 else 0
        bar = "█" * pct + "░" * (20 - pct)
        dim_table.add_row(label, f"{val:.1f}", str(mx), f"[cyan]{bar}[/cyan]")

    console.print(dim_table)

    # Indicadores crudos
    console.print("\n[bold]Indicadores crudos:[/bold]")
    raw = result.get("raw_indicators", {})
    ind_scores = result.get("indicator_scores", {})

    ind_table = Table(show_header=True, header_style="bold")
    ind_table.add_column("Indicador", style="dim")
    ind_table.add_column("Valor crudo", justify="right")
    ind_table.add_column("Score 0-100", justify="right", style="yellow")

    for name, val in raw.items():
        val_str   = f"{val:.4f}" if isinstance(val, float) else str(val)
        score_val = ind_scores.get(name, 0)
        ind_table.add_row(name, val_str if val is not None else "—", f"{score_val:.1f}")

    console.print(ind_table)

    if result.get("applied_overrides"):
        console.print(f"\n[yellow]Overrides aplicados: {result['applied_overrides']}[/yellow]")
    if result.get("override_notes"):
        console.print(f"[dim]{result['override_notes']}[/dim]")


@cli.command()
@click.pass_context
def universe(ctx):
    """Mostrar universo actual."""
    cfg = ctx.obj["cfg"]
    console.print("\n[bold cyan]━━━ Universo de scan ━━━[/bold cyan]")
    console.print(f"Fuentes: {', '.join(cfg['universe']['sources'])}")

    univ = load_cached_universe(Path("data/processed"))
    if univ is None:
        console.print("[yellow]Universo no cacheado. Construyendo...[/yellow]")
        univ = build_universe(cfg)
        save_universe(univ, Path("data/processed"))

    console.print(f"Total: [green]{len(univ)}[/green] tickers")
    console.print(f"\nDistribución por índice:")
    console.print(univ["index_membership"].value_counts().to_string())
    console.print(f"\nDistribución por sector (top 5):")
    console.print(univ["sector"].value_counts().head(5).to_string())


@cli.command()
@click.pass_context
def profiles(ctx):
    """Mostrar perfiles disponibles y sus pesos."""
    cfg = ctx.obj["cfg"]
    console.print("\n[bold cyan]━━━ Perfiles disponibles ━━━[/bold cyan]\n")

    for name, profile in cfg["profiles"].items():
        marker = "[bold green]● ACTIVO[/bold green]" if name == cfg["active_profile"] else ""
        console.print(f"[bold]{name}[/bold] {marker}")
        console.print(f"  [dim]{profile['description']}[/dim]")
        for dim, weight in profile["weights"].items():
            bar = "█" * (weight // 2)
            console.print(f"  {dim:18s} [cyan]{bar}[/cyan] {weight}")
        console.print()


@cli.command()
@click.pass_context
def validate(ctx):
    """[Fase 3] Correr validación de factores con alphalens."""
    console.print("[yellow]Fase 3 — Pendiente de implementación.[/yellow]")
    console.print("Este comando correrá alphalens sobre los 28 indicadores y")
    console.print("generará ranking de IC (qué indicadores realmente predicen).")


@cli.command()
@click.pass_context
def backtest(ctx):
    """[Fase 4] Correr backtest walk-forward con PyBroker."""
    console.print("[yellow]Fase 4 — Pendiente de implementación.[/yellow]")
    console.print("Walk-forward 5 ventanas, bootstrap 1000 muestras.")


@cli.command()
@click.option("--file", "xlsx_path", default="data/forward_test.xlsx",
              help="Ruta al Excel de forward-test")
def track(xlsx_path):
    """Refresca precios y summary del forward-test sin correr un scan."""
    from src.reporting.forward_tracker import update_snapshot

    path = Path(xlsx_path)
    if not path.exists():
        console.print(f"[yellow]No existe {path}. Corre `scan` y agrega posiciones primero.[/yellow]")
        return
    console.print(f"[cyan]Actualizando snapshot en {path}...[/cyan]")
    update_snapshot(path)
    console.print("[green]✓ Snapshot actualizado.[/green]")


# --- Helpers ------------------------------------------------------------------


def _calc_suggested_entry(
    current_price: float | None,
    rsi: float | None,
    pct_vs_sma200: float | None,
) -> float | None:
    """Precio sugerido de entrada según RSI y SMA200.

    Lógica:
      - RSI < 30 (sobreventa fuerte): entrar al precio actual
      - RSI < 40: pequeño descuento 3%
      - RSI < 50: esperar 5% o SMA200
      - RSI < 60: esperar 8% o SMA200
      - RSI < 70: esperar 12% o SMA200
      - RSI ≥ 70 (sobrecompra): esperar 18% o SMA200
    Siempre usa el menor entre la entrada calculada y SMA200
    cuando el precio está por encima de la SMA200.
    """
    if current_price is None or pd.isna(current_price):
        return None

    sma200 = None
    if pct_vs_sma200 is not None and not pd.isna(pct_vs_sma200):
        sma200 = current_price / (1 + pct_vs_sma200)

    if rsi is None or pd.isna(rsi):
        if sma200 is not None and sma200 < current_price:
            return round(sma200, 2)
        return round(current_price * 0.95, 2)

    if rsi < 30:
        entry = current_price
    elif rsi < 40:
        entry = current_price * 0.97
    elif rsi < 50:
        entry = current_price * 0.95
    elif rsi < 60:
        entry = current_price * 0.92
    elif rsi < 70:
        entry = current_price * 0.88
    else:
        entry = current_price * 0.82

    if sma200 is not None and sma200 < current_price:
        entry = min(entry, sma200)

    return round(entry, 2)


def _print_results_table(df: pd.DataFrame, profile: str):
    """Imprime tabla bonita con rich."""
    console.print(f"\n[bold cyan]━━━ Resultados (perfil: {profile}) ━━━[/bold cyan]\n")

    table = Table(show_header=True, header_style="bold magenta")
    table.add_column("#", style="dim", width=3)
    table.add_column("Ticker", style="cyan bold")
    table.add_column("Sector", style="dim", max_width=15)
    table.add_column("Score", justify="right", style="green bold")
    table.add_column("Clase", max_width=20)
    table.add_column("D1", justify="right", style="yellow")
    table.add_column("D2", justify="right", style="yellow")
    table.add_column("D3", justify="right", style="yellow")
    table.add_column("D4", justify="right", style="yellow")
    table.add_column("D5", justify="right", style="yellow")
    table.add_column("D6", justify="right", style="yellow")
    table.add_column("RSI", justify="right", style="dim")
    table.add_column("DD52w", justify="right", style="dim")
    table.add_column("Precio", justify="right", style="white")
    table.add_column("Entrada", justify="right", style="cyan")

    for i, row in df.head(30).iterrows():
        table.add_row(
            str(i + 1),
            str(row["ticker"]),
            str(row.get("sector", ""))[:15],
            f"{row['bargain_score']:.1f}",
            str(row.get("classification", "")),
            f"{row.get('d1_valuation', 0):.1f}",
            f"{row.get('d2_quality', 0):.1f}",
            f"{row.get('d3_safety', 0):.1f}",
            f"{row.get('d4_momentum', 0):.1f}",
            f"{row.get('d5_catalysts', 0):.1f}",
            f"{row.get('d6_volatility', 0):.1f}",
            f"{row.get('rsi_14', 0):.0f}" if pd.notna(row.get('rsi_14')) else "-",
            f"{row.get('drawdown_52w', 0) * 100:.0f}%" if pd.notna(row.get('drawdown_52w')) else "-",
            f"${row['current_price']:.2f}" if pd.notna(row.get('current_price')) else "-",
            f"${row['suggested_entry']:.2f}" if pd.notna(row.get('suggested_entry')) else "-",
        )

    console.print(table)


def _score_color(val: float) -> str:
    if val >= 70:
        return "#22c55e"  # green
    if val >= 50:
        return "#f59e0b"  # amber
    if val >= 30:
        return "#fb923c"  # orange
    return "#6b7280"      # gray


def _rsi_color(val) -> str:
    if pd.isna(val):
        return "#6b7280"
    if val >= 70:
        return "#ef4444"   # overbought
    if val <= 30:
        return "#22c55e"   # oversold
    return "#e2e8f0"


def _export_html(df: pd.DataFrame, path):
    from datetime import datetime

    rows_html = ""
    for _, row in df.iterrows():
        score = row.get("bargain_score", 0) or 0
        rsi = row.get("rsi_14")
        dd = row.get("drawdown_52w")
        dd_str = f"{dd * 100:.1f}%" if pd.notna(dd) else "—"
        rsi_str = f"{rsi:.0f}" if pd.notna(rsi) else "—"
        cls = str(row.get("classification", ""))
        precio = row.get("current_price")
        entrada = row.get("suggested_entry")
        precio_str = f"${precio:.2f}" if pd.notna(precio) else "—"
        entrada_str = f"${entrada:.2f}" if pd.notna(entrada) else "—"

        def dim(col):
            v = row.get(col, 0) or 0
            color = _score_color(v) if v > 0 else "#4b5563"
            return f'<td style="color:{color};font-weight:600">{v:.1f}</td>'

        rows_html += f"""
        <tr>
          <td class="ticker">{row['ticker']}</td>
          <td class="sector">{str(row.get('sector',''))}</td>
          <td><span class="score-badge" style="background:{_score_color(score)}">{score:.1f}</span></td>
          <td class="cls">{cls}</td>
          {dim('d1_valuation')}
          {dim('d2_quality')}
          {dim('d3_safety')}
          {dim('d4_momentum')}
          {dim('d5_catalysts')}
          {dim('d6_volatility')}
          <td style="color:{_rsi_color(rsi)}">{rsi_str}</td>
          <td class="dd">{dd_str}</td>
          <td class="precio">{precio_str}</td>
          <td class="entrada">{entrada_str}</td>
        </tr>"""

    html = f"""<!DOCTYPE html>
<html lang="es">
<head>
<meta charset="UTF-8">
<title>Bargain Hunter — Scan {datetime.now().strftime('%Y-%m-%d %H:%M')}</title>
<style>
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  body {{ background: #0f172a; color: #e2e8f0; font-family: 'Segoe UI', system-ui, sans-serif; padding: 2rem; }}
  h1 {{ font-size: 1.5rem; font-weight: 700; color: #38bdf8; margin-bottom: 0.25rem; }}
  .meta {{ color: #64748b; font-size: 0.85rem; margin-bottom: 1.5rem; }}
  .search-wrap {{ margin-bottom: 1rem; }}
  #search {{ background: #1e293b; border: 1px solid #334155; color: #e2e8f0;
             padding: 0.5rem 1rem; border-radius: 6px; width: 280px; font-size: 0.9rem; }}
  table {{ width: 100%; border-collapse: collapse; font-size: 0.88rem; }}
  thead th {{ background: #1e293b; color: #94a3b8; text-transform: uppercase;
              font-size: 0.75rem; letter-spacing: .05em; padding: 0.65rem 0.75rem;
              border-bottom: 1px solid #334155; cursor: pointer; user-select: none; white-space: nowrap; }}
  thead th:hover {{ color: #38bdf8; }}
  tbody tr {{ border-bottom: 1px solid #1e293b; transition: background .15s; }}
  tbody tr:hover {{ background: #1e293b; }}
  td {{ padding: 0.55rem 0.75rem; vertical-align: middle; }}
  .ticker {{ font-weight: 700; color: #38bdf8; font-size: 0.95rem; }}
  .sector {{ color: #64748b; font-size: 0.8rem; max-width: 140px; }}
  .cls {{ font-size: 0.8rem; color: #94a3b8; }}
  .dd {{ color: #f87171; }}
  .precio {{ color: #e2e8f0; }}
  .entrada {{ color: #38bdf8; font-weight: 600; }}
  .score-badge {{ display: inline-block; padding: 0.2rem 0.55rem; border-radius: 999px;
                  color: #0f172a; font-weight: 700; font-size: 0.9rem; min-width: 48px; text-align: center; }}
  th.sort-asc::after {{ content: ' ▲'; }}
  th.sort-desc::after {{ content: ' ▼'; }}
  .footer {{ margin-top: 1.5rem; color: #334155; font-size: 0.8rem; }}
</style>
</head>
<body>
<h1>🔍 Bargain Hunter — Resultados</h1>
<p class="meta">Generado: {datetime.now().strftime('%Y-%m-%d %H:%M')} &nbsp;|&nbsp; {len(df)} tickers</p>

<div class="search-wrap">
  <input id="search" type="text" placeholder="Filtrar ticker o sector..." oninput="filterTable()">
</div>

<table id="main-table">
  <thead>
    <tr>
      <th onclick="sortTable(0)">Ticker</th>
      <th onclick="sortTable(1)">Sector</th>
      <th onclick="sortTable(2)">Score</th>
      <th>Clase</th>
      <th onclick="sortTable(4)">D1 Val</th>
      <th onclick="sortTable(5)">D2 Cal</th>
      <th onclick="sortTable(6)">D3 Seg</th>
      <th onclick="sortTable(7)">D4 Mom</th>
      <th onclick="sortTable(8)">D5 Cat</th>
      <th onclick="sortTable(9)">D6 Vol</th>
      <th onclick="sortTable(10)">RSI</th>
      <th onclick="sortTable(11)">DD52w</th>
      <th onclick="sortTable(12)">Precio</th>
      <th onclick="sortTable(13)">Entrada</th>
    </tr>
  </thead>
  <tbody id="table-body">
    {rows_html}
  </tbody>
</table>

<p class="footer">Bargain Hunter v3 &nbsp;·&nbsp; D1-D3-D5 pendientes de Fase 1 (edgar_client)</p>

<script>
let sortDir = {{}};
function sortTable(col) {{
  const tbody = document.getElementById('table-body');
  const rows = Array.from(tbody.querySelectorAll('tr'));
  const dir = sortDir[col] = -(sortDir[col] || -1);
  rows.sort((a, b) => {{
    const av = a.cells[col].innerText.trim().replace('%','');
    const bv = b.cells[col].innerText.trim().replace('%','');
    const an = parseFloat(av), bn = parseFloat(bv);
    if (!isNaN(an) && !isNaN(bn)) return dir * (an - bn);
    return dir * av.localeCompare(bv);
  }});
  rows.forEach(r => tbody.appendChild(r));
  document.querySelectorAll('th').forEach((th, i) => {{
    th.className = i === col ? (dir === 1 ? 'sort-asc' : 'sort-desc') : '';
  }});
}}
function filterTable() {{
  const q = document.getElementById('search').value.toLowerCase();
  document.querySelectorAll('#table-body tr').forEach(r => {{
    r.style.display = r.innerText.toLowerCase().includes(q) ? '' : 'none';
  }});
}}
// Default: ordenar por score desc
sortTable(2);
</script>
</body>
</html>"""

    path.write_text(html, encoding="utf-8")


def _export_results(df: pd.DataFrame, format: str):
    """Exporta resultados en el formato pedido."""
    from datetime import date as _date
    out_dir = Path("data/processed")
    out_dir.mkdir(parents=True, exist_ok=True)
    fname = f"scan_{_date.today().isoformat()}"

    if format == "csv":
        path = out_dir / f"{fname}.csv"
        df.to_csv(path, index=False)
    elif format == "json":
        path = out_dir / f"{fname}.json"
        df.to_json(path, orient="records", indent=2)
    elif format == "html":
        path = out_dir / f"{fname}.html"
        _export_html(df, path)

    console.print(f"\n[green]✓ Exportado a {path}[/green]")


@cli.command("social-scan")
@click.option("--ticker", "-t", help="Ticker individual a analizar (ej. NVDA)")
@click.option(
    "--source",
    "-s",
    default="reddit,stocktwits",
    help="Fuentes separadas por coma: reddit,stocktwits",
)
@click.option("--hours", "-h", default=24, type=int, help="Ventana horas (default: 24)")
@click.option("--max-results", "-m", default=100, type=int, help="Máximo resultados por fuente")
@click.option("--debug", is_flag=True, help="Mostrar detalles de cada mención")
@click.option(
    "--validate-credentials",
    is_flag=True,
    help="Solo validar credenciales y curated_accounts.yaml",
)
@click.pass_context
def social_scan(ctx, ticker, source, hours, max_results, debug, validate_credentials):
    """Escanea menciones sociales para D7 Sentimiento.

    Ejemplos:
        bargain-hunter social-scan --validate-credentials
        bargain-hunter social-scan --ticker NVDA --source reddit
        bargain-hunter social-scan --ticker AAPL --hours 48 --debug
    """
    if validate_credentials:
        _run_validation_mode()
        return

    if not ticker:
        console.print(
            "[red]Error:[/red] Debes especificar --ticker o --validate-credentials"
        )
        ctx.exit(1)

    ticker = ticker.upper().strip().lstrip("$")
    sources_requested = [s.strip().lower() for s in source.split(",")]

    console.print(
        f"\n[bold cyan]━━━ Social Scan: {ticker} ━━━[/bold cyan]\n"
        f"Ventana: últimas {hours}h · Max resultados/fuente: {max_results}\n"
        f"Fuentes: {', '.join(sources_requested)}\n"
    )

    all_mentions: dict[str, list[Mention]] = {}

    if "reddit" in sources_requested:
        all_mentions["reddit"] = _fetch_reddit(ticker, hours, max_results)

    if "stocktwits" in sources_requested:
        all_mentions["stocktwits"] = _fetch_stocktwits(ticker, hours, max_results)

    _print_summary(ticker, all_mentions, debug=debug)


def _run_validation_mode():
    """Modo --validate-credentials: chequea todo el setup."""
    console.print("\n[bold cyan]━━━ Validación D7 Setup ━━━[/bold cyan]\n")

    try:
        registry = get_curated_accounts()
        stats = registry.stats()
        console.print(
            f"[green]✓[/green] curated_accounts.yaml cargado:\n"
            f"  • {stats['total_curated']} cuentas curadas "
            f"({stats['tier_S']} S, {stats['tier_A']} A, {stats['tier_B']} B)\n"
            f"  • {stats['short_sellers']} short sellers configurados\n"
            f"  • {stats['famous_investors']} inversores famosos auto-flag\n"
            f"  • Backend X: {registry.x_backend}"
        )
    except FileNotFoundError as e:
        console.print(f"[red]✗[/red] curated_accounts.yaml: {e}")
    except ValueError as e:
        console.print(f"[red]✗[/red] curated_accounts.yaml inválido: {e}")

    console.print()
    try:
        reddit = RedditSource()
        if reddit.is_available():
            summary = reddit.get_subreddit_summary()
            console.print(
                f"[green]✓[/green] Reddit credentials válidas\n"
                f"  • Monitoreando {summary['total_subs']} subreddits"
            )
            for sub in summary["subreddits"]:
                console.print(f"    - r/{sub['name']} (peso {sub['weight']})")
        else:
            console.print("[red]✗[/red] Reddit: credenciales inválidas o API no responde")
    except CredentialsError as e:
        console.print(f"[red]✗[/red] Reddit: {e}")
        console.print("[dim]  Configura REDDIT_CLIENT_ID, REDDIT_CLIENT_SECRET, REDDIT_USER_AGENT en .env[/dim]")
    except Exception as e:
        console.print(f"[red]✗[/red] Reddit error: {e}")

    console.print()
    try:
        st = StockTwitsSource()
        if st.is_available():
            console.print(
                "[green]✓[/green] StockTwits API accesible\n"
                "  • Sin token: rate limit ~200/h"
            )
        else:
            console.print("[yellow]⚠[/yellow] StockTwits no responde (puede ser rate limit transitorio)")
    except Exception as e:
        console.print(f"[red]✗[/red] StockTwits error: {e}")

    console.print()


def _fetch_reddit(ticker: str, hours: int, max_results: int) -> list[Mention]:
    console.print("[dim]Buscando en Reddit...[/dim]")
    try:
        source = RedditSource()
        if not source.is_available():
            console.print("[yellow]⚠ Reddit no disponible, skipping[/yellow]")
            return []
        mentions = source.fetch_mentions(ticker, hours=hours, max_results=max_results)
        console.print(f"[green]Reddit:[/green] {len(mentions)} menciones encontradas")
        return mentions
    except CredentialsError as e:
        console.print(f"[red]Reddit credentials error:[/red] {e}")
        return []
    except Exception as e:
        console.print(f"[red]Reddit error:[/red] {e}")
        return []


def _fetch_stocktwits(ticker: str, hours: int, max_results: int) -> list[Mention]:
    console.print("[dim]Buscando en StockTwits...[/dim]")
    try:
        source = StockTwitsSource()
        mentions = source.fetch_mentions(ticker, hours=hours, max_results=max_results)
        console.print(f"[green]StockTwits:[/green] {len(mentions)} menciones encontradas")
        return mentions
    except Exception as e:
        console.print(f"[red]StockTwits error:[/red] {e}")
        return []


def _print_summary(ticker: str, all_mentions: dict[str, list[Mention]], debug: bool = False):
    total = sum(len(m) for m in all_mentions.values())
    if total == 0:
        console.print(
            f"\n[yellow]⚠ Sin menciones encontradas para {ticker} en la ventana especificada.[/yellow]\n"
            "Posibles causas: ticker poco popular, ventana muy corta, "
            "credenciales con rate limit."
        )
        return

    console.print(f"\n[bold]━━━ Resumen agregado: {ticker} ━━━[/bold]")

    summary_table = Table(show_header=True, header_style="bold magenta")
    summary_table.add_column("Fuente", style="cyan")
    summary_table.add_column("Menciones", justify="right")
    summary_table.add_column("Sentiment promedio", justify="right")
    summary_table.add_column("Engagement total", justify="right")

    all_sentiments = []
    all_weights = []

    for source_name, mentions in all_mentions.items():
        if not mentions:
            summary_table.add_row(source_name, "0", "—", "—")
            continue

        sentiments = [m.sentiment for m in mentions if m.sentiment]
        weights = [max(m.engagement, 1) for m in mentions if m.sentiment]

        if sentiments:
            avg = aggregate_sentiments(sentiments, weights)
            all_sentiments.extend(sentiments)
            all_weights.extend(weights)
            color = (
                "green" if avg.compound > 0.1 else "red" if avg.compound < -0.1 else "white"
            )
            summary_table.add_row(
                source_name,
                str(len(mentions)),
                f"[{color}]{avg.compound:+.3f}[/{color}] ({avg.label.value})",
                f"{sum(m.engagement for m in mentions):,}",
            )
        else:
            summary_table.add_row(source_name, str(len(mentions)), "—", "—")

    console.print(summary_table)

    if all_sentiments:
        global_avg = aggregate_sentiments(all_sentiments, all_weights)
        color = (
            "green bold" if global_avg.compound > 0.1
            else "red bold" if global_avg.compound < -0.1
            else "white"
        )
        console.print(
            f"\n[bold]Sentiment global:[/bold] "
            f"[{color}]{global_avg.compound:+.3f}[/{color}] "
            f"({global_avg.label.value}, confidence {global_avg.confidence:.2f})"
        )

    if debug:
        console.print("\n[bold]━━━ Top menciones ━━━[/bold]")
        for source_name, mentions in all_mentions.items():
            if not mentions:
                continue
            console.print(f"\n[cyan]── {source_name} ──[/cyan]")
            top = sorted(mentions, key=lambda m: m.engagement, reverse=True)[:5]
            for m in top:
                sent_str = (
                    f"[green]{m.sentiment.compound:+.2f}[/green]"
                    if m.sentiment and m.sentiment.compound > 0
                    else f"[red]{m.sentiment.compound:+.2f}[/red]"
                    if m.sentiment and m.sentiment.compound < 0
                    else "—"
                )
                meta = ""
                if "subreddit" in m.metadata:
                    meta = f" [r/{m.metadata['subreddit']}]"
                console.print(
                    f"  • [@{m.author}{meta}] {sent_str} ({m.engagement} eng) "
                    f"\"{m.text[:120]}...\""
                )


def main():
    cli(obj={})


if __name__ == "__main__":
    main()
