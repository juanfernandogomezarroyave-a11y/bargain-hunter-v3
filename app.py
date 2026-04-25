#!/usr/bin/env python3
"""
Bargain Hunter V3 — Servidor Flask para la interfaz gráfica.
Ejecutar: python app.py
Luego abrir: http://localhost:5000
"""
from __future__ import annotations

import json
import logging
import os
import subprocess
import sys
import threading
import traceback
import queue
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).parent
sys.path.insert(0, str(ROOT))

from flask import Flask, Response, jsonify, render_template, request, send_file, stream_with_context

app = Flask(__name__)
logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
logger = logging.getLogger(__name__)

XLSX_PATH = ROOT / "data" / "forward_test.xlsx"

# ─── Estado global del scan ───────────────────────────────────────────────────
_lock = threading.Lock()
_state: dict = {
    "running": False,
    "progress": 0,
    "total": 0,
    "current_ticker": "",
    "results": None,
    "error": None,
    "profile": "growth",
    "started_at": None,
}
_sse_subscribers: list[queue.Queue] = []


def _broadcast(data: dict) -> None:
    msg = f"data: {json.dumps(data, default=str)}\n\n"
    dead = []
    for q in _sse_subscribers:
        try:
            q.put_nowait(msg)
        except queue.Full:
            dead.append(q)
    for d in dead:
        try:
            _sse_subscribers.remove(d)
        except ValueError:
            pass


def _progress_cb(ticker: str, current: int, total: int) -> None:
    with _lock:
        _state["progress"] = current
        _state["total"] = total
        _state["current_ticker"] = ticker
    _broadcast({"type": "progress", "ticker": ticker, "current": current,
                "total": total, "pct": round(current / total * 100, 1) if total else 0})


# ─── Rutas ───────────────────────────────────────────────────────────────────

@app.route("/")
def index():
    return render_template("index.html")


@app.route("/api/config")
def api_config():
    from src.config import load_config
    cfg = load_config()
    return jsonify({
        "profiles": list(cfg.get("profiles", {}).keys()),
        "universe_sources": ["growth", "sp500", "sp400_midcap", "sp600_smallcap"],
        "active_profile": cfg.get("active_profile", "growth"),
    })


@app.route("/api/scan", methods=["POST"])
def api_scan():
    with _lock:
        if _state["running"]:
            return jsonify({"error": "Scan en progreso"}), 409
        params = request.json or {}
        _state.update({
            "running": True, "progress": 0, "total": 0, "current_ticker": "",
            "results": None, "error": None,
            "profile": params.get("profile", "growth"),
            "started_at": datetime.now().isoformat(),
        })

    def _run():
        try:
            from src.config import load_config
            from src.data_layer.enrichment import build_enriched_data
            from src.data_layer.price_client import fetch_prices
            from src.data_layer.universe import build_universe
            from src.scoring.aggregator import screen_universe

            cfg = load_config()
            profile = params.get("profile", "growth")
            sources = params.get("sources", ["growth"])
            top_n = int(params.get("top_n", 30))
            min_score = float(params.get("min_score", 0))
            specific = [t.strip().upper() for t in params.get("tickers", []) if t.strip()]

            cfg["active_profile"] = profile

            _broadcast({"type": "status", "message": "Construyendo universo..."})

            if specific:
                import pandas as pd
                universe_df = pd.DataFrame({
                    "ticker": specific, "name": specific,
                    "sector": "N/A", "index_membership": "custom",
                })
            else:
                cfg["universe"]["sources"] = sources
                universe_df = build_universe(cfg)

            total = len(universe_df)
            _broadcast({"type": "status", "message": f"Analizando {total} tickers con perfil '{profile}'..."})

            spy_prices = fetch_prices("SPY", cfg)
            cache_dir = ROOT / "data" / "raw"

            def enrichment_fn(ticker):
                return build_enriched_data(ticker, spy_prices, cache_dir=cache_dir)

            results_df = screen_universe(
                universe_df, enrichment_fn, cfg,
                top_n=top_n, progress_callback=_progress_cb,
            )

            if min_score > 0 and not results_df.empty:
                results_df = results_df[results_df["bargain_score"] >= min_score]

            # Guardar snapshot en Excel
            if not results_df.empty:
                try:
                    from src.reporting.forward_tracker import save_scan_snapshot
                    save_scan_snapshot(results_df, XLSX_PATH, profile, top_n=min(10, top_n))
                except Exception as exc:
                    logger.warning(f"No se pudo guardar snapshot: {exc}")

            # Convertir a JSON (manejar NaN y tipos especiales)
            records = []
            for row in results_df.to_dict(orient="records"):
                clean = {}
                for k, v in row.items():
                    if isinstance(v, float) and (v != v):  # NaN
                        clean[k] = None
                    elif hasattr(v, "item"):  # numpy scalar
                        clean[k] = v.item()
                    else:
                        clean[k] = v
                records.append(clean)

            with _lock:
                _state["results"] = records
                _state["running"] = False

            _broadcast({"type": "done", "count": len(records)})

        except Exception as exc:
            err = traceback.format_exc()
            logger.error(err)
            with _lock:
                _state["error"] = str(exc)
                _state["running"] = False
            _broadcast({"type": "error", "message": str(exc)})

    threading.Thread(target=_run, daemon=True).start()
    return jsonify({"status": "iniciado"})


@app.route("/api/scan/stream")
def api_scan_stream():
    q: queue.Queue = queue.Queue(maxsize=500)
    _sse_subscribers.append(q)

    def generate():
        try:
            while True:
                try:
                    msg = q.get(timeout=25)
                    yield msg
                except queue.Empty:
                    yield 'data: {"type":"ping"}\n\n'
        except GeneratorExit:
            pass
        finally:
            try:
                _sse_subscribers.remove(q)
            except ValueError:
                pass

    return Response(
        stream_with_context(generate()),
        mimetype="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.route("/api/scan/results")
def api_scan_results():
    with _lock:
        return jsonify({
            "running": _state["running"],
            "results": _state["results"],
            "error": _state["error"],
        })


@app.route("/api/backtest", methods=["POST"])
def api_backtest():
    params = request.json or {}
    tickers = params.get("tickers", [])
    lookback_years = int(params.get("lookback_years", 2))

    if not tickers:
        return jsonify({"error": "Sin tickers seleccionados"}), 400
    try:
        from src.backtest_basic import run_basic_backtest
        result = run_basic_backtest(tickers, lookback_years=lookback_years)
        return jsonify(result)
    except Exception as exc:
        return jsonify({"error": str(exc)}), 500


@app.route("/api/projections", methods=["POST"])
def api_projections():
    params = request.json or {}
    tickers = params.get("tickers", [])
    lookback = int(params.get("lookback", 2))
    reversion = float(params.get("reversion", 0.5))
    n_paths = int(params.get("n_paths", 5000))
    horizon_months = int(params.get("horizon_months", 12))
    if horizon_months not in (12, 24, 36):
        horizon_months = 12

    if not tickers:
        return jsonify({"error": "Sin tickers seleccionados"}), 400

    try:
        args = [sys.executable, str(ROOT / "project_signals.py")] + tickers + [
            "--lookback", str(lookback),
            "--reversion", str(reversion),
            "--paths", str(n_paths),
            "--horizon-months", str(horizon_months),
        ]
        proc = subprocess.run(
            args, capture_output=True, text=True, cwd=str(ROOT),
            timeout=600, encoding="utf-8", errors="replace",
        )
        if proc.returncode != 0:
            raise RuntimeError(proc.stderr or "Error en project_signals.py")

        proj_dir = ROOT / "data" / "processed" / "projections"
        images = []
        csv_path = proj_dir / "summary.csv"
        summary_rows = []

        if csv_path.exists():
            import pandas as pd
            summary_df = pd.read_csv(csv_path)
            if "ticker" in summary_df.columns:
                summary_df = summary_df[summary_df["ticker"].isin(tickers)]
            summary_rows = summary_df.to_dict(orient="records")
            for row in summary_rows:
                for k, v in row.items():
                    if isinstance(v, float) and v != v:
                        row[k] = None

        for t in tickers:
            img = proj_dir / f"{t}_projection.png"
            if img.exists():
                images.append(t)

        return jsonify({
            "tickers_with_images": images,
            "summary": summary_rows,
            "horizon_months": horizon_months,
        })
    except subprocess.TimeoutExpired:
        return jsonify({"error": "Timeout: las proyecciones tardaron demasiado"}), 504
    except Exception as exc:
        return jsonify({"error": str(exc)}), 500


@app.route("/api/ticker/<ticker>/info")
def api_ticker_info(ticker: str):
    """Información completa del ticker: yfinance info + precios + raw del último scan."""
    ticker = ticker.upper().strip()
    if not ticker.replace(".", "").replace("-", "").isalnum():
        return jsonify({"error": "Ticker inválido"}), 400

    try:
        import yfinance as yf
        import pandas as pd
    except ImportError:
        return jsonify({"error": "yfinance no disponible"}), 500

    out: dict = {"ticker": ticker}

    # 1. Row del scan actual (si existe)
    with _lock:
        results = _state.get("results") or []
    scan_row = next((r for r in results if r.get("ticker") == ticker), None)
    if scan_row:
        out["scan"] = scan_row

    # 2. yfinance info + fundamentals
    try:
        t = yf.Ticker(ticker)
        info = dict(t.info or {})
        # limpiar campos no serializables
        for k, v in list(info.items()):
            if isinstance(v, float) and (v != v):
                info[k] = None
            elif hasattr(v, "item"):
                info[k] = v.item()
        out["info"] = info
    except Exception as exc:
        logger.warning(f"info {ticker}: {exc}")
        out["info"] = {}

    # 3. Serie de precios (1 año para gráfica)
    try:
        cache_path = ROOT / "data" / "raw" / "prices" / f"{ticker}_prices.parquet"
        if cache_path.exists():
            dfp = pd.read_parquet(cache_path)
            col = "Adj Close" if "Adj Close" in dfp.columns else "Close"
            series = dfp[col].dropna()
            cutoff = series.index.max() - pd.DateOffset(years=1)
            series = series[series.index >= cutoff]
        else:
            dfp = yf.download(ticker, period="1y", auto_adjust=True,
                              progress=False, threads=False)
            series = dfp["Close"].dropna() if not dfp.empty else pd.Series(dtype=float)
            if isinstance(series, pd.DataFrame):
                series = series.iloc[:, 0]

        if not series.empty:
            out["prices"] = {
                "dates": [d.strftime("%Y-%m-%d") for d in series.index],
                "close": [float(x) for x in series.values],
            }
        else:
            out["prices"] = {"dates": [], "close": []}
    except Exception as exc:
        logger.warning(f"prices {ticker}: {exc}")
        out["prices"] = {"dates": [], "close": []}

    return jsonify(out)


@app.route("/api/projections/image/<ticker>")
def api_projection_image(ticker: str):
    ticker = ticker.upper().replace("..", "").replace("/", "")
    img_path = ROOT / "data" / "processed" / "projections" / f"{ticker}_projection.png"
    if not img_path.exists():
        return jsonify({"error": "Imagen no encontrada"}), 404
    return send_file(img_path, mimetype="image/png")


@app.route("/api/excel/track", methods=["POST"])
def api_excel_track():
    params = request.json or {}
    selected = params.get("tickers", [])
    notes = params.get("notes", "")

    with _lock:
        results = _state.get("results")
        profile = _state.get("profile", "growth")

    if not results:
        return jsonify({"error": "No hay resultados de scan activos"}), 400
    if not selected:
        return jsonify({"error": "Sin tickers seleccionados"}), 400

    try:
        import pandas as pd
        from src.reporting.forward_tracker import add_positions
        results_df = pd.DataFrame(results)

        # Reconstruir raw_indicators y indicator_scores si existen
        count = add_positions(selected, results_df, profile, XLSX_PATH, notes=notes)
        return jsonify({"status": "ok", "added": count})
    except Exception as exc:
        logger.error(traceback.format_exc())
        return jsonify({"error": str(exc)}), 500


@app.route("/api/excel/update", methods=["POST"])
def api_excel_update():
    try:
        from src.reporting.forward_tracker import update_snapshot
        update_snapshot(XLSX_PATH)
        return jsonify({"status": "ok"})
    except Exception as exc:
        return jsonify({"error": str(exc)}), 500


@app.route("/api/excel/download")
def api_excel_download():
    if not XLSX_PATH.exists():
        return jsonify({"error": "Excel no encontrado. Primero ejecuta un scan."}), 404
    fname = f"forward_test_{datetime.now().strftime('%Y%m%d')}.xlsx"
    return send_file(XLSX_PATH, as_attachment=True, download_name=fname)


if __name__ == "__main__":
    import webbrowser
    port = int(os.environ.get("PORT", 5000))
    print(f"\n{'='*55}")
    print(f"  🎯  BARGAIN HUNTER V3")
    print(f"  Abre tu navegador en: http://localhost:{port}")
    print(f"{'='*55}\n")
    # Abrir el navegador automáticamente
    threading.Timer(1.5, lambda: webbrowser.open(f"http://localhost:{port}")).start()
    app.run(host="0.0.0.0", port=port, debug=False, threaded=True)
