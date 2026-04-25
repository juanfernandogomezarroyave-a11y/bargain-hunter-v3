# 🎯 Bargain Hunter v3.0

Screener multi-dimensional de gangas bursátiles USA con validación estadística rigurosa y optimización de portafolio.

**No es otro screener más**: la diferencia entre v3.0 y el 99% del retail quant open-source es que aquí los 28 indicadores no se usan a ciegas — se validan con `alphalens`, se backtestean con `pybroker` walk-forward + bootstrap, y se convierten en órdenes ejecutables en Schwab con `pyportfolioopt`.

---

## 🧠 Filosofía

Una ganga real no es solo "barata". Es:
- **Barata** (D1 Valuación)
- **Buen negocio** (D2 Calidad)
- **Financieramente sana** (D3 Seguridad — Altman Z + Beneish M)
- **Con momentum favorable** (D4 Timing)
- **Con catalizadores** (D5)
- **Con volatilidad aceptable** (D6 — Conservative Formula de Van Vliet)

Cada dimensión filtra un tipo distinto de riesgo. La mayoría de screeners solo usa 1-2 dimensiones; este usa 6.

---

## 🚀 Quickstart

### 1. Instalar `uv` (si no lo tienes)

```bash
# macOS / Linux
curl -LsSf https://astral.sh/uv/install.sh | sh

# Windows
powershell -c "irm https://astral.sh/uv/install.ps1 | iex"
```

### 2. Setup del proyecto

```bash
cd bargain_hunter_v3
uv venv
source .venv/bin/activate   # En Windows: .venv\Scripts\activate
uv sync
```

### 3. Configurar EDGAR (requerido para Fase 1+)

```bash
cp .env.example .env
# Editar .env y completar EDGAR_IDENTITY con tu nombre y email
```

### 4. Primer scan

```bash
# Ver universo disponible
uv run python cli.py universe

# Ver perfiles disponibles
uv run python cli.py profiles

# Scan completo (usa perfil activo de config.yaml)
uv run python cli.py scan --top 30

# Scan rápido (solo S&P 500)
uv run python cli.py scan --quick --top 20

# Con perfil distinto
uv run python cli.py scan --profile defensive --top 20

# Tickers específicos
uv run python cli.py scan --tickers AAPL MSFT META GOOGL

# Exportar resultados
uv run python cli.py scan --top 30 --export csv
```

### 5. Explicar un ticker en detalle

```bash
uv run python cli.py explain AAPL
```

---

## 🏗️ Arquitectura

```
bargain_hunter_v3/
├── config.yaml              # Toda la configuración (pesos, umbrales, perfiles)
├── pyproject.toml           # Dependencias con uv
├── cli.py                   # Entry point CLI
│
├── src/
│   ├── config.py            # Loader de config con validación
│   ├── data_layer/
│   │   ├── universe.py      # S&P 500 + MidCap + SmallCap
│   │   ├── price_client.py  # yfinance con cache parquet
│   │   └── edgar_client.py  # SEC XBRL fundamentales (Fase 1)
│   ├── indicators/
│   │   ├── d1_valuation.py  # Acquirer's Multiple, Earnings Yield, P/B, P/FCF...
│   │   ├── d2_quality.py    # Piotroski F-Score (9 señales), ROC, FCF/NI
│   │   ├── d3_safety.py     # Altman Z-Score, Beneish M-Score
│   │   ├── d4_momentum.py   # 12-1M, SMA, RSI, MACD, Drawdown
│   │   ├── d5_catalysts.py  # Insider buying, Institutional, Short Interest
│   │   └── d6_volatility.py # Vol 36M, Beta, Net Payout Yield
│   ├── scoring/
│   │   ├── scorer.py        # Score 0-100 con 3 direcciones
│   │   └── aggregator.py    # Bargain Score + overrides
│   ├── validation/
│   │   ├── factor_analysis.py  # alphalens IC (Fase 3)
│   │   └── backtest.py         # PyBroker walk-forward (Fase 4)
│   └── portfolio/
│       └── optimizer.py     # PyPortfolioOpt HRP + DiscreteAllocation (Fase 2)
│
├── data/
│   ├── raw/              # Cache de datos (no versionado)
│   ├── processed/        # Universe, resultados de scans
│   └── overrides.json    # Overrides manuales (sí versionado)
│
├── tests/                # pytest (33 tests al momento)
├── notebooks/            # Jupyter para exploración
└── logs/
```

---

## 📊 Las 6 Dimensiones

### D1: Valuación (25 pts default)
| Indicador | Peso interno | Fuente académica |
|---|---|---|
| Acquirer's Multiple (EV/EBITDA) | 5 | Carlisle |
| Earnings Yield (EBITDA/EV) | 5 | Greenblatt Magic Formula |
| P/B | 4 | Fama-French |
| P/FCF | 5 | — |
| Dividend Yield | 3 | — |
| PEG Ratio | 3 | Peter Lynch |

### D2: Calidad (20 pts default)
| Indicador | Peso | Fuente |
|---|---|---|
| Return on Capital | 5 | Greenblatt |
| Piotroski F-Score (0-9) | 4 | Piotroski 2002 |
| Gross Margin | 3 | — |
| FCF/NI Ratio | 4 | Accruals quality |
| ROIC - WACC Spread | 4 | EVA / valor económico |

### D3: Seguridad (15 pts default)
| Indicador | Peso | Fuente |
|---|---|---|
| Altman Z-Score | 5 | Altman 1968 |
| Beneish M-Score | 4 | Beneish 1999 |
| Debt/Equity | 3 | — |
| Current Ratio | 3 | — |

**Nota:** D3 tiene el mejor backing empírico del modelo. LSEG 2010-2025: Altman + Beneish combinados generaron **+862 bps/año** sobre S&P 500.

### D4: Momentum (15 pts default)
| Indicador | Peso | Fuente |
|---|---|---|
| 12-1M Price Momentum | 4 | Jegadeesh-Titman |
| Price vs SMA 200 | 3 | — |
| RSI (14) | 3 | Wilder |
| MACD Crossover | 2 | — |
| Drawdown 52w | 3 | — |

### D5: Catalizadores (15 pts default)
| Indicador | Peso |
|---|---|
| Insider Buying | 4 |
| Institutional Ownership | 4 |
| Short Interest | 3 |
| Analyst Upside | 4 |

### D6: Volatilidad (10 pts default)
| Indicador | Peso | Fuente |
|---|---|---|
| Volatilidad 36M | 4 | Van Vliet Low-Vol |
| Beta | 3 | CAPM |
| Net Payout Yield | 3 | Shareholder Yield |

---

## 🎛️ Perfiles disponibles

Cambia `active_profile` en `config.yaml` o usa `--profile <nombre>` en CLI:

| Perfil | Enfoque | Cuándo usar |
|---|---|---|
| `balanced` | Default del modelo | Uso general |
| `defensive` | Low-vol + high quality | Mercado bajista, capital preservation |
| `growth` | GARP + momentum + catalysts | Mercado alcista, tolerancia a riesgo |
| `dividend` | Alto yield + estabilidad | Ingreso pasivo |
| `deep_value` | Acquirer's Multiple puro | Contrarian deep value |

---

## 🎯 Roadmap de implementación

### ✅ Fase 0: Scaffolding (completada)
- Estructura modular
- Config system con validación
- Scorer 0-100 con 3 direcciones (higher/lower/sweet_spot)
- 28 indicadores con fórmulas académicas exactas
- 33 tests pasando (Altman, Beneish, Piotroski verificados)
- CLI funcional con `rich`

### 🔨 Fase 1: edgartools (próximo — 2-3h)
**Problema que resuelve:** yfinance tiene valores faltantes inconsistentes (~15-30%) y errores en ratios calculados. edgartools lee XBRL oficial de SEC con point-in-time correcto.

- `edgar_client.fetch_fundamentals(ticker)` → FundamentalSnapshot
- `edgar_client.fetch_insider_trading(ticker)` → Form 4 filings
- Mapper XBRL concepts → campos del modelo
- Cache en parquet

### 🔨 Fase 2: PyPortfolioOpt (1-2h)
**Del ranking al portafolio ejecutable en Schwab.**

- HRP (Hierarchical Risk Parity) de López de Prado por default
- Ledoit-Wolf covariance shrinkage
- `DiscreteAllocation` → número exacto de acciones dado capital

### 🔨 Fase 3: alphalens-reloaded (3-4h)
**Validación factor por factor. Lo que nadie hace en retail.**

- Information Coefficient (IC) por indicador
- Quantile returns (Q1 vs Q5)
- Ranking de factores → decisión: keep/drop/invert
- **Insight esperado:** 8-12 de los 28 indicadores cargan el 90% del alpha

### 🔨 Fase 4: PyBroker + QuantStats (4-6h)
**Evidencia estadística de la estrategia completa.**

- Walk-forward 5 ventanas, bootstrap 1000 muestras
- CAGR, Sharpe, Sortino, Max DD con CI 95%
- Tear-sheet HTML profesional

---

## ⚙️ Override manual

Edita `data/overrides.json` para ajustar scores crudos o añadir notas cualitativas:

```json
{
  "NVDA": {
    "scores": {
      "insider_buying": 5,
      "analyst_upside": 0.35
    },
    "notes": "Nuevo chip Blackwell anunciado Q4. Buyback autorizado $50B."
  }
}
```

Los overrides se aplican automáticamente en cada scan, marcados con ⚡ en los resultados.

---

## 🧪 Tests

```bash
uv run pytest tests/ -v
```

Actualmente: **33 tests pasando** cubriendo scorer + indicadores críticos (Altman Z-Score, Beneish M-Score, Piotroski F-Score, Acquirer's Multiple).

---

## 📚 Referencias académicas

- **Acquirer's Multiple** → Tobias Carlisle, *Deep Value* (2014)
- **Magic Formula** → Joel Greenblatt, *The Little Book That Beats the Market* (2006)
- **Piotroski F-Score** → Piotroski (2002), "Value Investing: The Use of Historical Financial Statement Information..."
- **Conservative Formula** → Van Vliet & Blitz (Robeco 2018), *The Conservative Formula: 15.1% CAGR desde 1929*
- **Altman Z-Score** → Altman (1968), "Financial Ratios, Discriminant Analysis and the Prediction of Corporate Bankruptcy"
- **Beneish M-Score** → Beneish (1999), "The Detection of Earnings Manipulation"
- **HRP** → López de Prado (2016), "Building Diversified Portfolios that Outperform Out of Sample"

---

## 🌎 Roadmap Fase 2+: BVC Colombia

Una vez validado el stack en USA, el 80% es reutilizable para Colombia:
- `alphalens`, `pybroker`, `pyportfolioopt`, `quantstats` → agnósticos al mercado
- Solo hay que reemplazar la data layer (scraping BVC o API local)
