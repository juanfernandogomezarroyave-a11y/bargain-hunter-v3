"""
reporter.py — Bargain Hunter v4
================================
Genera el reporte HTML estático (output) con:
  · Precio de entrada sugerido  (entry_price)
  · Precio de salida / objetivo (exit_price)
  · Stop-loss sugerido
  · Modal de empresa al hacer clic (igual que launcher.html)
  · Favicon logo en pestaña
  · Responsive
"""

from __future__ import annotations
import json
import os
import webbrowser
from datetime import datetime
from pathlib import Path


# ══════════════════════════════════════════════════════════════════════
# PRECIO DE ENTRADA / SALIDA
# ══════════════════════════════════════════════════════════════════════

def calc_entry_price(r: dict) -> float | None:
    """
    Precio de entrada sugerido.
    Si el scanner ya lo calculó, úsalo. Si no, derivarlo del precio actual.
    Lógica: descuento al precio actual según conviction del score.
    """
    if r.get("entry_price"):
        return float(r["entry_price"])
    cp = r.get("current_price") or r.get("price") or r.get("last_price")
    if not cp:
        return None
    score = r.get("score") or r.get("total_score") or r.get("final_score") or 0
    # Alta convicción (≥70) → entrada más agresiva (−3%)
    # Media (55-69) → esperar pullback mayor (−5%)
    # Baja (<55)   → solo en caída fuerte (−7%)
    discount = 0.03 if score >= 70 else 0.05 if score >= 55 else 0.07
    return round(float(cp) * (1 - discount), 2)


def calc_exit_price(r: dict) -> float | None:
    """
    Precio objetivo de salida.
    Prioridad: fair_value del scanner → retorno esperado por score.
    """
    if r.get("exit_price"):
        return float(r["exit_price"])
    cp = r.get("current_price") or r.get("price") or r.get("last_price")
    if not cp:
        return None
    cp = float(cp)
    score = r.get("score") or r.get("total_score") or r.get("final_score") or 0
    # Retorno objetivo según conviction
    target = 0.30 if score >= 75 else 0.22 if score >= 65 else 0.15 if score >= 55 else 0.10
    # Si el scanner calculó un fair value, usarlo como techo
    fv = r.get("fair_value")
    if fv and float(fv) > cp:
        return round(min(float(fv), cp * (1 + target)), 2)
    return round(cp * (1 + target), 2)


def calc_stop_loss(entry: float | None) -> float | None:
    """Stop-loss sugerido: −7% desde entrada."""
    if not entry:
        return None
    return round(entry * 0.93, 2)


def enrich_prices(results: list[dict]) -> list[dict]:
    """Agrega entry_price, exit_price, stop_loss, upside_pct a cada resultado."""
    enriched = []
    for r in results:
        r = dict(r)
        ep = calc_entry_price(r)
        xp = calc_exit_price(r)
        sl = calc_stop_loss(ep)
        cp = r.get("current_price") or r.get("price") or 0
        if cp and xp:
            r["upside_pct"] = round((xp - float(cp)) / float(cp) * 100, 1)
        r["entry_price"] = ep
        r["exit_price"]  = xp
        r["stop_loss"]   = sl
        enriched.append(r)
    return enriched


# ══════════════════════════════════════════════════════════════════════
# HELPERS
# ══════════════════════════════════════════════════════════════════════

def _fmt_price(v) -> str:
    if v is None: return "—"
    try: return f"${float(v):,.2f}"
    except: return "—"

def _fmt_ratio(v) -> str:
    if v is None: return "—"
    try: return f"{float(v):.2f}"
    except: return "—"

def _fmt_pct(v) -> str:
    if v is None: return "—"
    try:
        val = float(v)
        sign = "+" if val >= 0 else ""
        return f"{sign}{val:.1f}%"
    except: return "—"

def _fmt_mcap(v) -> str:
    if not v: return "—"
    try:
        v = float(v)
        if v >= 1e12: return f"${v/1e12:.1f}T"
        if v >= 1e9:  return f"${v/1e9:.1f}B"
        if v >= 1e6:  return f"${v/1e6:.0f}M"
        return f"${v:,.0f}"
    except: return "—"

def _score_color(s) -> str:
    try:
        s = float(s)
        if s >= 70: return "#10b981"
        if s >= 50: return "#fbbf24"
        return "#f87171"
    except: return "#8899aa"

def _signal_class(sig: str) -> str:
    sig = (sig or "").upper()
    if sig == "BUY":   return "badge-buy"
    if sig == "WATCH": return "badge-watch"
    return "badge-skip"

def _bar_html(val, max_val, color) -> str:
    try:
        pct = min(100, max(0, float(val) / float(max_val) * 100))
    except:
        pct = 0
    return f'<div class="dim-bar-bg"><div class="dim-bar-fill" style="width:{pct:.0f}%;background:{color}"></div></div>'


FAVICON_SVG = (
    "data:image/svg+xml,"
    "<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 32'>"
    "<rect width='32' height='32' rx='7' fill='%230f1117'/>"
    "<text x='50%25' y='54%25' dominant-baseline='middle' text-anchor='middle' "
    "font-size='18' font-family='Georgia,serif' fill='%2322d3ee'>B</text>"
    "<circle cx='24' cy='8' r='5' fill='%2310b981'/>"
    "<text x='24' y='8' dominant-baseline='middle' text-anchor='middle' "
    "font-size='6' font-family='sans-serif' fill='white' font-weight='bold'>↑</text>"
    "</svg>"
)


# ══════════════════════════════════════════════════════════════════════
# FILA DE TABLA
# ══════════════════════════════════════════════════════════════════════

def _build_row(r: dict, idx: int) -> str:
    ticker  = r.get("ticker", r.get("Ticker", "—"))
    company = r.get("company", r.get("Company", r.get("name", r.get("Name", ""))))
    sector  = r.get("sector", r.get("Sector", "—"))
    score   = r.get("score") or r.get("total_score") or r.get("final_score") or 0
    signal  = (r.get("signal") or r.get("classification") or "WATCH").upper()
    cp      = r.get("current_price") or r.get("price") or r.get("last_price") or 0
    ep      = r.get("entry_price")
    xp      = r.get("exit_price")
    sl      = r.get("stop_loss")
    up_pct  = r.get("upside_pct")

    d1 = r.get("d1_score") or r.get("D1") or 0
    d2 = r.get("d2_score") or r.get("D2") or 0
    d4 = r.get("d4_score") or r.get("D4") or 0

    sc = _score_color(score)
    try: score_f = float(score)
    except: score_f = 0
    bar_pct = min(100, max(0, score_f))

    sig_class = _signal_class(signal)
    up_class  = ("up" if (up_pct or 0) >= 10 else "down" if (up_pct or 0) < 0 else "")

    # data-* para filtrado JS
    data_attrs = f'data-ticker="{ticker}" data-sector="{sector}" data-signal="{signal}" data-score="{score_f}"'

    row_json = json.dumps(r, default=str)

    return f"""
<tr {data_attrs} onclick='openModal({row_json})' style="cursor:pointer">
  <td style="color:var(--text3);font-family:var(--mono);font-size:12px">{idx}</td>
  <td>
    <div class="ticker-cell">
      <span class="ticker-btn">{ticker}</span>
      <span class="company-name">{company}</span>
    </div>
  </td>
  <td><span class="badge badge-sector">{sector}</span></td>
  <td>
    <div class="score-bar-wrap">
      <div class="score-bar"><div class="score-bar-fill" style="width:{bar_pct:.0f}%;background:{sc}"></div></div>
      <span class="score-num">{score_f:.1f}</span>
    </div>
  </td>
  <td class="price-current">{_fmt_price(cp)}</td>
  <td class="price-entry">{_fmt_price(ep)}</td>
  <td class="price-exit">{_fmt_price(xp)}</td>
  <td class="price-stop">{_fmt_price(sl)}</td>
  <td class="price-upside {'up' if (up_pct or 0)>=10 else 'down' if (up_pct or 0)<0 else ''}">{_fmt_pct(up_pct)}</td>
  <td><span style="font-family:var(--mono);font-size:12px">{_fmt_ratio(d1)}</span></td>
  <td><span style="font-family:var(--mono);font-size:12px">{_fmt_ratio(d2)}</span></td>
  <td><span style="font-family:var(--mono);font-size:12px">{_fmt_ratio(d4)}</span></td>
  <td><span class="badge {sig_class}">{signal}</span></td>
</tr>"""


# ══════════════════════════════════════════════════════════════════════
# GENERATE HTML
# ══════════════════════════════════════════════════════════════════════

def generate_html(
    results: list[dict],
    universe: str = "",
    holding: str = "",
    run_timestamp: str = "",
    # Compatibilidad con firma extendida de main.py
    validation_results=None,
    scores_df=None,
    kill_summary=None,
    oos_comparisons=None,
    **kwargs,
) -> str:
    """Genera el HTML completo del reporte."""

    results = enrich_prices(results)
    ts = run_timestamp or datetime.now().strftime("%Y-%m-%d %H:%M")

    # Stats
    n = len(results)
    avg_score = sum(float(r.get("score") or r.get("total_score") or 0) for r in results) / max(n, 1)
    buy_count = sum(1 for r in results if (r.get("signal") or "").upper() == "BUY")

    # Top picks para banner
    top_picks = [r for r in results if
                 float(r.get("score") or r.get("total_score") or 0) >= 68
                 and (r.get("signal") or "").upper() == "BUY"]
    if not top_picks:
        top_picks = results[:5]
    top_picks = top_picks[:8]
    top_pick_pills = "".join(
        f'<span class="rec-ticker-pill" onclick="openModal({json.dumps(r, default=str)})">{r.get("ticker","")}</span>'
        for r in top_picks
    )

    # Sectores únicos para filtros
    sectors = sorted(set(r.get("sector","") for r in results if r.get("sector")))
    sector_btns = "".join(
        f'<button class="filter-btn" onclick="filterSector(\'{s}\',this)">{s}</button>'
        for s in sectors
    )

    # Filas de tabla
    rows_html = "".join(_build_row(r, i+1) for i, r in enumerate(results))

    # JSON embebido para el JS
    all_data_json = json.dumps(results, default=str)

    # ── HTML ─────────────────────────────────────────────────────────
    html = f"""<!DOCTYPE html>
<html lang="es">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1.0">
<title>Bargain Hunter v4 · {universe or "Reporte"}</title>
<link rel="icon" href="{FAVICON_SVG}">
<link rel="preconnect" href="https://fonts.googleapis.com">
<link href="https://fonts.googleapis.com/css2?family=Space+Mono:wght@400;700&family=DM+Sans:wght@300;400;500;600;700&display=swap" rel="stylesheet">
<style>
:root {{
  --bg:#090c10;--bg2:#0f1318;--bg3:#161b22;--bg4:#1c2230;
  --border:#222b38;--border2:#2d3748;
  --text:#e2e8f0;--text2:#8899aa;--text3:#4a5568;
  --cyan:#22d3ee;--green:#10b981;--red:#f87171;
  --yellow:#fbbf24;--purple:#a78bfa;--orange:#fb923c;
  --mono:'Space Mono',monospace;--sans:'DM Sans',sans-serif;--r:10px;
}}
*{{box-sizing:border-box;margin:0;padding:0}}
html{{scroll-behavior:smooth}}
body{{background:var(--bg);color:var(--text);font-family:var(--sans);font-size:15px;line-height:1.6;min-height:100vh}}
::-webkit-scrollbar{{width:6px;height:6px}}
::-webkit-scrollbar-track{{background:var(--bg2)}}
::-webkit-scrollbar-thumb{{background:var(--border2);border-radius:3px}}
.header{{background:var(--bg2);border-bottom:1px solid var(--border);padding:0 24px;height:60px;display:flex;align-items:center;justify-content:space-between;position:sticky;top:0;z-index:100}}
.logo{{display:flex;align-items:center;gap:10px}}
.logo-icon{{width:34px;height:34px;background:linear-gradient(135deg,#0e3a4a,#164e63);border:1px solid var(--cyan);border-radius:8px;display:flex;align-items:center;justify-content:center;font-family:var(--mono);font-size:16px;font-weight:700;color:var(--cyan);box-shadow:0 0 12px rgba(34,211,238,.2)}}
.logo-text{{font-family:var(--mono);font-size:15px;font-weight:700;letter-spacing:.5px}}
.logo-text span{{color:var(--cyan)}}
.logo-sub{{font-size:11px;color:var(--text3);font-family:var(--mono)}}
.run-info{{font-size:11px;color:var(--text3);text-align:right;font-family:var(--mono)}}
.container{{max-width:1400px;margin:0 auto;padding:24px 20px}}
.section-title{{font-size:12px;font-weight:600;letter-spacing:1.5px;text-transform:uppercase;color:var(--text3);margin-bottom:14px;display:flex;align-items:center;gap:8px}}
.section-title::after{{content:'';flex:1;height:1px;background:var(--border)}}
.rec-banner{{background:linear-gradient(135deg,rgba(16,185,129,.12),rgba(16,185,129,.04));border:1px solid rgba(16,185,129,.3);border-radius:var(--r);padding:16px 20px;margin-bottom:24px;display:flex;align-items:flex-start;gap:14px}}
.rec-icon{{font-size:22px;margin-top:2px}}
.rec-title{{font-size:13px;font-weight:700;color:var(--green);margin-bottom:6px;font-family:var(--mono)}}
.rec-tickers{{display:flex;flex-wrap:wrap;gap:8px;margin-top:8px}}
.rec-ticker-pill{{background:rgba(16,185,129,.15);border:1px solid rgba(16,185,129,.3);border-radius:6px;padding:5px 12px;font-family:var(--mono);font-size:13px;font-weight:700;color:var(--green);cursor:pointer;transition:all .2s}}
.rec-ticker-pill:hover{{background:rgba(16,185,129,.3);transform:translateY(-1px)}}
.stat-row{{display:grid;grid-template-columns:repeat(auto-fill,minmax(160px,1fr));gap:12px;margin-bottom:24px}}
.stat-card{{background:var(--bg3);border:1px solid var(--border);border-radius:var(--r);padding:16px}}
.stat-label{{font-size:10px;font-weight:600;letter-spacing:1px;text-transform:uppercase;color:var(--text3);margin-bottom:6px}}
.stat-value{{font-size:26px;font-weight:700;font-family:var(--mono)}}
.stat-sub{{font-size:11px;color:var(--text3);margin-top:3px}}
.filters-row{{display:flex;flex-wrap:wrap;gap:10px;align-items:center;margin-bottom:16px}}
.search-wrap{{flex:1;min-width:180px;max-width:300px;position:relative}}
.search-wrap input{{width:100%;padding:8px 12px 8px 34px;background:var(--bg3);border:1px solid var(--border);border-radius:7px;font-size:13px;color:var(--text);outline:none}}
.search-wrap::before{{content:'⌕';position:absolute;left:10px;top:50%;transform:translateY(-50%);color:var(--text3);font-size:15px;pointer-events:none}}
.filter-btn{{background:var(--bg3);border:1px solid var(--border);border-radius:6px;padding:6px 12px;font-size:12px;color:var(--text2);cursor:pointer;transition:all .2s;font-family:var(--sans);white-space:nowrap}}
.filter-btn:hover,.filter-btn.active{{background:var(--bg4);border-color:var(--cyan);color:var(--cyan)}}
.table-wrap{{overflow-x:auto;border-radius:var(--r);border:1px solid var(--border)}}
table{{width:100%;border-collapse:collapse;min-width:1000px}}
thead{{background:var(--bg3);position:sticky;top:60px}}
th{{padding:10px 14px;font-size:11px;font-weight:600;letter-spacing:.8px;text-transform:uppercase;color:var(--text3);text-align:left;white-space:nowrap;border-bottom:1px solid var(--border);cursor:pointer;user-select:none;transition:color .15s}}
th:hover{{color:var(--text2)}}
td{{padding:10px 14px;border-bottom:1px solid var(--border);vertical-align:middle;font-size:13px}}
tr:last-child td{{border-bottom:none}}
tr:hover td{{background:rgba(255,255,255,.02)}}
.ticker-cell{{display:flex;align-items:center;gap:8px}}
.ticker-btn{{background:rgba(34,211,238,.1);border:1px solid rgba(34,211,238,.25);border-radius:5px;padding:3px 8px;font-family:var(--mono);font-size:13px;font-weight:700;color:var(--cyan);cursor:pointer;transition:all .15s}}
.ticker-btn:hover{{background:rgba(34,211,238,.2)}}
.company-name{{font-size:12px;color:var(--text3);max-width:130px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}}
.score-bar-wrap{{display:flex;align-items:center;gap:8px}}
.score-bar{{height:6px;border-radius:3px;flex:1;background:var(--bg4);overflow:hidden;min-width:55px}}
.score-bar-fill{{height:100%;border-radius:3px}}
.score-num{{font-family:var(--mono);font-size:12px;color:var(--text2);min-width:36px;text-align:right}}
.badge{{display:inline-flex;align-items:center;border-radius:5px;padding:3px 8px;font-size:11px;font-weight:600;font-family:var(--mono);white-space:nowrap}}
.badge-buy{{background:rgba(16,185,129,.15);color:var(--green);border:1px solid rgba(16,185,129,.3)}}
.badge-watch{{background:rgba(251,191,36,.12);color:var(--yellow);border:1px solid rgba(251,191,36,.3)}}
.badge-skip{{background:rgba(248,113,113,.1);color:var(--red);border:1px solid rgba(248,113,113,.25)}}
.badge-sector{{background:rgba(139,92,246,.1);color:var(--purple);border:1px solid rgba(139,92,246,.25);font-size:10px}}
.price-current{{font-family:var(--mono);font-size:13px}}
.price-entry{{color:var(--green);font-family:var(--mono);font-size:12px;font-weight:700}}
.price-exit{{color:var(--yellow);font-family:var(--mono);font-size:12px;font-weight:700}}
.price-stop{{color:var(--red);font-family:var(--mono);font-size:12px}}
.price-upside{{font-family:var(--mono);font-size:12px;color:var(--text3)}}
.price-upside.up{{color:var(--green)}}
.price-upside.down{{color:var(--red)}}
/* Modal */
.modal-overlay{{position:fixed;inset:0;background:rgba(0,0,0,.8);backdrop-filter:blur(6px);z-index:500;display:none;align-items:center;justify-content:center;padding:20px}}
.modal-overlay.open{{display:flex}}
.modal{{background:var(--bg2);border:1px solid var(--border2);border-radius:14px;width:100%;max-width:860px;max-height:90vh;overflow-y:auto;box-shadow:0 4px 40px rgba(0,0,0,.6);animation:slideUp .25s ease}}
@keyframes slideUp{{from{{opacity:0;transform:translateY(20px)}}to{{opacity:1;transform:translateY(0)}}}}
.modal-header{{padding:20px 24px 16px;display:flex;align-items:flex-start;justify-content:space-between;position:sticky;top:0;background:var(--bg2);border-bottom:1px solid var(--border);z-index:1}}
.modal-ticker{{font-family:var(--mono);font-size:28px;font-weight:700;color:var(--cyan)}}
.modal-company{{font-size:14px;color:var(--text2);margin-top:3px}}
.modal-close{{background:var(--bg4);border:1px solid var(--border);border-radius:7px;padding:6px 12px;cursor:pointer;color:var(--text2);font-size:13px;transition:all .15s;flex-shrink:0;margin-left:12px;margin-top:4px}}
.modal-close:hover{{color:var(--text);border-color:var(--border2)}}
.modal-body{{padding:20px 24px 24px}}
.modal-top-cards{{display:grid;grid-template-columns:repeat(auto-fill,minmax(140px,1fr));gap:10px;margin-bottom:20px}}
.m-card{{background:var(--bg3);border:1px solid var(--border);border-radius:8px;padding:14px}}
.m-card-label{{font-size:10px;font-weight:600;letter-spacing:.8px;text-transform:uppercase;color:var(--text3);margin-bottom:5px}}
.m-card-value{{font-size:20px;font-weight:700;font-family:var(--mono)}}
.m-card-sub{{font-size:11px;color:var(--text3);margin-top:2px}}
.price-box{{display:grid;grid-template-columns:1fr 1fr;gap:12px;margin-bottom:20px}}
.price-entry-box{{background:rgba(16,185,129,.08);border:1px solid rgba(16,185,129,.25);border-radius:8px;padding:16px}}
.price-exit-box{{background:rgba(251,191,36,.07);border:1px solid rgba(251,191,36,.25);border-radius:8px;padding:16px}}
.price-box-label{{font-size:10px;font-weight:700;letter-spacing:1px;text-transform:uppercase;margin-bottom:6px}}
.price-entry-box .price-box-label{{color:var(--green)}}
.price-exit-box .price-box-label{{color:var(--yellow)}}
.price-box-value{{font-family:var(--mono);font-size:26px;font-weight:700;margin-bottom:4px}}
.price-entry-box .price-box-value{{color:var(--green)}}
.price-exit-box .price-box-value{{color:var(--yellow)}}
.price-box-note{{font-size:11px;color:var(--text3);line-height:1.5}}
.price-box-detail{{font-family:var(--mono);font-size:13px;font-weight:600;margin-top:6px}}
.dim-grid{{display:grid;grid-template-columns:1fr 1fr;gap:10px;margin-bottom:20px}}
.dim-row{{background:var(--bg3);border:1px solid var(--border);border-radius:8px;padding:12px}}
.dim-header{{display:flex;align-items:center;justify-content:space-between;margin-bottom:8px}}
.dim-name{{font-size:12px;font-weight:600;color:var(--text2)}}
.dim-score{{font-family:var(--mono);font-size:13px;font-weight:700}}
.dim-bar-bg{{height:5px;background:var(--bg4);border-radius:3px;overflow:hidden}}
.dim-bar-fill{{height:100%;border-radius:3px}}
.fund-grid{{display:grid;grid-template-columns:1fr 1fr;gap:16px;margin-bottom:20px}}
.fund-section{{background:var(--bg3);border:1px solid var(--border);border-radius:8px;padding:14px}}
.fund-section-title{{font-size:11px;font-weight:700;letter-spacing:.8px;text-transform:uppercase;color:var(--text3);margin-bottom:10px}}
.fund-row{{display:flex;justify-content:space-between;padding:5px 0;border-bottom:1px solid var(--border)}}
.fund-row:last-child{{border-bottom:none}}
.fund-key{{font-size:12px;color:var(--text3)}}
.fund-val{{font-family:var(--mono);font-size:12px;font-weight:600}}
.kill-badge{{background:rgba(248,113,113,.1);border:1px solid rgba(248,113,113,.3);border-radius:6px;padding:10px 14px;font-size:12px;color:var(--red);margin-bottom:16px;display:none}}
.kill-badge.visible{{display:block}}
.footer{{background:var(--bg2);border-top:1px solid var(--border);padding:16px 24px;font-size:11px;color:var(--text3);text-align:center;margin-top:48px;font-family:var(--mono)}}
@media(max-width:768px){{
  .container{{padding:14px 10px}}
  .price-box{{grid-template-columns:1fr}}
  .dim-grid{{grid-template-columns:1fr}}
  .fund-grid{{grid-template-columns:1fr}}
  .modal{{max-height:100vh;border-radius:10px}}
  .modal-ticker{{font-size:22px}}
  .stat-row{{grid-template-columns:repeat(2,1fr)}}
  .modal-top-cards{{grid-template-columns:repeat(2,1fr)}}
}}
</style>
</head>
<body>

<header class="header">
  <div class="logo">
    <div class="logo-icon">B</div>
    <div>
      <div class="logo-text">Bargain <span>Hunter</span></div>
      <div class="logo-sub">v4.0 · Reporte de Resultados</div>
    </div>
  </div>
  <div class="run-info">
    Universo: <strong style="color:var(--cyan)">{universe or "—"}</strong><br>
    {ts} · Holding: {holding or "—"}
  </div>
</header>

<div class="container">

  <!-- RECOMENDACIÓN -->
  {"" if not top_picks else f'''
  <div class="rec-banner">
    <div class="rec-icon">🎯</div>
    <div style="flex:1">
      <div class="rec-title">ENTRARLE A ESTAS ↓</div>
      <div style="font-size:12px;color:var(--text3);margin-bottom:8px">
        Score ≥ 68 · Señal BUY · Sin kill flags activos
      </div>
      <div class="rec-tickers">{top_pick_pills}</div>
    </div>
  </div>'''}

  <!-- STAT CARDS -->
  <div class="stat-row">
    <div class="stat-card">
      <div class="stat-label">Universo</div>
      <div class="stat-value" style="font-size:16px;color:var(--cyan)">{universe or "—"}</div>
      <div class="stat-sub">{n} candidatos</div>
    </div>
    <div class="stat-card">
      <div class="stat-label">Score Promedio</div>
      <div class="stat-value">{avg_score:.1f}</div>
      <div class="stat-sub">de 100 pts</div>
    </div>
    <div class="stat-card">
      <div class="stat-label">Señales BUY</div>
      <div class="stat-value" style="color:var(--green)">{buy_count}</div>
      <div class="stat-sub">de {n} candidatos</div>
    </div>
    <div class="stat-card">
      <div class="stat-label">Top Score</div>
      <div class="stat-value" style="color:var(--yellow)">{float(results[0].get("score") or results[0].get("total_score") or 0):.1f}</div>
      <div class="stat-sub">{results[0].get("ticker","") if results else ""}</div>
    </div>
  </div>

  <!-- TABLE -->
  <div class="section-title">Candidatos rankeados</div>

  <div class="filters-row">
    <div class="search-wrap">
      <input type="text" placeholder="Buscar ticker o empresa..." id="searchInput" oninput="filterTable()">
    </div>
    <button class="filter-btn active" onclick="filterSector('all',this)">Todos</button>
    {sector_btns}
    <select style="background:var(--bg3);border:1px solid var(--border);color:var(--text);border-radius:6px;padding:6px 10px;font-size:12px" onchange="filterSignal(this.value)">
      <option value="all">Todas las señales</option>
      <option value="BUY">Solo BUY</option>
      <option value="WATCH">Solo WATCH</option>
    </select>
  </div>

  <div class="table-wrap">
    <table>
      <thead>
        <tr>
          <th>#</th>
          <th>Ticker</th>
          <th>Sector</th>
          <th>Score</th>
          <th>Precio Actual</th>
          <th style="color:var(--green)">Entrada 🎯</th>
          <th style="color:var(--yellow)">Salida 🎯</th>
          <th style="color:var(--red)">Stop-Loss</th>
          <th>Upside</th>
          <th>D1 Val</th>
          <th>D2 Cal</th>
          <th>D4 Mom</th>
          <th>Señal</th>
        </tr>
      </thead>
      <tbody id="mainTbody">{rows_html}</tbody>
    </table>
  </div>

</div>

<!-- FOOTER -->
<div class="footer">
  Bargain Hunter v4.0 · Generado {ts} · Universo: {universe or "—"} · Solo para investigación personal — no es asesoría financiera
</div>

<!-- MODAL -->
<div class="modal-overlay" id="modalOverlay" onclick="closeModal(event)">
  <div class="modal" id="modal">
    <div class="modal-header">
      <div>
        <div class="modal-ticker" id="m-ticker">—</div>
        <div class="modal-company" id="m-company">—</div>
      </div>
      <button class="modal-close" onclick="closeModalBtn()">✕ Cerrar</button>
    </div>
    <div class="modal-body" id="modal-body"></div>
  </div>
</div>

<script>
const ALL_DATA = {all_data_json};

// ── Filtros ────────────────────────────────────────────────────────
function filterSector(sector, btn) {{
  document.querySelectorAll('.filter-btn').forEach(b => b.classList.remove('active'));
  if (btn) btn.classList.add('active');
  applyFilters();
}}
function filterSignal(sig) {{ applyFilters(); }}
function filterTable() {{ applyFilters(); }}

function applyFilters() {{
  const q   = document.getElementById('searchInput').value.toLowerCase();
  const sec = document.querySelector('.filter-btn.active')?.textContent?.trim();
  const sig = document.querySelector('select[onchange="filterSignal(this.value)"]')?.value || 'all';
  document.querySelectorAll('#mainTbody tr').forEach(row => {{
    const matchQ   = !q   || row.textContent.toLowerCase().includes(q);
    const matchSec = !sec || sec === 'Todos' || (row.dataset.sector || '') === sec;
    const matchSig = sig === 'all' || (row.dataset.signal || '') === sig;
    row.style.display = (matchQ && matchSec && matchSig) ? '' : 'none';
  }});
}}

// ── Modal ──────────────────────────────────────────────────────────
function openModal(d) {{
  const ticker  = d.ticker || '—';
  const company = d.company || d.name || d.sector || '';
  const cp      = parseFloat(d.current_price || d.price || 0);
  const ep      = parseFloat(d.entry_price || 0) || null;
  const xp      = parseFloat(d.exit_price  || 0) || null;
  const sl      = parseFloat(d.stop_loss   || 0) || null;
  const score   = parseFloat(d.score || d.total_score || 0);
  const signal  = (d.signal || 'WATCH').toUpperCase();
  const upside  = d.upside_pct;

  document.getElementById('m-ticker').textContent  = ticker;
  document.getElementById('m-company').textContent = company;

  const sc = score >= 70 ? '#10b981' : score >= 50 ? '#fbbf24' : '#f87171';
  const sigColor = signal === 'BUY' ? '#10b981' : signal === 'WATCH' ? '#fbbf24' : '#f87171';

  let html = '';

  // Kill flag
  if (d.kill_flag || d.killed) {{
    html += `<div class="kill-badge visible">⛔ ${{d.kill_reason || 'Kill Flag activo — revisar antes de entrar'}}</div>`;
  }}

  // Top cards
  html += `<div class="modal-top-cards">
    <div class="m-card"><div class="m-card-label">Score</div><div class="m-card-value" style="color:${{sc}}">${{score.toFixed(1)}}</div><div class="m-card-sub">de 100 pts</div></div>
    <div class="m-card"><div class="m-card-label">Señal</div><div class="m-card-value" style="color:${{sigColor}};font-size:16px">${{signal}}</div><div class="m-card-sub">${{d.timing||''}}</div></div>
    <div class="m-card"><div class="m-card-label">Precio Actual</div><div class="m-card-value">${{cp ? '$'+cp.toFixed(2) : '—'}}</div><div class="m-card-sub">${{d.sector||''}}</div></div>
    <div class="m-card"><div class="m-card-label">Market Cap</div><div class="m-card-value" style="font-size:16px">${{fmtMcap(d.market_cap||d.marketCap)}}</div><div class="m-card-sub">${{d.exchange||''}}</div></div>
    <div class="m-card"><div class="m-card-label">Piotroski</div><div class="m-card-value" style="color:${{(d.piotroski||0)>=6?'var(--green)':'var(--text2)'}}">${{d.piotroski!=null?d.piotroski+'/ 9':'—'}}</div><div class="m-card-sub">F-Score</div></div>
    <div class="m-card"><div class="m-card-label">RSI 14d</div><div class="m-card-value" style="color:${{(d.rsi||50)<35?'var(--green)':(d.rsi||50)>70?'var(--red)':'var(--text)'}}">${{d.rsi!=null?parseFloat(d.rsi).toFixed(1):'—'}}</div><div class="m-card-sub">${{(d.rsi||50)<35?'Oversold':(d.rsi||50)>70?'Overbought':'Neutral'}}</div></div>
  </div>`;

  // Price boxes
  const entryDiff = ep && cp ? ((ep-cp)/cp*100).toFixed(1) : null;
  const upsideStr = upside!=null ? (upside>=0?'+':'')+upside.toFixed(1)+'%' : (xp&&cp ? ((xp-cp)/cp*100>=0?'+':'')+((xp-cp)/cp*100).toFixed(1)+'%' : '—');
  const conviction = score>=70?'Alta convicción — score ≥ 70':score>=55?'Convicción media — posición moderada':'Baja convicción — posición pequeña';

  html += `<div class="price-box">
    <div class="price-entry-box">
      <div class="price-box-label">📈 PRECIO DE ENTRADA SUGERIDO</div>
      <div class="price-box-value">${{ep ? '$'+ep.toFixed(2) : '—'}}</div>
      <div class="price-box-note">
        ${{entryDiff ? entryDiff+'% vs precio actual. ' : ''}}Orden límite recomendada — esperar pullback.
      </div>
      <div class="price-box-detail" style="color:var(--green);margin-top:6px">${{conviction}}</div>
    </div>
    <div class="price-exit-box">
      <div class="price-box-label">🎯 PRECIO DE SALIDA OBJETIVO</div>
      <div class="price-box-value">${{xp ? '$'+xp.toFixed(2) : '—'}}</div>
      <div class="price-box-note">
        Upside esperado: <strong style="color:var(--yellow)">${{upsideStr}}</strong> desde precio actual.<br>
        Stop-loss: <span style="color:var(--red)">${{sl ? '$'+sl.toFixed(2) : '—'}}</span> (−7% desde entrada)
      </div>
      <div class="price-box-detail" style="color:var(--yellow);margin-top:6px">R/R ≈ ${{ep&&sl&&xp ? ((xp-ep)/(ep-sl)).toFixed(1)+':1' : '—'}}</div>
    </div>
  </div>`;

  // Dimensiones
  const dims = [
    {{name:'D1 Valuación',  key:'d1_score', max:25, color:'var(--cyan)'}},
    {{name:'D2 Calidad',    key:'d2_score', max:20, color:'var(--green)'}},
    {{name:'D3 Seguridad',  key:'d3_score', max:15, color:'var(--purple)'}},
    {{name:'D4 Momentum',   key:'d4_score', max:20, color:'var(--yellow)'}},
    {{name:'D5 Catalizadores',key:'d5_score',max:10,color:'var(--orange)'}},
    {{name:'D6 Volatilidad',key:'d6_score', max:10, color:'var(--red)'}},
  ];
  html += '<div style="font-size:12px;font-weight:700;letter-spacing:.8px;text-transform:uppercase;color:var(--text3);margin-bottom:10px">Dimensiones</div><div class="dim-grid">';
  dims.forEach(dim => {{
    const val = parseFloat(d[dim.key] || d[dim.key.replace('_score','')] || d[dim.key.toUpperCase()] || 0);
    const pct = Math.min(100, (val / dim.max) * 100);
    html += `<div class="dim-row">
      <div class="dim-header">
        <div class="dim-name">${{dim.name}}</div>
        <div class="dim-score" style="color:${{dim.color}}">${{val.toFixed(1)}} / ${{dim.max}}</div>
      </div>
      <div class="dim-bar-bg"><div class="dim-bar-fill" style="width:${{pct.toFixed(0)}}%;background:${{dim.color}}"></div></div>
    </div>`;
  }});
  html += '</div>';

  // Fundamentales
  const fmt = v => (v==null||v===undefined||isNaN(v)) ? '—' : typeof v==='number' ? v.toFixed(2) : v;
  const fmtP = v => v ? (parseFloat(v)*100).toFixed(1)+'%' : '—';

  html += `<div style="font-size:12px;font-weight:700;letter-spacing:.8px;text-transform:uppercase;color:var(--text3);margin-bottom:10px">Fundamentales</div>
  <div class="fund-grid">
    <div class="fund-section">
      <div class="fund-section-title">Valuación</div>
      ${{[['P/E',fmt(d.pe_ratio||d.PE)],['P/B',fmt(d.pb_ratio||d.PB)],['P/FCF',fmt(d.pfcf||d.P_FCF)],['EV/EBITDA',fmt(d.ev_ebitda)],['Earnings Yield',fmtP(d.earnings_yield)],['PEG',fmt(d.peg)]].map(([k,v])=>`<div class="fund-row"><div class="fund-key">${{k}}</div><div class="fund-val">${{v}}</div></div>`).join('')}}
    </div>
    <div class="fund-section">
      <div class="fund-section-title">Calidad & Riesgo</div>
      ${{[['ROE',fmtP(d.roe)],['ROC',fmtP(d.roc)],['FCF/NI',fmt(d.fcf_ni)],['Deuda/Equity',fmt(d.debt_equity)],['Altman Z',fmt(d.altman_z)],['Mom 12-1M',fmtP(d.mom_12_1)]].map(([k,v])=>`<div class="fund-row"><div class="fund-key">${{k}}</div><div class="fund-val">${{v}}</div></div>`).join('')}}
    </div>
  </div>`;

  document.getElementById('modal-body').innerHTML = html;
  document.getElementById('modalOverlay').classList.add('open');
  document.body.style.overflow = 'hidden';
}}

function fmtMcap(v) {{
  if (!v) return '—';
  v = parseFloat(v);
  if (v>=1e12) return '$'+(v/1e12).toFixed(1)+'T';
  if (v>=1e9)  return '$'+(v/1e9).toFixed(1)+'B';
  if (v>=1e6)  return '$'+(v/1e6).toFixed(0)+'M';
  return '$'+v;
}}

function closeModal(e) {{
  if (e.target === document.getElementById('modalOverlay')) closeModalBtn();
}}
function closeModalBtn() {{
  document.getElementById('modalOverlay').classList.remove('open');
  document.body.style.overflow = '';
}}
document.addEventListener('keydown', e => {{ if(e.key==='Escape') closeModalBtn(); }});
</script>
</body>
</html>"""
    return html


# ══════════════════════════════════════════════════════════════════════
# SAVE HTML
# ══════════════════════════════════════════════════════════════════════

def save_html(
    html: str,
    universe: str = "",
    holding: str = "",
    ts: str | None = None,
    output_dir: str = "outputs",
) -> str:
    """Guarda el HTML en outputs/ y retorna la ruta."""
    Path(output_dir).mkdir(parents=True, exist_ok=True)
    if ts is None:
        ts = datetime.now().strftime("%Y%m%d_%H%M")
    fname = f"{universe or 'scan'}_{holding or ''}_{ts}_report.html".replace("__", "_")
    path = os.path.join(output_dir, fname)
    with open(path, "w", encoding="utf-8", errors="replace") as f:
        f.write(html)
    # Abrir en browser automáticamente
    try:
        webbrowser.open("file://" + os.path.abspath(path))
    except Exception:
        pass
    return path
