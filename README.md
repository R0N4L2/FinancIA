# Agente Financiero IA (FinancIA)

Agente de análisis financiero impulsado por **Claude (Anthropic)** con capacidades de análisis técnico, predicción ML, análisis de sentimiento y paper trading. Disponible como CLI interactiva y como dashboard web.

> Migrado y completado a partir de `Agente-IA-Financiero`. El proyecto original en `Documents/Agente-IA-Financiero/` se mantiene intacto (no se borró ni modificó) — esta es una copia extendida con noticias multi-fuente, noticias bursátiles y base histórica de 10 años.

## Trading simulado con IA (`trading/`)

Además del análisis, el repo incluye un sistema de trading **solo en simulación** (dry-run / paper):

- **`trading/trader-ia`** — Freqtrade sobre Binance (datos públicos, sin claves), PostgreSQL local con
  histórico, VaR histórico/paramétrico en SQL, GARCH(1,1)-t, VaR Monte Carlo, pesos HRP/mínima varianza,
  predictor LightGBM (FreqAI), filtro local de IA (≤2,5 GB RAM) con consenso ponderado y veto, y una capa
  de riesgo determinista. Dos bots en A/B: sin IA y con IA. Decisiones y benchmarks en `DECISIONES.md`.
- **`trading/agents`** — agentes LangGraph (acciones y cripto) que actúan como comité de la capa lenta.
- **Puentes** — el histórico de 10 años de FinancIA alimenta el riesgo de trader-ia, y los resultados de
  trader-ia se sincronizan a Supabase para el dashboard.

Ver [docs/ARQUITECTURA.md](docs/ARQUITECTURA.md).

## Características

- **Precios en tiempo real** desde Binance, Coinbase, Kraken y +100 exchanges via CCXT
- **Análisis técnico** — RSI, MACD, Bollinger Bands, EMAs, ATR, señales de trading
- **Predicción ML** — Gradient Boosting entrenado en tiempo real con features técnicos (7–30 días)
- **Análisis de sentimiento** — Fear & Greed Index, noticias (CryptoPanic), Reddit, CoinGecko
- **Noticias crypto multi-fuente** — CryptoPanic + CoinDesk RSS + CoinTelegraph RSS, deduplicadas y ordenadas por fecha
- **Noticias de mercados bursátiles** — por ticker (Yahoo Finance) y búsquedas generales (Google News RSS)
- **Base histórica local de hasta 10 años** — SQLite con velas diarias de crypto y acciones, persistidas vía backfill idempotente
- **Paper trading** — simulación de órdenes con portafolio virtual de $10,000 USDT
- **Acciones tradicionales** — datos via Yahoo Finance (AAPL, TSLA, SPY, ETFs...)
- **Order book** — profundidad de mercado y presión compradora/vendedora
- **Dashboard web (local)** — interfaz Streamlit con gráficos Plotly interactivos
- **KPIs financieros por tipo de activo (capa Gold)** — volatilidad, drawdown, Sharpe, RSI, Beta para todo el watchlist; PER/P-B/ROE/Dividend Yield/EV-EBITDA para acciones; AUM/expense ratio para ETFs; TVL/direcciones activas/oferta circulante on-chain para crypto. Snapshot append-only en cada corrida, para ver su evolución en el tiempo
- **Sync a Supabase** — histórico OHLCV + predicciones + KPIs se replican a Postgres (Supabase) vía upsert idempotente
- **Dashboard web (vivo, Vercel)** — Next.js en `web/`, lee de Supabase y se actualiza solo con cada corrida diaria

## Arquitectura

```
Agente-IA-Financiero/
├── main.py                  # CLI interactiva (Rich)
├── dashboard.py             # Dashboard web (Streamlit + Plotly)
├── config.py                # Variables de entorno y configuración
├── config_loader.py         # Carga de connections.json
├── connections.json         # Configuración de exchanges y watchlist
├── agent/
│   ├── financial_agent.py   # Agente Claude con agentic loop
│   ├── tools.py             # Definición de las 17 herramientas
│   └── sentiment_analyzer.py# Síntesis de señal IA (COMPRAR/MANTENER/VENDER)
├── data/
│   ├── market_data.py       # Datos OHLCV, ticker, orderbook via CCXT + yfinance
│   ├── sentiment.py         # Fear & Greed, CryptoPanic, CoinGecko, Reddit, noticias crypto multi-fuente
│   ├── market_news.py       # Noticias bursátiles: por ticker (yfinance) y búsqueda general (Google News RSS)
│   ├── historical_db.py     # Base SQLite local: OHLCV histórico + tracking de predicciones + KPIs (capa Gold)
│   ├── historical/          # financia.db (gitignored) — se genera con el backfill
│   ├── asset_types.py       # Clasifica símbolo → 'crypto' | 'stock' | 'etf'
│   ├── asset_kpis.py        # Cálculo de KPIs universales + fetch de fundamentales/on-chain
│   └── supabase_sync.py     # Sync SQLite → Supabase (Postgres) vía upsert idempotente
├── scripts/
│   ├── backfill_historical.py # Backfill incremental de 10 años (stocks + crypto)
│   ├── compute_kpis.py        # Calcula y guarda el snapshot de KPIs (capa Gold) por símbolo
│   ├── log_predictions.py     # Corre el modelo ML diario y loguea la predicción
│   ├── evaluate_predictions.py# Completa el precio real y calcula KPIs de acierto
│   ├── sync_supabase.py       # Sube ohlcv + predictions + kpis a Supabase
│   └── daily_run.bat          # Wrapper para Task Scheduler (backfill + kpis + log + evaluate + sync)
├── models/
│   └── predictor.py         # Gradient Boosting + análisis técnico
├── utils/
│   └── logging_config.py    # Logging compartido para corridas desatendidas (logs/financia.log)
├── tests/                   # Suite pytest (historical_db, market_news, sentiment, run_tool)
├── exchanges/
│   └── connector.py         # Motor de paper trading
└── web/                     # Dashboard Next.js — lee de Supabase, se despliega en Vercel
    ├── app/page.tsx          # Server Component: lista de símbolos vía RPC distinct_symbols()
    ├── components/Dashboard.tsx # Client Component: selector + badge de tipo de activo + gráfico (recharts) + KPIs financieros + tabla
    └── lib/supabase.ts       # Cliente supabase-js (anon key, solo lectura)
```

## Herramientas del agente

| Herramienta | Descripción |
|---|---|
| `get_price` | Precio actual y stats 24h desde un exchange |
| `get_historical_data` | Datos OHLCV históricos (hasta 500 velas) |
| `predict_price` | Predicción ML de precio para N días |
| `technical_analysis` | RSI, MACD, Bollinger Bands, EMAs, tendencia |
| `get_orderbook` | Book de órdenes con profundidad configurable |
| `paper_trade` | Ejecutar orden simulada (buy/sell) |
| `get_portfolio` | Ver portafolio y órdenes de paper trading |
| `list_markets` | Listar pares disponibles en un exchange |
| `get_stock` | Datos de acciones/ETFs via Yahoo Finance |
| `analyze_sentiment` | Señal IA sintetizando todas las fuentes |
| `get_fear_greed` | Fear & Greed Index actual + historial 7 días |
| `get_news` | Noticias crypto multi-fuente (CryptoPanic + CoinDesk + CoinTelegraph) |
| `get_global_market` | Market cap total, dominancia BTC/ETH |
| `get_trending` | Criptomonedas en tendencia (CoinGecko) |
| `get_stock_news` | Noticias recientes de un ticker específico (Yahoo Finance) |
| `get_market_news` | Noticias generales de mercado por búsqueda libre (Google News RSS) |
| `get_price_history_db` | Consulta el histórico local de hasta 10 años (crypto/acciones) sin pegarle a la API en vivo |

### Base histórica local (10 años)

`scripts/backfill_historical.py` puebla `data/historical/financia.db` (SQLite, gitignored) con velas diarias:

- **Acciones** (`connections.json["stocks_watchlist"]`): 10 años completos vía `yfinance` — sin limitaciones.
- **Crypto** (`connections.json["watchlist"]`): backfill paginado vía CCXT sobre el exchange configurado. La cobertura real depende de cuánta historia tenga el exchange para cada par — **no todos los pares tienen 10 años**. Por ejemplo, en Binance, BTC/USDT y ETH/USDT alcanzan ~8.9 años (el exchange abrió en agosto 2017) y SOL/USDT solo ~5.9 años (el token no existía antes de 2020). El script imprime la cobertura real lograda por símbolo al finalizar — no se finge una cobertura de 10 años donde el activo no la tiene.

Es re-ejecutable e incremental: usa upsert (`ON CONFLICT ... DO UPDATE`) y `get_last_ts()` para retomar desde la última vela guardada, así que correrlo de nuevo solo trae velas nuevas sin duplicar filas ni re-descargar todo el histórico.

```bash
python scripts/backfill_historical.py
```

### Tracking de predicciones y KPIs de acierto

Además del histórico de precios, `data/historical_db.py` guarda cada predicción del modelo ML en la tabla `predictions` (símbolo, horizonte, precio al momento de predecir, precio predicho, dirección esperada) para poder compararla más adelante contra lo que realmente pasó:

- **`scripts/log_predictions.py`** — corre `predict_future` sobre el histórico local (sin gastar tokens de Claude) para todo el watchlist (crypto + acciones) y loguea una predicción por símbolo.
- **`scripts/evaluate_predictions.py`** — busca predicciones cuyo `target_date` ya llegó, completa el precio real desde el histórico local y calcula el error.
- **`predictions_kpis()`** — agrega, por símbolo, `n_predictions`, `direction_accuracy_pct` (% de aciertos en la dirección bullish/bearish) y `avg_abs_pct_error` (error porcentual absoluto promedio).

Estos KPIs se ven en la pestaña **🎯 Predicciones & KPIs** del dashboard (ver más abajo).

```bash
python scripts/log_predictions.py
python scripts/evaluate_predictions.py
```

### KPIs financieros por tipo de activo (capa Gold)

Siguiendo un esquema tipo medallón (Bronze/Silver = `ohlcv`/`predictions` deduplicadas vía upsert; Gold = `kpis`), `scripts/compute_kpis.py` calcula un snapshot de KPIs financieros por símbolo en cada corrida y lo guarda en la tabla **append-only** `kpis` (nunca se sobreescribe una fila vieja). Como cada fila queda con su `computed_at`, la evolución de un KPI corrida a corrida sale directo de leer su historial ordenado por fecha (`get_kpi_history()`) — no hace falta lógica especial de "delta contra la corrida anterior".

`data/asset_types.py::classify_asset_type()` primero determina si un símbolo es `crypto`, `stock` o `etf` (via `connections.json["etf_tickers"]`, hoy `SPY`/`QQQ`), para saber qué KPIs le aplican:

| Categoría | KPIs | Fuente |
|---|---|---|
| Universales (todos) | Volatilidad anualizada, Drawdown máximo, Sharpe Ratio (risk-free = 0%), RSI(14), Rango diario (High-Low), Beta (vs. BTC/USDT para crypto, vs. SPY para acciones/ETFs) | Histórico OHLCV local |
| Acciones | PER, P/B, ROE, Dividend Yield, EV/EBITDA | `yfinance` (`.info`) |
| ETFs | AUM, Expense Ratio (TER) | `yfinance` (`.info`) |
| Crypto on-chain | TVL de la chain, Direcciones activas diarias (**solo BTC**), Oferta circulante | DefiLlama / blockchain.info / CoinGecko — todas gratis, sin API key |

**KPIs de la lista original que se omiten deliberadamente** (no hay fuente gratuita que respete su definición real — se prefiere omitir antes que aproximar/fabricar un valor):

- **MVRV, NVT** (cripto): requieren "realized cap" y volumen on-chain en USD, solo disponibles en proveedores de pago (Glassnode, CoinMetrics Pro).
- **Tracking Error, Premium/Discount a NAV** (ETFs): requieren un feed de NAV/índice de referencia que el proyecto no tiene.
- **Todos los KPIs de Bonos, Opciones y Forex**: no aplican — el watchlist actual no incluye bonos, derivados ni pares de divisas.

```bash
python scripts/compute_kpis.py
```

El dashboard (`web/components/Dashboard.tsx`) muestra el último snapshot de cada KPI agrupado por categoría, junto con un indicador ▲/▼ comparando contra el snapshot anterior — solo se muestran los KPIs que realmente existen para el símbolo seleccionado.

### Automatización con Task Scheduler (Windows)

`scripts/daily_run.bat` encadena backfill → log de predicciones → evaluación, activando el venv del proyecto. Para correrlo todos los días automáticamente:

```powershell
$action = New-ScheduledTaskAction -Execute "E:\Agentes\FinancIA\scripts\daily_run.bat" -WorkingDirectory "E:\Agentes\FinancIA"
$trigger = New-ScheduledTaskTrigger -Daily -At 8:00AM
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -DontStopOnIdleEnd
Register-ScheduledTask -TaskName "FinancIA_DailyRun" -Action $action -Trigger $trigger -Settings $settings -Force
```

Los logs de cada corrida quedan en `logs/financia.log` (vía `utils/logging_config.py`).

## Sync a Supabase + dashboard vivo en Vercel

La base local (SQLite) sigue siendo la fuente de verdad. `scripts/sync_supabase.py` empuja `ohlcv`, `predictions` y `kpis` a un proyecto Supabase (Postgres) vía upsert (en el caso de `kpis`, `ON CONFLICT DO NOTHING` — son snapshots inmutables), y el dashboard Next.js en `web/` lee de ahí — así los datos y gráficos quedan disponibles en un link público, actualizándose solo con cada `daily_run.bat`.

### 1. Backend (sync)

1. En Supabase: **Project Settings → Database → Connection string** (modo *URI*, con el password de la base).
2. Setear la variable de entorno localmente (no pegarla en el chat ni commitearla):
   ```
   setx SUPABASE_DB_URL "postgresql://postgres:<password>@<host>:5432/postgres"
   ```
   Abrir una terminal nueva para que la tome.
3. `pip install -r requirements.txt` (agrega `psycopg2-binary`).
4. Correr `python scripts/sync_supabase.py` una vez a mano — crea las tablas (`ohlcv`, `predictions`, `kpis`), la función `distinct_symbols()` y las políticas RLS de solo-lectura, y sincroniza lo que haya en la base local. Ya queda encadenado en `daily_run.bat`.

Las tablas se crean con Row Level Security habilitado y una policy de `SELECT` pública — el dashboard usa la *anon key* (solo lectura); los *writes* solo pasan por la connection string directa (`SUPABASE_DB_URL`), que nunca se expone al frontend.

### 2. Dashboard (`web/`)

1. En Supabase: **Project Settings → API** — copiar `Project URL` y `anon public` key.
2. Local: `cd web && npm install`, crear `web/.env.local` (a partir de `.env.example`) con `NEXT_PUBLIC_SUPABASE_URL` y `NEXT_PUBLIC_SUPABASE_ANON_KEY`, y correr `npm run dev`.
3. Deploy en Vercel: importar el repo de GitHub, y en **Project Settings → General → Root Directory** apuntar a `web` (el repo tiene el proyecto Next.js en un subdirectorio, no en la raíz). Agregar las mismas dos env vars (`NEXT_PUBLIC_*`) en **Project Settings → Environment Variables**. Cada push a la rama conectada dispara un deploy nuevo; los datos se refrescan solos (`revalidate = 300`) sin redeploy.

## Requisitos

- Python 3.11+
- API key de [Anthropic](https://console.anthropic.com)
- Keys de exchanges (opcionales — solo para datos privados; los datos públicos no requieren autenticación)

## Instalación

```bash
git clone https://github.com/R0N4L2/Agente-IA-Financiero.git
cd Agente-IA-Financiero

pip install -r requirements.txt

# Para el dashboard web también se necesitan:
pip install streamlit plotly
```

## Configuración

Copia el archivo de ejemplo y añade tu API key de Anthropic:

```bash
cp .env.example .env
```

Edita `.env`:

```env
ANTHROPIC_API_KEY=sk-ant-...

# Exchanges (opcional)
BINANCE_API_KEY=
BINANCE_SECRET=
COINBASE_API_KEY=
COINBASE_SECRET=
KRAKEN_API_KEY=
KRAKEN_SECRET=
```

> Las APIs públicas de Binance, CoinGecko, CryptoPanic, Fear & Greed y Reddit funcionan sin autenticación. Las keys de exchange solo son necesarias para acceder a datos de cuenta privados.

## Uso

### CLI interactiva

```bash
python main.py
```

Ejemplos de consultas:

```
Analiza BTC/USDT y dame una recomendación
Predice el precio de ETH/USDT para los próximos 7 días
Compra 0.1 BTC en paper trading
Muéstrame mi portafolio actual
Analiza el precio de AAPL (Apple)
¿Cuál es el Fear & Greed Index hoy?
¿Qué criptos están en tendencia ahora?
```

### Dashboard web

```bash
streamlit run dashboard.py
```

El dashboard se abre en `http://localhost:8501` con 7 pestañas:

| Pestaña | Contenido |
|---|---|
| **Precio & Velas** | Gráfico de velas OHLCV + rendimiento acumulado |
| **Análisis Técnico** | RSI, MACD, EMAs, Bollinger Bands, correlaciones |
| **Predicción ML** | Curva de predicción con banda de incertidumbre ± MAPE |
| **Order Book** | Bids/asks en tiempo real + gráfico de profundidad |
| **Paper Trading** | Portafolio virtual, ejecución de órdenes, historial |
| **Sentimiento & Señal** | Fear & Greed, noticias crypto multi-fuente, noticias bursátiles por ticker, histórico local de 10 años, señal IA principal |
| **🎯 Predicciones & KPIs** | Tabla de KPIs de acierto por símbolo (dirección, error % promedio) + gráfico predicho vs. real por símbolo, alimentado por `log_predictions.py`/`evaluate_predictions.py` |

## Tests

Suite pytest (aislada — no toca `data/historical/financia.db` real ni hace llamadas de red):

```bash
pip install -r requirements-dev.txt
pytest
```

Cubre `data/historical_db.py` (esquema, upsert idempotente, predicciones/KPIs), `data/market_news.py` (parseo de RSS), `data/sentiment.py` (dedup/orden/filtrado de noticias multi-fuente) y `agent/financial_agent.py::run_tool` (dispatcher de herramientas).

## Stack tecnológico

| Componente | Tecnología |
|---|---|
| Agente IA | Claude Sonnet 4.6 (Anthropic) |
| Exchanges | CCXT (+100 exchanges) |
| Acciones | yfinance (Yahoo Finance) |
| ML / Predicción | scikit-learn (Gradient Boosting) |
| Indicadores técnicos | ta-lib Python (`ta`) |
| CLI | Rich |
| Dashboard | Streamlit + Plotly |
| HTTP | httpx |

## Aviso legal

Las predicciones y señales generadas son **orientativas** y no constituyen asesoramiento financiero. Opera siempre con gestión de riesgo adecuada. El paper trading no implica riesgo real pero los mercados reales conllevan riesgo de pérdida de capital.
