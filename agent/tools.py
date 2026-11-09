"""Definición de tools para el agente Claude."""

TOOLS = [
    {
        "name": "get_price",
        "description": "Obtiene el precio actual y estadísticas 24h de un par crypto (ej: BTC/USDT) desde un exchange.",
        "input_schema": {
            "type": "object",
            "properties": {
                "symbol": {"type": "string", "description": "Par de trading, ej: BTC/USDT, ETH/USDT"},
                "exchange": {"type": "string", "description": "Exchange: binance, coinbase, kraken", "default": "binance"},
            },
            "required": ["symbol"],
        },
    },
    {
        "name": "get_historical_data",
        "description": "Obtiene datos históricos OHLCV de un par crypto para análisis técnico y entrenamiento de modelos.",
        "input_schema": {
            "type": "object",
            "properties": {
                "symbol": {"type": "string", "description": "Par de trading, ej: BTC/USDT"},
                "timeframe": {"type": "string", "description": "Intervalo: 1m, 5m, 1h, 4h, 1d, 1w", "default": "1d"},
                "limit": {"type": "integer", "description": "Número de velas históricas (max 500)", "default": 365},
                "exchange": {"type": "string", "default": "binance"},
            },
            "required": ["symbol"],
        },
    },
    {
        "name": "predict_price",
        "description": "Entrena un modelo ML con datos históricos y predice el precio futuro del activo para N días.",
        "input_schema": {
            "type": "object",
            "properties": {
                "symbol": {"type": "string", "description": "Par de trading, ej: BTC/USDT"},
                "days": {"type": "integer", "description": "Días a predecir (1-30)", "default": 7},
                "exchange": {"type": "string", "default": "binance"},
            },
            "required": ["symbol"],
        },
    },
    {
        "name": "technical_analysis",
        "description": "Realiza análisis técnico completo: RSI, MACD, Bollinger Bands, EMAs, tendencia y señales de trading.",
        "input_schema": {
            "type": "object",
            "properties": {
                "symbol": {"type": "string", "description": "Par de trading, ej: BTC/USDT"},
                "exchange": {"type": "string", "default": "binance"},
            },
            "required": ["symbol"],
        },
    },
    {
        "name": "get_orderbook",
        "description": "Obtiene el libro de órdenes (bids/asks) para analizar liquidez y presión compradora/vendedora.",
        "input_schema": {
            "type": "object",
            "properties": {
                "symbol": {"type": "string"},
                "exchange": {"type": "string", "default": "binance"},
                "depth": {"type": "integer", "default": 10},
            },
            "required": ["symbol"],
        },
    },
    {
        "name": "paper_trade",
        "description": "Ejecuta una orden simulada (paper trading) de compra o venta sin dinero real.",
        "input_schema": {
            "type": "object",
            "properties": {
                "symbol": {"type": "string", "description": "Par de trading, ej: BTC/USDT"},
                "side": {"type": "string", "enum": ["buy", "sell"], "description": "Dirección de la orden"},
                "amount": {"type": "number", "description": "Cantidad del activo base a comprar/vender"},
            },
            "required": ["symbol", "side", "amount"],
        },
    },
    {
        "name": "get_portfolio",
        "description": "Muestra el portafolio actual del paper trading con balances y órdenes recientes.",
        "input_schema": {
            "type": "object",
            "properties": {},
        },
    },
    {
        "name": "list_markets",
        "description": "Lista los pares de trading disponibles en un exchange.",
        "input_schema": {
            "type": "object",
            "properties": {
                "exchange": {"type": "string", "default": "binance"},
            },
        },
    },
    {
        "name": "get_stock",
        "description": "Obtiene datos de acciones tradicionales (ej: AAPL, TSLA, SPY) via Yahoo Finance.",
        "input_schema": {
            "type": "object",
            "properties": {
                "ticker": {"type": "string", "description": "Símbolo bursátil: AAPL, TSLA, BTC-USD"},
                "period": {"type": "string", "description": "Período: 1d, 5d, 1mo, 3mo, 6mo, 1y, 2y", "default": "1y"},
            },
            "required": ["ticker"],
        },
    },
    {
        "name": "analyze_sentiment",
        "description": "Analiza sentimiento completo de un activo usando noticias (CryptoPanic), Fear & Greed Index, Reddit, CoinGecko y análisis técnico. Claude sintetiza todo y emite señal COMPRAR/MANTENER/VENDER con nivel de confianza.",
        "input_schema": {
            "type": "object",
            "properties": {
                "symbol": {"type": "string", "description": "Par de trading, ej: BTC/USDT"},
                "exchange": {"type": "string", "default": "binance"},
            },
            "required": ["symbol"],
        },
    },
    {
        "name": "get_fear_greed",
        "description": "Obtiene el Fear & Greed Index actual del mercado crypto (0=miedo extremo, 100=codicia extrema) con historial de 7 días.",
        "input_schema": {
            "type": "object",
            "properties": {},
        },
    },
    {
        "name": "get_news",
        "description": "Obtiene noticias recientes de un activo crypto desde CryptoPanic con votos de la comunidad.",
        "input_schema": {
            "type": "object",
            "properties": {
                "symbol": {"type": "string", "description": "Par de trading, ej: BTC/USDT"},
                "limit": {"type": "integer", "default": 10},
            },
            "required": ["symbol"],
        },
    },
    {
        "name": "get_global_market",
        "description": "Obtiene métricas globales del mercado crypto: market cap total, dominancia BTC/ETH, volumen 24h.",
        "input_schema": {
            "type": "object",
            "properties": {},
        },
    },
    {
        "name": "get_trending",
        "description": "Obtiene las criptomonedas en tendencia ahora mismo según CoinGecko.",
        "input_schema": {
            "type": "object",
            "properties": {},
        },
    },
    {
        "name": "get_stock_news",
        "description": "Obtiene noticias recientes de una acción o ETF específico (ej: AAPL, TSLA) desde Yahoo Finance.",
        "input_schema": {
            "type": "object",
            "properties": {
                "ticker": {"type": "string", "description": "Símbolo bursátil: AAPL, TSLA, SPY"},
                "limit": {"type": "integer", "default": 10},
            },
            "required": ["ticker"],
        },
    },
    {
        "name": "get_market_news",
        "description": "Obtiene noticias generales de mercados financieros vía Google News RSS. Sirve para cualquier búsqueda: un índice (S&P 500), un sector, un ticker o un tema macro.",
        "input_schema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Término de búsqueda, ej: 'S&P 500', 'Federal Reserve interest rates'", "default": "mercado bursátil"},
                "limit": {"type": "integer", "default": 10},
            },
        },
    },
    {
        "name": "get_price_history_db",
        "description": "Consulta el histórico local de precios (hasta 10 años, crypto y acciones) guardado en el PostgreSQL local, en vez de pedirlo en vivo al exchange/Yahoo Finance. Útil para rangos largos que la API en vivo no cubre bien. Requiere haber corrido el backfill previamente.",
        "input_schema": {
            "type": "object",
            "properties": {
                "asset_class": {"type": "string", "enum": ["crypto", "stock"], "description": "Clase de activo"},
                "symbol": {"type": "string", "description": "Símbolo: BTC/USDT para crypto, AAPL para acciones"},
                "timeframe": {"type": "string", "default": "1d"},
                "start_date": {"type": "string", "description": "Fecha inicio ISO (YYYY-MM-DD), opcional"},
                "end_date": {"type": "string", "description": "Fecha fin ISO (YYYY-MM-DD), opcional"},
            },
            "required": ["asset_class", "symbol"],
        },
    },
    {
        "name": "get_trading_status",
        "description": "Estado del trading SIMULADO (dry-run) de trading/trader-ia, en solo lectura: resultados de los dos bots del A/B (sin IA y con IA), riesgo (volatilidad, VaR y CVaR al 95%), pesos de cartera, VaR Monte Carlo, y las últimas decisiones del filtro de IA y del comité. No permite operar ni crear órdenes.",
        "input_schema": {
            "type": "object",
            "properties": {
                "symbol": {"type": "string", "description": "Par opcional para filtrar, ej: BTC/USDT. Sin símbolo devuelve todo."},
            },
            "required": [],
        },
    },
]
