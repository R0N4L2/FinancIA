"""Claude analiza todo el sentimiento disponible y emite señal COMPRAR/MANTENER/VENDER."""

import json
import anthropic
from config_loader import CONN
from config import ANTHROPIC_API_KEY, ANTHROPIC_MODEL
from data.sentiment import (
    get_fear_greed, get_crypto_news, get_coingecko_sentiment,
    get_reddit_sentiment, get_global_market, get_trending_coins,
)
from data.market_data import fetch_ticker, fetch_ohlcv
from models.predictor import technical_analysis

_client = None


def _get_client():
    global _client
    if _client is None:
        _client = anthropic.Anthropic(api_key=ANTHROPIC_API_KEY)
    return _client


def _collect_all_data(symbol: str, exchange: str) -> dict:
    """Recolecta todas las fuentes de datos para un símbolo."""
    base = symbol.split("/")[0]

    data = {}

    try:
        data["ticker"] = fetch_ticker(symbol, exchange)
    except Exception as e:
        data["ticker"] = {"error": str(e)}

    try:
        df = fetch_ohlcv(symbol, "1d", 200, exchange)
        data["technical"] = technical_analysis(df)
    except Exception as e:
        data["technical"] = {"error": str(e)}

    try:
        data["fear_greed"] = get_fear_greed()
    except Exception as e:
        data["fear_greed"] = {"error": str(e)}

    try:
        data["coingecko"] = get_coingecko_sentiment(symbol)
    except Exception as e:
        data["coingecko"] = {"error": str(e)}

    try:
        data["news"] = get_crypto_news(symbol, limit=15)
    except Exception as e:
        data["news"] = {"error": str(e)}

    try:
        data["reddit"] = get_reddit_sentiment(symbol)
    except Exception as e:
        data["reddit"] = {"error": str(e)}

    try:
        data["global_market"] = get_global_market()
    except Exception as e:
        data["global_market"] = {"error": str(e)}

    try:
        data["trending"] = get_trending_coins()
    except Exception as e:
        data["trending"] = {"error": str(e)}

    return data


def analyze_sentiment(symbol: str, exchange: str = "binance") -> dict:
    """
    Recolecta datos de múltiples fuentes y usa Claude para generar
    una señal de trading con justificación completa.
    """
    raw = _collect_all_data(symbol, exchange)

    prompt = f"""Eres un analista financiero senior especializado en criptomonedas.
Analiza los siguientes datos de mercado y sentimiento para {symbol} y emite una señal de trading.

=== DATOS DISPONIBLES ===
{json.dumps(raw, indent=2, default=str, ensure_ascii=False)}

=== INSTRUCCIONES ===
Analiza de forma exhaustiva:
1. Precio actual, tendencia técnica (RSI, MACD, EMAs, Bollinger)
2. Sentimiento del mercado (Fear & Greed Index)
3. Noticias recientes (títulos y votos positivos/negativos)
4. Sentimiento en Reddit (posts populares)
5. Métricas globales del mercado crypto
6. Datos de comunidad de CoinGecko

Emite tu análisis en el siguiente formato JSON exacto (sin texto extra, solo JSON):
{{
  "signal": "COMPRAR" | "MANTENER" | "VENDER",
  "confidence": <número 0-100>,
  "price_target_7d": <precio objetivo en 7 días>,
  "stop_loss": <precio de stop loss sugerido>,
  "summary": "<resumen ejecutivo de 2-3 oraciones>",
  "bullish_factors": ["<factor 1>", "<factor 2>", ...],
  "bearish_factors": ["<factor 1>", "<factor 2>", ...],
  "news_sentiment": "positivo" | "neutro" | "negativo",
  "social_sentiment": "positivo" | "neutro" | "negativo",
  "technical_sentiment": "alcista" | "neutral" | "bajista",
  "risk_level": "bajo" | "medio" | "alto",
  "recommended_action": "<acción concreta a tomar, ej: comprar en el rango $X-$Y con stop en $Z>"
}}"""

    client = _get_client()
    response = client.messages.create(
        model=ANTHROPIC_MODEL,
        max_tokens=2048,
        messages=[{"role": "user", "content": prompt}],
    )

    text = response.content[0].text.strip()

    # Extraer JSON de la respuesta
    if "```json" in text:
        text = text.split("```json")[1].split("```")[0].strip()
    elif "```" in text:
        text = text.split("```")[1].split("```")[0].strip()

    try:
        analysis = json.loads(text)
    except json.JSONDecodeError:
        analysis = {
            "signal": "MANTENER",
            "confidence": 0,
            "summary": text,
            "error": "No se pudo parsear JSON",
        }

    analysis["symbol"] = symbol
    analysis["exchange"] = exchange
    analysis["raw_data"] = raw
    analysis["analyzed_at"] = __import__("datetime").datetime.utcnow().isoformat()

    return analysis
