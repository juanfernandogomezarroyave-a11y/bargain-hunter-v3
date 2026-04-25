"""
Forward-test tracker.

Después de un scan, permite al usuario seleccionar posiciones (por índice) y
las agrega a un Excel con:

  - `positions`       : log append-only de cada posición agregada (fecha entrada,
                        precio entrada y TODO el detalle del scan: dimensiones,
                        indicadores crudos, scores por indicador, overrides).
  - `price_history`   : snapshots de precio de cierre de cada ticker + SPY,
                        regenerado cada vez que se actualiza.
  - `summary`         : P&L actual por posición (retorno vs. entrada, retorno
                        SPY desde la fecha de entrada, alpha, días).

Uso pensado:
  from src.reporting.forward_tracker import prompt_and_track, update_snapshot

  prompt_and_track(results_df, profile, xlsx_path)  # al final de `scan`
  update_snapshot(xlsx_path)                         # refresca precios/summary
"""

from __future__ import annotations

import json
import logging
import re
from datetime import date, datetime
from pathlib import Path
from typing import Iterable

import pandas as pd
from rich.console import Console
from rich.prompt import Prompt

logger = logging.getLogger(__name__)
console = Console()

SHEET_POSITIONS = "positions"
SHEET_PRICE_HISTORY = "price_history"
SHEET_SUMMARY = "summary"

# Columnas del snapshot de escaneo (una hoja por corrida, nombrada con la fecha).
SCAN_SNAPSHOT_COLUMNS = [
    "rank",
    "ticker",
    "sector",
    "bargain_score",
    "classification",
    "d1_valuation",
    "d2_quality",
    "d3_safety",
    "d4_momentum",
    "d5_catalysts",
    "d6_volatility",
    "rsi_14",
    "drawdown_52w",
    "current_price",
    "suggested_entry",
]

# Columnas "fijas" al frente de `positions`. Todo lo demás (raw_/score_) se
# concatena después en orden estable.
FIXED_COLUMNS = [
    "entry_date",
    "ticker",
    "sector",
    "profile",
    "entry_price",
    "bargain_score",
    "classification",
    "action",
    "d1_valuation",
    "d2_quality",
    "d3_safety",
    "d4_momentum",
    "d5_catalysts",
    "d6_volatility",
    "rsi_14",
    "drawdown_52w",
    "price_vs_sma200",
    "suggested_entry",
    "applied_overrides",
    "override_notes",
    "notes",
]


def prompt_and_track(
    results_df: pd.DataFrame,
    profile: str,
    xlsx_path: Path,
    top_shown: int = 30,
) -> None:
    """Pregunta al usuario qué posiciones agregar al forward-test log."""
    if results_df.empty:
        return

    console.print(
        "\n[bold cyan]━━━ Portafolio virtual de comprobación ━━━[/bold cyan]\n"
        "[dim]El log completo del scan ya quedó guardado en la hoja [cyan]scan_<fecha>[/cyan]. "
        "Aquí eliges cuáles [bold]compras virtualmente[/bold] hoy — quedan en la hoja "
        "[cyan]positions[/cyan] y cada vez que corras el scanner se refresca su precio "
        "y su retorno vs. SPY, para evidenciar si la ganga era real o un cuchillo cayendo.\n"
        "[dim]Escribe índices separados por coma (ej: [cyan]1,3,5[/cyan]), "
        "[cyan]all[/cyan] para agregar los mostrados, o [cyan]enter[/cyan] para saltar.[/dim]"
    )

    shown = results_df.head(top_shown).reset_index(drop=True)

    while True:
        raw = Prompt.ask("[cyan]Índices a agregar[/cyan]", default="").strip().lower()
        if not raw:
            console.print("[dim]Nada agregado.[/dim]")
            return

        if raw == "all":
            selected_idx = list(range(len(shown)))
        else:
            tokens = re.findall(r"\d+", raw)
            if not tokens:
                console.print("[red]Entrada inválida. Se esperaban índices enteros. Intenta de nuevo.[/red]")
                continue
            selected_idx = [int(n) - 1 for n in tokens]

        valid = [i for i in selected_idx if 0 <= i < len(shown)]
        if not valid:
            console.print(
                f"[red]Ningún índice válido dentro del rango 1-{len(shown)}. Intenta de nuevo.[/red]"
            )
            continue
        break

    notes = Prompt.ask(
        "[cyan]Nota opcional para estas posiciones[/cyan] (enter para omitir)",
        default="",
    ).strip()

    picked = shown.iloc[valid]
    rows = [_build_position_row(r, profile, notes) for _, r in picked.iterrows()]
    new_positions = pd.DataFrame(rows)

    xlsx_path.parent.mkdir(parents=True, exist_ok=True)
    existing = _read_sheet(xlsx_path, SHEET_POSITIONS)
    combined = pd.concat([existing, new_positions], ignore_index=True)
    combined = _reorder_columns(combined)

    update_snapshot(xlsx_path, positions_override=combined)

    console.print(
        f"[green]✓ {len(new_positions)} posición(es) agregada(s) a "
        f"{xlsx_path}[/green]"
    )


def save_scan_snapshot(
    results_df: pd.DataFrame,
    xlsx_path: Path,
    profile: str,
    top_n: int = 10,
) -> str | None:
    """Guarda el top-N del scan en una hoja nueva nombrada con la fecha.

    Si ya existe una hoja para hoy, agrega sufijo `_2`, `_3`, etc. Retorna
    el nombre de la hoja creada, o None si no había resultados.
    """
    if results_df.empty:
        return None

    top = results_df.head(top_n).reset_index(drop=True).copy()
    top.insert(0, "rank", range(1, len(top) + 1))
    top.insert(1, "profile", profile)

    cols = ["rank", "profile"] + [c for c in SCAN_SNAPSHOT_COLUMNS if c != "rank" and c in top.columns]
    snapshot = top[cols]

    xlsx_path.parent.mkdir(parents=True, exist_ok=True)

    base_name = f"scan_{date.today().isoformat()}"
    sheet_name = base_name
    existing_sheets: set[str] = set()
    if xlsx_path.exists():
        try:
            existing_sheets = set(pd.read_excel(xlsx_path, sheet_name=None).keys())
        except Exception as e:
            logger.warning(f"No se pudo leer {xlsx_path} para nombrar hoja: {e}")
    i = 2
    while sheet_name in existing_sheets:
        sheet_name = f"{base_name}_{i}"
        i += 1

    _write_sheets(xlsx_path, {sheet_name: snapshot})
    console.print(f"[green]✓ Top {len(snapshot)} del scan guardado en hoja '{sheet_name}' de {xlsx_path}[/green]")
    return sheet_name


def update_snapshot(
    xlsx_path: Path,
    positions_override: pd.DataFrame | None = None,
) -> None:
    """Refresca `price_history` y `summary` con precios actuales.

    Args:
        xlsx_path: ruta al Excel.
        positions_override: si se pasa, usa este DataFrame como fuente de
            positions (útil al agregar nuevas filas dentro del mismo write).
    """
    positions = (
        positions_override
        if positions_override is not None
        else _read_sheet(xlsx_path, SHEET_POSITIONS)
    )

    if positions.empty:
        _write_sheets(xlsx_path, {SHEET_POSITIONS: positions})
        return

    tickers = sorted(positions["ticker"].dropna().unique().tolist())
    today = date.today().isoformat()

    current_prices = _fetch_current_prices(tickers + ["SPY"])
    spy_close_today = current_prices.get("SPY")

    price_history_prev = _read_sheet(xlsx_path, SHEET_PRICE_HISTORY)
    new_snapshot = pd.DataFrame(
        [
            {
                "date": today,
                "ticker": t,
                "close": current_prices.get(t),
                "spy_close": spy_close_today,
            }
            for t in tickers + ["SPY"]
            if current_prices.get(t) is not None
        ]
    )
    # Reemplaza snapshot del día si ya existía, para no duplicar.
    if not price_history_prev.empty:
        price_history_prev = price_history_prev[price_history_prev["date"] != today]
    price_history = pd.concat([price_history_prev, new_snapshot], ignore_index=True)

    summary = _build_summary(positions, current_prices, spy_close_today, xlsx_path)

    _write_sheets(
        xlsx_path,
        {
            SHEET_POSITIONS: positions,
            SHEET_PRICE_HISTORY: price_history,
            SHEET_SUMMARY: summary,
        },
    )


# ── helpers ──────────────────────────────────────────────────────────────────


def add_positions(
    tickers: list[str],
    results_df: pd.DataFrame,
    profile: str,
    xlsx_path: Path,
    notes: str = "",
) -> int:
    """Agrega posiciones seleccionadas al Excel de forward-test. Retorna cuántas se agregaron."""
    selected = results_df[results_df["ticker"].isin(tickers)]
    if selected.empty:
        return 0
    rows = [_build_position_row(r, profile, notes) for _, r in selected.iterrows()]
    new_positions = pd.DataFrame(rows)
    existing = _read_sheet(xlsx_path, SHEET_POSITIONS)
    combined = pd.concat([existing, new_positions], ignore_index=True)
    combined = _reorder_columns(combined)
    update_snapshot(xlsx_path, positions_override=combined)
    return len(new_positions)


def _build_position_row(row: pd.Series, profile: str, notes: str) -> dict:
    """Aplana una fila de resultados en un dict con todo el detalle."""
    out: dict = {
        "entry_date": date.today().isoformat(),
        "ticker": row.get("ticker"),
        "sector": row.get("sector"),
        "profile": profile,
        "entry_price": row.get("current_price"),
        "bargain_score": row.get("bargain_score"),
        "classification": row.get("classification"),
        "action": row.get("action"),
        "d1_valuation": row.get("d1_valuation"),
        "d2_quality": row.get("d2_quality"),
        "d3_safety": row.get("d3_safety"),
        "d4_momentum": row.get("d4_momentum"),
        "d5_catalysts": row.get("d5_catalysts"),
        "d6_volatility": row.get("d6_volatility"),
        "rsi_14": row.get("rsi_14"),
        "drawdown_52w": row.get("drawdown_52w"),
        "price_vs_sma200": row.get("price_vs_sma200"),
        "suggested_entry": row.get("suggested_entry"),
        "applied_overrides": _jsonify(row.get("applied_overrides")),
        "override_notes": row.get("override_notes"),
        "notes": notes,
    }

    raw = row.get("raw_indicators")
    if isinstance(raw, dict):
        for k, v in raw.items():
            out[f"raw_{k}"] = v

    scores = row.get("indicator_scores")
    if isinstance(scores, dict):
        for k, v in scores.items():
            out[f"score_{k}"] = v

    return out


def _reorder_columns(df: pd.DataFrame) -> pd.DataFrame:
    fixed = [c for c in FIXED_COLUMNS if c in df.columns]
    raw_cols = sorted([c for c in df.columns if c.startswith("raw_")])
    score_cols = sorted([c for c in df.columns if c.startswith("score_")])
    rest = [c for c in df.columns if c not in fixed + raw_cols + score_cols]
    return df[fixed + raw_cols + score_cols + rest]


def _fetch_current_prices(tickers: Iterable[str]) -> dict[str, float]:
    """Último precio de cierre disponible. Usa `fetch_prices` con cache corto."""
    from src.data_layer.price_client import fetch_prices

    out: dict[str, float] = {}
    cache_dir = Path("data/raw/prices")
    for t in tickers:
        try:
            df = fetch_prices(t, period="1mo", cache_dir=cache_dir, ttl_hours=6)
            if df.empty:
                continue
            out[t] = float(df["Close"].iloc[-1])
        except Exception as e:
            logger.warning(f"{t}: no se pudo obtener precio actual: {e}")
    return out


def _build_summary(
    positions: pd.DataFrame,
    current_prices: dict[str, float],
    spy_close_today: float | None,
    xlsx_path: Path,
) -> pd.DataFrame:
    """Calcula P&L por posición vs. SPY desde su fecha de entrada."""
    history = _read_sheet(xlsx_path, SHEET_PRICE_HISTORY)
    rows = []
    today = date.today()

    for _, p in positions.iterrows():
        ticker = p["ticker"]
        entry_price = p.get("entry_price")
        entry_date = p.get("entry_date")
        current = current_prices.get(ticker)

        ret = _pct(current, entry_price)

        spy_entry = _spy_price_on(entry_date, history)
        spy_ret = _pct(spy_close_today, spy_entry)
        alpha = ret - spy_ret if (ret is not None and spy_ret is not None) else None

        days_held = None
        try:
            days_held = (today - date.fromisoformat(str(entry_date))).days
        except (ValueError, TypeError):
            pass

        rows.append(
            {
                "ticker": ticker,
                "entry_date": entry_date,
                "days_held": days_held,
                "entry_price": entry_price,
                "current_price": current,
                "return_pct": ret,
                "spy_return_since_entry_pct": spy_ret,
                "alpha_pct": alpha,
                "bargain_score_at_entry": p.get("bargain_score"),
                "classification_at_entry": p.get("classification"),
                "profile": p.get("profile"),
            }
        )

    return pd.DataFrame(rows)


def _spy_price_on(target_date, history: pd.DataFrame) -> float | None:
    """Precio de SPY en una fecha; si no está, toma el snapshot más cercano previo."""
    if history.empty or target_date is None:
        return None
    spy_rows = history[history["ticker"] == "SPY"].copy()
    if spy_rows.empty:
        return None
    spy_rows["date"] = spy_rows["date"].astype(str)
    target = str(target_date)
    exact = spy_rows[spy_rows["date"] == target]
    if not exact.empty:
        return float(exact["close"].iloc[0])
    prior = spy_rows[spy_rows["date"] <= target].sort_values("date")
    if not prior.empty:
        return float(prior["close"].iloc[-1])
    return None


def _pct(cur, base) -> float | None:
    if cur is None or base is None:
        return None
    try:
        if float(base) == 0:
            return None
        return round((float(cur) / float(base) - 1) * 100, 2)
    except (TypeError, ValueError):
        return None


def _jsonify(val) -> str | None:
    if val is None:
        return None
    if isinstance(val, (list, dict)):
        try:
            return json.dumps(val, default=str)
        except TypeError:
            return str(val)
    return str(val)


def _read_sheet(xlsx_path: Path, sheet: str) -> pd.DataFrame:
    if not xlsx_path.exists():
        return pd.DataFrame()
    try:
        return pd.read_excel(xlsx_path, sheet_name=sheet)
    except ValueError:
        return pd.DataFrame()


def _write_sheets(xlsx_path: Path, sheets: dict[str, pd.DataFrame]) -> None:
    """Reescribe el Excel preservando hojas no incluidas en `sheets`."""
    existing: dict[str, pd.DataFrame] = {}
    if xlsx_path.exists():
        try:
            existing = pd.read_excel(xlsx_path, sheet_name=None)
        except Exception as e:
            logger.warning(f"No se pudo leer {xlsx_path}: {e}")

    existing.update(sheets)

    with pd.ExcelWriter(xlsx_path, engine="openpyxl") as writer:
        for name, df in existing.items():
            df.to_excel(writer, sheet_name=name, index=False)
