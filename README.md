# Agente Financiero IA (FinancIA)

Agente de análisis financiero impulsado por **Claude (Anthropic)** con capacidades de análisis técnico, predicción ML, análisis de sentimiento y paper trading. Disponible como CLI interactiva y como dashboard web.

> Migrado y completado a partir de `Agente-IA-Financiero`. El proyecto original en `Documents/Agente-IA-Financiero/` se mantiene intacto (no se borró ni modificó) — esta es una copia extendida con noticias multi-fuente, noticias bursátiles y base histórica de 10 años.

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
- **Dashboard web** — interfaz Streamlit con gráficos Plotly interactivos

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
│   ├── historical_db.py     # Base SQLite local con OHLCV histórico (hasta 10 años)
│   └── historical/          # financia.db (gitignored) — se genera con el backfill
├── scripts/
│   └── backfill_historical.py # Backfill idempotente de 10 años (stocks + crypto)
├── models/
│   └── predictor.py         # Gradient Boosting + análisis técnico
└── exchanges/
    └── connector.py         # Motor de paper trading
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

Es re-ejecutable: usa upsert (`ON CONFLICT ... DO UPDATE`), así que correrlo de nuevo actualiza datos recientes sin duplicar filas.

```bash
python scripts/backfill_historical.py
```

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

El dashboard se abre en `http://localhost:8501` con 6 pestañas:

| Pestaña | Contenido |
|---|---|
| **Precio & Velas** | Gráfico de velas OHLCV + rendimiento acumulado |
| **Análisis Técnico** | RSI, MACD, EMAs, Bollinger Bands, correlaciones |
| **Predicción ML** | Curva de predicción con banda de incertidumbre ± MAPE |
| **Order Book** | Bids/asks en tiempo real + gráfico de profundidad |
| **Paper Trading** | Portafolio virtual, ejecución de órdenes, historial |
| **Sentimiento & Señal** | Fear & Greed, noticias crypto multi-fuente, noticias bursátiles por ticker, histórico local de 10 años, señal IA principal |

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
