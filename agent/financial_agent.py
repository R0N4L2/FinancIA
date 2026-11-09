import json
import anthropic
from data.market_data import (
    fetch_ticker, fetch_ohlcv, fetch_orderbook, fetch_stock, list_markets
)
from models.predictor import predict_future, technical_analysis
from exchanges.connector import (
    place_paper_order, get_paper_portfolio, get_paper_orders
)
from data.sentiment import (
    get_fear_greed, get_crypto_news, get_crypto_news_multi, get_global_market, get_trending_coins
)
from data.market_news import get_stock_news, get_market_news
from data.historical_db import query_ohlcv
from data.trading_status import get_trading_status
from agent.sentiment_analyzer import analyze_sentiment
from config import ANTHROPIC_API_KEY, ANTHROPIC_MODEL
from agent.tools import TOOLS
import pandas as pd

SYSTEM_PROMPT = """Eres un agente financiero experto especializado en criptomonedas y mercados financieros.

Tus capacidades:
- Leer precios en tiempo real de múltiples exchanges (Binance, Coinbase, Kraken, etc.)
- Analizar datos históricos y calcular indicadores técnicos (RSI, MACD, Bollinger Bands, EMAs)
- Predecir precios usando modelos de Machine Learning (Gradient Boosting con features técnicos)
- Ejecutar paper trading para simular estrategias sin riesgo
- Analizar acciones tradicionales y ETFs
- Consultar en solo lectura el trading simulado de trader-ia (bots, VaR, cartera, decisiones de IA)

Cuando analices un activo:
1. Obtén el precio actual y contexto 24h
2. Realiza análisis técnico completo
3. Entrena el modelo predictivo y muestra la predicción
4. Da una recomendación clara: COMPRAR / VENDER / MANTENER con razones
5. Especifica niveles de soporte/resistencia y stop-loss sugerido

Siempre aclara que las predicciones son orientativas y no constituyen asesoramiento financiero.
Responde en español, de forma clara y estructurada."""


def run_tool(tool_name: str, tool_input: dict) -> str:
    try:
        if tool_name == "get_price":
            result = fetch_ticker(tool_input["symbol"], tool_input.get("exchange", "binance"))
            return json.dumps(result, default=str)

        elif tool_name == "get_historical_data":
            df = fetch_ohlcv(
                tool_input["symbol"],
                tool_input.get("timeframe", "1d"),
                tool_input.get("limit", 365),
                tool_input.get("exchange", "binance"),
            )
            summary = {
                "rows": len(df),
                "from": str(df.index[0]),
                "to": str(df.index[-1]),
                "last_close": df["close"].iloc[-1],
                "avg_volume": df["volume"].mean(),
                "max_price": df["high"].max(),
                "min_price": df["low"].min(),
            }
            return json.dumps(summary, default=str)

        elif tool_name == "predict_price":
            df = fetch_ohlcv(tool_input["symbol"], "1d", 500, tool_input.get("exchange", "binance"))
            result = predict_future(df, tool_input.get("days", 7))
            result["predictions"] = [round(p, 2) for p in result["predictions"]]
            return json.dumps(result, default=str)

        elif tool_name == "technical_analysis":
            df = fetch_ohlcv(tool_input["symbol"], "1d", 200, tool_input.get("exchange", "binance"))
            result = technical_analysis(df)
            return json.dumps(result, default=str)

        elif tool_name == "get_orderbook":
            result = fetch_orderbook(tool_input["symbol"], tool_input.get("exchange", "binance"), tool_input.get("depth", 10))
            return json.dumps(result, default=str)

        elif tool_name == "paper_trade":
            ticker = fetch_ticker(tool_input["symbol"])
            price = ticker["price"]
            result = place_paper_order(tool_input["symbol"], tool_input["side"], tool_input["amount"], price)
            return json.dumps(result, default=str)

        elif tool_name == "get_portfolio":
            portfolio = get_paper_portfolio()
            orders = get_paper_orders()
            return json.dumps({"portfolio": portfolio, "recent_orders": orders}, default=str)

        elif tool_name == "list_markets":
            markets = list_markets(tool_input.get("exchange", "binance"))
            return json.dumps({"markets": markets[:30]})

        elif tool_name == "get_stock":
            df = fetch_stock(tool_input["ticker"], tool_input.get("period", "1y"))
            summary = {
                "ticker": tool_input["ticker"],
                "last_close": round(df["Close"].iloc[-1], 2),
                "period_return_pct": round((df["Close"].iloc[-1] / df["Close"].iloc[0] - 1) * 100, 2),
                "max_price": round(df["High"].max(), 2),
                "min_price": round(df["Low"].min(), 2),
                "avg_volume": int(df["Volume"].mean()),
            }
            return json.dumps(summary, default=str)

        elif tool_name == "analyze_sentiment":
            result = analyze_sentiment(tool_input["symbol"], tool_input.get("exchange", "binance"))
            # No incluir raw_data en la respuesta al agente (muy pesado)
            result_clean = {k: v for k, v in result.items() if k != "raw_data"}
            return json.dumps(result_clean, default=str)

        elif tool_name == "get_fear_greed":
            return json.dumps(get_fear_greed(), default=str)

        elif tool_name == "get_news":
            news = get_crypto_news_multi(tool_input["symbol"], tool_input.get("limit", 10))
            return json.dumps({"news": news}, default=str)

        elif tool_name == "get_global_market":
            return json.dumps(get_global_market(), default=str)

        elif tool_name == "get_trending":
            return json.dumps({"trending": get_trending_coins()}, default=str)

        elif tool_name == "get_stock_news":
            news = get_stock_news(tool_input["ticker"], tool_input.get("limit", 10))
            return json.dumps({"news": news}, default=str)

        elif tool_name == "get_market_news":
            news = get_market_news(tool_input.get("query", "mercado bursátil"), tool_input.get("limit", 10))
            return json.dumps({"news": news}, default=str)

        elif tool_name == "get_price_history_db":
            start_ts = None
            end_ts = None
            if tool_input.get("start_date"):
                start_ts = int(pd.Timestamp(tool_input["start_date"]).timestamp() * 1000)
            if tool_input.get("end_date"):
                end_ts = int(pd.Timestamp(tool_input["end_date"]).timestamp() * 1000)

            df = query_ohlcv(
                tool_input["asset_class"],
                tool_input["symbol"],
                tool_input.get("timeframe", "1d"),
                start_ts,
                end_ts,
            )
            if df.empty:
                return json.dumps({"error": "Sin datos locales para ese símbolo. Corré scripts/backfill_historical.py primero."})

            summary = {
                "rows": len(df),
                "from": str(df["date"].iloc[0]),
                "to": str(df["date"].iloc[-1]),
                "last_close": float(df["close"].iloc[-1]),
                "max_price": float(df["high"].max()),
                "min_price": float(df["low"].min()),
                "avg_volume": float(df["volume"].mean()),
            }
            return json.dumps(summary, default=str)

        elif tool_name == "get_trading_status":
            symbol = tool_input.get("symbol")
            result = get_trading_status(symbol.strip().upper() if symbol else None)
            return json.dumps(result, default=str)

        return json.dumps({"error": f"Tool desconocida: {tool_name}"})

    except Exception as e:
        return json.dumps({"error": str(e)})


def chat(user_message: str, history: list) -> tuple[str, list]:
    client = anthropic.Anthropic(api_key=ANTHROPIC_API_KEY)
    history.append({"role": "user", "content": user_message})

    while True:
        response = client.messages.create(
            model=ANTHROPIC_MODEL,
            max_tokens=4096,
            system=SYSTEM_PROMPT,
            tools=TOOLS,
            messages=history,
        )

        if response.stop_reason == "tool_use":
            tool_results = []
            assistant_content = response.content

            for block in response.content:
                if block.type == "tool_use":
                    result = run_tool(block.name, block.input)
                    tool_results.append({
                        "type": "tool_result",
                        "tool_use_id": block.id,
                        "content": result,
                    })

            history.append({"role": "assistant", "content": assistant_content})
            history.append({"role": "user", "content": tool_results})

        else:
            text = next((b.text for b in response.content if hasattr(b, "text")), "")
            history.append({"role": "assistant", "content": text})
            return text, history
