#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Proyección 12 meses para señales de compra del Bargain Hunter v3.

Modelo híbrido: Monte Carlo (bootstrap por bloques) + ancla fundamental + catalizadores.

Componentes:
1. BOOTSTRAP POR BLOQUES (lookback 2y por defecto)
   Remuestrea retornos diarios reales en bloques de 10 días → preserva colas
   gordas y autocorrelación. El lookback corto enfatiza el régimen reciente.

2. ANCLA FUNDAMENTAL (drift ajustado por mean reversion)
   Calcula fair value combinando:
     - Múltiplos: forwardEps × P/E histórico mediano
     - DCF 2-etapas: FCF actual + crecimiento + WACC (vía beta) + terminal
     - Consenso analistas: targetMedianPrice (yfinance)
   Ajusta el drift de cada trayectoria para que la mediana se mueva hacia el FV
   con velocidad de reversión κ (default 0.5/año).

3. CATALIZADORES (shocks discretos)
   Aplica un retorno extra Normal(μ, σ) en fechas específicas:
     - Próximo earnings (auto desde yfinance.calendar)
     - Eventos manuales en data/catalysts.json (FDA, M&A, guidance, etc.)

Uso:
    python project_signals.py                          # auto: GANGAs del último scan
    python project_signals.py CTSH UHS AAPL            # tickers específicos
    python project_signals.py --no-anchor CTSH         # solo bootstrap (sin FV)
    python project_signals.py --reversion 0.8 CTSH    # reversión más fuerte
    python project_signals.py --lookback 5 CTSH        # 5 años de historia
"""

from __future__ import annotations

import argparse
import io
import json
import os
import re
import sys
import warnings
from datetime import datetime
from pathlib import Path

if sys.platform == "win32":
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
    os.environ["PYTHONIOENCODING"] = "utf-8"

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.dates as mdates
import numpy as np
import pandas as pd

warnings.filterwarnings("ignore")

ROOT = Path(__file__).parent
PRICES_DIR = ROOT / "data" / "raw" / "prices"
SCAN_DIR = ROOT / "data" / "processed"
CATALYSTS_FILE = ROOT / "data" / "catalysts.json"
OUT_DIR = ROOT / "data" / "processed" / "projections"
OUT_DIR.mkdir(parents=True, exist_ok=True)

# ── Defaults ──
HORIZON_DAYS = 252
N_PATHS = 10_000
BLOCK_SIZE = 10
LOOKBACK_YEARS = 2          # corto = más sensible al régimen reciente
REVERSION_SPEED = 0.5       # fracción del gap precio→FV cerrada en 1 año
RISK_FREE = 0.04
EQUITY_RISK_PREMIUM = 0.05
TERMINAL_GROWTH = 0.025
DCF_YEARS = 5
MAX_GROWTH_CAP = 0.15

COLORS = {
    "bg":         "#0f172a",
    "panel":      "#1e293b",
    "text":       "#e2e8f0",
    "text_dim":   "#64748b",
    "median":     "#38bdf8",
    "band_outer": "#38bdf8",
    "band_inner": "#0ea5e9",
    "current":    "#fbbf24",
    "fv_blend":   "#a78bfa",
    "fv_method":  "#7c3aed",
    "loss":       "#f87171",
    "gain":       "#22c55e",
    "catalyst":   "#f97316",
}


# ════════════════════════════════════════════════════════════════════
# 1. CARGA DE DATOS
# ════════════════════════════════════════════════════════════════════

def load_prices(ticker: str, years: int) -> pd.Series | None:
    fp = PRICES_DIR / f"{ticker}_prices.parquet"
    if fp.exists():
        df = pd.read_parquet(fp)
        col = "Adj Close" if "Adj Close" in df.columns else "Close"
        s = df[col].dropna()
    else:
        try:
            import yfinance as yf
        except ImportError:
            return None
        print(f"  [{ticker}] descargando precios...")
        df = yf.download(ticker, period=f"{max(years, 5)}y", auto_adjust=True,
                         progress=False, threads=False)
        if df.empty:
            return None
        s = df["Close"].dropna()
        if isinstance(s, pd.DataFrame):
            s = s.iloc[:, 0]

    s.index = pd.to_datetime(s.index).tz_localize(None)
    cutoff = s.index.max() - pd.DateOffset(years=years)
    return s[s.index >= cutoff]


def load_full_history(ticker: str) -> pd.Series | None:
    """Para calcular P/E histórico necesitamos toda la historia disponible."""
    fp = PRICES_DIR / f"{ticker}_prices.parquet"
    if not fp.exists():
        return None
    df = pd.read_parquet(fp)
    col = "Adj Close" if "Adj Close" in df.columns else "Close"
    s = df[col].dropna()
    s.index = pd.to_datetime(s.index).tz_localize(None)
    return s


def load_fundamentals(ticker: str) -> dict:
    """Snapshot fundamental + calendario via yfinance."""
    try:
        import yfinance as yf
    except ImportError:
        return {}
    try:
        t = yf.Ticker(ticker)
        info = t.info or {}
        cal = {}
        try:
            cal = t.calendar or {}
        except Exception:
            pass
        return {"info": info, "calendar": cal}
    except Exception as e:
        print(f"  [{ticker}] sin fundamentales: {e}")
        return {}


def find_buy_signals_from_scan() -> list[str]:
    scans = sorted(SCAN_DIR.glob("scan_*.html"))
    if not scans:
        return []
    latest = scans[-1]
    print(f"  Leyendo señales de: {latest.name}")
    html = latest.read_text(encoding="utf-8")
    pat = re.compile(
        r'<tr>.*?<td class="ticker">([A-Z\.\-]+)</td>.*?(?:GANGA|PREMIUM).*?</tr>',
        re.DOTALL,
    )
    seen, out = set(), []
    for t in pat.findall(html):
        if t not in seen:
            seen.add(t)
            out.append(t)
    return out


def load_catalysts() -> dict:
    if not CATALYSTS_FILE.exists():
        return {}
    try:
        data = json.loads(CATALYSTS_FILE.read_text(encoding="utf-8"))
        return {k: v for k, v in data.items() if not k.startswith("_") and k != "EXAMPLE_TICKER"}
    except Exception:
        return {}


# ════════════════════════════════════════════════════════════════════
# 2. VALORACIÓN FUNDAMENTAL (FAIR VALUE)
# ════════════════════════════════════════════════════════════════════

def fair_value_multiples(info: dict, full_prices: pd.Series | None) -> float | None:
    """forwardEps × P/E histórico mediano (proxy: mediana del P/E trailing actual)."""
    eps_fwd = info.get("forwardEps") or info.get("trailingEps")
    pe_now = info.get("trailingPE") or info.get("forwardPE")
    if not eps_fwd or eps_fwd <= 0 or not pe_now or pe_now <= 0:
        return None
    # Sin P/E histórico real (yfinance no da serie), usar el trailing actual
    # como proxy conservador y ajustarlo por el rango sectorial habitual (10-25x).
    pe_anchor = float(np.clip(pe_now, 10, 25))
    return float(eps_fwd * pe_anchor)


def fair_value_dcf(info: dict) -> float | None:
    """DCF 2-etapas simplificado."""
    fcf = info.get("freeCashflow")
    shares = info.get("sharesOutstanding")
    if not fcf or fcf <= 0 or not shares or shares <= 0:
        return None
    growth = info.get("earningsGrowth") or info.get("revenueGrowth") or 0.05
    growth = float(np.clip(growth, -0.05, MAX_GROWTH_CAP))
    beta = info.get("beta") or 1.0
    wacc = RISK_FREE + float(beta) * EQUITY_RISK_PREMIUM
    if wacc <= TERMINAL_GROWTH + 0.01:
        wacc = TERMINAL_GROWTH + 0.03

    # Etapa 1: 5 años de crecimiento
    cashflows = [fcf * (1 + growth) ** y for y in range(1, DCF_YEARS + 1)]
    discounted = [cf / (1 + wacc) ** y for y, cf in enumerate(cashflows, start=1)]
    fcf_year5 = cashflows[-1]
    # Etapa 2: terminal
    terminal_value = fcf_year5 * (1 + TERMINAL_GROWTH) / (wacc - TERMINAL_GROWTH)
    terminal_disc = terminal_value / (1 + wacc) ** DCF_YEARS

    enterprise_value = sum(discounted) + terminal_disc
    net_debt = (info.get("totalDebt") or 0) - (info.get("totalCash") or 0)
    equity_value = enterprise_value - net_debt
    return float(equity_value / shares)


def fair_value_analyst(info: dict) -> float | None:
    target = info.get("targetMedianPrice") or info.get("targetMeanPrice")
    return float(target) if target and target > 0 else None


def compute_fair_value(ticker: str, info: dict, full_prices: pd.Series | None,
                        current_price: float) -> dict:
    """Combina los tres métodos. Filtra outliers (>3x precio actual o <0.3x)."""
    fv_mult = fair_value_multiples(info, full_prices)
    fv_dcf = fair_value_dcf(info)
    fv_an = fair_value_analyst(info)

    methods = {"multiples": fv_mult, "dcf": fv_dcf, "analyst": fv_an}
    valid = {}
    for name, val in methods.items():
        if val is None:
            continue
        if val < current_price * 0.3 or val > current_price * 3.0:
            continue  # descartar valores extremos
        valid[name] = val

    if not valid:
        return {"methods": methods, "valid": {}, "blended": None}

    # Promedio simple (todos los métodos confiables pesan igual)
    blended = float(np.mean(list(valid.values())))
    return {"methods": methods, "valid": valid, "blended": blended}


# ════════════════════════════════════════════════════════════════════
# 3. MONTE CARLO CON ANCLA Y CATALIZADORES
# ════════════════════════════════════════════════════════════════════

def block_bootstrap(log_returns: np.ndarray, n_paths: int, horizon: int,
                     block_size: int, rng: np.random.Generator) -> np.ndarray:
    n = len(log_returns)
    if n < block_size + 5:
        raise ValueError(f"historial insuficiente: {n} días")
    n_blocks = int(np.ceil(horizon / block_size))
    starts = rng.integers(0, n - block_size + 1, size=(n_paths, n_blocks))
    offsets = np.arange(block_size)
    idx = starts[:, :, None] + offsets[None, None, :]
    return log_returns[idx].reshape(n_paths, -1)[:, :horizon]


def apply_mean_reversion_drift(paths_log: np.ndarray, S0: float, fv: float | None,
                                hist_mean_daily: float, reversion_speed: float) -> np.ndarray:
    """
    Resta la deriva histórica y la reemplaza por una deriva ajustada hacia FV.

    drift_to_fv_daily = log(FV/S0) / 252      # subir/bajar para llegar a FV en 1 año
    drift_blended    = hist_mean × (1−κ) + drift_to_fv × κ
    """
    if fv is None or reversion_speed <= 0:
        return paths_log
    drift_to_fv_daily = np.log(fv / S0) / 252
    drift_blended = hist_mean_daily * (1 - reversion_speed) + drift_to_fv_daily * reversion_speed
    return paths_log - hist_mean_daily + drift_blended


def apply_catalysts(paths_log: np.ndarray, future_dates: pd.DatetimeIndex,
                     catalysts: list, rng: np.random.Generator) -> list:
    """Suma shocks Normal(μ, σ) en los días de evento. Retorna lista de eventos aplicados."""
    applied = []
    n_paths = paths_log.shape[0]
    for ev in catalysts:
        try:
            ev_date = pd.Timestamp(ev["date"])
        except Exception:
            continue
        # Encontrar el índice del día hábil más cercano
        if ev_date < future_dates[0] or ev_date > future_dates[-1]:
            continue
        idx = future_dates.get_indexer([ev_date], method="nearest")[0]
        mu = float(ev.get("shock_pct_mean", 0))
        sd = float(ev.get("shock_pct_std", 0.04))
        shocks = rng.normal(mu, sd, size=n_paths)
        paths_log[:, idx] += shocks
        applied.append({"date": future_dates[idx], "type": ev.get("type", "?"),
                         "mu": mu, "sd": sd, "note": ev.get("note", "")})
    return applied


def simulate(prices: pd.Series, horizon: int, n_paths: int, block_size: int,
              fv: float | None, reversion: float, catalysts: list,
              seed: int = 42) -> dict:
    log_r = np.log(prices / prices.shift(1)).dropna().values
    hist_mean = float(log_r.mean())
    rng = np.random.default_rng(seed)

    paths_log = block_bootstrap(log_r, n_paths, horizon, block_size, rng)
    S0 = float(prices.iloc[-1])

    # Ancla fundamental
    paths_log = apply_mean_reversion_drift(paths_log, S0, fv, hist_mean, reversion)

    # Catalizadores
    last_date = prices.index[-1]
    future_dates = pd.bdate_range(last_date + pd.Timedelta(days=1), periods=horizon)
    applied_catalysts = apply_catalysts(paths_log, future_dates, catalysts, rng)

    # Trayectorias en precio
    cum_log = np.cumsum(paths_log, axis=1)
    paths = S0 * np.exp(cum_log)

    pcts = np.percentile(paths, [10, 25, 50, 75, 90], axis=0)
    final = paths[:, -1]

    return {
        "S0":           S0,
        "last_date":    last_date,
        "future_dates": future_dates,
        "p10":          pcts[0], "p25": pcts[1], "p50": pcts[2],
        "p75":          pcts[3], "p90": pcts[4],
        "final":        final,
        "ret_mean":     final.mean() / S0 - 1,
        "ret_med":      np.median(final) / S0 - 1,
        "p_loss":       (final < S0).mean(),
        "p_above_fv":   (final > fv).mean() if fv else None,
        "vol_ann":      log_r.std() * np.sqrt(252),
        "hist_drift":   hist_mean * 252,
        "catalysts":    applied_catalysts,
    }


# ════════════════════════════════════════════════════════════════════
# 4. VISUALIZACIÓN
# ════════════════════════════════════════════════════════════════════

def plot_fan(ticker: str, sim: dict, fv_info: dict, out_path: Path,
              n_paths: int, lookback: int, reversion: float,
              horizon_months: int = 12) -> None:
    fd = sim["future_dates"]

    fig, ax = plt.subplots(figsize=(12, 7), facecolor=COLORS["bg"])
    ax.set_facecolor(COLORS["bg"])

    # Bandas Monte Carlo
    ax.fill_between(fd, sim["p10"], sim["p90"], color=COLORS["band_outer"],
                    alpha=0.15, label="P10–P90 (escenario)")
    ax.fill_between(fd, sim["p25"], sim["p75"], color=COLORS["band_inner"],
                    alpha=0.30, label="P25–P75 (probable)")
    ax.plot(fd, sim["p50"], color=COLORS["median"], lw=2.2, label="Mediana (P50)")

    # Precio actual
    ax.axhline(sim["S0"], color=COLORS["current"], ls="--", lw=1.2, alpha=0.85,
               label=f"Precio hoy: ${sim['S0']:.2f}")

    # Fair value: línea horizontal por método + blended
    method_styles = {"multiples": ":", "dcf": "-.", "analyst": (0, (3, 1, 1, 1))}
    for method, val in fv_info.get("valid", {}).items():
        ax.axhline(val, color=COLORS["fv_method"], ls=method_styles.get(method, ":"),
                   lw=1.0, alpha=0.6,
                   label=f"FV {method}: ${val:.2f} ({val/sim['S0']-1:+.0%})")
    if fv_info.get("blended"):
        fv = fv_info["blended"]
        ax.axhline(fv, color=COLORS["fv_blend"], ls="-", lw=2.0, alpha=0.9,
                   label=f"FV combinado: ${fv:.2f} ({fv/sim['S0']-1:+.0%})")

    # Catalizadores
    for ev in sim["catalysts"]:
        ax.axvline(ev["date"], color=COLORS["catalyst"], ls=":", lw=1.2, alpha=0.6)
        ax.annotate(f"{ev['type']}\nμ={ev['mu']:+.0%} σ={ev['sd']:.0%}",
                    xy=(ev["date"], ax.get_ylim()[1]),
                    xytext=(2, -10), textcoords="offset points",
                    color=COLORS["catalyst"], fontsize=8, va="top",
                    bbox=dict(boxstyle="round,pad=0.3", facecolor=COLORS["bg"],
                              edgecolor=COLORS["catalyst"], alpha=0.85))

    # Anotaciones de percentiles finales
    for label, val, color in [
        ("P10", sim["p10"][-1], COLORS["loss"]),
        ("P50", sim["p50"][-1], COLORS["median"]),
        ("P90", sim["p90"][-1], COLORS["gain"]),
    ]:
        ax.annotate(f"{label}: ${val:.2f} ({val/sim['S0']-1:+.0%})",
                    xy=(fd[-1], val), xytext=(8, 0), textcoords="offset points",
                    color=color, fontsize=9, fontweight="bold", va="center")

    # Estética
    ax.set_title(f"{ticker} — Proyección {horizon_months}m  |  MC bootstrap + ancla fundamental + catalizadores",
                 color=COLORS["text"], fontsize=13, pad=15)
    ax.set_ylabel("Precio (USD)", color=COLORS["text_dim"])
    ax.tick_params(colors=COLORS["text_dim"])
    for sp in ax.spines.values():
        sp.set_color(COLORS["text_dim"])
    ax.grid(True, alpha=0.12, color=COLORS["text_dim"])
    ax.xaxis.set_major_locator(mdates.MonthLocator(interval=2))
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%b %Y"))

    # Caja resumen
    fv_blend = fv_info.get("blended")
    fv_text = (f"Fair value combinado:    ${fv_blend:.2f}  ({fv_blend/sim['S0']-1:+.1%})"
               if fv_blend else "Fair value: no disponible")
    p_above = (f"P(precio > FV en {horizon_months}m):   {sim['p_above_fv']:.0%}"
               if sim['p_above_fv'] is not None else "")
    txt = (f"Retorno esperado:        {sim['ret_mean']:+.1%}\n"
           f"Retorno mediano:         {sim['ret_med']:+.1%}\n"
           f"Probabilidad de pérdida: {sim['p_loss']:.1%}\n"
           f"Volatilidad anual:       {sim['vol_ann']:.1%}\n"
           f"{fv_text}\n"
           f"{p_above}")
    ax.text(0.012, 0.98, txt, transform=ax.transAxes,
            fontsize=9.5, family="monospace", color=COLORS["text"],
            va="top", ha="left",
            bbox=dict(boxstyle="round,pad=0.6", facecolor=COLORS["panel"],
                      edgecolor=COLORS["text_dim"], alpha=0.92))

    # Footer con parámetros del modelo
    footer = (f"{n_paths:,} trayectorias · lookback {lookback}y · "
              f"bloques de 10d · κ_reversión={reversion:.2f}/año")
    ax.text(0.99, 0.01, footer, transform=ax.transAxes, ha="right", va="bottom",
            color=COLORS["text_dim"], fontsize=8, style="italic")

    leg = ax.legend(loc="lower left", facecolor=COLORS["panel"],
                    edgecolor=COLORS["text_dim"], labelcolor=COLORS["text"],
                    fontsize=8.5, ncol=2)
    leg.get_frame().set_alpha(0.92)

    plt.tight_layout()
    plt.savefig(out_path, dpi=120, facecolor=COLORS["bg"])
    plt.close(fig)


# ════════════════════════════════════════════════════════════════════
# 5. MAIN
# ════════════════════════════════════════════════════════════════════

def main():
    ap = argparse.ArgumentParser(description="Proyección 12m con ancla fundamental.")
    ap.add_argument("tickers", nargs="*", help="Tickers a proyectar (vacío = scan más reciente)")
    ap.add_argument("--paths", type=int, default=N_PATHS)
    ap.add_argument("--horizon", type=int, default=HORIZON_DAYS,
                    help="Horizonte en días hábiles (ignorado si se pasa --horizon-months)")
    ap.add_argument("--horizon-months", type=int, default=None,
                    help="Horizonte en meses (12, 24, 36). Convierte a ~21 días hábiles/mes.")
    ap.add_argument("--block", type=int, default=BLOCK_SIZE)
    ap.add_argument("--lookback", type=int, default=LOOKBACK_YEARS,
                    help="Años de historial para muestrear retornos (corto = sensible al régimen)")
    ap.add_argument("--reversion", type=float, default=REVERSION_SPEED,
                    help="Velocidad de mean reversion al FV [0..1]")
    ap.add_argument("--no-anchor", action="store_true", help="Desactivar ancla fundamental")
    ap.add_argument("--no-catalysts", action="store_true", help="Desactivar earnings auto")
    args = ap.parse_args()

    tickers = args.tickers or find_buy_signals_from_scan()
    if not tickers:
        print("Sin tickers para procesar.")
        sys.exit(1)

    if args.horizon_months:
        horizon_days = args.horizon_months * 21
        horizon_months = args.horizon_months
    else:
        horizon_days = args.horizon
        horizon_months = max(1, round(horizon_days / 21))

    catalysts_db = load_catalysts() if not args.no_catalysts else {}

    print(f"\n  Proyectando {len(tickers)} tickers a {horizon_months}m ({horizon_days}d) "
          f"({args.paths:,} paths, lookback {args.lookback}y, κ={args.reversion})\n")

    summary = []
    for tk in tickers:
        prices = load_prices(tk, args.lookback)
        if prices is None or len(prices) < 60:
            print(f"  [{tk}] sin datos suficientes — saltando")
            continue
        S0 = float(prices.iloc[-1])

        # Fundamentales y FV
        fv_info = {"valid": {}, "blended": None}
        if not args.no_anchor:
            fund = load_fundamentals(tk)
            if fund:
                full_prices = load_full_history(tk)
                fv_info = compute_fair_value(tk, fund.get("info", {}), full_prices, S0)

        # Catalizadores: manual + earnings auto
        catalysts = list(catalysts_db.get(tk, []))
        if not args.no_catalysts:
            fund = locals().get("fund") or load_fundamentals(tk)
            cal = fund.get("calendar", {}) if fund else {}
            ed = cal.get("Earnings Date")
            if ed:
                ed_date = ed[0] if isinstance(ed, list) else ed
                # Solo añadir si no está ya en la lista manual
                manual_dates = {c["date"] for c in catalysts}
                if str(ed_date) not in manual_dates:
                    catalysts.append({
                        "date": str(ed_date), "type": "earnings",
                        "shock_pct_mean": 0.0, "shock_pct_std": 0.05,
                        "note": "Próximo earnings (auto)"
                    })

        try:
            sim = simulate(prices, horizon_days, args.paths, args.block,
                            fv_info.get("blended"), args.reversion, catalysts)
        except ValueError as e:
            print(f"  [{tk}] {e} — saltando")
            continue

        out_path = OUT_DIR / f"{tk}_projection.png"
        plot_fan(tk, sim, fv_info, out_path, args.paths, args.lookback, args.reversion,
                  horizon_months=horizon_months)

        fv = fv_info.get("blended")
        summary.append({
            "ticker":           tk,
            "horizon_months":   horizon_months,
            "S0":               S0,
            "fv":               fv,
            "fv_upside":        (fv / S0 - 1) if fv else None,
            "p10_final":        sim["p10"][-1],
            "p50_final":        sim["p50"][-1],
            "p90_final":        sim["p90"][-1],
            "expected_return_pct": sim["ret_med"],
            "ret_mean":         sim["ret_mean"],
            "prob_loss":        sim["p_loss"],
            "vol_anual":        sim["vol_ann"],
            "n_catalysts":      len(sim["catalysts"]),
        })
        fv_str = f"FV ${fv:.2f}" if fv else "FV n/a"
        print(f"  [{tk}] ${S0:.2f} | {fv_str} | P50→${sim['p50'][-1]:.2f} "
              f"({sim['ret_med']:+.1%}) | P(loss)={sim['p_loss']:.0%} | "
              f"{len(sim['catalysts'])} catalizador(es)")

    if summary:
        df = pd.DataFrame(summary)
        csv_path = OUT_DIR / "summary.csv"
        df.to_csv(csv_path, index=False, float_format="%.4f")
        print(f"\n  Resumen → {csv_path}")
        print(f"  PNGs   → {OUT_DIR}")


if __name__ == "__main__":
    main()
