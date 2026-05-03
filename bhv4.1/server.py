"""
server.py — Bargain Hunter v4 · Servidor local
================================================
Corre en http://localhost:8765
Hace de puente entre launcher.html y el scanner Python.

USO:
    python server.py

El HTML se conecta a este servidor para:
  - /ping          → verificar que está vivo
  - /scan          → iniciar scan + SSE streaming de progreso
  - /scan/start    → iniciar scan (polling fallback)
  - /scan/status   → estado actual del scan (polling fallback)
  - /company/<t>   → datos extra de una empresa
"""

import json
import os
import sys
import time
import threading
import traceback
from pathlib import Path
from datetime import datetime

# ── Flask ────────────────────────────────────────────────────────────
try:
    from flask import Flask, Response, jsonify, request, send_file
    from flask_cors import CORS
except ImportError:
    print("\n❌  Faltan dependencias. Instala con:\n")
    print("    pip install flask flask-cors\n")
    sys.exit(1)

# ── Intenta importar el scanner ──────────────────────────────────────
SCANNER_AVAILABLE = False
try:
    # Ajusta el import según cómo se llame tu módulo principal
    # Si tienes main.py con una función run_scan(), cámbialo aquí
    import main as scanner_module
    SCANNER_AVAILABLE = True
    print("✅  Scanner importado correctamente")
except ImportError as e:
    print(f"⚠️   No se pudo importar el scanner: {e}")
    print("     El servidor correrá en modo DEMO (carga JSONs existentes)")

app = Flask(__name__)
CORS(app, origins="*")   # Permite que el HTML local se conecte

# ── Estado del scan (para polling fallback) ──────────────────────────
_scan_state = {
    "running": False,
    "done": False,
    "pct": 0,
    "label": "Esperando...",
    "log": "",
    "data": [],
    "error": None,
}
_scan_lock = threading.Lock()


# ══════════════════════════════════════════════════════════════════════
# ENDPOINTS
# ══════════════════════════════════════════════════════════════════════

@app.route("/")
def index():
    """Sirve el launcher.html al abrir http://localhost:8765/"""
    return send_file(Path(__file__).parent / "launcher.html")


@app.route("/ping")
def ping():
    """Health check — el launcher verifica que el servidor está vivo."""
    return jsonify({
        "status": "ok",
        "scanner": SCANNER_AVAILABLE,
        "ts": datetime.now().isoformat(),
    })


@app.route("/scan")
def scan_sse():
    """
    Scan con Server-Sent Events (SSE) — el launcher recibe progreso en tiempo real.
    Params: universe, top_n, holding, profile
    """
    universe = request.args.get("universe", "sp400")
    top_n    = int(request.args.get("top_n", 25))
    holding  = request.args.get("holding", "63d")
    profile  = request.args.get("profile", "balanced")

    def generate():
        def send(type_, **kwargs):
            data = json.dumps({"type": type_, **kwargs}, default=str)
            return f"data: {data}\n\n"

        yield send("progress", pct=2, label="Iniciando scan...", log=f"Universo: {universe} · Top {top_n}")

        if not SCANNER_AVAILABLE:
            # ── MODO DEMO: simula progreso realista por etapas ────────────
            demo_steps = [
                (5,  "Descargando tickers del universo...",              2.0),
                (12, "Calculando kill filters (Altman Z, Beneish M)...", 2.5),
                (25, "D1: Calculando métricas de valuación...",          2.5),
                (40, "D2: Calidad — ROC, Piotroski, FCF...",             2.0),
                (52, "D3: Seguridad — Deuda, Z-score...",                2.0),
                (65, "D4: Momentum — 12-1M, RSI, MACD...",               2.0),
                (77, "D5: Catalizadores — Insider, institucional...",    1.5),
                (88, "D6: Volatilidad — Beta, drawdown...",              1.5),
                (95, "Rankeando candidatos finales...",                   1.5),
            ]
            for pct, label, delay in demo_steps:
                yield send("progress", pct=pct, label=label, log=label)
                time.sleep(delay)

            results = _load_latest_json(universe)
            if results:
                yield send("progress", pct=100, label=f"✅ Cargados {len(results)} candidatos desde archivo", log="")
                time.sleep(0.3)
                yield send("done", data=results)
            else:
                yield send("progress", pct=100, label="Generando datos demo...", log="")
                time.sleep(0.3)
                demo = _generate_demo_data(top_n)
                yield send("done", data=demo)
            return

        # ── SCAN REAL ─────────────────────────────────────────────────
        try:
            # El scanner puede tardar varios minutos. Lo corremos en hilo.
            results_holder = [None]
            error_holder   = [None]

            def _progress_cb(pct, label, log=""):
                pass  # lo usaremos abajo

            def run():
                try:
                    # ── Adapta esta llamada a tu API de scanner ────────
                    # Opción A: si main.py tiene run_scan(universe, top_n, holding, profile)
                    if hasattr(scanner_module, "run_scan"):
                        results_holder[0] = scanner_module.run_scan(
                            universe=universe,
                            top_n=top_n,
                            holding=holding,
                            profile=profile,
                        )
                    # Opción B: si tienes main() que lee sys.argv
                    elif hasattr(scanner_module, "main"):
                        # Parchea sys.argv temporalmente
                        old_argv = sys.argv
                        sys.argv = ["main.py", "--universe", universe,
                                    "--top", str(top_n), "--holding", holding]
                        try:
                            results_holder[0] = scanner_module.main()
                        finally:
                            sys.argv = old_argv
                    # Opción C: busca resultados en outputs/
                    else:
                        results_holder[0] = _load_latest_json(universe)
                except Exception as e:
                    error_holder[0] = str(e)

            t = threading.Thread(target=run, daemon=True)
            t.start()

            # Simula progreso mientras el scanner trabaja
            steps = [
                (5,  "Descargando tickers del universo..."),
                (12, "Calculando kill filters (Altman Z, Beneish M)..."),
                (25, "D1: Calculando métricas de valuación..."),
                (40, "D2: Calidad — ROC, Piotroski, FCF..."),
                (52, "D3: Seguridad — Deuda, Z-score..."),
                (65, "D4: Momentum — 12-1M, RSI, MACD..."),
                (77, "D5: Catalizadores — Insider, institucional..."),
                (88, "D6: Volatilidad — Beta, drawdown..."),
                (95, "Rankeando candidatos finales..."),
            ]
            step_idx = 0
            while t.is_alive():
                if step_idx < len(steps):
                    pct, label = steps[step_idx]
                    yield send("progress", pct=pct, label=label, log=label)
                    step_idx += 1
                time.sleep(3)

            t.join()

            if error_holder[0]:
                yield send("error", message=error_holder[0])
                return

            results = results_holder[0] or []

            # Normaliza los resultados al formato que el HTML entiende
            results = _normalize_results(results)

            yield send("progress", pct=100, label=f"✅ Scan completo — {len(results)} candidatos", log="")
            time.sleep(0.4)
            yield send("done", data=results)

        except Exception as e:
            tb = traceback.format_exc()
            print(f"Error en scan SSE:\n{tb}")
            yield send("error", message=str(e))

    return Response(generate(), mimetype="text/event-stream",
                    headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.route("/scan/start", methods=["POST"])
def scan_start():
    """Fallback polling — inicia el scan en background."""
    global _scan_state
    params = request.get_json() or {}

    with _scan_lock:
        if _scan_state["running"]:
            return jsonify({"status": "already_running"})
        _scan_state = {"running":True, "done":False, "pct":0,
                       "label":"Iniciando...", "log":"", "data":[], "error":None}

    def _run():
        global _scan_state
        try:
            if SCANNER_AVAILABLE and hasattr(scanner_module, "run_scan"):
                data = scanner_module.run_scan(**params)
            else:
                poll_steps = [
                    (10, "Descargando tickers del universo...",         2),
                    (25, "Calculando kill filters...",                  2),
                    (40, "D1-D2: Valuación y Calidad...",               3),
                    (58, "D3-D4: Seguridad y Momentum...",              3),
                    (75, "D5-D6: Catalizadores y Volatilidad...",       2),
                    (90, "Rankeando candidatos finales...",             2),
                ]
                for pct, label, delay in poll_steps:
                    with _scan_lock:
                        _scan_state.update({"pct": pct, "label": label, "log": label})
                    time.sleep(delay)
                data = _generate_demo_data(params.get("top_n", 25))

            data = _normalize_results(data or [])
            with _scan_lock:
                _scan_state.update({"running":False, "done":True, "pct":100,
                                    "label":"Completo", "data":data})
        except Exception as e:
            with _scan_lock:
                _scan_state.update({"running":False, "done":True,
                                    "error":str(e), "pct":100})

    threading.Thread(target=_run, daemon=True).start()
    return jsonify({"status": "started"})


@app.route("/scan/status")
def scan_status():
    """Estado actual del scan para polling."""
    with _scan_lock:
        return jsonify(dict(_scan_state))


@app.route("/company/<ticker>")
def company_info(ticker):
    """Datos extra de una empresa — descripción, logo, etc."""
    try:
        import yfinance as yf
        info = yf.Ticker(ticker).info
        return jsonify({
            "ticker":      ticker,
            "description": info.get("longBusinessSummary", ""),
            "website":     info.get("website", ""),
            "employees":   info.get("fullTimeEmployees"),
            "country":     info.get("country", ""),
            "industry":    info.get("industry", ""),
            "logo_url":    info.get("logo_url", ""),
        })
    except Exception as e:
        return jsonify({"ticker": ticker, "error": str(e)}), 200


@app.route("/outputs")
def list_outputs():
    """Lista JSONs guardados en la carpeta outputs/."""
    out_dir = Path("outputs")
    if not out_dir.exists():
        return jsonify([])
    files = sorted(out_dir.glob("*.json"), key=lambda f: f.stat().st_mtime, reverse=True)
    return jsonify([str(f) for f in files[:20]])


# ══════════════════════════════════════════════════════════════════════
# HELPERS
# ══════════════════════════════════════════════════════════════════════

def _load_latest_json(universe: str = "") -> list:
    """Carga el JSON más reciente de la carpeta outputs/."""
    out_dir = Path("outputs")
    if not out_dir.exists():
        return []
    pattern = f"*{universe}*" if universe else "*.json"
    files = sorted(out_dir.glob(pattern), key=lambda f: f.stat().st_mtime, reverse=True)
    if not files:
        # Intenta cualquier JSON
        files = sorted(out_dir.glob("*.json"), key=lambda f: f.stat().st_mtime, reverse=True)
    if not files:
        return []
    with open(files[0], "r", encoding="utf-8") as f:
        data = json.load(f)
    if isinstance(data, list):
        return data
    return data.get("results", data.get("candidates", []))


def _normalize_results(results) -> list:
    """
    Normaliza resultados al formato que el HTML espera.
    Adapta según los keys reales de tu scanner.
    """
    if not results:
        return []

    # Si ya es lista de dicts con los keys correctos, pasa directo
    if isinstance(results, list) and results and isinstance(results[0], dict):
        normalized = []
        for i, r in enumerate(results):
            n = dict(r)
            # Aliases comunes
            n.setdefault("ticker", n.get("Ticker", n.get("symbol", f"TICK{i}")))
            n.setdefault("company", n.get("Company", n.get("name", n.get("Name", ""))))
            n.setdefault("sector", n.get("Sector", n.get("gics_sector", "")))
            n.setdefault("score", n.get("Score", n.get("total_score", n.get("final_score", 0))))
            n.setdefault("signal", n.get("Signal", n.get("classification", "WATCH")))
            n.setdefault("current_price", n.get("Price", n.get("price", n.get("last_price", 0))))
            # Dimensiones
            for d_key in ["d1_score","d2_score","d3_score","d4_score","d5_score","d6_score"]:
                upper = d_key.upper().replace("_SCORE","")
                n.setdefault(d_key, n.get(upper, n.get(d_key.replace("_score",""), 0)))
            normalized.append(n)
        return normalized

    # Si viene como DataFrame (cuando se llama desde Python directamente)
    try:
        import pandas as pd
        if isinstance(results, pd.DataFrame):
            return results.to_dict(orient="records")
    except ImportError:
        pass

    return results


def _generate_demo_data(n: int = 25) -> list:
    """Datos demo para cuando el scanner no está disponible."""
    import random
    tickers = ["AAPL","MSFT","GOOGL","AMZN","META","NVDA","BRK.B","JPM","V","UNH",
               "JNJ","XOM","PG","HD","CVX","MA","PFE","ABBV","KO","LLY",
               "AVGO","CSCO","PEP","TMO","ACN","DHR","TXN","NEE","WMT","CRM"][:n]
    sectors = ["Technology","Healthcare","Finance","Consumer","Energy","Industrials"]
    companies = {
        "AAPL":"Apple Inc","MSFT":"Microsoft Corp","GOOGL":"Alphabet Inc","AMZN":"Amazon.com",
        "META":"Meta Platforms","NVDA":"NVIDIA Corp","BRK.B":"Berkshire Hathaway","JPM":"JPMorgan Chase",
        "V":"Visa Inc","UNH":"UnitedHealth Group","JNJ":"Johnson & Johnson","XOM":"Exxon Mobil",
        "PG":"Procter & Gamble","HD":"Home Depot","CVX":"Chevron","MA":"Mastercard",
        "PFE":"Pfizer Inc","ABBV":"AbbVie Inc","KO":"Coca-Cola","LLY":"Eli Lilly",
        "AVGO":"Broadcom Inc","CSCO":"Cisco Systems","PEP":"PepsiCo","TMO":"Thermo Fisher",
        "ACN":"Accenture","DHR":"Danaher Corp","TXN":"Texas Instruments","NEE":"NextEra Energy",
        "WMT":"Walmart Inc","CRM":"Salesforce",
    }
    data = []
    random.seed(42)
    for i, t in enumerate(tickers):
        score = random.uniform(45, 88)
        cp = random.uniform(50, 500)
        sig = "BUY" if score >= 68 else "WATCH" if score >= 52 else "SKIP"
        data.append({
            "ticker": t,
            "company": companies.get(t, t),
            "sector": random.choice(sectors),
            "score": round(score, 2),
            "signal": sig,
            "current_price": round(cp, 2),
            "d1_score": round(random.uniform(8, 23), 1),
            "d2_score": round(random.uniform(6, 19), 1),
            "d3_score": round(random.uniform(5, 14), 1),
            "d4_score": round(random.uniform(5, 19), 1),
            "d5_score": round(random.uniform(2, 9), 1),
            "d6_score": round(random.uniform(2, 9), 1),
            "pe_ratio":  round(random.uniform(10, 35), 1),
            "pb_ratio":  round(random.uniform(1, 8), 2),
            "roe":       round(random.uniform(0.05, 0.35), 3),
            "rsi":       round(random.uniform(28, 72), 1),
            "piotroski": random.randint(3, 9),
            "altman_z":  round(random.uniform(1.5, 5), 2),
            "market_cap": random.randint(10, 3000) * 1_000_000_000,
            "mom_12_1":  round(random.uniform(-0.2, 0.5), 3),
        })
    data.sort(key=lambda x: x["score"], reverse=True)
    return data


# ══════════════════════════════════════════════════════════════════════
# MAIN
# ══════════════════════════════════════════════════════════════════════

if __name__ == "__main__":
    PORT = 8765
    print("\n" + "═"*55)
    print("  🎯  Bargain Hunter v4 — Servidor local")
    print("═"*55)
    print(f"  URL:     http://localhost:{PORT}")
    print(f"  Scanner: {'✅ disponible' if SCANNER_AVAILABLE else '⚠️  modo demo'}")
    print(f"  Outputs: {Path('outputs').resolve()}")
    print("═"*55)
    print("  Abre launcher.html en tu browser y listo.")
    print("  Ctrl+C para detener.\n")

    app.run(host="0.0.0.0", port=PORT, debug=False, threaded=True)
